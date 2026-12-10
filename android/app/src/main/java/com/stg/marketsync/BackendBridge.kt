package com.stg.marketsync

import android.content.Context
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.time.Instant
import java.util.concurrent.Executors
import javax.net.ssl.HttpsURLConnection

/** HTTPS only. Serial/latest-only queue prevents reordered observations at server. */
object BackendBridge {
    private val executor = Executors.newSingleThreadExecutor()
    private data class Pending(val serial: Long, val json: JSONObject, val state: VersionedState.Capture<MarketState.Snapshot>)
    private var pending: Pending? = null
    private var running = false
    private var serial = 0L

    @Synchronized fun submit(context: Context, candidate: MarketHeaderParser.Candidate?, foreground: Boolean,
                             scanStatus: String = if (foreground) "MARKET_NOT_DETECTED" else "SCAN_STOPPED") {
        val now = Instant.now().toString()
        val data = JSONObject().put("asset", candidate?.pair ?: "")
            .put("market_type", candidate?.type ?: "UNKNOWN")
            .put("confidence", 0.0) // Not a measured recognition confidence.
            .put("source", "ACCESSIBILITY")
            .put("status", if (!foreground) "QUOTEX_BACKGROUND" else if (candidate == null) "MARKET_NOT_DETECTED" else "DETECTED")
            .put("scan_status", scanStatus)
            .put("quotex_foreground", foreground).put("timestamp", now)
        serial += 1
        pending = Pending(serial, data, MarketState.capture())
        if (!running) {
            running = true
            executor.execute { drain(context.applicationContext) }
        }
    }
    private fun drain(context: Context) {
        while (true) {
            val item = synchronized(this) {
                val p = pending
                pending = null
                if (p == null) running = false
                p
            } ?: return
            var conn: HttpURLConnection? = null
            try {
                // Snapshot endpoint and token together: reconfiguration must not send an old token to a new host.
                val config = BridgeConfig.connection(context) ?: error("No connection settings")
                val token = config.token
                val url = URL(config.endpoint + "/api/detection/event?defer_analysis=true")
                require(url.protocol == "https" && LocalTls.valid(config.endpoint, config.certificatePin))
                val https = url.openConnection() as HttpsURLConnection
                // Do not override hostname verification; only the same-phone server uses a pin.
                if (config.certificatePin.isNotEmpty()) https.sslSocketFactory = LocalTls.socketFactory(config.certificatePin)
                conn = https
                conn.instanceFollowRedirects = false
                conn.connectTimeout = 3000
                conn.readTimeout = 6000
                conn.requestMethod = "POST"
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.setRequestProperty("X-Local-Token", token)
                conn.outputStream.use { it.write(item.json.toString().toByteArray(Charsets.UTF_8)) }
                if (conn.responseCode !in 200..299) error("Bridge error")
                if (conn.contentLengthLong > BoundedResponse.MAX_BYTES) error("Bridge response too large")
                val response = conn.inputStream.use { BoundedResponse.readUtf8(it) }
                val state = JSONObject(response).optJSONObject("status")
                val local = item.state.value
                val detected = state?.optJSONObject("detection")
                val matches = detected?.optString("asset") == local.pair && detected?.optString("market_type") == local.type
                synchronized(this) {
                    if (item.serial == serial && matches) {
                        val data = state?.optJSONObject("data_status")
                        val waitOnly = BridgeResponsePolicy.isWait(state?.optString("state"), state?.optString("signal"))
                        val source = if (waitOnly) BridgeResponsePolicy.safeSource(data?.optString("source", "") ?: "") else ""
                        val dataState = when {
                            !waitOnly -> "UNAVAILABLE"
                            data == null || !data.optBoolean("connected") -> "OFFLINE"
                            !data.optBoolean("fresh") -> "STALE"
                            else -> "FRESH (UNVERIFIED)"
                        }
                        val report = state?.optJSONObject("gate_evaluation")
                        val gateArray = report?.optJSONArray("blocking_gates")
                        val blocked = if (report?.optString("decision") == "WAIT" && gateArray != null && gateArray.length() <= 28) {
                            val values = (0 until gateArray.length()).map { gateArray.opt(it) }
                            if (values.all { it is String }) values.filterIsInstance<String>() else null
                        } else null
                        // Compare-and-set closes the gap between a UI market change and submit().
                        val backendStatus = if (waitOnly) "WAIT · ${BridgeResponsePolicy.waitReason(state?.optString("reason"))} · ${BridgeResponsePolicy.waitBlockers(blocked)}"
                            else "INVALID BACKEND RESPONSE"
                        val instance = state?.optString("observation_instance", "") ?: ""
                        val revision = state?.optLong("observation_revision", -1) ?: -1
                        val validIdentity = waitOnly && instance.matches(Regex("[0-9a-f]{32}")) && revision in 1..9007199254740992L
                        MarketState.updateIfCurrent(item.state, local.copy(backend = backendStatus,
                            dataSource = source, dataStatus = dataState,
                            bridgeInstance = if (validIdentity) instance else "", bridgeRevision = if (validIdentity) revision else -1))
                    }
                }
            } catch (_: Exception) {
                synchronized(this) {
                    if (item.serial == serial) MarketState.updateIfCurrent(item.state, item.state.value.copy(backend = "DATA OFFLINE"))
                }
            } finally { conn?.disconnect() }
        }
    }

