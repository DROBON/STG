package com.stg.marketsync

import java.math.BigDecimal
import java.math.MathContext

/** Same-frame OCR scale diagnostics only. Never supplies prices to the bridge or certifies a scale. */
object AxisScaleEvidence {
    data class Label(val text: String, val confidence: Float, val bounds: List<Int>)
    data class Reading(val frameId: Long, val observedAtMs: Long, val labels: List<Label>)
    data class Candidate(val points: List<Pair<Int, BigDecimal>>, val chartWidth: Int, val chartHeight: Int,
                         val crop: List<Int>)

    /** A single ambiguous/clipped/non-numeric line invalidates the entire selected region. */
    fun candidate(reading: Reading, frameId: Long, observedAtMs: Long, nowMs: Long,
                  width: Int, height: Int, crop: List<Int>): Candidate? {
        if (frameId <= 0 || reading.frameId != frameId || observedAtMs <= 0 || reading.observedAtMs != observedAtMs ||
            nowMs < observedAtMs || nowMs - observedAtMs > 5000 || width !in 3..4096 || height !in 3..4096 ||
            crop.size != 4 || crop[0] < 0 || crop[1] < 0 || crop[2] > width || crop[3] > height ||
            crop[2] <= crop[0] || crop[3] <= crop[1] || reading.labels.size !in 3..12) return null
        val cw = crop[2] - crop[0]; val ch = crop[3] - crop[1]
        if (cw > 1024 || ch > 1024 || cw.toLong() * ch > 500000) return null
        val points = mutableListOf<Pair<Int, BigDecimal>>()
        val boxes = mutableListOf<List<Int>>()
        for (label in reading.labels) {
            val box = label.bounds
            val text = NumericOcrPolicy.select(listOf(label.text), label.confidence) ?: return null
            if (!text.contains('.')) return null // integers have too little known display precision
            if (box.size != 4 || box[0] <= 0 || box[1] <= 0 || box[2] <= box[0] || box[3] <= box[1] ||
                box[2] >= cw || box[3] >= ch) return null
            val value = BigDecimal(text)
            boxes.add(box)
            points.add((crop[1] + (box[1] + box[3]) / 2) to value)
        }
        if (boxes.sortedBy { it[1] }.zipWithNext().any { (a, b) -> a[3] >= b[1] }) return null
        points.sortBy { it.first }
        if (points.zipWithNext().any { (a, b) -> b.first - a.first < 3 || a.second <= b.second }) return null
        val top = points.first(); val bottom = points.last()
        val span = bottom.first - top.first
        if (span < 10) return null
        val difference = top.second.subtract(bottom.second)
        val tick = points.maxOf { BigDecimal.ONE.scaleByPowerOfTen(-it.second.scale()) }
        // Labels must resolve the displayed range well enough for this conservative check.
        if (tick.multiply(BigDecimal.TEN) > difference) return null
        val tolerance = tick.add(difference.divide(BigDecimal.valueOf(span.toLong()), MathContext.DECIMAL128))
        if (tolerance.multiply(BigDecimal.valueOf(20)) > difference) return null
        for ((y, price) in points) {
            val expected = top.second.subtract(difference.multiply(BigDecimal.valueOf((y - top.first).toLong()))
                .divide(BigDecimal.valueOf(span.toLong()), MathContext.DECIMAL128))
            if (expected.subtract(price).abs() > tolerance) return null
        }
        return Candidate(points, width, height, crop.toList())
    }
}

/** Conservative consistency across sampled frames; equality does not prove unchanged scale. */
class AxisScaleTracker(private val maxGapMs: Long = 12000L) {
    private var prior: AxisScaleEvidence.Candidate? = null
    private var priorAt = 0L
    private var lastFrame = 0L
    private var lastAt = 0L // Replay watermarks survive resets and unknown samples.
    init { require(maxGapMs in 1..30000) }
    fun reset() { prior = null; priorAt = 0L }
    fun observe(frameId: Long, acquiredAt: Long, candidate: AxisScaleEvidence.Candidate?): String {
        if (frameId <= lastFrame) { reset(); return "UNKNOWN" }
        lastFrame = frameId
        if (acquiredAt <= lastAt || acquiredAt <= 0) { reset(); return "UNKNOWN" }
        lastAt = acquiredAt
        if (candidate == null) { reset(); return "UNKNOWN" }
        val before = prior
        if (before == null || acquiredAt - priorAt > maxGapMs) {
            prior = candidate; priorAt = acquiredAt; return "BASELINE_UNVERIFIED"
        }
        if (before != candidate) {
            reset(); return "CHANGED_UNVERIFIED"
        }
        prior = candidate; priorAt = acquiredAt
        return "CONSISTENT_UNVERIFIED"
    }
}
