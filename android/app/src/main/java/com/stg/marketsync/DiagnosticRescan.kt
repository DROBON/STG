package com.stg.marketsync

/**
 * Local, conservative two-observation recheck. Never grants signal authority.
 * OCR and geometry are unverified; timestamps are acquisition times, not exchange
 * time. No pixels are retained. Caller confines this object to the capture worker.
 */
class DiagnosticRescan(private val maxAgeMs: Long = 10000L) {
    data class Frame(val id: Long, val elapsedMs: Long, val observedAtMs: Long, val generation: Int, val marketRevision: Long,
                     val width: Int, val height: Int, val shapes: List<ScreenCandleExtractor.Shape>)
    data class Result(val status: String = "WAIT", val reason: String)
    private data class Baseline(val frame: Frame, val numericText: String, val bounds: List<Int>)
    private var baseline: Baseline? = null
    private var lastId = 0L
    private var lastTime = 0L
    private var lastWallTime = 0L

    init { require(maxAgeMs in 1..30000) }
    // Clear evidence but retain the session watermark: resets must not make a
    // previously consumed frame fresh again. A new capture service creates a new instance.
    fun reset() { baseline = null }

    /** OCR null means not sampled; a sampled UNKNOWN or FAILED result invalidates the baseline. */
    fun observe(frame: Frame, ocr: OcrProvider.Result?): Result {
        if (frame.id <= lastId) {
            reset()
            return Result(reason = "Invalid frame, geometry or OCR association; prior recheck discarded")
        }
        lastId = frame.id // Consume even when the rest of this frame is malformed.
        if (frame.elapsedMs <= 0 || frame.observedAtMs <= 0 || (lastTime > 0 && frame.elapsedMs <= lastTime) ||
            (lastWallTime > 0 && frame.observedAtMs <= lastWallTime) ||
            frame.width !in 1..4096 || frame.height !in 1..4096 || frame.shapes.isEmpty() ||
            frame.shapes.size > 128 || frame.shapes.any { s ->
                s.clipped || s.direction !in setOf("BULLISH_COLOR", "BEARISH_COLOR") ||
                    s.left < 0 || s.right < s.left || s.right >= frame.width || s.top < 0 ||
                    s.bottom >= frame.height || s.top > s.bodyTop || s.bodyTop > s.bodyBottom || s.bodyBottom > s.bottom
            } || frame.shapes.zipWithNext().any { (a, b) -> a.right >= b.left } ||
            (ocr != null && (ocr.frameId != frame.id || ocr.observedAtMs != frame.observedAtMs))) {
            reset()
            return Result(reason = "Invalid frame, geometry or OCR association; prior recheck discarded")
        }
        lastTime = frame.elapsedMs; lastWallTime = frame.observedAtMs
        val current = frame.copy(shapes = frame.shapes.toList())
        val previous = baseline
        if (previous != null && (current.generation != previous.frame.generation ||
                    current.marketRevision != previous.frame.marketRevision || current.width != previous.frame.width ||
                    current.height != previous.frame.height || current.shapes != previous.frame.shapes ||
                    current.elapsedMs - previous.frame.elapsedMs !in 0..maxAgeMs)) {
            baseline = null
        }
        if (ocr == null) return Result(reason = "Awaiting a fresh OCR sample; market, candle time and scale remain unknown")
        val text = ocr.text
        if (ocr.status != "OCR_ESTIMATE" || text == null || NumericOcrPolicy.select(listOf(text), ocr.confidence ?: Float.NaN) == null ||
            ocr.bounds == null || ocr.bounds.size != 4 || ocr.bounds[0] <= 0 || ocr.bounds[1] <= 0 ||
            ocr.bounds[2] <= ocr.bounds[0] || ocr.bounds[3] <= ocr.bounds[1] ||
            ocr.bounds[2] >= frame.width || ocr.bounds[3] >= frame.height) {
            baseline = null
            return Result(reason = "OCR unknown, failed or invalid; prior recheck discarded")
        }
        val prior = baseline
        baseline = Baseline(current, text, ocr.bounds.toList())
        if (prior == null) return Result(reason = "First OCR and geometry sample; another fresh sample required")
        if (prior.numericText != text || prior.bounds != ocr.bounds)
            return Result(reason = "OCR value or bounds changed; prior analysis invalidated")
        return Result(reason = "Two local samples agree; still unverified. Candle identity/time/closure, price scale and broker source UNKNOWN")
    }
}