    // Opt-in frame metadata and separately opted-in one-frame estimate. Never enqueue pixels or OCR text.
    private data class ScreenWork(val epoch: Long, val market: VersionedState.Capture<MarketState.Snapshot>,
        val frameId: Long, val observedAt: Long, val geometry: String, val candidates: Int, val ocr: String,
        val estimate: Map<String, String>?, val estimateSource: String?, val timeframeSeconds: Int?, val chartSession: String?,
        val association: BridgeResponsePolicy.GeometryAssociation?, val result: (String) -> Unit)
    private data class ScreenLease(val config: BridgeConfig.Connection, val instance: String, val revision: Long, val id: String)
    private data class ScreenRescan(val lease: String, val id: String, val baseline: Long)
    private val screenExecutor = Executors.newSingleThreadExecutor()
    private var screenEnabled = false
    private var screenEpoch = 0L
    private var screenRunning = false
    private var screenPending: ScreenWork? = null
    private var screenLease: ScreenLease? = null
    private var screenRescan: ScreenRescan? = null
    private var screenConnection: HttpsURLConnection? = null

    @Synchronized fun enableScreenDiagnostics() {
        screenEpoch += 1; screenEnabled = true; screenPending = null; screenLease = null; screenRescan = null
    }

    /** Cancel in-flight and queued work before an intervening invalid frame can be coalesced away.
     * A stop is best effort: an already delivered response cannot be recalled. */
    @Synchronized fun invalidateScreenDiagnostics() {
        if (!screenEnabled) return
        retireScreenLease()
    }

    // Caller holds this object's lock. The serial executor sends the best-effort
    // stop after earlier work; a stop for an old lease cannot revoke a new one.
    private fun retireScreenLease() {
        screenEpoch += 1; screenPending = null
        screenConnection?.disconnect()
        val old = screenLease; screenLease = null; screenRescan = null
        if (old != null) screenExecutor.execute { try { screenRequest(old.config, "/api/screen/stop", JSONObject().put("lease", old.id), null) } catch (_: Exception) {} }
    }

    @Synchronized fun disableScreenDiagnostics() {
        screenEnabled = false
        retireScreenLease()
    }

