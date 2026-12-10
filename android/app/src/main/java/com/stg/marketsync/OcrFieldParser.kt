package com.stg.marketsync

/**
 * Offline parser for future opt-in OCR results. This does NOT capture screens or run OCR.
 * Inputs must come from separate, user-approved regions; no input is logged, saved or sent.
 * Confidence must be supplied by the recognizer; it is never fabricated or called verified.
 */
object OcrFieldParser {
    data class TextEstimate(val text: String, val confidence: Float?)
    private const val THRESHOLD = 0.90f
    private const val MAX_AGE_MS = 5000L
    private val timeframe = Regex("^(?:(?:1|3|5|15|30|60|240)[mM]|4[hH])$")
    private val countdown = Regex("^(?:[0-5]?[0-9]):[0-5][0-9]$")
    private val number = Regex("^[0-9]{1,8}(?:\\.[0-9]{1,8})?$")
    private val percent = Regex("^([0-9]{1,3}(?:\\.[0-9]{1,2})?)%$")

    private fun select(values: List<TextEstimate>?): TextEstimate? {
        if (values == null || values.size != 1) return null
        val item = values.single()
        val confidence = item.confidence ?: return null
        if (!confidence.isFinite() || confidence < THRESHOLD || confidence > 1f || item.text.length > 48) return null
        return item
    }
    private fun <T> unknown(time: Long, state: FieldStatus = FieldStatus.UNKNOWN) =
        VisibleField<T>(status = state, observedAtMs = time, source = "OCR")
    private fun <T> estimate(value: T, item: TextEstimate, time: Long) =
        VisibleField(value, FieldStatus.OCR_ESTIMATE, time, "OCR", item.confidence)

    /** Return only a strictly parsed field, never arbitrary recognized screen text. */
    fun selectRecognized(field: String, text: String, confidence: Float, observedAtMs: Long, nowMs: Long): String? {
        if (field !in setOf("header", "timeframe", "price")) return null
        val input = if (field == "price") text.trim() else text
        val fields = parse(mapOf(field to listOf(TextEstimate(input, confidence))), observedAtMs, nowMs)
        return when (field) {
            "header" -> if (fields.pair.status == FieldStatus.OCR_ESTIMATE && fields.marketType.status == FieldStatus.OCR_ESTIMATE)
                "${fields.pair.value} ${fields.marketType.value}" else null
            "timeframe" -> fields.timeframe.value.takeIf { fields.timeframe.status == FieldStatus.OCR_ESTIMATE }
            "price" -> text.trim().takeIf { fields.price.status == FieldStatus.OCR_ESTIMATE && NumericOcrPolicy.select(listOf(it), confidence) != null }
            else -> null
        }
    }

    /** Recheck provider output against the exact crop/frame before any claim is consumed. */
    fun validateResult(result: OcrProvider.Result, field: String, frameId: Long, observedAtMs: Long,
                       nowMs: Long, width: Int, height: Int): OcrProvider.Result {
        fun unknown() = OcrProvider.Result("OCR_UNKNOWN", frameId, observedAtMs, reason = "Unusable or mismatched OCR result")
        if (field !in setOf("header", "timeframe", "price") || frameId <= 0 || observedAtMs <= 0 ||
            result.frameId != frameId || result.observedAtMs != observedAtMs || nowMs < observedAtMs ||
            nowMs - observedAtMs > MAX_AGE_MS || width !in 1..1024 || height !in 1..1024 ||
            width.toLong() * height > 500000) return unknown()
        if (result.status == "OCR_FAILED") return OcrProvider.Result("OCR_FAILED", frameId, observedAtMs, reason = "Local OCR unavailable")
        if (result.status != "OCR_ESTIMATE") return unknown()
        val confidence = result.confidence ?: return unknown()
        val text = result.text ?: return unknown()
        val value = selectRecognized(field, text, confidence, observedAtMs, nowMs) ?: return unknown()
        val box = result.bounds ?: return unknown()
        if (box.size != 4 || box[0] <= 0 || box[1] <= 0 || box[2] <= box[0] || box[3] <= box[1] ||
            box[2] >= width || box[3] >= height) return unknown()
        return OcrProvider.Result("OCR_ESTIMATE", frameId, observedAtMs, value, confidence,
            "Unverified on-device OCR; confidence is not correctness", box.toList())
    }

    /** A disagreement blocks the frame; agreement is not independent verification. */
    fun conflictsWithHeader(ocrHeader: String?, expectedPair: String, expectedMarket: String): Boolean {
        val candidate = ocrHeader?.let { MarketHeaderParser.parse(it) } ?: return false
        return candidate.pair != expectedPair || candidate.type != expectedMarket
    }

    /** `regions` keys: header, price, timeframe, countdown, expiry, payout. */
    fun parse(regions: Map<String, List<TextEstimate>>, observedAtMs: Long, nowMs: Long): VisibleMarketFields {
        if (observedAtMs <= 0 || nowMs < observedAtMs || nowMs - observedAtMs > MAX_AGE_MS) {
            return VisibleMarketFields(pair = unknown(observedAtMs, FieldStatus.STALE),
                marketType = unknown(observedAtMs, FieldStatus.STALE), price = unknown(observedAtMs, FieldStatus.STALE),
                timeframe = unknown(observedAtMs, FieldStatus.STALE), countdown = unknown(observedAtMs, FieldStatus.STALE),
                expiry = unknown(observedAtMs, FieldStatus.STALE), payout = unknown(observedAtMs, FieldStatus.STALE))
        }
        val header = select(regions["header"])
        val market = header?.let { MarketHeaderParser.parse(it.text) }
        val price = select(regions["price"])
        val priceValue = price?.text?.takeIf { number.matches(it) }?.toDoubleOrNull()?.takeIf { it.isFinite() && it > 0 }
        val tf = select(regions["timeframe"])
        val timer = select(regions["countdown"])
        val expiry = select(regions["expiry"])
        val payout = select(regions["payout"])
        val payoutValue = payout?.text?.let { percent.matchEntire(it)?.groupValues?.get(1)?.toDoubleOrNull() }?.takeIf { it in 0.0..100.0 }
        return VisibleMarketFields(
            pair = if (header != null && market != null) estimate(market.pair, header, observedAtMs) else unknown(observedAtMs),
            marketType = if (header != null && market != null) estimate(market.type, header, observedAtMs) else unknown(observedAtMs),
            price = if (price != null && priceValue != null) estimate(priceValue, price, observedAtMs) else unknown(observedAtMs),
            timeframe = if (tf != null && timeframe.matches(tf.text)) estimate(if (tf.text.equals("4h", ignoreCase = true)) "240m" else tf.text.lowercase(), tf, observedAtMs) else unknown(observedAtMs),
            countdown = if (timer != null && countdown.matches(timer.text)) estimate(timer.text, timer, observedAtMs) else unknown(observedAtMs),
            expiry = if (expiry != null && timeframe.matches(expiry.text)) estimate(if (expiry.text.equals("4h", ignoreCase = true)) "240m" else expiry.text.lowercase(), expiry, observedAtMs) else unknown(observedAtMs),
            payout = if (payout != null && payoutValue != null) estimate(payoutValue, payout, observedAtMs) else unknown(observedAtMs)
        )
    }
}
