package com.stg.marketsync

import android.os.Handler
import android.os.Looper

/** Process-local display state. Signals remain WAIT until end-to-end validation exists. */
object MarketState {
    data class Snapshot(val pair: String = "", val type: String = "UNKNOWN", val detection: String = "MARKET UNKNOWN",
        val timestamp: Long = 0, val backend: String = "NOT CONNECTED",
        val dataSource: String = "", val dataStatus: String = "UNAVAILABLE",
        val bridgeInstance: String = "", val bridgeRevision: Long = -1)
    private val state = VersionedState(Snapshot())
    val current: Snapshot get() = state.capture().value
    private val listeners = mutableSetOf<(Snapshot) -> Unit>()
    private val main = Handler(Looper.getMainLooper())
    private fun notifyListeners() {
        main.post { val latest = current; listeners.toList().forEach { it(latest) } }
    }
    fun capture(): VersionedState.Capture<Snapshot> = state.capture()
    /** Only for short in-memory UI commits; never invoke listeners or do I/O under this lock. */
    fun ifCurrent(expected: VersionedState.Capture<Snapshot>, commit: (Snapshot) -> Unit): Boolean =
        state.ifCurrent(expected, commit)
    fun update(value: Snapshot) { state.set(value); notifyListeners() }
    fun updateIfCurrent(expected: VersionedState.Capture<Snapshot>, value: Snapshot): Boolean {
        if (!state.setIfCurrent(expected, value)) return false
        notifyListeners()
        return true
    }
    fun subscribe(listener: (Snapshot) -> Unit) { listeners.add(listener); listener(current) }
    fun unsubscribe(listener: (Snapshot) -> Unit) { listeners.remove(listener) }
}
