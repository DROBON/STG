package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

class ChartCompatibilityTest {
    @Test fun configuredObservationNeverBecomesBrokerVerified() {
        val result = ChartCompatibility.classify(true, "ACCESSIBILITY (UNVERIFIED)", "EUR/USD", "OTC", 1000, 2000, true, "PARTIAL")
        assertEquals("CONFIGURED_TARGET_UNVERIFIED", result.target)
        assertEquals("USER_CROP_UNVERIFIED", result.chart)
        assertEquals("EUR/USD (UNVERIFIED)", result.pair)
        assertEquals("OTC (UNVERIFIED)", result.market)
        assertEquals("TIMEFRAME_UNKNOWN", result.timeframe); assertEquals("PRICE_UNKNOWN", result.price)
        assertEquals("WAIT", result.signal)
    }
    @Test fun staleOrUnknownClearsClaimsAndCrop() {
        val stale = ChartCompatibility.classify(true, "ACCESSIBILITY (UNVERIFIED)", "EUR/USD", "NORMAL", 1000, 17000, true, "PARTIAL")
        assertEquals("TARGET_APP_UNKNOWN", stale.target); assertEquals("PAIR_UNKNOWN", stale.pair)
        assertEquals("CHART_REGION_UNKNOWN", stale.chart)
        val unknown = ChartCompatibility.classify(true, "ACCESSIBILITY (UNVERIFIED)", "EUR/USD", "UNKNOWN", 1000, 2000, true, "PARTIAL")
        assertEquals("MARKET_TYPE_UNKNOWN", unknown.market)
    }
}
