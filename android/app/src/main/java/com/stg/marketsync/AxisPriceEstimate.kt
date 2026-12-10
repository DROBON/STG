package com.stg.marketsync

/**
 * Same-frame experimental mapping, NEVER a verified price or closed candle.
 * Caller must use a freshly revalidated OCR reading and current geometry; no
 * calibration survives this call. The chart may be non-linear or mislabeled.
 */
object AxisPriceEstimate {
    fun estimate(reading: AxisScaleEvidence.Reading?, frameId: Long, observedAtMs: Long, nowMs: Long,
                 width: Int, height: Int, crop: List<Int>?, state: String, layout: String,
                 shapes: List<ScreenCandleExtractor.Shape>): ScreenPriceEstimate.Result {
        fun blocked() = ScreenPriceEstimate.Result("BLOCK", emptyList(),
            "No current consistent unverified axis and geometry; no mapping")
        if (reading == null || crop == null || state != "CONSISTENT_UNVERIFIED" || layout != "STABLE_UNVERIFIED") return blocked()
        val candidate = AxisScaleEvidence.candidate(reading, frameId, observedAtMs, nowMs, width, height, crop) ?: return blocked()
        val top = candidate.points.first(); val bottom = candidate.points.last()
        val calibration = ScreenPriceEstimate.Calibration(top.first, bottom.first, top.second, bottom.second)
        val result = ScreenPriceEstimate.estimate(shapes, height, calibration, frameId)
        return if (result.status == "SCREEN_ESTIMATED") result.copy(reason =
            "Same-frame OCR-axis estimate, unverified linear assumption; not broker OHLC, candle time or closure") else result
    }
}
