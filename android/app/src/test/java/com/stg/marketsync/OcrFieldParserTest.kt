package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

class OcrFieldParserTest {
    private fun e(text: String, confidence: Float? = 0.95f) = listOf(OcrFieldParser.TextEstimate(text, confidence))
    @Test fun typedEstimatesNeverBecomeVerified() {
        val result = OcrFieldParser.parse(mapOf("header" to e("EUR/USD NORMAL"), "price" to e("1.2345"),
            "timeframe" to e("5m"), "countdown" to e("00:30"), "expiry" to e("5m"), "payout" to e("85%")), 1000, 2000)
        assertEquals("EUR/USD", result.pair.value)
        assertEquals(FieldStatus.OCR_ESTIMATE, result.pair.status)
        assertEquals(FieldStatus.OCR_ESTIMATE, result.price.status)
        assertEquals(FieldStatus.UNAVAILABLE, result.candles.status)
    }
    @Test fun ambiguityLowConfidenceAndMissingTypeAreUnknown() {
        val result = OcrFieldParser.parse(mapOf("header" to e("EUR/USD"), "price" to e("1.2345", 0.4f),
            "payout" to e("85%") + e("90%"), "timeframe" to e("5m", null)), 1000, 1001)
        assertEquals(FieldStatus.UNKNOWN, result.pair.status)
        assertEquals(FieldStatus.UNKNOWN, result.marketType.status)
        assertEquals(FieldStatus.UNKNOWN, result.price.status)
        assertEquals(FieldStatus.UNKNOWN, result.payout.status)
        assertEquals(FieldStatus.UNKNOWN, result.timeframe.status)
    }
    @Test fun typedRecognizerReturnsOnlyAllowlistedFreshFields() {
        assertEquals("EUR/USD OTC", OcrFieldParser.selectRecognized("header", "eur/usd (otc)", .95f, 1000, 1001))
        assertEquals("5m", OcrFieldParser.selectRecognized("timeframe", "5M", .95f, 1000, 1001))
        assertEquals("240m", OcrFieldParser.selectRecognized("timeframe", "4H", .95f, 1000, 1001))
        assertEquals("240m", OcrFieldParser.selectRecognized("timeframe", "240m", .95f, 1000, 1001))
        assertNull(OcrFieldParser.selectRecognized("timeframe", "4h", .89f, 1000, 1001))
        assertEquals("1.234", OcrFieldParser.selectRecognized("price", " 1.234 ", .95f, 1000, 1001))
        assertNull(OcrFieldParser.selectRecognized("header", "EUR/USD", .95f, 1000, 1001))
        assertNull(OcrFieldParser.selectRecognized("header", "EUR/USD OTC account 123", .95f, 1000, 1001))
        assertNull(OcrFieldParser.selectRecognized("timeframe", "1 minute", .95f, 1000, 1001))
        assertNull(OcrFieldParser.selectRecognized("timeframe", "5m", .89f, 1000, 1001))
        assertNull(OcrFieldParser.selectRecognized("timeframe", "5m", .95f, 1000, 7000))
        assertNull(OcrFieldParser.selectRecognized("countdown", "00:30", .95f, 1000, 1001))
        assertNull(OcrFieldParser.selectRecognized("header", "EUR/USD OTC", Float.NaN, 1000, 1001))
    }
    @Test fun providerResultsMustMatchFrameTimeCropAndTypedConfidence() {
        val original = OcrProvider.Result("OCR_ESTIMATE", 7, 1000, "EUR/USD NORMAL", .95f, "not proof", listOf(1, 1, 8, 8))
        fun check(value: OcrProvider.Result = original, field: String = "header", now: Long = 1100,
                  width: Int = 20, height: Int = 20) =
            OcrFieldParser.validateResult(value, field, 7, 1000, now, width, height)
        assertEquals("OCR_ESTIMATE", check().status)
        assertEquals("EUR/USD NORMAL", check().text)
        assertEquals("OCR_UNKNOWN", check(original.copy(frameId = 6)).status)
        assertEquals("OCR_UNKNOWN", check(original.copy(observedAtMs = 999)).status)
        assertEquals("OCR_UNKNOWN", check(now = 6001).status)
        assertEquals("OCR_UNKNOWN", check(now = 999).status)
        assertEquals("OCR_UNKNOWN", check(original.copy(confidence = .89f)).status)
        assertEquals("OCR_UNKNOWN", check(original.copy(confidence = Float.NaN)).status)
        assertEquals("OCR_UNKNOWN", check(original.copy(bounds = listOf(0, 1, 8, 8))).status)
        assertEquals("OCR_UNKNOWN", check(original.copy(bounds = listOf(1, 1, 20, 8))).status)
        assertEquals("OCR_UNKNOWN", check(original.copy(bounds = null)).status)
        assertEquals("OCR_UNKNOWN", check(original, field = "timeframe").status)
        val unknown = check(original.copy(status = "OCR_UNKNOWN", text = "sensitive raw text"))
        assertEquals("OCR_UNKNOWN", unknown.status); assertNull(unknown.text); assertNull(unknown.bounds)
        assertEquals("OCR_FAILED", check(original.copy(status = "OCR_FAILED")).status)
        assertEquals("OCR_UNKNOWN", check(width = 1025).status)
        val tf = original.copy(text = "4H")
        assertEquals("240m", check(tf, "timeframe").text)
    }
    @Test fun marketOcrConflictBlocksButAgreementDoesNotVerify() {
        assertTrue(OcrFieldParser.conflictsWithHeader("EUR/USD OTC", "EUR/USD", "NORMAL"))
        assertTrue(OcrFieldParser.conflictsWithHeader("GBP/USD NORMAL", "EUR/USD", "NORMAL"))
        assertFalse(OcrFieldParser.conflictsWithHeader("EUR/USD NORMAL", "EUR/USD", "NORMAL"))
        assertFalse(OcrFieldParser.conflictsWithHeader(null, "EUR/USD", "NORMAL"))
    }
    @Test fun oldObservationsAreStale() {
        val result = OcrFieldParser.parse(mapOf("header" to e("GBP/USD (OTC)")), 1000, 7000)
        assertEquals(FieldStatus.STALE, result.pair.status)
        assertNull(result.pair.value)
    }
}
