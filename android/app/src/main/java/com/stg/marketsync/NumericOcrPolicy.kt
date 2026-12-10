package com.stg.marketsync

/** Deliberately narrow policy: only one unsigned dot-decimal line, not verified prices. */
object NumericOcrPolicy {
    fun select(lines: List<String>, confidence: Float): String? {
        if (lines.size != 1 || !confidence.isFinite() || confidence < 0.9f || confidence > 1f) return null
        val value = lines.single().trim()
        if (!Regex("^[0-9]{1,8}(?:\\.[0-9]{1,8})?$").matches(value)) return null
        return value.takeIf { value.toDoubleOrNull()?.let { it.isFinite() && it > 0 } == true }
    }
}
