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

/**
 * Fail-closed layout change detector for opted-in screen observations. Matching
 * colored shapes is not proof of chart identity, scale, fresh data or closure.
 * No pixel data or prices are retained. Confined to the capture worker.
 */
class ChartLayoutGuard {
    data class Observation(val state: String, val reason: String, val segmentId: String? = null,
                           val samples: Int = 0, val candidateState: String = "UNKNOWN")
    private data class Layout(val width: Int, val height: Int, val fixedShapes: List<ScreenCandleExtractor.Shape>, val lastX: Pair<Int, Int>)
    private data class Segment(val id: String, val generation: Int, val revision: Long,
                               val last: ScreenCandleExtractor.Shape, val samples: Int)
    private var prior: Layout? = null
    private var segment: Segment? = null
    private var frameWatermark = 0L
    private var elapsedWatermark = 0L
    private var wallWatermark = 0L
    fun reset() { prior = null; segment = null }

    /**
     * Track a conservative geometric association, not a candle identity. Any
     * skipped/old frame, changed scope, shrink or moved opening pixel breaks
     * the segment; a later frame must establish a new baseline. Even agreement
     * cannot prove price scale, candle time, market freshness or closure.
     */
    fun observeFrame(width: Int, height: Int, shapes: List<ScreenCandleExtractor.Shape>, frameId: Long,
                     elapsedMs: Long, wallMs: Long, generation: Int, revision: Long): Observation {
        if (frameId <= frameWatermark) {
            reset(); return Observation("UNKNOWN", "Replayed or reordered frame; association discarded")
        }
        val previousFrame = frameWatermark
        frameWatermark = frameId // A malformed frame cannot be replayed with corrected contents.
        if (elapsedMs <= 0 || wallMs <= 0 || elapsedMs <= elapsedWatermark || wallMs <= wallWatermark || generation < 0 || revision < 0) {
            reset(); return Observation("UNKNOWN", "Invalid frame time or scope; association discarded")
        }
        val gap = previousFrame > 0 && (frameId != previousFrame + 1 || elapsedMs - elapsedWatermark > 5000L)
        elapsedWatermark = elapsedMs; wallWatermark = wallMs
        val old = segment
        if (gap || (old != null && (old.generation != generation || old.revision != revision))) {
            reset(); return Observation("CHANGED", "Skipped frame or capture/market revision changed; reacquire baseline")
        }
        val layout = observe(width, height, shapes)
        if (layout.state == "UNKNOWN" || layout.state == "CHANGED") {
            reset(); return layout
        }
        val latest = shapes.last()
        if (old != null) {
            fun openPixel(s: ScreenCandleExtractor.Shape) = if (s.direction == "BULLISH_COLOR") s.bodyBottom else s.bodyTop
            if (latest.top > old.last.top || latest.bottom < old.last.bottom || openPixel(latest) != openPixel(old.last) || old.samples >= 1000000) {
                reset(); return Observation("CHANGED", "Candidate geometry contradicts association; reacquire baseline")
            }
        }
        val current = Segment(old?.id ?: java.util.UUID.randomUUID().toString(), generation, revision, latest, (old?.samples ?: 0) + 1)
        segment = current
        return Observation(layout.state, layout.reason, current.id, current.samples, "UNANCHORED")
    }

    fun observe(width: Int, height: Int, shapes: List<ScreenCandleExtractor.Shape>): Observation {
        if (width !in 1..4096 || height !in 1..4096 || shapes.size !in 2..128 ||
            shapes.any { it.clipped || it.left < 0 || it.right >= width || it.left > it.right ||
                it.top < 0 || it.bottom >= height || it.top > it.bodyTop || it.bodyTop > it.bodyBottom ||
                it.bodyBottom > it.bottom || it.direction !in setOf("BULLISH_COLOR", "BEARISH_COLOR") ||
                it.status != "PARTIAL" || it.completion != "UNKNOWN" } ||
            shapes.zipWithNext().any { (a, b) -> a.right >= b.left }) {
            reset(); return Observation("UNKNOWN", "Missing, clipped or ambiguous geometry; no layout continuity")
        }
        // The rightmost candidate can evolve. All other color geometry and the
        // rightmost horizontal position must agree exactly; no fuzzy alignment,
        // implicit chart scrolling or scale reconstruction is attempted.
        val current = Layout(width, height, shapes.dropLast(1).toList(), Pair(shapes.last().left, shapes.last().right))
        val previous = prior
        prior = current
        if (previous == null) return Observation("BASELINE", "First layout sample; identity and scale unknown")
        if (previous != current) return Observation("CHANGED", "Geometry changed; discard previous manual scale and reacquire")
        return Observation("STABLE_UNVERIFIED", "Geometry matched twice; chart identity, scale and candle closure remain unknown")
    }
}
