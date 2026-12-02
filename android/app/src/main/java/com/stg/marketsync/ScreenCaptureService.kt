package com.stg.marketsync

import android.app.Activity
import android.app.KeyguardManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.util.DisplayMetrics

/** User-consented, non-persistent diagnostic capture. No image is saved, logged or sent. */
class ScreenCaptureService : Service() {
    companion object {
        const val START = "com.stg.marketsync.capture.START"
        const val PAUSE = "com.stg.marketsync.capture.PAUSE"
        const val RESUME = "com.stg.marketsync.capture.RESUME"
        const val STOP = "com.stg.marketsync.capture.STOP"
        @Volatile var active = false
            private set
    }
    private val main = Handler(android.os.Looper.getMainLooper())
    private lateinit var worker: HandlerThread
    private lateinit var workerHandler: Handler
    private var projection: MediaProjection? = null
    private var display: VirtualDisplay? = null
    private var reader: ImageReader? = null
    private var width = 0; private var height = 0; private var density = 0
    private var crop = floatArrayOf(0f, 0f, 1f, 1f)
    private var bull = 0; private var bear = 0
    private var allowOtc = false
    private var sendDiagnostics = false
    private var sendEstimate = false
    private var axisEstimate = false
    private var sendTimeframe = false
    private var lastDiagnosticSent = 0L // Main thread; metadata transport is separately opted in.
    private var lastDiagnosticStatus = ""
    private var lastPublishedAt = 0L // Main-thread monotonic acquisition time, not candle time.
    private var ocrCrop: FloatArray? = null
    private var headerCrop: FloatArray? = null
    private var timeframeCrop: FloatArray? = null
    private var axisCrop: FloatArray? = null
    private var lastAxisTime = 0L // Worker only; axis readings are never reused for prices.
    private val axisScale = AxisScaleTracker() // In-memory, unverified consistency diagnostics only.
    private var ocr: LocalTextOcr? = null // Worker only.
    private var ocrFailed = false
    private var lastOcrTime = 0L
    private var frameId = 0L
    @Volatile private var estimateInputs: Array<String>? = null
    private var estimateDeadline = 0L
    @Volatile private var generation = 0
    @Volatile private var paused = false
    @Volatile private var lastFrame = 0L
    private val frameHealth = FrameHealth() // Worker thread only; sampled hashes never prove feed freshness.
    private val diagnosticRescan = DiagnosticRescan() // Worker only; no signal authority.
    private val chartLayout = ChartLayoutGuard() // Worker only; matching geometry is not source verification.
    private val chartIdentity = ChartObservationIdentity() // Worker only; OCR agreement remains an unverified claim.
    private var hashGeneration = -1 // Reset change detection after every pause/resume.
    private var hashMarketRevision = -1L
    private val marketListener: (MarketState.Snapshot) -> Unit = {
        workerHandler.post { diagnosticRescan.reset(); chartLayout.reset(); chartIdentity.reset(); axisScale.reset() }
        if (active && !paused && sendDiagnostics) BackendBridge.invalidateScreenDiagnostics()
        if (active && !paused && ScreenObservationState.current.status in setOf("PARTIAL", "MISSING", "INVALID"))
            ScreenObservationState.set(ScreenObservationState.Snapshot("RESYNC_REQUIRED", "Market observation changed; waiting for a fresh frame"))
    }
    private var finalStatus = "STOPPED"
    private var finalDetail = "Capture stopped"
    private val projectionCallback = object : MediaProjection.Callback() {
        override fun onStop() { fail("INTERRUPTED", "Android stopped screen sharing; fresh permission required") }
        override fun onCapturedContentResize(width: Int, height: Int) {
            if (width != this@ScreenCaptureService.width || height != this@ScreenCaptureService.height)
                fail("RESYNC_REQUIRED", "Capture dimensions changed; stop and grant fresh permission")
        }
    }
    private val watchdog = object : Runnable {
        override fun run() {
            if (active && !paused) {
                val locked = (getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked
                val interactive = (getSystemService(Context.POWER_SERVICE) as PowerManager).isInteractive
                if (locked || !interactive) { fail("INTERRUPTED", "Screen locked or off; permission must be requested again"); return }
                val m = MarketState.current
                if (!ScreenObservationPolicy.mayInspectWithOtcOptIn(BridgeConfig.enabled(this@ScreenCaptureService), m.detection, m.type, m.pair, m.timestamp, System.currentTimeMillis(), allowOtc)) {
                    if (sendDiagnostics) BackendBridge.invalidateScreenDiagnostics()
                    if (ScreenObservationState.current.status in setOf("PARTIAL", "MISSING"))
                        ScreenObservationState.set(ScreenObservationState.Snapshot("WAITING_FOR_TARGET", "Selected supported market header not currently observed; old results discarded"))
                }
                val current = ScreenObservationState.current
                if (current.frameId > 0 && current.status in setOf("PARTIAL", "MISSING", "INVALID", "UNCHANGED_UNVERIFIED", "BLANK_FRAME") &&
                    ScreenObservationPolicy.publishedFrameStale(lastPublishedAt, SystemClock.elapsedRealtime())) {
                    generation++; lastPublishedAt = 0L; estimateInputs = null
                    if (sendDiagnostics) BackendBridge.invalidateScreenDiagnostics()
                    workerHandler.post { diagnosticRescan.reset(); chartLayout.reset(); chartIdentity.reset(); axisScale.reset() }
                    ScreenObservationState.set(ScreenObservationState.Snapshot("STALE", "No recent published frame; prior observation discarded. Fresh chart, scale and identity required; WAIT."))
                }
                if (SystemClock.elapsedRealtime() - lastFrame > 10000) { fail("INTERRUPTED", "No readable frames; permission must be requested again"); return }
            }
            main.postDelayed(this, 2000)
        }
    }
    override fun onBind(intent: Intent?): IBinder? = null
    override fun onCreate() {
        super.onCreate()
        worker = HandlerThread("stg-screen-observation").apply { start() }
        workerHandler = Handler(worker.looper)
        MarketState.subscribe(marketListener)
    }
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            START -> startCapture(intent)
            PAUSE -> if (active && !paused) {
                generation++; paused = true; estimateInputs = null
                BackendBridge.disableScreenDiagnostics()
                workerHandler.post { diagnosticRescan.reset(); axisScale.reset() }
                display?.setSurface(null)
                reader?.setOnImageAvailableListener(null, null); reader?.close(); reader = null
                ScreenObservationState.set(ScreenObservationState.Snapshot("PAUSED", "No frames acquired; resume or stop"))
            }
            RESUME -> if (active && paused) {
                try {
                    generation++; paused = false; lastFrame = SystemClock.elapsedRealtime(); lastDiagnosticSent = 0L; lastDiagnosticStatus = ""
                    if (sendDiagnostics) BackendBridge.enableScreenDiagnostics()
                    val next = createReader(); reader = next
                    display?.setSurface(next.surface) ?: error("Display unavailable")
                    ScreenObservationState.set(ScreenObservationState.Snapshot("RESYNC_REQUIRED", "Waiting for a fresh frame; all prior observations discarded"))
                } catch (_: Exception) { fail("INTERRUPTED", "Resume failed; fresh permission required") }
            }
            STOP -> fail("STOPPED", "Capture stopped by user")
            else -> stopSelf()
        }
        return START_NOT_STICKY
    }
    @Suppress("DEPRECATION")
    private fun startCapture(intent: Intent) {
        if (active) return
        // A service must enter foreground before consuming the Android consent result.
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("screen_capture", "Screen observation", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 1, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        startForeground(1002, Notification.Builder(this, "screen_capture").setSmallIcon(android.R.drawable.ic_menu_camera)
            .setContentTitle("Screen observation active").setContentText("Screen sharing is on. Tap to pause or stop. No signals.")
            .setContentIntent(open).setOngoing(true).build())
        try {
            val result = intent.getIntExtra("result", Activity.RESULT_CANCELED)
            val data = if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra("data", Intent::class.java) else intent.getParcelableExtra("data")
            val area = intent.getFloatArrayExtra("crop") ?: error("No chart crop")
            require(result == Activity.RESULT_OK && data != null && area.size == 4 && area.all { it.isFinite() && it in 0f..1f })
            require(area[0] < area[2] && area[1] < area[3])
            crop = area.copyOf(); bull = intent.getIntExtra("bull", 0); bear = intent.getIntExtra("bear", 0)
            allowOtc = intent.getBooleanExtra("allow_otc", false)
            sendDiagnostics = intent.getBooleanExtra("send_diagnostics", false)
            sendEstimate = intent.getBooleanExtra("send_estimate", false)
            axisEstimate = intent.getBooleanExtra("axis_estimate", false)
            sendTimeframe = intent.getBooleanExtra("send_timeframe", false)
            require(!sendEstimate || (sendDiagnostics && (intent.getStringArrayExtra("scale") != null || axisEstimate)))
            if (sendDiagnostics) {
                val connection = BridgeConfig.connection(this) ?: error("Local bridge unavailable")
                require(java.net.URI(connection.endpoint).host == "127.0.0.1" && LocalTls.valid(connection.endpoint, connection.certificatePin))
            }
            estimateInputs = intent.getStringArrayExtra("scale")?.also { s ->
                require(s.size == 4 && s[0].toInt() in 0..99 && s[2].toInt() in 1..100 && s[0].toInt() < s[2].toInt())
                require(s[1].matches(Regex("[0-9]{1,12}(\\.[0-9]{1,12})?")) && s[3].matches(Regex("[0-9]{1,12}(\\.[0-9]{1,12})?")))
                require(java.math.BigDecimal(s[1]) > java.math.BigDecimal(s[3]) && java.math.BigDecimal(s[3]).signum() > 0)
            }?.copyOf()
            estimateDeadline = SystemClock.elapsedRealtime() + 30000L
            fun readCrop(key: String): FloatArray? = intent.getFloatArrayExtra(key)?.also { a ->
                require(a.size == 4 && a.all { it.isFinite() && it in 0f..1f } && a[0] < a[2] && a[1] < a[3])
            }?.copyOf()
            ocrCrop = readCrop("ocr_crop")
            headerCrop = readCrop("header_crop")
            timeframeCrop = readCrop("timeframe_crop")
            axisCrop = readCrop("axis_crop")
            require(axisCrop == null || estimateInputs == null)
            require(!axisEstimate || axisCrop != null)
            require(!sendEstimate || estimateInputs != null || axisEstimate)
            require((headerCrop == null) == (timeframeCrop == null))
            require(!sendTimeframe || (sendDiagnostics && headerCrop != null && timeframeCrop != null))
            val metrics = DisplayMetrics()
            @Suppress("DEPRECATION")
            (getSystemService(WINDOW_SERVICE) as android.view.WindowManager).defaultDisplay.getRealMetrics(metrics)
            width = metrics.widthPixels; height = metrics.heightPixels; density = metrics.densityDpi
            require(width in 1..8192 && height in 1..8192)
            val manager = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
            val p = manager.getMediaProjection(result, data) ?: error("Projection unavailable")
            projection = p; p.registerCallback(projectionCallback, main)
            val r = createReader(); reader = r
            display = p.createVirtualDisplay("STG user observation", width, height, density,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, r.surface, null, main) ?: error("Display unavailable")
            active = true; paused = false; lastFrame = SystemClock.elapsedRealtime(); lastDiagnosticSent = 0L; lastDiagnosticStatus = ""
            if (sendDiagnostics) BackendBridge.enableScreenDiagnostics()
            ScreenObservationState.set(ScreenObservationState.Snapshot("STARTING", "Waiting for screen frames; no verified market data"))
            main.postDelayed(watchdog, 2000)
        } catch (_: Exception) { fail("INTERRUPTED", "Capture could not start; fresh consent required") }
    }
    private fun createReader(): ImageReader {
        val r = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 2)
        r.setOnImageAvailableListener({ source ->
            val rev = generation
            try {
                val image = source.acquireLatestImage() ?: return@setOnImageAvailableListener
                image.use {
                    if (paused || !active || rev != generation) return@use
                    val now = SystemClock.elapsedRealtime()
                    if (now - lastFrame < 900) return@use
                    lastFrame = now
                    frameId += 1
                    val observedAt = System.currentTimeMillis()
                    val currentFrameId = frameId
                    val locked = (getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager).isKeyguardLocked
                    val interactive = (getSystemService(Context.POWER_SERVICE) as PowerManager).isInteractive
                    if (locked || !interactive) { main.post { fail("INTERRUPTED", "Screen locked or off") }; return@use }
                    if (hashGeneration != rev) { frameHealth.reset(); diagnosticRescan.reset(); chartLayout.reset(); chartIdentity.reset(); axisScale.reset(); hashGeneration = rev }
                    // Do not inspect pixels unless the separately enabled accessibility monitor
                    // currently sees the selected package/header with an explicit market label.
                    // This is a safety restriction, not verification of the app or market.
                    val market = MarketState.capture()
                    val observed = market.value
                    if (hashMarketRevision != market.revision) {
                        if (hashMarketRevision >= 0) estimateInputs = null // Any revision could hide an intervening switch.
                        frameHealth.reset(); diagnosticRescan.reset(); chartLayout.reset(); chartIdentity.reset(); axisScale.reset(); hashMarketRevision = market.revision
                    }
                    if (!ScreenObservationPolicy.mayInspectWithOtcOptIn(BridgeConfig.enabled(this), observed.detection,
                            observed.type, observed.pair, observed.timestamp, System.currentTimeMillis(), allowOtc)) {
                        diagnosticRescan.reset(); chartLayout.reset(); chartIdentity.reset(); axisScale.reset(); estimateInputs = null
                        main.post { if (active && !paused && generation == rev) {
                            if (sendDiagnostics) BackendBridge.invalidateScreenDiagnostics()
                            ScreenObservationState.set(ScreenObservationState.Snapshot("WAITING_FOR_TARGET", "Explicit NORMAL market header not observed or OTC excluded; no pixels inspected."))
                        } }
                        return@use
                    }
                    if (image.width != width || image.height != height) { main.post { fail("RESYNC_REQUIRED", "Capture size changed") }; return@use }
                    val l = (crop[0] * width).toInt().coerceIn(0, width - 1); val t = (crop[1] * height).toInt().coerceIn(0, height - 1)
                    val rgt = (crop[2] * width).toInt().coerceIn(l + 1, width); val bot = (crop[3] * height).toInt().coerceIn(t + 1, height)
                    val w = rgt - l; val h = bot - t
                    if (w.toLong() * h > 2_000_000 || w > 4096 || h > 4096) { main.post { fail("INVALID", "Chart crop too large") }; return@use }
                    val plane = image.planes[0]; val buf = plane.buffer; val pixels = IntArray(w * h)
                    var hash = 1
                    for (y in 0 until h) for (x in 0 until w) {
                        val pos = (t + y) * plane.rowStride + (l + x) * plane.pixelStride
                        val red = buf.get(pos).toInt() and 255; val green = buf.get(pos + 1).toInt() and 255; val blue = buf.get(pos + 2).toInt() and 255
                        val rgb = (red shl 16) or (green shl 8) or blue
                        pixels[y * w + x] = rgb
                        if (x % 32 == 0 && y % 32 == 0) hash = 31 * hash + rgb
                    }
                    if (pixels.all { it == pixels[0] }) {
                        diagnosticRescan.reset(); chartLayout.reset(); chartIdentity.reset(); axisScale.reset(); estimateInputs = null
                        pixels.fill(0)
                        main.post {
                            publishFrame(market, rev, now, ScreenObservationState.Snapshot("BLANK_FRAME", "Uniform selected region; no OCR or candidates", observedAt, 0, currentFrameId, if (ocrCrop == null && headerCrop == null) "DISABLED" else "NOT_SAMPLED"))
                        }
                        return@use
                    }
                    val health = frameHealth.observe(hash, now)
                    var ocrText = if (ocrCrop == null) "OCR disabled" else "OCR not sampled on this frame"
                    var contextText = if (headerCrop == null) "Market/timeframe OCR disabled" else "Market/timeframe OCR not sampled on this frame"
                    var contextStatus = if (headerCrop == null) "DISABLED" else "NOT_SAMPLED"
                    var contextConflict = false
                    var timeframeClaim: Int? = null
                    var contextSampled = false
                    var contextPair: String? = null
                    var contextMarket: String? = null
                    var contextPeriod: Int? = null
                    var ocrResult: OcrProvider.Result? = null
                    var axisSampled = false
                    var axisReading: AxisScaleEvidence.Reading? = null
                    var axisBounds: List<Int>? = null
                    val result = try {
                        val axis = axisCrop
                        if (axis != null && health.state != "UNCHANGED_UNVERIFIED" && (lastAxisTime == 0L || now - lastAxisTime >= 5000)) {
                            lastAxisTime = now; axisSampled = true
                            val al = (axis[0] * w).toInt().coerceIn(0, w - 1); val at = (axis[1] * h).toInt().coerceIn(0, h - 1)
                            val ar = (axis[2] * w).toInt().coerceIn(al + 1, w); val ab = (axis[3] * h).toInt().coerceIn(at + 1, h)
                            axisBounds = listOf(al, at, ar, ab)
                            val aw = ar - al; val ah = ab - at
                            if (aw <= 1024 && ah <= 1024 && aw.toLong() * ah <= 500000) {
                                val axisPixels = IntArray(aw * ah)
                                try {
                                    for (yy in 0 until ah) System.arraycopy(pixels, (at + yy) * w + al, axisPixels, yy * aw, aw)
                                    val provider = ocr ?: LocalTextOcr(applicationContext).also { ocr = it }
                                    axisReading = provider.recognizeAxis(axisPixels, aw, ah, currentFrameId, observedAt)
                                } catch (_: Exception) { axisReading = null }
                                finally { axisPixels.fill(0) }
                            }
                        }
                        val area = ocrCrop
                        if ((area != null || headerCrop != null) && !ocrFailed && health.state != "UNCHANGED_UNVERIFIED" && (lastOcrTime == 0L || now - lastOcrTime >= 5000)) {
                            lastOcrTime = now
                            if (area != null) {
                                val ol = (area[0] * w).toInt().coerceIn(0, w - 1); val ot = (area[1] * h).toInt().coerceIn(0, h - 1)
                                val oright = (area[2] * w).toInt().coerceIn(ol + 1, w); val ob = (area[3] * h).toInt().coerceIn(ot + 1, h)
                                val ow = oright - ol; val oh = ob - ot
                                if (ow > 1024 || oh > 1024 || ow.toLong() * oh > 500000) {
                                    ocrFailed = true; ocrText = "OCR_FAILED: selected region too large"
                                } else {
                                    val cropPixels = IntArray(ow * oh)
                                    try {
                                        for (yy in 0 until oh) System.arraycopy(pixels, (ot + yy) * w + ol, cropPixels, yy * ow, ow)
                                        val provider = ocr ?: LocalTextOcr(applicationContext).also { ocr = it }
                                        val raw = provider.recognize(cropPixels, ow, oh, currentFrameId, observedAt)
                                        val read = OcrFieldParser.validateResult(raw, "price", currentFrameId, observedAt,
                                            System.currentTimeMillis(), ow, oh)
                                        ocrResult = read
                                        if (read.status == "OCR_FAILED") ocrFailed = true
                                        ocrText = if (read.text != null) "${read.status}: ${read.text} (unverified, model confidence ${read.confidence}, crop-relative box ${read.bounds})" else "${read.status}: ${read.reason}"
                                    } catch (_: Exception) { ocrFailed = true; ocrText = "OCR_UNAVAILABLE" }
                                    finally { cropPixels.fill(0) }
                                }
                            }
                            val headerRegion = headerCrop; val timeframeRegion = timeframeCrop
                            if (headerRegion != null && timeframeRegion != null) contextSampled = true
                            if (!ocrFailed && headerRegion != null && timeframeRegion != null) {
                                try {
                                    val header = recognizeContextRegion(plane, width, height, headerRegion, "header", currentFrameId, observedAt)
                                    val timeframe = recognizeContextRegion(plane, width, height, timeframeRegion, "timeframe", currentFrameId, observedAt)
                                    if (header.status == "OCR_FAILED" || timeframe.status == "OCR_FAILED") ocrFailed = true
                                    contextStatus = if (ocrFailed) "OCR_FAILED" else if (header.status == "OCR_ESTIMATE" && timeframe.status == "OCR_ESTIMATE") "OCR_ESTIMATE" else "OCR_UNKNOWN"
                                    contextConflict = OcrFieldParser.conflictsWithHeader(header.text, observed.pair, observed.type)
                                    val candidate = header.text?.let { MarketHeaderParser.parse(it) }
                                    if (!ocrFailed && header.status == "OCR_ESTIMATE" && timeframe.status == "OCR_ESTIMATE") {
                                        contextPair = candidate?.pair; contextMarket = candidate?.type
                                        contextPeriod = timeframe.text?.removeSuffix("m")?.toIntOrNull()?.times(60)
                                            ?.takeIf { BridgeResponsePolicy.screenTimeframeAllowed(it, "PARTIAL") }
                                    }
                                    contextText = when {
                                        contextConflict -> "OCR/accessibility market conflict; frame discarded."
                                        else -> "OCR market=${header.text ?: "UNKNOWN"}, timeframe=${timeframe.text ?: "UNKNOWN"}; unverified, no candle timestamp or closure."
                                    }
                                } catch (_: Exception) { ocrFailed = true; contextText = "Market/timeframe OCR unavailable" }
                            }
                        } else if (ocrFailed) ocrText = "OCR_UNAVAILABLE: restart capture to retry"
                        ScreenCandleExtractor.extract(pixels, w, h, bull, bear)
                    } finally { pixels.fill(0) } // Best effort; OS buffers are managed by Android.
                    val sampledOcrUnknown = ocrResult != null && ocrResult?.status != "OCR_ESTIMATE"
                    val layout = if (contextConflict || ocrFailed || sampledOcrUnknown || result.status != "PARTIAL" || health.state == "UNCHANGED_UNVERIFIED") {
                        chartLayout.reset()
                        ChartLayoutGuard.Observation("UNKNOWN", "Geometry or context unavailable; scale continuity unknown")
                    } else chartLayout.observeFrame(w, h, result.shapes, currentFrameId, now, observedAt, rev, market.revision)
                    if (layout.state in setOf("UNKNOWN", "CHANGED")) {
                        estimateInputs = null
                        diagnosticRescan.reset(); chartIdentity.reset()
                    }
                    val identity = if (contextSampled && layout.state in setOf("BASELINE", "STABLE_UNVERIFIED"))
                        chartIdentity.observe(currentFrameId, now, SystemClock.elapsedRealtime(), contextPair, contextMarket, contextPeriod,
                            observed.pair, observed.type)
                    else ChartObservationIdentity.Result("UNKNOWN")
                    val identityInvalid = contextSampled && identity.status in setOf("UNKNOWN", "INVALID", "CHANGED")
                    if (identityInvalid) {
                        estimateInputs = null; diagnosticRescan.reset(); chartLayout.reset()
                    }
                    if (sendTimeframe && identity.status == "CLAIM_UNVERIFIED") timeframeClaim = identity.periodSeconds
                    var axisState = if (axisCrop == null) "DISABLED" else "NOT_SAMPLED"
                    if (contextConflict || ocrFailed || identityInvalid || layout.state != "STABLE_UNVERIFIED" ||
                        result.status != "PARTIAL" || health.state == "UNCHANGED_UNVERIFIED") {
                        axisScale.reset()
                        if (axisSampled) axisState = "UNKNOWN"
                    } else if (axisSampled) {
                        val reading = axisReading; val bounds = axisBounds
                        val candidate = if (reading != null && bounds != null) AxisScaleEvidence.candidate(
                            reading, currentFrameId, observedAt, System.currentTimeMillis(), w, h, bounds) else null
                        axisState = axisScale.observe(currentFrameId, now, candidate)
                    }
                    if (axisSampled && axisState in setOf("UNKNOWN", "CHANGED_UNVERIFIED")) diagnosticRescan.reset()
                    val inputs = estimateInputs
                    var estimatePayload: Map<String, String>? = null
                    var estimateSource: String? = null
                    var estimateNote = "Layout ${layout.state}: ${layout.reason}. "
                    if (axisEstimate && axisSampled && !identityInvalid &&
                        (headerCrop == null || identity.status == "CLAIM_UNVERIFIED")) {
                        val axisResult = AxisPriceEstimate.estimate(axisReading, currentFrameId, observedAt,
                            System.currentTimeMillis(), w, h, axisBounds, axisState, layout.state, result.shapes)
                        val last = axisResult.candles.lastOrNull()
                        if (last != null && sendEstimate) {
                            estimatePayload = mapOf("open" to last.open, "high" to last.high, "low" to last.low, "close" to last.close)
                            estimateSource = "OCR_AXIS_UNVERIFIED"
                        }
                        estimateNote = if (last == null) "Axis price mapping ${axisResult.status}: ${axisResult.reason}" else
                            "OCR-axis SCREEN_ESTIMATED: ${axisResult.candles.size} candidates; last O=${last.open} H=${last.high} L=${last.low} C=${last.close}. Unverified linear scale; candle time/closure UNKNOWN."
                    }
                    if (inputs != null && layout.state == "STABLE_UNVERIFIED" &&
                        (headerCrop == null || identity.status == "CLAIM_UNVERIFIED")) {
                        estimateInputs = null // One frame only; no reuse after chart scaling or switching.
                        if (now > estimateDeadline) {
                            estimateNote = "Manual scale expired before an eligible frame."
                        } else {
                            val top = inputs[0].toInt() * (h - 1) / 100
                            val bottom = inputs[2].toInt() * (h - 1) / 100
                            val scale = ScreenPriceEstimate.Calibration(top, bottom, java.math.BigDecimal(inputs[1]), java.math.BigDecimal(inputs[3]))
                            val estimate = ScreenPriceEstimate.estimate(result.shapes, h, scale, currentFrameId)
                            val last = estimate.candles.lastOrNull()
                            if (last != null && sendEstimate) {
                                estimatePayload = mapOf("open" to last.open, "high" to last.high, "low" to last.low, "close" to last.close)
                                estimateSource = "USER_SCALE_UNVERIFIED"
                            }
                            estimateNote = if (last == null) "Scale ${estimate.status}: ${estimate.reason}" else
                                "${estimate.status}: ${estimate.candles.size} candidates; last O=${last.open} H=${last.high} L=${last.low} C=${last.close}. User-claimed linear scale, not verified; candle time/closure UNKNOWN."
                        }
                    }
                    val axisUnsafe = axisSampled && axisState in setOf("UNKNOWN", "CHANGED_UNVERIFIED")
                    val recheck = if (axisUnsafe || ocrCrop == null || ocrFailed || contextConflict || identityInvalid || layout.state != "STABLE_UNVERIFIED" || result.status != "PARTIAL" || health.state == "UNCHANGED_UNVERIFIED") {
                        diagnosticRescan.reset()
                        "WAIT: OCR, candidate geometry or frame freshness unavailable."
                    } else {
                        val frame = DiagnosticRescan.Frame(currentFrameId, now, observedAt, rev, market.revision, w, h, result.shapes)
                        val check = diagnosticRescan.observe(frame, ocrResult)
                        "${check.status}: ${check.reason}"
                    }
                    val newest = result.shapes.lastOrNull()
                    val geometry = if (newest == null) "No candidate" else "Last candidate crop-relative bounds=(${newest.left},${newest.top},${newest.right},${newest.bottom}), body y=${newest.bodyTop}..${newest.bodyBottom}, color=${newest.direction}, range=${newest.bottom - newest.top + 1}px, upper=${newest.bodyTop - newest.top}px, lower=${newest.bottom - newest.bodyBottom}px, clipped=${newest.clipped}, completion=${newest.completion}"
                    val unchanged = health.state == "UNCHANGED_UNVERIFIED"
                    val metadataOcr = if (ocrFailed) "OCR_FAILED" else if (ocrCrop != null) ocrResult?.status ?: "NOT_SAMPLED" else contextStatus
                    val snapshot = if (unchanged) ScreenObservationState.Snapshot("UNCHANGED_UNVERIFIED",
                        "Sampled crop unchanged for ${health.unchangedForMs} ms; feed freshness unknown, candidates cleared. A static market is not proof of a stalled feed.", observedAt, 0, currentFrameId, metadataOcr)
                    else if (contextConflict) ScreenObservationState.Snapshot("INVALID",
                        "OCR/accessibility market conflict; frame and estimate discarded. Both sources are unverified. WAIT.", observedAt, 0, currentFrameId, metadataOcr)
                    else if (identityInvalid) ScreenObservationState.Snapshot("INVALID",
                        "Chart identity ${identity.status}; scale and prior identity discarded. WAIT.", observedAt, 0, currentFrameId, metadataOcr)
                    else if (layout.state != "STABLE_UNVERIFIED") ScreenObservationState.Snapshot("INVALID",
                        "Layout ${layout.state}: ${layout.reason}. No estimate or candle identity; WAIT.", observedAt, 0, currentFrameId, metadataOcr)
                    else if (axisUnsafe) ScreenObservationState.Snapshot("INVALID",
                        "Axis $axisState: ambiguous labels or changed mapping; local baseline discarded. Price mapping BLOCK; WAIT.", observedAt, 0, currentFrameId, metadataOcr)
                    else ScreenObservationState.Snapshot(result.status,
                        "Frame $currentFrameId · consented screen capture, source unverified · chart crop screen bounds=($l,$t,$rgt,$bot), $w × $h; $geometry; sampled change=${health.state}. Geometry segment ${layout.segmentId ?: "UNKNOWN"}, ${layout.samples} samples, candidate ${layout.candidateState}; no candle identity or closure. $ocrText. $contextText. Axis $axisState; no verified mapping. Chart identity ${identity.status} (never verified). Diagnostic recheck $recheck. $estimateNote No verified price, candle time or closure.", observedAt, result.shapes.size, currentFrameId, metadataOcr)
                    val claimedPeriod = if (snapshot.status == "PARTIAL") timeframeClaim else null
                    val sessionClaim = if (claimedPeriod != null) identity.sessionId else null
                    val association = if (snapshot.status == "PARTIAL" && layout.segmentId != null && layout.samples >= 2)
                        BridgeResponsePolicy.GeometryAssociation(currentFrameId, layout.segmentId, rev, now, layout.samples) else null
                    main.post { publishFrame(market, rev, now, snapshot, estimatePayload, estimateSource, claimedPeriod, sessionClaim, association) }
                }
            } catch (_: Exception) { main.post { if (active && generation == rev) fail("INTERRUPTED", "Frame processing failed") } }
        }, workerHandler)
        return r
    }
    /** Worker-only. Each typed region is bounded and cleared; no raw OCR text is retained or sent. */
    private fun recognizeContextRegion(plane: android.media.Image.Plane, width: Int, height: Int, area: FloatArray,
                                       field: String, frameId: Long, observedAt: Long): OcrProvider.Result {
        val left = (area[0] * width).toInt().coerceIn(0, width - 1)
        val top = (area[1] * height).toInt().coerceIn(0, height - 1)
        val right = (area[2] * width).toInt().coerceIn(left + 1, width)
        val bottom = (area[3] * height).toInt().coerceIn(top + 1, height)
        val w = right - left; val h = bottom - top
        if (w > 1024 || h > 1024 || w.toLong() * h > 500000)
            return OcrProvider.Result("OCR_FAILED", frameId, observedAt, reason = "OCR region too large")
        val region = IntArray(w * h)
        try {
            val buffer = plane.buffer
            for (y in 0 until h) for (x in 0 until w) {
                val pos = (top + y) * plane.rowStride + (left + x) * plane.pixelStride
                region[y * w + x] = ((buffer.get(pos).toInt() and 255) shl 16) or
                    ((buffer.get(pos + 1).toInt() and 255) shl 8) or (buffer.get(pos + 2).toInt() and 255)
            }
            val provider = ocr ?: LocalTextOcr(applicationContext).also { ocr = it }
            val raw = provider.recognizeField(region, w, h, frameId, observedAt, field)
            return OcrFieldParser.validateResult(raw, field, frameId, observedAt, System.currentTimeMillis(), w, h)
        } finally { region.fill(0) }
    }

    /** Runs on main. The market revision check and in-memory UI state commit share one lock. */
    private fun publishFrame(market: VersionedState.Capture<MarketState.Snapshot>, rev: Int,
                             acquiredAt: Long, snapshot: ScreenObservationState.Snapshot,
                             estimate: Map<String, String>? = null, estimateSource: String? = null, timeframeSeconds: Int? = null, chartSession: String? = null,
                             association: BridgeResponsePolicy.GeometryAssociation? = null) {
        val enabled = BridgeConfig.enabled(this)
        var published = false
        MarketState.ifCurrent(market) { latest ->
            val eligible = ScreenObservationPolicy.mayInspectWithOtcOptIn(enabled, latest.detection, latest.type,
                latest.pair, latest.timestamp, System.currentTimeMillis(), allowOtc)
            if (ScreenObservationPolicy.mayPublish(active, paused, rev, generation, market.revision, market.revision, eligible) &&
                SystemClock.elapsedRealtime() - acquiredAt in 0L..5000L) {
                lastPublishedAt = acquiredAt
                ScreenObservationState.set(snapshot)
                published = true
            }
        }
        // This runs for every published frame, not just throttled submissions.
        // Otherwise the latest-only network queue could hide an intervening
        // blank, invalid or sampled-unknown frame from the rescan ticket.
        if (active && !paused && generation == rev && sendDiagnostics &&
            (!published || BridgeResponsePolicy.screenFrameBreaksContinuity(snapshot.status, snapshot.ocrStatus)))
            BackendBridge.invalidateScreenDiagnostics()
        if (published && sendDiagnostics && snapshot.frameId > 0 &&
            (association != null || estimate != null || timeframeSeconds != null || snapshot.status != lastDiagnosticStatus || acquiredAt - lastDiagnosticSent >= 4000L)) {
            lastDiagnosticSent = acquiredAt; lastDiagnosticStatus = snapshot.status
            BackendBridge.submitScreenDiagnostics(this, market, snapshot.frameId, snapshot.observedAt,
                snapshot.status, snapshot.candidates, snapshot.ocrStatus, estimate, estimateSource, timeframeSeconds, chartSession, association) { message ->
                main.post {
                    if (active && !paused && generation == rev && ScreenObservationState.current.frameId == snapshot.frameId) {
                        MarketState.ifCurrent(market) { ScreenObservationState.set(snapshot.copy(detail = snapshot.detail + " " + message)) }
                    }
                }
            }
        }
        if (!published) {
            workerHandler.post { diagnosticRescan.reset(); axisScale.reset() }
            if (active && !paused && generation == rev)
                ScreenObservationState.set(ScreenObservationState.Snapshot("RESYNC_REQUIRED", "Market or frame changed; observation discarded"))
        }
    }
    private fun fail(status: String, detail: String) {
        generation++; paused = true; finalStatus = status; finalDetail = detail
        BackendBridge.disableScreenDiagnostics()
        ScreenObservationState.set(ScreenObservationState.Snapshot(status, detail))
        stopSelf()
    }
    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (active) fail("RESYNC_REQUIRED", "Orientation changed; request fresh permission")
    }
    override fun onDestroy() {
        generation++; active = false; paused = true; main.removeCallbacks(watchdog)
        BackendBridge.disableScreenDiagnostics()
        MarketState.unsubscribe(marketListener)
        reader?.setOnImageAvailableListener(null, null); display?.release(); display = null
        reader?.close(); reader = null
        projection?.unregisterCallback(projectionCallback); projection?.stop(); projection = null
        workerHandler.post { diagnosticRescan.reset(); axisScale.reset(); ocr?.close(); ocr = null }
        worker.quitSafely()
        ScreenObservationState.set(ScreenObservationState.Snapshot(finalStatus, finalDetail))
        super.onDestroy()
    }
}
