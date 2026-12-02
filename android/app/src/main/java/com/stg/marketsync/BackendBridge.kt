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
                        // Compare-and-set closes the gap between a UI market change and submit().
                        val backendStatus = if (waitOnly) "WAIT · ${BridgeResponsePolicy.waitReason(state?.optString("reason"))}"
                            else "INVALID BACKEND RESPONSE"
                        MarketState.updateIfCurrent(item.state, local.copy(backend = backendStatus,
                            dataSource = source, dataStatus = dataState))
                    }
                }
            } catch (_: Exception) {
                synchronized(this) {
                    if (item.serial == serial) MarketState.updateIfCurrent(item.state, item.state.value.copy(backend = "DATA OFFLINE"))
                }
            } finally { conn?.disconnect() }
        }
    }
}
