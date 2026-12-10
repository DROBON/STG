package com.stg.marketsync

import java.util.UUID

/**
 * Short-lived consistency of separately consented header/timeframe OCR claims.
 * Matching samples never authenticate an app, broker, account, price, candle,
 * chart time, scale or closure. No raw OCR text or pixels are retained.
 * Confined to the capture worker; reset on interruptions and layout uncertainty.
 */
class ChartObservationIdentity(private val maxAgeMs: Long = 10000L) {
    data class Result(val status: String, val sessionId: String? = null, val periodSeconds: Int? = null)
    private data class Sample(val pair: String, val market: String, val period: Int, val at: Long)
    private var previous: Sample? = null
    private var sessionId = UUID.randomUUID().toString()
    private var lastFrameId = 0L
    private var lastAt = 0L

    init { require(maxAgeMs in 1..30000) }
    fun reset() { previous = null; sessionId = UUID.randomUUID().toString() }

    /** A sampled unknown/conflict clears the prior claim. Frame ID watermark survives reset. */
    fun observe(frameId: Long, acquiredAt: Long, now: Long, ocrPair: String?, ocrMarket: String?, period: Int?,
                headerPair: String, headerMarket: String): Result {
        if (frameId <= lastFrameId) { reset(); return Result("INVALID") }
        lastFrameId = frameId
        if (acquiredAt <= 0 || now < acquiredAt || now - acquiredAt > maxAgeMs || acquiredAt <= lastAt) {
            reset(); return Result("INVALID")
        }
        lastAt = acquiredAt
        if (ocrPair == null || ocrMarket != "NORMAL" || headerMarket != "NORMAL" || ocrPair != headerPair ||
            !ocrPair.matches(Regex("[A-Z]{3}/[A-Z]{3,4}")) || period !in setOf(60,180,300,900,1800,3600,14400)) {
            reset(); return Result("UNKNOWN")
        }
        val candidate = Sample(ocrPair, ocrMarket, period!!, acquiredAt)
        val before = previous
        if (before == null || acquiredAt - before.at > maxAgeMs) {
            reset(); previous = candidate
            return Result("BASELINE")
        }
        if (before.pair != candidate.pair || before.market != candidate.market || before.period != candidate.period) {
            reset(); previous = candidate
            return Result("CHANGED")
        }
        previous = candidate
        return Result("CLAIM_UNVERIFIED", sessionId, candidate.period)
    }
}
