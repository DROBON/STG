package com.stg.marketsync

/** Native UI never accepts directional or malformed responses as a signal state. */
object BridgeResponsePolicy {
    fun isWait(state: String?, signal: String?): Boolean = state == "WAIT" && signal == "WAIT"
    fun safeSource(source: String): String = source.take(80).filter { it.isLetterOrDigit() || it in " ._-/" }
    /** Never render arbitrary backend text or imply a verified source. */
    fun waitReason(reason: String?): String = when (reason) {
        "OTC SIGNALS DISABLED — MARKET UNVERIFIED" -> "OTC market unverified; signals disabled"
        "NO VERIFIED BROKER PRICE OR LIVE FEED" -> "No verified broker price or live feed"
        "MARKET UNKNOWN OR STALE" -> "Market unknown or stale"
        else -> "Evidence unavailable or unverified"
    }
    private val knownGates = setOf("TARGET_APP_CHART", "PAIR_VERIFIED", "TIMEFRAME_VERIFIED", "MARKET_CLASSIFICATION",
        "ENGINE_MATCH", "SOURCE_QUALITY", "DATA_FRESHNESS", "SCREEN_CURRENT", "EXTRACTION_QUALITY", "CANDLE_INTEGRITY",
        "MISSING_DATA", "SOURCE_SCREEN_CONFLICT", "PATTERN_EVIDENCE", "PATTERN_CONFIRMATION", "STRUCTURE", "REGIME",
        "SUPPORT_RESISTANCE_RISK", "REJECTION_BREAKOUT", "DIRECTIONAL_CONFLICT", "OPPOSING_ZONE_RISK", "ENTRY_TIMING",
        "SIGNAL_FRESHNESS", "FINAL_RESCAN", "FINAL_PRICE_CANDLE_REVALIDATION", "INVALIDATION", "EXPIRY_TIMEFRAME",
        "OTC_CALIBRATION", "MODEL_ANALYSIS_REVISION")
    /** Render only fixed safety guidance, never arbitrary server text or a readiness claim. */
    fun waitBlockers(blocked: List<String>?): String {
        if (blocked == null || blocked.isEmpty() || blocked.size > knownGates.size ||
            blocked.toSet().size != blocked.size || blocked.any { it !in knownGates })
            return "গেট যাচাই অসম্পূর্ণ"
        val items = listOf(
            "SOURCE_QUALITY" to "উৎস যাচাই হয়নি", "PAIR_VERIFIED" to "পেয়ার যাচাই হয়নি",
            "TIMEFRAME_VERIFIED" to "টাইমফ্রেম যাচাই হয়নি", "CANDLE_INTEGRITY" to "ক্যান্ডেল যাচাই হয়নি",
            "FINAL_RESCAN" to "শেষ যাচাই অসম্পূর্ণ", "OTC_CALIBRATION" to "OTC ক্যালিব্রেশন অসম্পূর্ণ"
        ).filter { it.first in blocked }.take(3).map { it.second }
        return if (items.isEmpty()) "নিরাপত্তা শর্ত পূরণ হয়নি" else items.joinToString(" · ")
    }
    fun screenEstimateAllowed(estimate: Map<String, String>?, geometry: String): Boolean {
        if (estimate == null) return true
        if (geometry != "PARTIAL" || estimate.keys != setOf("open", "high", "low", "close")) return false
        return try {
            val values = listOf("open", "high", "low", "close").map { key ->
                val text = estimate.getValue(key)
                require(text.length <= 40 && text.matches(Regex("[0-9]{1,13}(\\.[0-9]{1,20})?")))
                java.math.BigDecimal(text).also { require(it.signum() > 0 && it.precision() <= 30 && it < java.math.BigDecimal("10000000000000")) }
            }
            val (open, high, low, close) = values
            high >= open && high >= low && high >= close && low <= open && low <= close
        } catch (_: Exception) { false }
    }
    // A backend response is only a same-frame client diagnostic. Neither a
    // matching layout nor a valid OHLC claim verifies chart or candle identity.
    fun screenCandleTracking(status: String?, identity: String?, timeframe: String?, scale: String?, closure: String?,
                             decision: String?, geometry: String, estimateSent: Boolean): String {
        if (identity != "UNKNOWN" || timeframe != "UNKNOWN" || scale != "UNKNOWN" || closure != "UNKNOWN" || decision != "WAIT") return "UNKNOWN"
        return when {
            status == "UNANCHORED" && geometry == "PARTIAL" && estimateSent -> "UNANCHORED"
            status == "INVALID" && geometry != "PARTIAL" -> "INVALID"
            status == "UNKNOWN" -> "UNKNOWN"
            else -> "UNKNOWN"
        }
    }

