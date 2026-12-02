package com.stg.marketsync

import android.Manifest
import android.accessibilityservice.AccessibilityServiceInfo
import android.view.accessibility.AccessibilityManager
import android.app.Activity
import android.media.projection.MediaProjectionManager
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

class MainActivity : Activity() {
    private data class CaptureConfig(val crop: FloatArray, val bull: Int, val bear: Int, val allowOtc: Boolean,
                                     val ocrCrop: FloatArray?, val headerCrop: FloatArray?, val timeframeCrop: FloatArray?, val axisCrop: FloatArray?,
                                     val scale: Array<String>?, val axisEstimate: Boolean, val sendDiagnostics: Boolean, val sendEstimate: Boolean,
                                     val sendTimeframe: Boolean)
    private var pendingCapture: CaptureConfig? = null // Never persist or reuse the Android permission result.
    private var scanView: TextView? = null
    private var compatibilityView: TextView? = null
    private val statusHandler = android.os.Handler(android.os.Looper.getMainLooper())
    private val refreshCompatibility = object : Runnable {
        override fun run() {
            val m = MarketState.current
            val c = ChartCompatibility.classify(BridgeConfig.enabled(this@MainActivity), m.detection, m.pair, m.type,
                m.timestamp, System.currentTimeMillis(), ScreenCaptureService.active, ScreenObservationState.current.status)
            compatibilityView?.text = "QxBroker compatibility — not independently verified\nTarget: ${c.target}\nChart: ${c.chart}\nPair: ${c.pair}\nMarket: ${c.market}\nTimeframe: ${c.timeframe}\nPrice: ${c.price}\nOCR: opt-in local selected crops (unverified)\nREAL_ENGINE: NOT READY · OTC: EXCLUDED\nSignal: ${c.signal}"
            statusHandler.postDelayed(this, 1000)
        }
    }
    private val scanListener: (ScreenObservationState.Snapshot) -> Unit = {
        scanView?.text = "Screen scan: ${it.status}\n${it.detail}\nCandidates: ${it.candidates}; last frame: ${if (it.observedAt == 0L) "none" else java.time.Instant.ofEpochMilli(it.observedAt)}\nVerified market, timeframe and price: UNKNOWN. Signal: WAIT."
    }
    override fun onStart() { super.onStart(); ScreenObservationState.subscribe(scanListener); statusHandler.post(refreshCompatibility) }
    override fun onStop() { statusHandler.removeCallbacks(refreshCompatibility); ScreenObservationState.unsubscribe(scanListener); super.onStop() }
    @Deprecated("Android consent result is delivered here on supported API levels")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != 42) return
        val config = pendingCapture; pendingCapture = null
        if (resultCode != RESULT_OK || data == null || config == null) {
            ScreenObservationState.set(ScreenObservationState.Snapshot("STOPPED", "Capture permission denied or configuration lost; retry")); return
        }
        try {
            startForegroundService(Intent(this, ScreenCaptureService::class.java).setAction(ScreenCaptureService.START)
                .putExtra("result", resultCode).putExtra("data", data).putExtra("crop", config.crop)
                .putExtra("bull", config.bull).putExtra("bear", config.bear).putExtra("allow_otc", config.allowOtc)
                .putExtra("ocr_crop", config.ocrCrop).putExtra("header_crop", config.headerCrop)
                .putExtra("timeframe_crop", config.timeframeCrop).putExtra("axis_crop", config.axisCrop).putExtra("scale", config.scale)
                .putExtra("axis_estimate", config.axisEstimate)
                .putExtra("send_diagnostics", config.sendDiagnostics).putExtra("send_estimate", config.sendEstimate)
                .putExtra("send_timeframe", config.sendTimeframe))
        } catch (_: RuntimeException) { ScreenObservationState.set(ScreenObservationState.Snapshot("INTERRUPTED", "Cannot start capture service; request permission again")) }
    }
    private fun captureCommand(action: String) {
        if (ScreenCaptureService.active) startService(Intent(this, ScreenCaptureService::class.java).setAction(action))
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(32, 32, 32, 32) }
        column.addView(TextView(this).apply {
            text = "EXPERIMENTAL — QxBroker compatibility NOT VERIFIED\n\nAccessibility reads ONLY the specified market header view ID in the selected app while enabled. It does not capture screenshots or transmit raw text. A wrongly configured ID may expose unrelated text locally in memory. Incorrect view IDs, incomplete text and OCR can produce incorrect identity; use only a package and selected-header ID independently verified on your device. The service cannot infer NORMAL from missing OTC text. No price is sent and signals remain WAIT.\n\nUse private HTTPS and an API token; do not expose the backend publicly. For the same-phone Termux bridge, use https://127.0.0.1:8765 and enter the certificate SHA-256 shown by setup. For other HTTPS servers leave the pin blank and use a system-trusted certificate. Optional on-device OCR is experimental; no automatic trading."
            textSize = 15f
        })
        fun field(hintText: String, initial: String = "", secret: Boolean = false): EditText {
            val field = EditText(this).apply {
                hint = hintText; setText(initial); setSingleLine(true)
                if (secret) inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            }
            column.addView(field); return field
        }
        val pkg = field("Verified installed package name", BridgeConfig.packageName(this))
        val id = field("Exact selected header resource ID (package:id/name)", BridgeConfig.viewId(this))
        val endpoint = field("Private HTTPS backend URL", BridgeConfig.url(this))
        val pin = field("Same-phone certificate SHA-256 (loopback only)", BridgeConfig.certificatePin(this))
        val token = field("Backend API token (required on save)", secret = true)
        val feedback = TextView(this); column.addView(feedback)
        fun button(label: String, action: () -> Unit) {
            column.addView(Button(this).apply { text = label; setOnClickListener { action() } })
        }
        button("Save settings") {
            try {
                BridgeConfig.setEnabled(this, false)
                MarketState.update(MarketState.Snapshot())
                BackendBridge.submit(this, null, false)
                BridgeConfig.save(this, pkg.text.toString().trim(), id.text.toString().trim(), endpoint.text.toString().trim(), token.text.toString(), pin.text.toString())
                token.text.clear()
                feedback.text = "Saved securely. Enable the accessibility service in Android settings, then start monitoring."
            } catch (_: Exception) { feedback.text = "Invalid settings: use an exact package/resource ID, HTTPS URL and token. For 127.0.0.1, enter the 64-digit certificate SHA-256; remote HTTPS must use system trust without a pin." }
        }
        column.addView(TextView(this).apply {
            text = "OPTIONAL SCREEN OBSERVATION — experimental. Android will ask permission to share the screen; private notifications, passwords and other apps may be visible to Android capture. Stop before opening sensitive content. Frames are processed in memory only, never saved or uploaded. Enable and start the configured accessibility header monitor first; pixels are inspected only while it reports a recent explicit NORMAL header; OTC is excluded and the header is unverified and not a guarantee against sensitive content. Select the chart rectangle as left,top,right,bottom percentages of the captured screen and enter the chart's exact bullish and bearish RGB colors as six hex digits. Detection is color geometry only; overlays, text and other apps can cause false candidates. Optional local OCR reads only a separately specified region, and any numeric result remains unverified. No exact verified prices, closure, market verification or trading signals. Rotation or capture resize stops the session and requires new consent."
        })
        val area = field("Chart crop: left,top,right,bottom percent (e.g. 5,20,90,80)")
        val bull = field("Bullish chart RGB hex (e.g. 00ff00)")
        val bear = field("Bearish chart RGB hex (e.g. ff0000)")
        column.addView(TextView(this).apply { text = "Optional ML Kit OCR runs on-device on your selected crop. Google states images and OCR output are not sent to Google, but the SDK may send device/app details and usage/performance metrics to Google and may contact its servers. Enable only if you consent to those metrics. Select a price-label region, never passwords, OTPs or credentials. OCR is not broker verification." })
        val allowOcr = CheckBox(this).apply { text = "I consent to ML Kit metrics and opt in to local OCR for this session" }
        column.addView(allowOcr)
        val sendDiagnostics = CheckBox(this).apply {
            text = "Send unverified frame ID, time, candidate count, OCR/geometry status and a transient geometry segment ID, generation, elapsed time and sample count to the pinned same-phone bridge for this session. Frames may be sent about once per second. No pixels, OCR text or prices are sent by this option; prices require a separate opt-in."
        }
        column.addView(sendDiagnostics)
        val numericOcr = CheckBox(this).apply { text = "Read the selected numeric label locally"; isChecked = true }
        column.addView(numericOcr)
        val ocrArea = field("Numeric OCR crop within chart: left,top,right,bottom percent")
        val allowAxisOcr = CheckBox(this).apply {
            text = "Also inspect a separately selected price-axis region within the chart crop for local multi-label consistency diagnostics. Avoid sensitive content. No labels or scale are sent or saved; this does not verify price."
        }
        column.addView(allowAxisOcr)
        val axisArea = field("Axis OCR crop within chart: left,top,right,bottom percent")
        val allowAxisEstimate = CheckBox(this).apply {
            text = "Also calculate same-frame OCR-axis OHLC estimates locally when labels and geometry are consistent. Values can be wrong, scale is unverified, no candle time/closure or trading signal; sending requires the separate option below."
        }
        column.addView(allowAxisEstimate)
        val allowContextOcr = CheckBox(this).apply {
            text = "Also inspect separately selected market header and timeframe regions of the shared screen for this session. Avoid sensitive areas. Results stay on-device, unverified, and cannot enable signals."
        }
        column.addView(allowContextOcr)
        val headerArea = field("Header OCR region of screen: left,top,right,bottom percent")
        val timeframeArea = field("Timeframe OCR region of screen: left,top,right,bottom percent")
        val sendTimeframe = CheckBox(this).apply {
            text = "Also send the unverified recognized timeframe as seconds to the pinned same-phone bridge for this session. No OCR text is sent; this does not verify the timeframe or candle closure."
        }
        column.addView(sendTimeframe)
        column.addView(TextView(this).apply { text = "Optional one-frame screen-estimated OHLC: supply two manually read prices and their vertical positions inside the chart crop. Linear-scale assumption, colors and coordinates are unverified; zoom/scroll/price scaling can invalidate them immediately. No timestamp, closed-candle proof or trading use. Values stay on the device unless separately opted in below for the pinned same-phone bridge." })
        val allowEstimate = CheckBox(this).apply { text = "Enable a single unverified pixel price estimate for this session" }
        column.addView(allowEstimate)
        val sendEstimate = CheckBox(this).apply {
            text = "Also send the separately enabled unverified estimated OHLC (manual or sampled OCR-axis) to the pinned same-phone bridge for this session. The bridge may report unconfirmed single-frame shapes; no history or signal. No screenshot or OCR text is sent; this is not broker data."
        }
        column.addView(sendEstimate)
        val topY = field("Top anchor position % from crop top")
        val topPrice = field("Top anchor price, dot-decimal")
        val bottomY = field("Bottom anchor position % from crop top")
        val bottomPrice = field("Bottom anchor price, dot-decimal")
        scanView = TextView(this).also { column.addView(it); scanListener(ScreenObservationState.current) }
        compatibilityView = TextView(this).also { column.addView(it) }
        button("Request permission and start screen observation") {
            try {
                require(!ScreenCaptureService.active)
                val coords = area.text.toString().split(',').map { it.trim().toFloat() }
                require(coords.size == 4 && coords.all { it.isFinite() && it in 0f..100f } && coords[0] < coords[2] && coords[1] < coords[3])
                val b = bull.text.toString().trim(); val s = bear.text.toString().trim()
                require(b.matches(Regex("[0-9a-fA-F]{6}")) && s.matches(Regex("[0-9a-fA-F]{6}")))
                val bi = b.toInt(16); val si = s.toInt(16)
                require(ScreenCandleExtractor.extract(intArrayOf(0), 1, 1, bi, si).status != "INVALID")
                fun region(field: EditText): FloatArray {
                    val c = field.text.toString().split(',').map { it.trim().toFloat() }
                    require(c.size == 4 && c.all { it.isFinite() && it in 0f..100f } && c[0] < c[2] && c[1] < c[3])
                    return c.map { it / 100f }.toFloatArray()
                }
                require(!allowContextOcr.isChecked || allowOcr.isChecked)
                require(!allowAxisOcr.isChecked || allowOcr.isChecked)
                require(!allowOcr.isChecked || numericOcr.isChecked || allowContextOcr.isChecked || allowAxisOcr.isChecked)
                require(!allowAxisOcr.isChecked || !allowEstimate.isChecked) // Never mix axis and manual scales.
                require(!allowAxisEstimate.isChecked || allowAxisOcr.isChecked)
                val ocrCoords = if (allowOcr.isChecked && numericOcr.isChecked) region(ocrArea) else null
                val headerCoords = if (allowContextOcr.isChecked) region(headerArea) else null
                val timeframeCoords = if (allowContextOcr.isChecked) region(timeframeArea) else null
                val axisCoords = if (allowAxisOcr.isChecked) region(axisArea) else null
                val scale = if (allowEstimate.isChecked) {
                    val a = topY.text.toString().trim().toInt(); val z = bottomY.text.toString().trim().toInt()
                    val p = topPrice.text.toString().trim(); val q = bottomPrice.text.toString().trim()
                    require(a in 0..100 && z in 0..100 && a < z && p.matches(Regex("[0-9]{1,12}(\\.[0-9]{1,12})?")) && q.matches(Regex("[0-9]{1,12}(\\.[0-9]{1,12})?")))
                    require(java.math.BigDecimal(p) > java.math.BigDecimal(q) && java.math.BigDecimal(q).signum() > 0)
                    arrayOf(a.toString(), p, z.toString(), q)
                } else null
                if (sendDiagnostics.isChecked) {
                    val connection = BridgeConfig.connection(this) ?: error("Configure the local bridge first")
                    require(java.net.URI(connection.endpoint).host == "127.0.0.1" && LocalTls.valid(connection.endpoint, connection.certificatePin))
                }
                require(!sendEstimate.isChecked || (sendDiagnostics.isChecked && ((allowEstimate.isChecked && scale != null) || allowAxisEstimate.isChecked)))
                require(!sendTimeframe.isChecked || (sendDiagnostics.isChecked && allowContextOcr.isChecked && allowOcr.isChecked))
                pendingCapture = CaptureConfig(coords.map { it / 100f }.toFloatArray(), bi, si, false,
                    ocrCoords, headerCoords, timeframeCoords, axisCoords, scale, allowAxisEstimate.isChecked, sendDiagnostics.isChecked, sendEstimate.isChecked, sendTimeframe.isChecked)
                val manager = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
                @Suppress("DEPRECATION")
                startActivityForResult(manager.createScreenCaptureIntent(), 42)
            } catch (_: Exception) { pendingCapture = null; feedback.text = "Capture not started. Stop any existing capture, enter valid crop percentages and distinct RGB colors." }
        }
        button("Pause screen observation") { captureCommand(ScreenCaptureService.PAUSE) }
        button("Resume screen observation") { captureCommand(ScreenCaptureService.RESUME) }
        button("Stop screen observation") { captureCommand(ScreenCaptureService.STOP) }
        button("Open accessibility permission settings") { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
        button("Grant overlay permission") { startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName"))) }
        button("Allow notifications") {
            if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
            }
        }
        button("Start monitoring") {
            val accessibility = getSystemService(ACCESSIBILITY_SERVICE) as AccessibilityManager
            val serviceEnabled = accessibility.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
                .any { it.resolveInfo.serviceInfo.packageName == packageName &&
                    it.resolveInfo.serviceInfo.name == MarketAccessibilityService::class.java.name }
            if (BridgeConfig.packageName(this).isEmpty() || BridgeConfig.viewId(this).isEmpty() || BridgeConfig.token(this) == null) {
                feedback.text = "Save valid settings first."
            } else if (!serviceEnabled) {
                feedback.text = "Enable Market Sync accessibility in Android settings before starting."
            } else {
                BridgeConfig.setEnabled(this, true)
                feedback.text = "Monitoring enabled only if accessibility permission is active. Open the configured app. WAIT is enforced."
                startForegroundService(Intent(this, FloatingBubbleService::class.java))
            }
        }
        button("Stop monitoring and overlay") {
            captureCommand(ScreenCaptureService.STOP)
            BridgeConfig.setEnabled(this, false)
            MarketState.update(MarketState.Snapshot())
            BackendBridge.submit(this, null, false)
            stopService(Intent(this, FloatingBubbleService::class.java))
            feedback.text = "Monitoring stopped."
        }
        button("Forget settings and encrypted token") {
            captureCommand(ScreenCaptureService.STOP)
            BridgeConfig.setEnabled(this, false)
            MarketState.update(MarketState.Snapshot())
            BackendBridge.submit(this, null, false)
            stopService(Intent(this, FloatingBubbleService::class.java))
            try {
                BridgeConfig.forget(this)
                pkg.text.clear(); id.text.clear(); endpoint.text.clear(); pin.text.clear(); token.text.clear()
                feedback.text = "Local settings removed. Backend detection may take up to its heartbeat timeout to expire."
            } catch (_: Exception) { feedback.text = "Unable to remove keystore key; retry or clear app data." }
        }
        setContentView(ScrollView(this).apply { addView(column) })
    }
}
