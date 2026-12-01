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
    @Test fun oldObservationsAreStale() {
        val result = OcrFieldParser.parse(mapOf("header" to e("GBP/USD (OTC)")), 1000, 7000)
        assertEquals(FieldStatus.STALE, result.pair.status)
        assertNull(result.pair.value)
    }
}
