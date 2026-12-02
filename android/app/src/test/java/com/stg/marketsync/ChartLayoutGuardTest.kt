package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

/** Synthetic geometry only; matching frames never establishes market authenticity. */
class ChartLayoutGuardTest {
    private fun s(x: Int, top: Int = 5, bottom: Int = 15) =
        ScreenCandleExtractor.Shape("BULLISH_COLOR", x, x + 2, top, bottom, top + 2, bottom - 2)

    @Test fun requiresTwoSamplesButAllowsRightmostCandleToEvolve() {
        val g = ChartLayoutGuard()
        val first = listOf(s(4), s(12), s(20))
        assertEquals("BASELINE", g.observe(40, 30, first).state)
        val updated = first.dropLast(1) + s(20, 4, 17)
        val result = g.observe(40, 30, updated)
        assertEquals("STABLE_UNVERIFIED", result.state)
        assertTrue(result.reason.contains("unknown"))
    }
    @Test fun scrollZoomScaleAndDimensionChangesInvalidate() {
        val cases = listOf(listOf(s(5), s(13), s(21)), listOf(s(4), s(13), s(22)),
            listOf(s(4, 4, 16), s(12), s(20)), listOf(s(4), s(12)))
        for (next in cases) {
            val g = ChartLayoutGuard(); g.observe(40, 30, listOf(s(4), s(12), s(20)))
            assertEquals("CHANGED", g.observe(40, 30, next).state)
        }
        val g = ChartLayoutGuard(); g.observe(40, 30, listOf(s(4), s(12), s(20)))
        assertEquals("CHANGED", g.observe(40, 31, listOf(s(4), s(12), s(20))).state)
    }
    @Test fun clippedOverlappingMissingAndResetNeverPreserveOldBaseline() {
        val g = ChartLayoutGuard(); val baseline = listOf(s(4), s(12), s(20))
        assertEquals("BASELINE", g.observe(40, 30, baseline).state)
        assertEquals("UNKNOWN", g.observe(40, 30, listOf(s(4))).state)
        assertEquals("BASELINE", g.observe(40, 30, baseline).state)
        assertEquals("UNKNOWN", g.observe(40, 30, listOf(s(4), s(5))).state)
        assertEquals("UNKNOWN", g.observe(40, 30, listOf(s(4).copy(clipped = true), s(12))).state)
        assertEquals("UNKNOWN", g.observe(40, 30, listOf(s(4).copy(completion = "CLOSED"), s(12))).state)
        g.reset(); assertEquals("BASELINE", g.observe(40, 30, baseline).state)
    }
}
