package com.stg.marketsync

/** Native UI never accepts directional or malformed responses as a signal state. */
object BridgeResponsePolicy {
    fun isWait(state: String?, signal: String?): Boolean = state == "WAIT" && signal == "WAIT"
    fun safeSource(source: String): String = source.take(80).filter { it.isLetterOrDigit() || it in " ._-/" }
    /** Never render arbitrary backend text or imply a verified source. */
    fun waitReason(reason: String?): String = when (reason) {
        "OTC SIGNALS DISABLED — MARKET UNVERIFIED" -> "OTC market unverified; signals disabled"
        "NO VERIFIED BROKER PRICE OR LIVE FEED" -> "No verified broker price or live feed"
        "MARKET UNKNOWN OR STALE" -> "Market unknown or stale"
        else -> "Evidence unavailable or unverified"
    }
}