    @Synchronized fun submitScreenDiagnostics(context: Context, market: VersionedState.Capture<MarketState.Snapshot>,
        frameId: Long, observedAt: Long, geometry: String, candidates: Int, ocr: String,
        estimate: Map<String, String>?, estimateSource: String?, timeframeSeconds: Int?, chartSession: String?,
        association: BridgeResponsePolicy.GeometryAssociation?, result: (String) -> Unit) {
        val snapshot = market.value
        if (!screenEnabled || !BridgeResponsePolicy.screenMetadataAllowed(snapshot.bridgeInstance, snapshot.bridgeRevision,
                frameId, observedAt, geometry, candidates, ocr) || !BridgeResponsePolicy.screenEstimateAllowed(estimate, geometry) ||
            (estimate == null && estimateSource != null) ||
            (estimate != null && estimateSource !in setOf("USER_SCALE_UNVERIFIED", "OCR_AXIS_UNVERIFIED")) ||
            !BridgeResponsePolicy.screenTimeframeAllowed(timeframeSeconds, geometry) ||
            !BridgeResponsePolicy.screenChartSessionAllowed(chartSession, timeframeSeconds, geometry) ||
            !BridgeResponsePolicy.screenGeometryAllowed(association, frameId, geometry, candidates, ocr)) return
        screenPending = ScreenWork(screenEpoch, market, frameId, observedAt, geometry, candidates, ocr, estimate?.toMap(), estimateSource, timeframeSeconds, chartSession, association, result)
        if (!screenRunning) {
            screenRunning = true
            screenExecutor.execute { drainScreen(context.applicationContext) }
        }
    }

    private fun currentScreen(work: ScreenWork): Boolean {
        if (synchronized(this) { !screenEnabled || screenEpoch != work.epoch }) return false
        var current = false
        MarketState.ifCurrent(work.market) { current = true }
        return current && System.currentTimeMillis() - work.observedAt in 0L..5000L
    }

