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
