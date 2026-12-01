package com.stg.marketsync

/** A status is not a probability or proof of broker compatibility. */
enum class FieldStatus { VERIFIED, OCR_ESTIMATE, UNKNOWN, UNAVAILABLE, STALE }
data class VisibleField<T>(
    val value: T? = null,
    val status: FieldStatus = FieldStatus.UNAVAILABLE,
    val observedAtMs: Long? = null,
    val source: String? = null,
    val confidence: Float? = null
)
data class VisibleMarketFields(
    val pair: VisibleField<String> = VisibleField(status = FieldStatus.UNKNOWN),
    val marketType: VisibleField<String> = VisibleField(status = FieldStatus.UNKNOWN),
    val price: VisibleField<Double> = VisibleField(),
    val timeframe: VisibleField<String> = VisibleField(),
    val countdown: VisibleField<String> = VisibleField(),
    val expiry: VisibleField<String> = VisibleField(),
    val payout: VisibleField<Double> = VisibleField(),
    val candles: VisibleField<String> = VisibleField()
)
