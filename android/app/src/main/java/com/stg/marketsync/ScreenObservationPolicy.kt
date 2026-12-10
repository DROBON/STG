package com.stg.marketsync

/** Permission to inspect pixels is not permission to trade or proof of market identity. */
object ScreenObservationPolicy {
    fun mayInspect(enabled: Boolean, detection: String, marketType: String, pair: String, observedAt: Long, now: Long): Boolean =
        enabled && detection == "ACCESSIBILITY (UNVERIFIED)" && marketType == "NORMAL" && pair.isNotEmpty() &&
            observedAt > 0 && now >= observedAt && now - observedAt <= 15000L

    /** Legacy argument cannot enable OTC pixel inspection in the personal Forex workflow. */
    @Suppress("UNUSED_PARAMETER")
    fun mayInspectWithOtcOptIn(enabled: Boolean, detection: String, marketType: String, pair: String,
                               observedAt: Long, now: Long, allowOtc: Boolean): Boolean =
        mayInspect(enabled, detection, marketType, pair, observedAt, now)

    /** Monotonic age of the last published frame, not proof of market freshness. */
    fun publishedFrameStale(acquiredAt: Long, now: Long): Boolean =
        acquiredAt <= 0 || now < acquiredAt || now - acquiredAt > 5000L

    fun mayPublish(active: Boolean, paused: Boolean, capturedGeneration: Int, generation: Int,
                   capturedRevision: Long, revision: Long, stillEligible: Boolean): Boolean =
        active && !paused && capturedGeneration == generation && capturedRevision == revision && stillEligible
}