    private fun drainScreen(context: Context) {
        while (true) {
            val work = synchronized(this) {
                val next = screenPending; screenPending = null
                if (next == null) screenRunning = false
                next
            } ?: return
            if (!currentScreen(work)) continue
            try {
                val config = BridgeConfig.connection(context) ?: error("No local bridge")
                // Prevent screen-derived metadata being sent to a remote URL even if configured.
                require(java.net.URI(config.endpoint).host == "127.0.0.1" && LocalTls.valid(config.endpoint, config.certificatePin))
                val snapshot = work.market.value
                var lease = synchronized(this) { screenLease }
                if (lease == null || lease.config != config || lease.instance != snapshot.bridgeInstance || lease.revision != snapshot.bridgeRevision) {
                    val response = screenRequest(config, "/api/screen/start", JSONObject().put("instance", snapshot.bridgeInstance)
                        .put("revision", snapshot.bridgeRevision), work.epoch)
                    val id = response.optString("lease", "")
                    require(response.optString("state") == "WAIT" && id.matches(Regex("[0-9a-f]{32}")))
                    lease = ScreenLease(config, snapshot.bridgeInstance, snapshot.bridgeRevision, id)
                    if (!currentScreen(work)) {
                        try { screenRequest(config, "/api/screen/stop", JSONObject().put("lease", id), null) } catch (_: Exception) {}
                        continue
                    }
                    val installed = synchronized(this) {
                        if (screenEnabled && screenEpoch == work.epoch) { screenLease = lease; screenRescan = null; true } else false
                    }
                    if (!installed) {
                        try { screenRequest(config, "/api/screen/stop", JSONObject().put("lease", id), null) } catch (_: Exception) {}
                        continue
                    }
                }
                val chosenLease = lease ?: error("Screen lease unavailable")
                val body = JSONObject().put("lease", chosenLease.id).put("frame_id", work.frameId).put("observed_at_ms", work.observedAt)
                    .put("geometry_status", work.geometry).put("candidates", work.candidates).put("ocr_status", work.ocr)
                if (work.estimate != null) body.put("estimate", JSONObject(work.estimate)).put("estimate_source", work.estimateSource)
                if (work.timeframeSeconds != null) body.put("timeframe_seconds", work.timeframeSeconds)
                if (work.chartSession != null) body.put("chart_session", work.chartSession)
                if (work.association != null) body.put("geometry_association", JSONObject()
                    .put("frame_id", work.association.frameId).put("segment_id", work.association.segmentId)
                    .put("capture_generation", work.association.generation).put("elapsed_ms", work.association.elapsedMs)
                    .put("samples", work.association.samples))
                val response = screenRequest(config, "/api/screen/frame", body, work.epoch).optJSONObject("status") ?: error("Missing status")
                val diagnostic = response.optJSONObject("screen_diagnostic") ?: error("Missing diagnostic")
                require(BridgeResponsePolicy.isWait(response.optString("state"), response.optString("signal")) &&
                    response.optString("observation_instance") == snapshot.bridgeInstance &&
                    response.optLong("observation_revision", -1) == snapshot.bridgeRevision &&
                    diagnostic.optLong("frame_id", -1) == work.frameId && diagnostic.optString("classification") == "CLIENT_CLAIM")
                if (work.chartSession != null) {
                    val chart = diagnostic.optJSONObject("chart_context") ?: error("Missing chart claim")
                    require(chart.optString("status") == "CLAIM_UNVERIFIED" && chart.optString("session_claim") == work.chartSession &&
                        chart.optString("asset_claim") == snapshot.pair && chart.optString("market_type_claim") == snapshot.type &&
                        chart.optInt("period_seconds_claim", -1) == work.timeframeSeconds &&
                        chart.optString("account") == "UNKNOWN" && chart.optString("decision") == "WAIT")
                }
                val associationResult = if (work.association != null) {
                    val claim = diagnostic.optJSONObject("geometry_tracking") ?: error("Missing geometry diagnostic")
                    require(BridgeResponsePolicy.screenGeometryResponse(work.association, claim.optString("status"), claim.optString("reason"),
                        claim.optString("validation"), claim.optString("identity"), claim.optString("closure"), claim.optString("decision"),
                        claim.optLong("frame_id", -1), claim.optString("segment_id"), claim.optInt("capture_generation", -1),
                        claim.optInt("delivered_samples", -1)))
                    " Geometry association: ${claim.optInt("delivered_samples")} consecutively delivered client claims; unanchored."
                } else ""
                val tracking = diagnostic.optJSONObject("candle_tracking")
                val candleState = BridgeResponsePolicy.screenCandleTracking(tracking?.optString("status"), tracking?.optString("identity"),
                    tracking?.optString("timeframe"), tracking?.optString("scale"), tracking?.optString("closure"),
                    tracking?.optString("decision"), work.geometry, work.estimate != null)
                val research = diagnostic.optJSONObject("single_frame_research")
                val rawShapes = research?.optJSONArray("shapes")
                val shapeValues = if (rawShapes != null && rawShapes.length() <= 9) {
                    val entries = (0 until rawShapes.length()).map { rawShapes.opt(it) }
                    if (entries.all { it is String }) entries.filterIsInstance<String>() else null
                } else null
                val shapeCount = BridgeResponsePolicy.screenResearchCount(research?.optString("status"), research?.optString("source"),
                    research?.optString("identity"), research?.optString("closure"), research?.optString("confirmation"),
                    research?.optString("decision"), research?.optString("indicators"), research?.optString("zones"),
                    research?.optString("multi_timeframe"), research?.optLong("frame_id", -1) ?: -1, work.frameId,
                    shapeValues, work.estimate != null && candleState == "UNANCHORED")
                var rechecked = false
                // A server-side diagnostic recheck consumes a ticket against a later
                // frame while holding its revision lock; it can never authorize a signal.
                val previous = synchronized(this) { val old = screenRescan; screenRescan = null; old }
                if (work.geometry == "PARTIAL" && previous != null && previous.lease == chosenLease.id &&
                    previous.baseline < work.frameId && currentScreen(work)) {
                    try {
                        val checked = screenRequest(config, "/api/screen/rescan/finish", JSONObject()
                            .put("lease", chosenLease.id).put("rescan", previous.id).put("frame_id", work.frameId), work.epoch)
                        val checkedStatus = checked.optJSONObject("status")
                        rechecked = BridgeResponsePolicy.screenRescanAllowed(checked.optString("state"), checked.optString("classification"),
                            checked.optLong("baseline_frame_id", -1), checked.optLong("frame_id", -1), previous.baseline, work.frameId) &&
                            BridgeResponsePolicy.isWait(checkedStatus?.optString("state"), checkedStatus?.optString("signal")) &&
                            checkedStatus?.optString("observation_instance") == snapshot.bridgeInstance &&
                            checkedStatus?.optLong("observation_revision", -1) == snapshot.bridgeRevision
                    } catch (_: Exception) { /* Stale, revoked or unsupported bridge: remain WAIT. */ }
                }
                if (work.geometry == "PARTIAL" && currentScreen(work)) {
                    try {
                        val ticket = screenRequest(config, "/api/screen/rescan/start", JSONObject()
                            .put("lease", chosenLease.id).put("frame_id", work.frameId), work.epoch)
                        val id = ticket.optString("rescan", "")
                        if (ticket.optString("state") == "WAIT" && ticket.optString("classification") == "CLIENT_CLAIM" &&
                            id.matches(Regex("[0-9a-f]{32}")) && currentScreen(work)) {
                            synchronized(this) {
                                if (screenEnabled && screenEpoch == work.epoch && screenLease == chosenLease)
                                    screenRescan = ScreenRescan(chosenLease.id, id, work.frameId)
                            }
                        }
                    } catch (_: Exception) { /* No diagnostic ticket; never change WAIT. */ }
                }
                if (currentScreen(work)) work.result((if (rechecked)
                    "Backend WAIT: a newer unverified frame was rechecked."
                    else "Backend WAIT: screen metadata is an unverified client claim.") +
                    " Candle state $candleState; identity, timeframe, scale and closure UNKNOWN; no signal." + associationResult +
                    (if (shapeCount == null) "" else " Single-frame research: $shapeCount unconfirmed shapes; no time series or verified closure."))
            } catch (_: Exception) {
                synchronized(this) { if (screenEpoch == work.epoch) { screenLease = null; screenRescan = null } }
                if (currentScreen(work)) work.result("Backend screen diagnostic unavailable; WAIT. Retry on a later frame.")
            }
        }
    }

