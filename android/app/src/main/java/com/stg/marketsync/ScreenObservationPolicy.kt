package com.stg.marketsync

/** Permission to inspect pixels is not permission to trade or proof of market identity. */
object ScreenObservationPolicy {
    fun mayInspect(enabled: Boolean, detection: String, marketType: String, pair: String, observedAt: Long, now: Long): Boolean =
        enabled && detection == "ACCESSIBILITY (UNVERIFIED)" && marketType == "NORMAL" && pair.isNotEmpty() &&
            observedAt > 0 && now >= observedAt && now - observedAt <= 15000L

    /** OTC pixel inspection is separately opt-in and remains unverified, never a signal. */
    fun mayInspectWithOtcOptIn(enabled: Boolean, detection: String, marketType: String, pair: String,
                               observedAt: Long, now: Long, allowOtc: Boolean): Boolean =
        mayInspect(enabled, detection, marketType, pair, observedAt, now) ||
            (allowOtc && enabled && detection == "ACCESSIBILITY (UNVERIFIED)" && marketType == "OTC" && pair.isNotEmpty() &&
                observedAt > 0 && now >= observedAt && now - observedAt <= 15000L)

    fun mayPublish(active: Boolean, paused: Boolean, capturedGeneration: Int, generation: Int,
                   capturedRevision: Long, revision: Long, stillEligible: Boolean): Boolean =
        active && !paused && capturedGeneration == generation && capturedRevision == revision && stillEligible
}
