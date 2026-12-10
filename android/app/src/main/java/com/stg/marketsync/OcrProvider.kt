package com.stg.marketsync

/** OCR provider contract; recognizers must run locally and must not retain or upload the crop. */
interface OcrProvider {
    data class Result(val status: String, val frameId: Long, val observedAtMs: Long,
                      val text: String? = null, val confidence: Float? = null, val reason: String,
                      val bounds: List<Int>? = null)
    fun recognize(pixels: IntArray, width: Int, height: Int, frameId: Long, observedAtMs: Long): Result
    /** Optional typed field recognizer; implementations must not return arbitrary screen text. */
    fun recognizeField(pixels: IntArray, width: Int, height: Int, frameId: Long, observedAtMs: Long, field: String): Result =
        Result("OCR_UNKNOWN", frameId, observedAtMs, reason = "Typed OCR unavailable")
}

/** Default when no local recognizer is installed. Does not inspect or retain pixels. */
object UnavailableOcrProvider : OcrProvider {
    override fun recognize(pixels: IntArray, width: Int, height: Int, frameId: Long, observedAtMs: Long) =
        OcrProvider.Result("OCR_UNKNOWN", frameId, observedAtMs, reason = "No on-device OCR recognizer configured")
}
