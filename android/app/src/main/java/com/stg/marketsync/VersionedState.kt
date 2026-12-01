package com.stg.marketsync

/** Process-local atomic compare-and-set state. No I/O, Android dependencies or persistence. */
class VersionedState<T>(initial: T) {
    data class Capture<T> internal constructor(internal val owner: Any, val revision: Long, val value: T)
    private val identity = Any()
    private var revision = 0L
    private var value: T = initial

    @Synchronized fun capture(): Capture<T> = Capture(identity, revision, value)
    @Synchronized fun set(next: T) { value = next; revision += 1 }
    @Synchronized fun setIfCurrent(expected: Capture<T>, next: T): Boolean {
        if (expected.owner !== identity || expected.revision != revision) return false
        value = next
        revision += 1
        return true
    }
}
