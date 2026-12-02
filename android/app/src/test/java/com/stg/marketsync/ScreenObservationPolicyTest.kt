package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

class ScreenObservationPolicyTest {
    @Test fun inspectRequiresRecentExplicitNormalHeader() {
        fun eligible(enabled: Boolean = true, detection: String = "ACCESSIBILITY (UNVERIFIED)",
                     type: String = "NORMAL", pair: String = "EUR/USD", time: Long = 1000, now: Long = 2000) =
            ScreenObservationPolicy.mayInspect(enabled, detection, type, pair, time, now)
        assertTrue(eligible())
        assertFalse(eligible(enabled = false)); assertFalse(eligible(type = "OTC"))
        assertFalse(eligible(type = "UNKNOWN")); assertFalse(eligible(pair = ""))
        assertFalse(eligible(detection = "MARKET UNKNOWN")); assertFalse(eligible(now = 16001))
        assertFalse(eligible(now = 999)); assertFalse(eligible(time = 0))
    }
    @Test fun otcRemainsExcludedEvenWithLegacyOptIn() {
        fun inspect(allow: Boolean, type: String = "OTC", now: Long = 2000) =
            ScreenObservationPolicy.mayInspectWithOtcOptIn(true, "ACCESSIBILITY (UNVERIFIED)", type, "EUR/USD", 1000, now, allow)
        assertFalse(inspect(false)); assertFalse(inspect(true)); assertFalse(inspect(true, "UNKNOWN"))
        assertFalse(inspect(true, "OTC", 16001)); assertTrue(inspect(false, "NORMAL"))
    }
    @Test fun publishedFrameExpiresOnMonotonicAgeOrClockReversal() {
        assertFalse(ScreenObservationPolicy.publishedFrameStale(1000, 1000))
        assertFalse(ScreenObservationPolicy.publishedFrameStale(1000, 6000))
        assertTrue(ScreenObservationPolicy.publishedFrameStale(1000, 6001))
        assertTrue(ScreenObservationPolicy.publishedFrameStale(1000, 999))
        assertTrue(ScreenObservationPolicy.publishedFrameStale(0, 1000))
    }
    @Test fun pausedStoppedChangedOrStaleResultsCannotPublish() {
        fun publish(active: Boolean = true, paused: Boolean = false, g: Int = 1, currentG: Int = 1,
                    rev: Long = 2, currentRev: Long = 2, eligible: Boolean = true) =
            ScreenObservationPolicy.mayPublish(active, paused, g, currentG, rev, currentRev, eligible)
        assertTrue(publish()); assertFalse(publish(active = false)); assertFalse(publish(paused = true))
        assertFalse(publish(currentG = 2)); assertFalse(publish(currentRev = 3)); assertFalse(publish(eligible = false))
    }
}
