package com.stg.marketsync

import android.os.Handler
import android.os.Looper

/** Process-local display state. Signals remain WAIT until end-to-end validation exists. */
object MarketState {
    data class Snapshot(val pair: String = "", val type: String = "UNKNOWN", val detection: String = "MARKET UNKNOWN",
        val timestamp: Long = 0, val backend: String = "NOT CONNECTED",
        val dataSource: String = "", val dataStatus: String = "UNAVAILABLE")
    @Volatile var current = Snapshot()
        private set
    private val listeners = mutableSetOf<(Snapshot) -> Unit>()
    private val main = Handler(Looper.getMainLooper())
    fun update(value: Snapshot) {
        current = value
        main.post { val latest = current; listeners.toList().forEach { it(latest) } }
    }
    fun subscribe(listener: (Snapshot) -> Unit) { listeners.add(listener); listener(current) }
    fun unsubscribe(listener: (Snapshot) -> Unit) { listeners.remove(listener) }
}
