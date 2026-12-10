package com.stg.marketsync
import org.junit.Assert.*
import org.junit.Test

class BubblePresentationTest {
    private fun input(pair: String = "EUR/USD", type: String = "NORMAL", timestamp: Long = 1000,
                      state: String = "ACCESSIBILITY (UNVERIFIED)", backend: String = "WAITING") =
        BubblePresentation.Input(pair, type, state, timestamp, backend, "OFFLINE", "")
    @Test fun switchAndOfflineStayWait() {
        val first = BubblePresentation.render(input(), 2000)
        val second = BubblePresentation.render(input(pair = "GBP/USD", backend = "CONNECTION_LOST"), 2000)
        assertTrue(first.compact.contains("EUR/USD")); assertTrue(second.compact.contains("GBP/USD"))
        assertFalse(second.compact.contains("EUR/USD")); assertTrue(second.compact.contains("WAIT"))
        assertTrue(second.notification.contains("CONNECTION_LOST"))
    }
    @Test fun staleUnknownAndOtcNeverDisplaySignal() {
        val stale = BubblePresentation.render(input(), 17000)
        assertTrue(stale.compact.contains("MARKET UNKNOWN")); assertFalse(stale.compact.contains("EUR/USD"))
        val unknown = BubblePresentation.render(input(type = "UNKNOWN"), 2000)
        assertTrue(unknown.compact.contains("MARKET UNKNOWN"))
        val otc = BubblePresentation.render(input(type = "OTC"), 2000)
        assertTrue(otc.compact.contains("OTC")); assertTrue(otc.compact.contains("WAIT"))
        assertTrue(otc.compact.contains("BLOCKED")); assertTrue(otc.notification.contains("SIGNALS DISABLED"))
        assertFalse(otc.compact.contains("CALL")); assertFalse(otc.compact.contains("PUT"))
    }
}
