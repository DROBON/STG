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
        val typed = UnavailableOcrProvider.recognizeField(pixels, 1, 1, 7, 1234, "header")
        assertEquals("OCR_UNKNOWN", typed.status)
        assertNull(typed.text); assertNull(typed.confidence)
        assertEquals(42, pixels[0])
    }
}
