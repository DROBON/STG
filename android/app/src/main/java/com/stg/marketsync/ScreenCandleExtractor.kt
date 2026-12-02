package com.stg.marketsync

import kotlin.math.abs

/** Experimental color geometry only. Never yields a price, market identity or a trading signal. */
object ScreenCandleExtractor {
    data class Shape(val direction: String, val left: Int, val right: Int, val top: Int, val bottom: Int,
                     val bodyTop: Int, val bodyBottom: Int, val status: String = "PARTIAL",
                     val clipped: Boolean = false, val completion: String = "UNKNOWN")
    data class Result(val shapes: List<Shape>, val status: String, val note: String)

    /** RGB colors must be explicitly supplied by the user. Coordinates are relative to the selected crop. */
    fun extract(pixels: IntArray, width: Int, height: Int, bull: Int, bear: Int, tolerance: Int = 20): Result {
        require(width in 1..4096 && height in 1..4096 && width.toLong() * height <= 2_000_000 && pixels.size == width * height)
        require(tolerance in 0..40)
        fun distance(a: Int, b: Int): Int = maxOf(abs((a shr 16 and 255) - (b shr 16 and 255)),
            abs((a shr 8 and 255) - (b shr 8 and 255)), abs((a and 255) - (b and 255)))
        if (distance(bull, bear) <= 2 * tolerance) return Result(emptyList(), "INVALID", "Colors are ambiguous")
        fun kind(pixel: Int): Int {
            val a = distance(pixel, bull); val b = distance(pixel, bear)
            return if (a <= tolerance && a < b) 1 else if (b <= tolerance && b < a) -1 else 0
        }
        // Runs of color-bearing columns are candidates, not verified candles. Charts, grids and
        // text can resemble them. Require a horizontal body >= 2px and vertical height >= 3px.
        val counts = Array(2) { IntArray(width) }
        for (y in 0 until height) for (x in 0 until width) {
            when (kind(pixels[y * width + x])) { 1 -> counts[0][x]++; -1 -> counts[1][x]++ }
        }
        val shapes = mutableListOf<Shape>()
        for (color in 0..1) {
            var x = 0
            while (x < width && shapes.size < 128) {
                if (counts[color][x] < 2) { x++; continue }
                val left = x
                while (x < width && counts[color][x] >= 2) x++
                val right = x - 1
                if (right - left + 1 !in 2..(width / 8).coerceAtLeast(2)) continue
                val rows = IntArray(height)
                for (y in 0 until height) for (xx in left..right) {
                    if (kind(pixels[y * width + xx]) == if (color == 0) 1 else -1) rows[y]++
                }
                val top = rows.indexOfFirst { it > 0 }; val bottom = rows.indexOfLast { it > 0 }
                val threshold = maxOf(2, (right - left + 1) / 2)
                val bodyTop = rows.indexOfFirst { it >= threshold }; val bodyBottom = rows.indexOfLast { it >= threshold }
                if (top >= 0 && bottom - top >= 2 && bodyTop >= 0 && bodyBottom >= bodyTop)
                    shapes.add(Shape(if (color == 0) "BULLISH_COLOR" else "BEARISH_COLOR", left, right, top, bottom, bodyTop, bodyBottom,
                        clipped = left == 0 || right == width - 1 || top == 0 || bottom == height - 1))
            }
        }
        return Result(shapes.sortedBy { it.left }, if (shapes.isEmpty()) "MISSING" else "PARTIAL",
            "Color geometry only; no verified OHLC, candle closure, time, chart identity or calibrated confidence")
    }
}
