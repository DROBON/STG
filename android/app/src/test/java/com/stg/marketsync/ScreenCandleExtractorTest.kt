package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

/** Synthetic pixels exercise geometry only, not a real screen or market. */
class ScreenCandleExtractorTest {
    @Test fun coloredBodyAndWickYieldOnlyPartialGeometry() {
        val width = 32; val height = 24; val pixels = IntArray(width * height)
        for (y in 6..15) for (x in 8..11) pixels[y * width + x] = 0x00ff00
        for (y in 3..18) pixels[y * width + 9] = 0x00ff00
        val result = ScreenCandleExtractor.extract(pixels, width, height, 0x00ff00, 0xff0000)
        assertEquals("PARTIAL", result.status)
        assertEquals(1, result.shapes.size)
        val shape = result.shapes.single()
        assertEquals("BULLISH_COLOR", shape.direction)
        assertEquals(3, shape.top); assertEquals(18, shape.bottom)
        assertEquals(6, shape.bodyTop); assertEquals(15, shape.bodyBottom)
        assertEquals("PARTIAL", shape.status)
        assertFalse(shape.clipped); assertEquals("UNKNOWN", shape.completion)
        assertTrue(result.note.contains("no verified OHLC"))
    }
    @Test fun candidatesTouchingCropAreMarkedClipped() {
        val pixels = IntArray(32 * 24)
        for (y in 0..7) for (x in 8..11) pixels[y * 32 + x] = 0x00ff00
        val shape = ScreenCandleExtractor.extract(pixels, 32, 24, 0x00ff00, 0xff0000).shapes.single()
        assertTrue(shape.clipped); assertEquals("UNKNOWN", shape.completion)
    }
    @Test fun absentOrAmbiguousColorsAreNeverVerified() {
        assertEquals("MISSING", ScreenCandleExtractor.extract(IntArray(64), 8, 8, 0xff0000, 0x00ff00).status)
        assertEquals("INVALID", ScreenCandleExtractor.extract(IntArray(64), 8, 8, 0xff0000, 0xf00000).status)
    }
    @Test fun rejectsInvalidDimensionsAndTolerance() {
        try { ScreenCandleExtractor.extract(IntArray(1), 2, 2, 0xff0000, 0x00ff00); fail() } catch (_: IllegalArgumentException) { }
        try { ScreenCandleExtractor.extract(IntArray(1), 1, 1, 0xff0000, 0x00ff00, 41); fail() } catch (_: IllegalArgumentException) { }
    }
}
