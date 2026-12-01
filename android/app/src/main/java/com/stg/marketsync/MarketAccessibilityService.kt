package com.stg.marketsync

import android.accessibilityservice.AccessibilityService
import android.app.KeyguardManager
import android.content.Context
import android.graphics.Rect
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.view.accessibility.AccessibilityEvent

/** Reads only a user-configured view ID in the chosen foreground package. */
class MarketAccessibilityService : AccessibilityService() {
    private val handler = Handler(Looper.getMainLooper())
    private var lastSignature = ""
    private var lastSent = 0L
    private val poll = object : Runnable {
        override fun run() {
            inspect()
            handler.postDelayed(this, if (BridgeConfig.enabled(this@MarketAccessibilityService)) 1000 else 5000)
        }
    }
    override fun onServiceConnected() {
        super.onServiceConnected()
        // Do not silently resume monitoring after process death.
        BridgeConfig.setEnabled(this, false)
        clear(false)
        handler.post(poll)
    }
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (!BridgeConfig.enabled(this)) return
        if (event?.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED ||
            event?.eventType == AccessibilityEvent.TYPE_WINDOWS_CHANGED ||
            event?.eventType == AccessibilityEvent.TYPE_VIEW_CLICKED) {
            clear(false, "RESYNC_REQUIRED") // Drop the old observation before inspecting a changed window.
        }
        inspect()
    }
    private fun inspect() {
        if (!BridgeConfig.enabled(this)) return
        try {
            inspectActive()
        } catch (_: RuntimeException) {
            // Clear locally when an accessibility window disappears or becomes inaccessible.
            clear(false, "SCAN_INTERRUPTED")
        }
    }
    private fun inspectActive() {
        val power = getSystemService(Context.POWER_SERVICE) as PowerManager
        val keyguard = getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager
        if (!power.isInteractive || keyguard.isKeyguardLocked) { clear(false, "SCREEN_LOCKED"); return }
        val pkg = BridgeConfig.packageName(this)
        val id = BridgeConfig.viewId(this)
        if (pkg.isEmpty() || id.isEmpty()) { clear(false, "SETTINGS_REQUIRED"); return }
        val root = rootInActiveWindow
        if (root == null) { clear(false, "SCREEN_UNAVAILABLE"); return }
        if (root.packageName?.toString() != pkg) { clear(false, "TARGET_NOT_FOREGROUND"); return }
        val nodes = root.findAccessibilityNodeInfosByViewId(id)
        val visible = nodes.filter { it.isVisibleToUser && !it.isPassword && it.packageName?.toString() == pkg }
        if (visible.size != 1) { clear(true, "HEADER_UNAVAILABLE"); return }
        val bounds = Rect()
        visible[0].getBoundsInScreen(bounds)
        if (bounds.isEmpty) { clear(true, "HEADER_UNAVAILABLE"); return }
        // Only read this selected element. No subtree text, screenshots, logs, or price.
        val header = visible[0].text?.toString()?.takeIf { it.isNotBlank() }
            ?: visible[0].contentDescription?.toString() ?: ""
        val candidate = MarketHeaderParser.parse(header)
        val scanStatus = if (candidate == null) "MARKET_NOT_DETECTED" else "HEADER_OBSERVED_UNVERIFIED"
        val signature = "${candidate?.pair}|${candidate?.type}|$scanStatus"
        val snapshot = MarketState.Snapshot(candidate?.pair ?: "", candidate?.type ?: "UNKNOWN",
            if (candidate == null) "MARKET NOT DETECTED" else "ACCESSIBILITY (UNVERIFIED)", System.currentTimeMillis(), "WAITING FOR BACKEND")
        if (signature != lastSignature || SystemClock.elapsedRealtime() - lastSent >= 10000) {
            lastSignature = signature; lastSent = SystemClock.elapsedRealtime()
            MarketState.update(snapshot)
            BackendBridge.submit(this, candidate, true, scanStatus)
        }
    }
    private fun clear(foreground: Boolean, scanStatus: String = "SCAN_STOPPED") {
        val signature = "unknown|$foreground|$scanStatus"
        if (signature != lastSignature || SystemClock.elapsedRealtime() - lastSent >= 10000) {
            lastSignature = signature; lastSent = SystemClock.elapsedRealtime()
            MarketState.update(MarketState.Snapshot(detection = scanStatus.replace('_', ' '), timestamp = System.currentTimeMillis()))
            BackendBridge.submit(this, null, foreground, scanStatus)
        }
    }
    override fun onInterrupt() { BridgeConfig.setEnabled(this, false); clear(false, "SCAN_INTERRUPTED"); handler.removeCallbacks(poll) }
    override fun onDestroy() { BridgeConfig.setEnabled(this, false); clear(false, "SCAN_STOPPED"); handler.removeCallbacks(poll); super.onDestroy() }
}
