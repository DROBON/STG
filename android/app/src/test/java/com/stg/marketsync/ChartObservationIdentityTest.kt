package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

/** Synthetic OCR claims; none are proof of chart, account, source or candle identity. */
class ChartObservationIdentityTest {
    private fun sample(g: ChartObservationIdentity, id: Long, at: Long, period: Int? = 60,
                       pair: String? = "EUR/USD", market: String? = "NORMAL", now: Long = at) =
        g.observe(id, at, now, pair, market, period, "EUR/USD", "NORMAL")

    @Test fun matchedClaimsGetSessionButNeverVerification() {
        val g = ChartObservationIdentity()
        assertEquals("BASELINE", sample(g, 1, 1000).status)
        val stable = sample(g, 2, 6000)
        assertEquals("CLAIM_UNVERIFIED", stable.status)
        assertEquals(60, stable.periodSeconds)
        assertNotNull(stable.sessionId)
        assertEquals(stable.sessionId, sample(g, 3, 11000).sessionId)
        g.reset()
        assertEquals("BASELINE", sample(g, 4, 12000).status)
        assertNotEquals(stable.sessionId, sample(g, 5, 13000).sessionId)
    }
    @Test fun timeframeChangeAmbiguityAndOtcDiscardPriorIdentity() {
        val g = ChartObservationIdentity()
        sample(g, 1, 1000); val old = sample(g, 2, 2000)
        assertEquals("CHANGED", sample(g, 3, 3000, period = 300).status)
        val fresh = sample(g, 4, 4000, period = 300)
        assertEquals("CLAIM_UNVERIFIED", fresh.status); assertNotEquals(old.sessionId, fresh.sessionId)
        assertEquals("UNKNOWN", sample(g, 5, 5000, period = null).status)
        assertEquals("BASELINE", sample(g, 6, 6000, period = 300).status)
        assertEquals("UNKNOWN", sample(g, 7, 7000, market = "OTC").status)
        assertEquals("UNKNOWN", sample(g, 8, 8000, pair = "GBP/USD").status)
    }
    @Test fun ambiguityAndGapRequireNewSessionEvenWhenClaimReturns() {
        val g = ChartObservationIdentity()
        sample(g, 1, 1000)
        val first = sample(g, 2, 2000)
        assertEquals("UNKNOWN", sample(g, 3, 3000, period = null).status)
        assertEquals("BASELINE", sample(g, 4, 4000).status)
        val second = sample(g, 5, 5000)
        assertEquals("CLAIM_UNVERIFIED", second.status)
        assertNotEquals(first.sessionId, second.sessionId)
        assertEquals("BASELINE", sample(g, 6, 16001).status)
        val third = sample(g, 7, 17000)
        assertEquals("CLAIM_UNVERIFIED", third.status)
        assertNotEquals(second.sessionId, third.sessionId)
    }
    @Test fun staleDuplicateReorderedAndInterruptedFramesFailClosed() {
        val g = ChartObservationIdentity()
        sample(g, 1, 1000); sample(g, 2, 2000)
        assertEquals("INVALID", sample(g, 2, 3000).status)
        assertEquals("BASELINE", sample(g, 3, 4000).status)
        assertEquals("INVALID", sample(g, 4, 5000, now = 16001).status)
        assertEquals("BASELINE", sample(g, 5, 17000).status)
        assertEquals("BASELINE", sample(g, 6, 28001).status)
        g.reset() // pause/rotation/layout or revision transition
        assertEquals("BASELINE", sample(g, 7, 29000).status)
        assertEquals("INVALID", sample(g, 8, 28000, now = 29000).status)
    }
}
