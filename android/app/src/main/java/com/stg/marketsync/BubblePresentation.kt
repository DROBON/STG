package com.stg.marketsync

/** The native display deliberately has no API capable of rendering a CALL or PUT. */
object BubblePresentation {
    data class Input(val pair: String, val type: String, val detection: String, val timestamp: Long,
                     val backend: String, val dataStatus: String, val dataSource: String)
    data class Display(val compact: String, val expanded: String, val notification: String)

    fun render(input: Input, now: Long): Display {
        val fresh = input.timestamp > 0 && now >= input.timestamp && now - input.timestamp <= 15000
        val recognized = fresh && input.pair.isNotEmpty() && input.type in setOf("NORMAL", "OTC") &&
            input.detection == "ACCESSIBILITY (UNVERIFIED)"
        val pair = if (recognized) "${input.pair} · ${input.type}" else "MARKET UNKNOWN"
        val note = when {
            recognized && input.type == "OTC" -> "OTC UNVERIFIED · SIGNALS DISABLED"
            !fresh && input.timestamp > 0 -> "MARKET UNKNOWN · STALE"
            else -> input.detection
        }
        val dataStatus = if (recognized) input.dataStatus else "UNAVAILABLE"
        val source = if (recognized) input.dataSource.ifEmpty { "—" } else "—"
        val whenSeen = if (fresh) java.time.Instant.ofEpochMilli(input.timestamp).toString() else "—"
        return Display(
            compact = if (recognized && input.type == "OTC") "$pair · BLOCKED · WAIT" else "$pair · UNVERIFIED · WAIT",
            expanded = "$pair\n$note\nAccount: UNKNOWN · unverified\nWAIT · No verified price\nData: $dataStatus · $source\nQuality / expiry: UNAVAILABLE\nBackend: ${input.backend}\nTimestamp: $whenSeen\nLong-press to close",
            notification = "$note · ${input.backend}"
        )
    }
}
