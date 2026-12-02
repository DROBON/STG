package com.stg.marketsync

import android.graphics.Bitmap
import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import java.util.concurrent.TimeUnit

/** Bundled ML Kit Latin text recognizer. Isolated to an explicitly selected crop.
 * Never logs, sends, persists or marks returned OCR as verified. Calls must run off main thread.
 */
class LocalTextOcr : OcrProvider, AutoCloseable {
    private val recognizer = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
    override fun recognize(pixels: IntArray, width: Int, height: Int, frameId: Long, observedAtMs: Long): OcrProvider.Result {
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
            val value = NumericOcrPolicy.select(lines.map { it.text })
                ?: return OcrProvider.Result("OCR_UNKNOWN", frameId, observedAtMs, reason = "No single unambiguous dot-decimal line")
            val line = lines.single()
            val box = line.boundingBox
                ?: return OcrProvider.Result("OCR_UNKNOWN", frameId, observedAtMs, reason = "No bounding box")
            // Confidence is not calibrated for this chart or broker; do not invent one.
            return OcrProvider.Result("OCR_ESTIMATE", frameId, observedAtMs, value, null,
                "Unverified on-device OCR; not a verified price", listOf(box.left, box.top, box.right, box.bottom))
        } catch (_: Exception) {
            // If processing did not start, recycle; otherwise task completion owns recycling.
            if (!callbackOwnsBitmap && !bitmap.isRecycled) bitmap.recycle()
            return OcrProvider.Result("OCR_FAILED", frameId, observedAtMs, reason = "Local OCR unavailable or timed out")
        }
    }
    override fun close() = recognizer.close()
}
