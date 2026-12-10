package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

/** Synthetic labels only; consistent OCR cannot authenticate prices or a chart. */
class AxisScaleEvidenceTest {
    private fun label(text: String, center: Int, confidence: Float = 0.99f) =
        AxisScaleEvidence.Label(text, confidence, listOf(2, center - 2, 40, center + 2))
    private val labels = listOf(label("1.3000", 20), label("1.2000", 60), label("1.1000", 100))
    private fun candidate(items: List<AxisScaleEvidence.Label> = labels, frame: Long = 1, now: Long = 1000,
                          crop: List<Int> = listOf(10, 0, 60, 120), w: Int = 200, h: Int = 150) =
        AxisScaleEvidence.candidate(AxisScaleEvidence.Reading(frame, 1000, items), 1, 1000, now, w, h, crop)

    @Test fun validatesBoundsFreshnessAndLinearity() {
        val result = candidate()
        assertNotNull(result)
        assertEquals(listOf(20, 60, 100), result!!.points.map { it.first })
        assertNull(candidate(labels.take(2)))
        assertNull(candidate(labels + label("1.2500", 40, 0.4f)))
        assertNull(candidate(listOf(labels[0], label("1.2600", 60), labels[2])))
        assertNull(candidate(listOf(labels[0], label("1.4000", 60), labels[2])))
        assertNull(candidate(listOf(labels[0], label("1.200", 60), label("1.200", 100))))
        assertNull(candidate(listOf(labels[0], label("1.20?", 60), labels[2])))
        assertNull(candidate(listOf(labels[0], label("1.2000", 60, Float.NaN), labels[2])))
        assertNull(candidate(listOf(labels[0], labels[1].copy(bounds = listOf(0, 58, 40, 62)), labels[2])))
        assertNull(candidate(frame = 2))
        assertNull(candidate(now = 6001))
        assertNull(candidate(now = 999))
        assertNull(candidate(crop = listOf(10, 0, 201, 120)))
        assertNull(candidate(labels.map { it.copy(text = "1") }))
    }

    @Test fun rejectsMovementAndRecoversWithoutReusingScale() {
        val first = candidate()!!
        val moved = candidate(labels.map { it.copy(bounds = listOf(2, it.bounds[1] + 1, 40, it.bounds[3] + 1)) })!!
        val changed = candidate(listOf(label("1.4000", 20), label("1.2000", 60), label("1.0000", 100)))!!
        val resized = candidate(w = 201)!!
        for (other in listOf(moved, changed, resized)) {
            val g = AxisScaleTracker()
            assertEquals("BASELINE_UNVERIFIED", g.observe(1, 1000, first))
            assertEquals("CONSISTENT_UNVERIFIED", g.observe(2, 6000, first))
            assertEquals("CHANGED_UNVERIFIED", g.observe(3, 11000, other))
            assertEquals("BASELINE_UNVERIFIED", g.observe(4, 16000, other))
            assertEquals("CONSISTENT_UNVERIFIED", g.observe(5, 21000, other))
        }
    }

    @Test fun unknownGapAndReplayCannotReusePrior() {
        val value = candidate()!!; val g = AxisScaleTracker()
        assertEquals("BASELINE_UNVERIFIED", g.observe(1, 1000, value))
        assertEquals("UNKNOWN", g.observe(2, 2000, null))
        assertEquals("BASELINE_UNVERIFIED", g.observe(3, 3000, value))
        assertEquals("UNKNOWN", g.observe(3, 4000, value))
        assertEquals("BASELINE_UNVERIFIED", g.observe(4, 5000, value))
        assertEquals("BASELINE_UNVERIFIED", g.observe(5, 18001, value))
        assertEquals("UNKNOWN", g.observe(6, 18000, value))
        assertEquals("BASELINE_UNVERIFIED", g.observe(7, 19000, value))
        assertEquals("UNKNOWN", g.observe(8, 20000, null))
        assertEquals("UNKNOWN", g.observe(9, 19500, value)) // unknown did not erase the time watermark
        assertEquals("BASELINE_UNVERIFIED", g.observe(10, 21000, value))
        g.reset()
        assertEquals("UNKNOWN", g.observe(11, 20500, value))
    }
}
