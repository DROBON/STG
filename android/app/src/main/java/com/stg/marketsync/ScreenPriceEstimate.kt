package com.stg.marketsync

import java.math.BigDecimal
import java.math.MathContext

/** Single-frame, user-claimed linear scale. Not a broker price or verified candle. */
object ScreenPriceEstimate {
    data class Calibration(val topY: Int, val bottomY: Int, val topPrice: BigDecimal, val bottomPrice: BigDecimal)
    data class Candle(val frameId: Long, val position: Int, val open: String, val high: String, val low: String,
                      val close: String, val geometry: List<Int>, val userCalibration: Calibration,
                      val classification: String = "SCREEN_ESTIMATED", val completion: String = "UNKNOWN",
                      val timestamp: String? = null, val confidence: Float? = null)
    data class Result(val status: String, val candles: List<Candle>, val reason: String)

    /** Coordinates are relative to the chart crop. Reject extrapolation, clipped and overlapping shapes. */
    fun estimate(shapes: List<ScreenCandleExtractor.Shape>, height: Int, calibration: Calibration, frameId: Long): Result {
        val invalid = Result("INVALID", emptyList(), "Invalid scale or geometry; no estimates")
        if (height !in 3..4096 || frameId <= 0 || calibration.topY !in 0 until height ||
            calibration.bottomY !in 0 until height || calibration.bottomY - calibration.topY < 2 ||
            calibration.topPrice.signum() <= 0 || calibration.bottomPrice.signum() <= 0 ||
            calibration.topPrice <= calibration.bottomPrice || calibration.topPrice.precision() > 30 ||
            calibration.bottomPrice.precision() > 30 || calibration.topPrice.scale() !in 0..12 ||
            calibration.bottomPrice.scale() !in 0..12 || calibration.topPrice > BigDecimal("1000000000000")) return invalid
        if (shapes.isEmpty()) return Result("UNKNOWN", emptyList(), "No candle candidates")
        if (shapes.size > 128) return invalid
        val sorted = shapes.sortedBy { it.left }
        if (sorted.zipWithNext().any { (a, b) -> a.right >= b.left })
            return Result("INVALID", emptyList(), "Overlapping candidate colors; no estimates")
        val span = BigDecimal.valueOf((calibration.bottomY - calibration.topY).toLong())
        val difference = calibration.topPrice - calibration.bottomPrice
        fun price(y: Int): BigDecimal = calibration.topPrice.subtract(
            difference.multiply(BigDecimal.valueOf((y - calibration.topY).toLong())).divide(span, MathContext.DECIMAL64))
        val candles = mutableListOf<Candle>()
        for ((position, s) in sorted.withIndex()) {
            if (s.clipped || s.left < 0 || s.right < s.left || s.top < calibration.topY || s.bottom > calibration.bottomY ||
                s.bodyTop < s.top || s.bodyBottom < s.bodyTop || s.bodyBottom > s.bottom ||
                s.direction !in setOf("BULLISH_COLOR", "BEARISH_COLOR")) return invalid
            val high = price(s.top); val low = price(s.bottom)
            val open = price(if (s.direction == "BULLISH_COLOR") s.bodyBottom else s.bodyTop)
            val close = price(if (s.direction == "BULLISH_COLOR") s.bodyTop else s.bodyBottom)
            if (low.signum() <= 0 || high < open || high < close || low > open || low > close || high < low) return invalid
            candles.add(Candle(frameId, position, open.toPlainString(), high.toPlainString(), low.toPlainString(), close.toPlainString(),
                listOf(s.left, s.top, s.right, s.bottom, s.bodyTop, s.bodyBottom), calibration))
        }
        return Result("SCREEN_ESTIMATED", candles, "Unverified manual linear scale and colors; not broker OHLC, no timestamp or candle close")
    }
}
