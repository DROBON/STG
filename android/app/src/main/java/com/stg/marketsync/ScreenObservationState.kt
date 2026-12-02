package com.stg.marketsync

import android.os.Handler
import android.os.Looper

/** Ephemeral process-local diagnostic state; never persisted or used by the signal bridge. */
object ScreenObservationState {
    data class Snapshot(val status: String = "STOPPED", val detail: String = "Permission not active",
                        val observedAt: Long = 0, val candidates: Int = 0,
                        val frameId: Long = 0, val ocrStatus: String = "DISABLED")
    @Volatile var current = Snapshot()
        private set
    private val listeners = mutableSetOf<(Snapshot) -> Unit>()
    private val main = Handler(Looper.getMainLooper())
    fun set(next: Snapshot) {
        current = next
        main.post { val latest = current; listeners.toList().forEach { it(latest) } }
    }
    fun subscribe(listener: (Snapshot) -> Unit) { listeners.add(listener); listener(current) }
    fun unsubscribe(listener: (Snapshot) -> Unit) { listeners.remove(listener) }
}