    /** Only a same-frame, single-candle descriptive count, never a signal or verified pattern. */
    fun screenResearchCount(status: String?, source: String?, identity: String?, closure: String?,
                            confirmation: String?, decision: String?, indicators: String?, zones: String?, mtf: String?,
                            frame: Long, expectedFrame: Long, shapes: List<String>?, estimateSent: Boolean): Int? {
        val singleShapes = setOf("DOJI", "DRAGONFLY_DOJI", "GRAVESTONE_DOJI", "LONG_LEGGED_DOJI",
            "HAMMER_OR_BULLISH_PIN_SHAPE", "SHOOTING_STAR_OR_BEARISH_PIN_SHAPE", "BULLISH_MARUBOZU",
            "BEARISH_MARUBOZU", "SPINNING_TOP")
        if (!estimateSent || frame != expectedFrame || frame <= 0 || status != "SINGLE_FRAME_UNVERIFIED" ||
            source != "SCREEN_ESTIMATED" || identity != "UNKNOWN" || closure != "UNKNOWN" ||
            confirmation != "UNCONFIRMED" || decision != "BLOCK" || indicators != "UNKNOWN" ||
            zones != "UNKNOWN" || mtf != "UNKNOWN" || shapes == null || shapes.size > singleShapes.size ||
            shapes.toSet().size != shapes.size || shapes.any { it !in singleShapes }) return null
        return shapes.size
    }

    data class GeometryAssociation(val frameId: Long, val segmentId: String, val generation: Int,
                                   val elapsedMs: Long, val samples: Int)

    fun screenGeometryAllowed(value: GeometryAssociation?, frameId: Long, geometry: String, candidates: Int, ocr: String): Boolean =
        value == null || (geometry == "PARTIAL" && candidates in 2..128 &&
            ocr in setOf("DISABLED", "NOT_SAMPLED", "OCR_ESTIMATE") && value.frameId == frameId &&
            value.frameId in 1..9007199254740992L && value.generation >= 0 &&
            value.elapsedMs in 1..9007199254740992L && value.samples in 2..1000000 && value.samples.toLong() <= frameId &&
            value.segmentId.matches(Regex("[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")))

    fun screenGeometryResponse(value: GeometryAssociation, status: String?, reason: String?, validation: String?,
                               identity: String?, closure: String?, decision: String?, frameId: Long,
                               segmentId: String?, generation: Int, delivered: Int): Boolean =
        status == "UNANCHORED" && reason in setOf("FIRST_DELIVERED_FRAME", "SEGMENT_OR_CONTEXT_CHANGED", "DELIVERY_GAP", "CONSECUTIVE_CLIENT_CLAIMS") &&
            validation == "CLIENT_CLAIM" && identity == "UNKNOWN" && closure == "UNKNOWN" && decision == "WAIT" &&
            frameId == value.frameId && segmentId == value.segmentId && generation == value.generation &&
            delivered in 1..value.samples && ((reason == "CONSECUTIVE_CLIENT_CLAIMS") == (delivered >= 2))

    /** Intervening invalid observations cancel queued/in-flight diagnostics even if coalesced. */
    fun screenFrameBreaksContinuity(geometry: String, ocr: String): Boolean =
        geometry != "PARTIAL" || ocr !in setOf("DISABLED", "NOT_SAMPLED", "OCR_ESTIMATE")

    fun screenChartSessionAllowed(session: String?, seconds: Int?, geometry: String): Boolean =
        session == null || (seconds != null && screenTimeframeAllowed(seconds, geometry) &&
            session.matches(Regex("[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")))

    fun screenTimeframeAllowed(seconds: Int?, geometry: String): Boolean =
        seconds == null || (geometry == "PARTIAL" && seconds in setOf(60, 180, 300, 900, 1800, 3600, 14400))

    fun screenRescanAllowed(state: String?, classification: String?, baseline: Long, frame: Long,
                            expectedBaseline: Long, expectedFrame: Long): Boolean =
        state == "WAIT" && classification == "CLIENT_CLAIM" && baseline > 0 && frame > baseline &&
            baseline == expectedBaseline && frame == expectedFrame

    fun screenMetadataAllowed(instance: String, revision: Long, frameId: Long, observedAt: Long,
                              geometry: String, candidates: Int, ocr: String): Boolean =
        instance.matches(Regex("[0-9a-f]{32}")) && revision in 1..9007199254740992L &&
            frameId in 1..9007199254740992L && observedAt in 1..9007199254740992L && candidates in 0..128 &&
            geometry in setOf("PARTIAL", "MISSING", "INVALID", "BLANK_FRAME", "UNCHANGED_UNVERIFIED") &&
            ocr in setOf("DISABLED", "NOT_SAMPLED", "OCR_ESTIMATE", "OCR_UNKNOWN", "OCR_FAILED")

}