    private fun screenRequest(config: BridgeConfig.Connection, path: String, body: JSONObject, epoch: Long?): JSONObject {
        require(java.net.URI(config.endpoint).host == "127.0.0.1" && LocalTls.valid(config.endpoint, config.certificatePin))
        val connection = URL(config.endpoint + path).openConnection() as HttpsURLConnection
        try {
            synchronized(this) {
                if (epoch != null && (!screenEnabled || screenEpoch != epoch)) error("Screen session cancelled")
                if (epoch != null) screenConnection = connection
            }
            connection.sslSocketFactory = LocalTls.socketFactory(config.certificatePin)
            connection.instanceFollowRedirects = false; connection.connectTimeout = 3000; connection.readTimeout = 6000
            connection.requestMethod = "POST"; connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json")
            connection.setRequestProperty("X-Local-Token", config.token)
            val bytes = body.toString().toByteArray(Charsets.UTF_8)
            require(bytes.size <= 2048)
            connection.outputStream.use { it.write(bytes) }
            if (connection.responseCode !in 200..299 || connection.contentLengthLong > BoundedResponse.MAX_BYTES) error("Bridge unavailable")
            return JSONObject(connection.inputStream.use { BoundedResponse.readUtf8(it) })
        } finally {
            synchronized(this) { if (screenConnection === connection) screenConnection = null }
            connection.disconnect()
        }
    }

}
