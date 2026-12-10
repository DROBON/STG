package com.stg.marketsync

/** Sampled pixel hashes are only a change hint, never proof of a live or stalled feed. */
class FrameHealth(private val unchangedThresholdMs: Long = 5000L) {
    data class Observation(val state: String, val unchangedForMs: Long)
    private var previous: Int? = null
    private var since = 0L
    private var last = 0L
    init { require(unchangedThresholdMs > 0) }
    fun reset() { previous = null; since = 0L; last = 0L }
    fun observe(hash: Int, nowMs: Long): Observation {
        require(nowMs >= 0)
        if (previous == null || nowMs < last) {
            previous = hash; since = nowMs; last = nowMs
            return Observation("FIRST", 0)
        }
        last = nowMs
        if (previous != hash) {
            previous = hash; since = nowMs
            return Observation("CHANGED", 0)
        }
        val elapsed = nowMs - since
        return Observation(if (elapsed >= unchangedThresholdMs) "UNCHANGED_UNVERIFIED" else "UNCHANGED", elapsed)
    }
}
