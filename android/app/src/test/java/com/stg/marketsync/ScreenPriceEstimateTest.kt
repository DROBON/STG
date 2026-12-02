package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test
import java.math.BigDecimal

/** Synthetic pixel fixtures only; not a device, chart or broker data validation. */
class ScreenPriceEstimateTest {
    private fun scale() = ScreenPriceEstimate.Calibration(0, 20, BigDecimal("120"), BigDecimal("100"))
    private fun bullish(left: Int = 8) = ScreenCandleExtractor.Shape("BULLISH_COLOR", left, left + 3, 3, 18, 6, 15)
    @Test fun singleFrameGeometryCanOnlyProduceScreenEstimates() {
        val pixels = IntArray(32 * 24)
        for (y in 6..15) for (x in 8..11) pixels[y * 32 + x] = 0x00ff00
        for (y in 3..18) pixels[y * 32 + 9] = 0x00ff00
        val shapes = ScreenCandleExtractor.extract(pixels, 32, 24, 0x00ff00, 0xff0000).shapes
        val result = ScreenPriceEstimate.estimate(shapes, 24, scale(), 5)
        assertEquals("SCREEN_ESTIMATED", result.status)
        val c = result.candles.single()
        assertEquals("105", c.open); assertEquals("117", c.high); assertEquals("102", c.low); assertEquals("114", c.close)
        assertEquals("SCREEN_ESTIMATED", c.classification); assertEquals("UNKNOWN", c.completion); assertEquals(5L, c.frameId)
        assertEquals(listOf(8, 3, 11, 18, 6, 15), c.geometry); assertEquals(scale(), c.userCalibration)
        assertNull(c.timestamp); assertNull(c.confidence)
        assertTrue(result.reason.contains("not broker OHLC"))
    }
    @Test fun bearishBodyIsMappedInOppositeOrder() {
        val result = ScreenPriceEstimate.estimate(listOf(bullish().copy(direction = "BEARISH_COLOR")), 24, scale(), 1)
        assertEquals("114", result.candles.single().open)
        assertEquals("105", result.candles.single().close)
    }
    @Test fun rejectsBadScaleClippingExtrapolationAndOverlappingCandidates() {
        val shape = bullish()
        val badScales = listOf(scale().copy(topY = 10, bottomY = 10), scale().copy(topPrice = BigDecimal("99")),
            scale().copy(bottomPrice = BigDecimal("0")), scale().copy(topPrice = BigDecimal("1E+20")))
        for (bad in badScales) assertEquals("INVALID", ScreenPriceEstimate.estimate(listOf(shape), 24, bad, 1).status)
        assertEquals("INVALID", ScreenPriceEstimate.estimate(listOf(shape.copy(clipped = true)), 24, scale(), 1).status)
        assertEquals("INVALID", ScreenPriceEstimate.estimate(listOf(shape.copy(bottom = 21)), 24, scale(), 1).status)
        assertEquals("INVALID", ScreenPriceEstimate.estimate(listOf(shape, bullish(10)), 24, scale(), 1).status)
        assertEquals("INVALID", ScreenPriceEstimate.estimate(listOf(shape.copy(bodyTop = 0)), 24, scale(), 1).status)
        assertEquals("INVALID", ScreenPriceEstimate.estimate(listOf(shape), 24, scale(), 0).status)
        assertEquals("UNKNOWN", ScreenPriceEstimate.estimate(emptyList(), 24, scale(), 1).status)
    }
}
