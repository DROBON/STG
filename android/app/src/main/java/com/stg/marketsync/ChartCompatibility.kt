package com.stg.marketsync

/** Generic, platform-neutral observation adapter. No package name is assumed to be QxBroker. */
object ChartCompatibility {
    data class Result(val target: String, val chart: String, val pair: String, val market: String,
                      val timeframe: String, val price: String, val signal: String = "WAIT")
    fun classify(enabled: Boolean, detection: String, pair: String, type: String, observedAt: Long, now: Long,
                 captureActive: Boolean, scanStatus: String): Result {
        val fresh = enabled && detection == "ACCESSIBILITY (UNVERIFIED)" && pair.isNotEmpty() &&
            type in setOf("NORMAL", "OTC") && observedAt > 0 && now >= observedAt && now - observedAt <= 15000L
        val scanCurrent = fresh && captureActive && scanStatus in setOf("PARTIAL", "MISSING")
        return Result(
            target = if (fresh) "CONFIGURED_TARGET_UNVERIFIED" else "TARGET_APP_UNKNOWN",
            chart = if (scanCurrent) "USER_CROP_UNVERIFIED" else "CHART_REGION_UNKNOWN",
            pair = if (fresh) "$pair (UNVERIFIED)" else "PAIR_UNKNOWN",
            market = if (fresh) "$type (UNVERIFIED)" else "MARKET_TYPE_UNKNOWN",
            timeframe = "TIMEFRAME_UNKNOWN", price = "PRICE_UNKNOWN")
    }
}
