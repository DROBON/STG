package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

class FrameHealthTest {
    @Test fun identicalSamplesNeverProveStallAndChangesResetTimer() {
        val health = FrameHealth(5000)
        assertEquals("FIRST", health.observe(1, 1000).state)
        assertEquals("UNCHANGED", health.observe(1, 5999).state)
        val stale = health.observe(1, 6000)
        assertEquals("UNCHANGED_UNVERIFIED", stale.state); assertEquals(5000L, stale.unchangedForMs)
        assertEquals("CHANGED", health.observe(2, 7000).state)
        assertEquals("UNCHANGED", health.observe(2, 7001).state)
        health.reset(); assertEquals("FIRST", health.observe(2, 7100).state)
    }
    @Test fun reversedClockCannotCreateAStaleResult() {
        val health = FrameHealth()
        health.observe(1, 100)
        assertEquals("FIRST", health.observe(1, 99).state)
        try { health.observe(1, -1); fail() } catch (_: IllegalArgumentException) { }
    }
}
