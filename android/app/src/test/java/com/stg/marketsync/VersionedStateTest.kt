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

    @Test fun guardedCommitCannotUseStaleOrForeignCapture() {
        val state = VersionedState("EUR/USD")
        val old = state.capture()
        var published = "none"
        state.set("GBP/USD")
        state.set("EUR/USD")
        assertFalse(state.ifCurrent(old) { published = it })
        assertEquals("none", published)
        assertFalse(VersionedState("EUR/USD").ifCurrent(state.capture()) { published = it })
        assertTrue(state.ifCurrent(state.capture()) { published = it })
        assertEquals("EUR/USD", published)
    }

    @Test fun guardedCommitAndMarketChangeAreSerialized() {
        val state = VersionedState("old")
        val capture = state.capture()
        val entered = CountDownLatch(1); val release = CountDownLatch(1); val changed = CountDownLatch(1)
        val commit = Thread { state.ifCurrent(capture) { entered.countDown(); release.await(2, TimeUnit.SECONDS) } }
        commit.start()
        assertTrue(entered.await(2, TimeUnit.SECONDS))
        val updater = Thread { state.set("new"); changed.countDown() }
        updater.start()
        assertFalse(changed.await(100, TimeUnit.MILLISECONDS))
        release.countDown()
        commit.join(2000); updater.join(2000)
        assertFalse(commit.isAlive); assertFalse(updater.isAlive)
        assertEquals("new", state.capture().value)
        assertFalse(state.ifCurrent(capture) { fail("stale commit") })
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
