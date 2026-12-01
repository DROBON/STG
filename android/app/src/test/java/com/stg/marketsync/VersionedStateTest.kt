package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

class VersionedStateTest {
    @Test fun staleResponseCannotOverwriteMarketSwitchOrAba() {
        val state = VersionedState("EUR/USD NORMAL")
        val old = state.capture()
        state.set("GBP/USD NORMAL")
        assertFalse(state.setIfCurrent(old, "old EUR result"))
        state.set("EUR/USD NORMAL")
        assertFalse(state.setIfCurrent(old, "old EUR result"))
        assertEquals("EUR/USD NORMAL", state.capture().value)
    }

    @Test fun captureIsBoundToItsStateAndUsedOnce() {
        val one = VersionedState("same")
        val two = VersionedState("same")
        val old = one.capture()
        assertFalse(two.setIfCurrent(old, "bad"))
        assertTrue(one.setIfCurrent(old, "updated"))
        assertFalse(one.setIfCurrent(old, "duplicate"))
    }

    @Test fun delayedWorkerCannotRestoreStaleMarket() {
        val state = VersionedState("EUR/USD NORMAL")
        val captured = state.capture()
        val ready = CountDownLatch(1)
        val finish = CountDownLatch(1)
        var accepted = true
        val worker = Thread {
            ready.countDown()
            if (finish.await(2, TimeUnit.SECONDS)) accepted = state.setIfCurrent(captured, "EUR old result")
        }
        worker.start()
        assertTrue(ready.await(2, TimeUnit.SECONDS))
        state.set("EUR/USD OTC")
        finish.countDown()
        worker.join(2000)
        assertFalse(worker.isAlive)
        assertFalse(accepted)
        assertEquals("EUR/USD OTC", state.capture().value)
    }
}
