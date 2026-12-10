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
    @Test fun frameSegmentsAreUnanchoredAndAllowConservativeEvolution() {
        val g = ChartLayoutGuard()
        val first = listOf(s(4), s(12), s(20))
        val base = g.observeFrame(40, 30, first, 1, 1000, 10000, 1, 5)
        assertEquals("BASELINE", base.state)
        assertEquals("UNANCHORED", base.candidateState)
        assertEquals(1, base.samples)
        assertNotNull(base.segmentId)
        // Wick expands while the bullish opening pixel stays fixed.
        val expanded = first.dropLast(1) + first.last().copy(top = 3, bottom = 18, bodyTop = 6)
        val next = g.observeFrame(40, 30, expanded, 2, 2000, 11000, 1, 5)
        assertEquals("STABLE_UNVERIFIED", next.state)
        assertEquals(base.segmentId, next.segmentId)
        assertEquals(2, next.samples)
        // A color flip is allowed only when the inferred opening pixel agrees.
        val flip = expanded.dropLast(1) + expanded.last().copy(direction = "BEARISH_COLOR", bodyTop = 13, bodyBottom = 16)
        val third = g.observeFrame(40, 30, flip, 3, 3000, 12000, 1, 5)
        assertEquals("STABLE_UNVERIFIED", third.state)
        assertEquals(base.segmentId, third.segmentId)
        assertEquals(3, third.samples)
    }

    @Test fun gapOrderingAndBadTimeDiscardAssociationWithoutReplay() {
        val shapes = listOf(s(4), s(12), s(20))
        val g = ChartLayoutGuard()
        val initial = g.observeFrame(40, 30, shapes, 1, 1000, 10000, 1, 5)
        assertEquals("CHANGED", g.observeFrame(40, 30, shapes, 3, 3000, 12000, 1, 5).state)
        val reacquired = g.observeFrame(40, 30, shapes, 4, 4000, 13000, 1, 5)
        assertEquals("BASELINE", reacquired.state)
        assertNotEquals(initial.segmentId, reacquired.segmentId)
        assertEquals("UNKNOWN", g.observeFrame(40, 30, shapes, 4, 5000, 14000, 1, 5).state)
        assertEquals("UNKNOWN", g.observeFrame(40, 30, shapes, 5, 5000, 12000, 1, 5).state)
        assertEquals("UNKNOWN", g.observeFrame(40, 30, shapes, 5, 5000, 14000, 1, 5).state)
        assertEquals("BASELINE", g.observeFrame(40, 30, shapes, 6, 6000, 15000, 1, 5).state)
        assertEquals("CHANGED", g.observeFrame(40, 30, shapes, 7, 12001, 21001, 1, 5).state)
    }

    @Test fun contradictoryGeometryAndScopeChangesReacquire() {
        val shapes = listOf(s(4), s(12), s(20))
        val g = ChartLayoutGuard()
        g.observeFrame(40, 30, shapes, 1, 1000, 10000, 1, 5)
        assertEquals("CHANGED", g.observeFrame(40, 30, shapes.dropLast(1) + shapes.last().copy(top = 6), 2, 2000, 11000, 1, 5).state)
        g.observeFrame(40, 30, shapes, 3, 3000, 12000, 1, 5)
        assertEquals("CHANGED", g.observeFrame(40, 30, shapes.dropLast(1) + shapes.last().copy(bodyBottom = 12), 4, 4000, 13000, 1, 5).state)
        g.observeFrame(40, 30, shapes, 5, 5000, 14000, 1, 5)
        assertEquals("CHANGED", g.observeFrame(40, 30, shapes, 6, 6000, 15000, 2, 5).state)
        g.observeFrame(40, 30, shapes, 7, 7000, 16000, 2, 5)
        assertEquals("CHANGED", g.observeFrame(40, 30, shapes, 8, 8000, 17000, 2, 6).state)
        g.observeFrame(40, 30, shapes, 9, 9000, 18000, 2, 6)
        assertEquals("UNKNOWN", g.observeFrame(40, 30, listOf(s(4)), 10, 10000, 19000, 2, 6).state)
        val next = g.observeFrame(40, 30, shapes, 11, 11000, 20000, 2, 6)
        assertEquals("BASELINE", next.state)
        assertEquals(1, next.samples)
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
