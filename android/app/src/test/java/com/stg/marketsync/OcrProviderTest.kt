package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

class OcrProviderTest {
    @Test fun missingRecognizerNeverReturnsTextOrConfidence() {
        val pixels = intArrayOf(42)
        val result = UnavailableOcrProvider.recognize(pixels, 1, 1, 7, 1234)
        assertEquals("OCR_UNKNOWN", result.status)
        assertNull(result.text); assertNull(result.confidence)
        assertEquals(7L, result.frameId); assertEquals(1234L, result.observedAtMs)
        assertEquals(42, pixels[0])
    }
}
