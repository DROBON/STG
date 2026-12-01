package com.stg.marketsync

import android.content.Context
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.time.Instant
import java.util.concurrent.Executors

/** HTTPS only. Serial/latest-only queue prevents reordered observations at server. */
object BackendBridge {
    private val executor = Executors.newSingleThreadExecutor()
    private var pending: Pair<Long, JSONObject>? = null
    private var running = false
    private var serial = 0L

    @Synchronized fun submit(context: Context, candidate: MarketHeaderParser.Candidate?, foreground: Boolean) {
        val now = Instant.now().toString()
        val data = JSONObject().put("asset", candidate?.pair ?: "")
            .put("market_type", candidate?.type ?: "UNKNOWN")
            .put("confidence", if (candidate == null) 0.0 else 0.75)
            .put("source", "ACCESSIBILITY")
            .put("status", if (!foreground) "QUOTEX_BACKGROUND" else if (candidate == null) "MARKET_NOT_DETECTED" else "DETECTED")
            .put("quotex_foreground", foreground).put("timestamp", now)
        serial += 1
        pending = serial to data
        if (!running) {
            running = true
            executor.execute { drain(context.applicationContext) }
        }
    }
    private fun drain(context: Context) {
        while (true) {
            val item = synchronized(this) {
                val p = pending
                pending = null
                if (p == null) running = false
                p
            } ?: return
            var conn: HttpURLConnection? = null
            try {
                // Snapshot endpoint and token together: reconfiguration must not send an old token to a new host.
                val config = BridgeConfig.connection(context) ?: error("No connection settings")
                val token = config.second
                val url = URL(config.first + "/api/detection/event?defer_analysis=true")
                require(url.protocol == "https")
                conn = url.openConnection() as HttpURLConnection
                conn.instanceFollowRedirects = false
                conn.connectTimeout = 3000
                conn.readTimeout = 6000
                conn.requestMethod = "POST"
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.setRequestProperty("X-Local-Token", token)
                conn.outputStream.use { it.write(item.second.toString().toByteArray(Charsets.UTF_8)) }
                if (conn.responseCode !in 200..299) error("Bridge error")
                val response = conn.inputStream.bufferedReader().use { it.readText() }
                val state = JSONObject(response).optJSONObject("status")
                val local = MarketState.current
                val detected = state?.optJSONObject("detection")
                val matches = detected?.optString("asset") == local.pair && detected?.optString("market_type") == local.type
                synchronized(this) {
                    if (item.first == serial && matches) {
                        val data = state?.optJSONObject("data_status")
                        val source = data?.optString("source", "")?.take(80) ?: ""
                        val dataState = when {
                            data == null || !data.optBoolean("connected") -> "OFFLINE"
                            !data.optBoolean("fresh") -> "STALE"
                            else -> "FRESH (UNVERIFIED)"
                        }
                        MarketState.update(local.copy(backend = state?.optString("state", "UNKNOWN") ?: "UNKNOWN",
                            dataSource = source, dataStatus = dataState))
                    }
                }
            } catch (_: Exception) {
                synchronized(this) {
                    if (item.first == serial) MarketState.update(MarketState.current.copy(backend = "DATA OFFLINE"))
                }
            } finally { conn?.disconnect() }
        }
    }
}
