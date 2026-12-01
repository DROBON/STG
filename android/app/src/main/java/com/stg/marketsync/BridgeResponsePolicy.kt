package com.stg.marketsync

/** Native UI never accepts directional or malformed responses as a signal state. */
object BridgeResponsePolicy {
    fun isWait(state: String?, signal: String?): Boolean = state == "WAIT" && signal == "WAIT"
    fun safeSource(source: String): String = source.take(80).filter { it.isLetterOrDigit() || it in " ._-/" }
}
