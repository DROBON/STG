package com.stg.marketsync

import android.content.Context
import android.graphics.Bitmap
import com.google.mlkit.common.MlKit
import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import java.util.concurrent.TimeUnit

/** Bundled ML Kit Latin text recognizer. Isolated to an explicitly selected crop.
 * Never logs, sends, persists or marks returned OCR as verified. Calls must run off main thread.
 */
class LocalTextOcr(context: Context) : OcrProvider, AutoCloseable {
    companion object {
        private var initialized = false
        @Synchronized private fun initialize(context: Context) {
            if (!initialized) { MlKit.initialize(context.applicationContext); initialized = true }
        }
    }
    private val recognizer = run {
        initialize(context) // Only constructed when the user opted into OCR for this session.
        TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
    }
    override fun recognize(pixels: IntArray, width: Int, height: Int, frameId: Long, observedAtMs: Long): OcrProvider.Result =
        recognizeTyped(pixels, width, height, frameId, observedAtMs, "price")

    override fun recognizeField(pixels: IntArray, width: Int, height: Int, frameId: Long, observedAtMs: Long, field: String): OcrProvider.Result =
        recognizeTyped(pixels, width, height, frameId, observedAtMs, field)

    private fun recognizeTyped(pixels: IntArray, width: Int, height: Int, frameId: Long, observedAtMs: Long, field: String): OcrProvider.Result {
        if (field !in setOf("price", "header", "timeframe"))
            return OcrProvider.Result("OCR_UNKNOWN", frameId, observedAtMs, reason = "Unsupported OCR field")
        if (width !in 1..1024 || height !in 1..1024 || width.toLong() * height > 500000 || pixels.size != width * height)
            return OcrProvider.Result("OCR_FAILED", frameId, observedAtMs, reason = "Invalid OCR region")
        val bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        var callbackOwnsBitmap = false
        try {
            // Capture buffer stores RGB without alpha; make pixels opaque for ML Kit.
            for (i in pixels.indices) pixels[i] = pixels[i] or -0x1000000
            bitmap.setPixels(pixels, 0, width, 0, 0, width, height)
            val task = recognizer.process(InputImage.fromBitmap(bitmap, 0))
            // Recycle only after processing has finished, including a timeout path.
            task.addOnCompleteListener(java.util.concurrent.Executor { it.run() }) { bitmap.recycle() }
            callbackOwnsBitmap = true
            val result = Tasks.await(task, 4, TimeUnit.SECONDS)
            val lines = result.textBlocks.flatMap { it.lines }
            if (lines.size != 1) return OcrProvider.Result("OCR_UNKNOWN", frameId, observedAtMs, reason = "No single text line")
            val line = lines.single()
            val confidence = line.confidence
            val value = OcrFieldParser.selectRecognized(field, line.text, confidence, observedAtMs, System.currentTimeMillis())
                ?: return OcrProvider.Result("OCR_UNKNOWN", frameId, observedAtMs, confidence = confidence.takeIf { it.isFinite() && it in 0f..1f }, reason = "Low confidence, stale or ambiguous field")
            val box = line.boundingBox
                ?: return OcrProvider.Result("OCR_UNKNOWN", frameId, observedAtMs, reason = "No bounding box")
            if (box.left <= 0 || box.top <= 0 || box.right >= width || box.bottom >= height || box.isEmpty)
                return OcrProvider.Result("OCR_UNKNOWN", frameId, observedAtMs, reason = "Text may be clipped")
            // Model score is not calibrated for this chart and is not price correctness.
            return OcrProvider.Result("OCR_ESTIMATE", frameId, observedAtMs, value, confidence,
                "Unverified on-device OCR; confidence is not price accuracy", listOf(box.left, box.top, box.right, box.bottom))
        } catch (_: Exception) {
            // If processing did not start, recycle; otherwise task completion owns recycling.
            if (!callbackOwnsBitmap && !bitmap.isRecycled) bitmap.recycle()
            return OcrProvider.Result("OCR_FAILED", frameId, observedAtMs, reason = "Local OCR unavailable or timed out")
        }
    }
    /** Separately selected axis crop. All lines must be valid; no OCR text is logged or sent. */
    fun recognizeAxis(pixels: IntArray, width: Int, height: Int, frameId: Long, observedAtMs: Long): AxisScaleEvidence.Reading? {
        if (width !in 1..1024 || height !in 1..1024 || width.toLong() * height > 500000 || pixels.size != width * height) return null
        val bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        var callbackOwnsBitmap = false
        try {
            for (i in pixels.indices) pixels[i] = pixels[i] or -0x1000000
            bitmap.setPixels(pixels, 0, width, 0, 0, width, height)
            val task = recognizer.process(InputImage.fromBitmap(bitmap, 0))
            task.addOnCompleteListener(java.util.concurrent.Executor { it.run() }) { bitmap.recycle() }
            callbackOwnsBitmap = true
            val lines = Tasks.await(task, 4, TimeUnit.SECONDS).textBlocks.flatMap { it.lines }
            if (lines.size !in 3..12) return null
            val labels = lines.map { line ->
                val box = line.boundingBox ?: return null
                AxisScaleEvidence.Label(line.text, line.confidence, listOf(box.left, box.top, box.right, box.bottom))
            }
            return AxisScaleEvidence.Reading(frameId, observedAtMs, labels)
        } catch (_: Exception) {
            return null
        } finally {
            if (!callbackOwnsBitmap && !bitmap.isRecycled) bitmap.recycle()
        }
    }
    override fun close() = recognizer.close()
}
