package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

/** Controlled OCR/geometry values, not a real device or trusted market. */
class AxisPriceEstimateTest {
    private val crop = listOf(10, 0, 60, 120)
    private fun reading(id: Long = 2, at: Long = 2000, middle: String = "1.2000") = AxisScaleEvidence.Reading(id, at,
        listOf(AxisScaleEvidence.Label("1.3000", 0.99f, listOf(2,18,40,22)),
               AxisScaleEvidence.Label(middle, 0.99f, listOf(2,58,40,62)),
               AxisScaleEvidence.Label("1.1000", 0.99f, listOf(2,98,40,102))))
    private val shape = ScreenCandleExtractor.Shape("BULLISH_COLOR", 70, 73, 30, 90, 40, 80)
    private fun estimate(r: AxisScaleEvidence.Reading? = reading(), frame: Long = 2, observed: Long = 2000,
                         now: Long = 2001, state: String = "CONSISTENT_UNVERIFIED", layout: String = "STABLE_UNVERIFIED",
                         shapes: List<ScreenCandleExtractor.Shape> = listOf(shape)) =
        AxisPriceEstimate.estimate(r, frame, observed, now, 200, 150, crop, state, layout, shapes)

    @Test fun sameFrameAxisCandidateProducesOnlyUnverifiedEstimate() {
        val tracker = AxisScaleTracker()
        val r1 = reading(1,1000); val r2 = reading()
        val c1 = AxisScaleEvidence.candidate(r1,1,1000,1001,200,150,crop)!!
        val c2 = AxisScaleEvidence.candidate(r2,2,2000,2001,200,150,crop)!!
        assertEquals("BASELINE_UNVERIFIED", tracker.observe(1,1000,c1))
        val state = tracker.observe(2,2000,c2)
        val result = estimate(state = state)
        assertEquals("SCREEN_ESTIMATED", result.status)
        val bar = result.candles.single()
        assertEquals("SCREEN_ESTIMATED", bar.classification)
        assertEquals("UNKNOWN", bar.completion)
        assertNull(bar.timestamp); assertNull(bar.confidence)
        assertEquals(0, java.math.BigDecimal("1.2750").compareTo(java.math.BigDecimal(bar.high)))
        assertEquals(0, java.math.BigDecimal("1.1250").compareTo(java.math.BigDecimal(bar.low)))
        assertTrue(result.reason.contains("not broker OHLC"))
    }
    @Test fun syntheticPixelsFlowThroughGeometryAndAxisMapping() {
        val pixels = IntArray(200 * 150)
        for (y in 40..80) for (x in 70..73) pixels[y * 200 + x] = 0x00ff00
        for (y in 30..90) pixels[y * 200 + 71] = 0x00ff00
        val extracted = ScreenCandleExtractor.extract(pixels, 200, 150, 0x00ff00, 0xff0000)
        assertEquals("PARTIAL", extracted.status)
        val mapped = estimate(shapes = extracted.shapes)
        assertEquals("SCREEN_ESTIMATED", mapped.status)
        assertEquals("UNKNOWN", mapped.candles.single().completion)
        assertNull(mapped.candles.single().timestamp)
    }
    @Test fun missingStaleChangedOrUnboundedEvidenceNeverMaps() {
        assertEquals("BLOCK", estimate(r = null).status)
        assertEquals("BLOCK", estimate(frame = 3).status)
        assertEquals("BLOCK", estimate(observed = 2001).status)
        assertEquals("BLOCK", estimate(now = 7001).status)
        assertEquals("BLOCK", estimate(r = reading(middle = "1.25")).status)
        for (state in listOf("UNKNOWN", "BASELINE_UNVERIFIED", "CHANGED_UNVERIFIED", "NOT_SAMPLED"))
            assertEquals("BLOCK", estimate(state = state).status)
        for (layout in listOf("UNKNOWN", "BASELINE", "CHANGED")) assertEquals("BLOCK", estimate(layout = layout).status)
        assertEquals("INVALID", estimate(shapes = listOf(shape.copy(top = 19))).status) // no extrapolation
        assertEquals("INVALID", estimate(shapes = listOf(shape.copy(clipped = true))).status)
        assertEquals("UNKNOWN", estimate(shapes = emptyList()).status)
    }
}
