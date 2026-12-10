package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

/** Synthetic observations only; no proof of a broker, device, price or candle closure. */
class DiagnosticRescanTest {
    private val shape = ScreenCandleExtractor.Shape("BULLISH_COLOR", 8, 10, 1, 8, 2, 7)
    private fun frame(id: Long, time: Long = 1000L + id, generation: Int = 1, revision: Long = 1,
                      shapes: List<ScreenCandleExtractor.Shape> = listOf(shape)) =
        DiagnosticRescan.Frame(id, time, 100000L + id, generation, revision, 100, 50, shapes)
    private fun ocr(id: Long, value: String = "1.25") =
        OcrProvider.Result("OCR_ESTIMATE", id, 100000L + id, value, 0.95f, "unverified", listOf(1, 1, 5, 8))

    @Test fun twoSamplesRemainWaitAndDoNotVerifyMarket() {
        val scan = DiagnosticRescan()
        assertTrue(scan.observe(frame(1), ocr(1)).reason.contains("First"))
        assertTrue(scan.observe(frame(2), null).reason.contains("Awaiting"))
        val result = scan.observe(frame(3), ocr(3))
        assertEquals("WAIT", result.status)
        assertTrue(result.reason.contains("still unverified"))
        assertTrue(result.reason.contains("UNKNOWN"))
    }
    @Test fun changedGeometryMarketGenerationAndOcrInvalidate() {
        val scan = DiagnosticRescan()
        scan.observe(frame(1), ocr(1))
        scan.observe(frame(2, shapes = listOf(shape.copy(bottom = 9))), null)
        assertTrue(scan.observe(frame(3), ocr(3)).reason.contains("First")) // shape ABA
        assertTrue(scan.observe(frame(4), ocr(4, "1.26")).reason.contains("changed"))
        assertTrue(scan.observe(frame(5, revision = 2), ocr(5)).reason.contains("First"))
        assertTrue(scan.observe(frame(6, revision = 1), ocr(6)).reason.contains("First")) // market ABA
        assertTrue(scan.observe(frame(7, generation = 2), ocr(7)).reason.contains("First"))
        assertTrue(scan.observe(frame(8, generation = 2), ocr(8).copy(bounds = listOf(2, 1, 6, 8))).reason.contains("bounds changed"))
    }
    @Test fun staleDuplicateClippedAndMismatchedOcrFailClosed() {
        val scan = DiagnosticRescan(100)
        scan.observe(frame(1, 1000), ocr(1))
        assertTrue(scan.observe(frame(2, 1101), ocr(2)).reason.contains("First"))
        assertTrue(scan.observe(frame(2, 1102), ocr(2)).reason.contains("Invalid"))
        assertTrue(scan.observe(frame(3, 1103, shapes = listOf(shape.copy(clipped = true))), ocr(3)).reason.contains("Invalid"))
        assertTrue(scan.observe(frame(4, 1104), ocr(3)).reason.contains("Invalid"))
        assertTrue(scan.observe(frame(4, 1104), ocr(4).copy(observedAtMs = 1)).reason.contains("Invalid"))
        assertTrue(scan.observe(frame(4, 1104, shapes = listOf(shape, shape)), ocr(4)).reason.contains("Invalid"))
        assertTrue(scan.observe(frame(4, 1104, shapes = listOf(shape.copy(bodyTop = 0))), ocr(4)).reason.contains("Invalid"))
        scan.observe(frame(5, 1105), ocr(5))
        assertTrue(scan.observe(frame(6, 1104), ocr(6)).reason.contains("Invalid"))
        assertTrue(scan.observe(frame(7, 1106), ocr(7)).reason.contains("First"))
    }
    @Test fun resetAndMalformedFramesCannotReopenReplayWatermark() {
        val scan = DiagnosticRescan()
        assertTrue(scan.observe(frame(1), ocr(1)).reason.contains("First"))
        scan.reset()
        assertTrue(scan.observe(frame(1), ocr(1)).reason.contains("Invalid"))
        assertTrue(scan.observe(frame(2), ocr(2).copy(frameId = 1)).reason.contains("Invalid"))
        assertTrue(scan.observe(frame(2), ocr(2)).reason.contains("Invalid"))
        assertTrue(scan.observe(frame(3), ocr(3)).reason.contains("First"))
        assertTrue(scan.observe(frame(4).copy(observedAtMs = 100003), ocr(4).copy(observedAtMs = 100003)).reason.contains("Invalid"))
        assertTrue(scan.observe(frame(5), ocr(5)).reason.contains("First"))
        assertEquals("WAIT", scan.observe(frame(6), ocr(6)).status)
    }
    @Test fun unknownOcrAndResetNeverCarryPriorEvidence() {
        val scan = DiagnosticRescan()
        scan.observe(frame(1), ocr(1))
        val unknown = OcrProvider.Result("OCR_UNKNOWN", 2, 100002, reason = "ambiguous")
        assertTrue(scan.observe(frame(2), unknown).reason.contains("discarded"))
        assertTrue(scan.observe(frame(3), ocr(3)).reason.contains("First"))
        scan.reset()
        assertTrue(scan.observe(frame(4), ocr(4).copy(confidence = 0.89f)).reason.contains("discarded"))
        assertTrue(scan.observe(frame(5), ocr(5).copy(bounds = listOf(0, 0, 0, 1))).reason.contains("discarded"))
    }
}
