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
            clear(false) // Never retain a prior signal while a selection may be changing.
        }
        inspect()
    }
    private fun inspect() {
        if (!BridgeConfig.enabled(this)) return
        val power = getSystemService(Context.POWER_SERVICE) as PowerManager
        val keyguard = getSystemService(Context.KEYGUARD_SERVICE) as KeyguardManager
        if (!power.isInteractive || keyguard.isKeyguardLocked) { clear(false); return }
        val pkg = BridgeConfig.packageName(this)
        val id = BridgeConfig.viewId(this)
        if (pkg.isEmpty() || id.isEmpty()) { clear(false); return }
        val root = rootInActiveWindow
        if (root == null || root.packageName?.toString() != pkg) { clear(false); return }
        val nodes = root.findAccessibilityNodeInfosByViewId(id)
        val visible = nodes.filter { it.isVisibleToUser && !it.isPassword && it.packageName?.toString() == pkg }
        if (visible.size != 1) { clear(true); return }
        val bounds = Rect()
        visible[0].getBoundsInScreen(bounds)
        if (bounds.isEmpty) { clear(true); return }
        // Only read this selected element. No subtree text, screenshots, logs, or price.
        val header = visible[0].text?.toString()?.takeIf { it.isNotBlank() }
            ?: visible[0].contentDescription?.toString() ?: ""
        val candidate = MarketHeaderParser.parse(header)
        val signature = "${candidate?.pair}|${candidate?.type}|true"
        val snapshot = MarketState.Snapshot(candidate?.pair ?: "", candidate?.type ?: "UNKNOWN",
            if (candidate == null) "MARKET UNKNOWN" else "ACCESSIBILITY (UNVERIFIED)", System.currentTimeMillis(), "WAITING FOR BACKEND")
        if (signature != lastSignature || SystemClock.elapsedRealtime() - lastSent >= 10000) {
            lastSignature = signature; lastSent = SystemClock.elapsedRealtime()
            MarketState.update(snapshot)
            BackendBridge.submit(this, candidate, true)
        }
    }
    private fun clear(foreground: Boolean) {
        val signature = "unknown|$foreground"
        if (signature != lastSignature || SystemClock.elapsedRealtime() - lastSent >= 10000) {
            lastSignature = signature; lastSent = SystemClock.elapsedRealtime()
            MarketState.update(MarketState.Snapshot(detection = "MARKET UNKNOWN", timestamp = System.currentTimeMillis()))
            BackendBridge.submit(this, null, foreground)
        }
    }
    override fun onInterrupt() { BridgeConfig.setEnabled(this, false); clear(false); handler.removeCallbacks(poll) }
    override fun onDestroy() { BridgeConfig.setEnabled(this, false); clear(false); handler.removeCallbacks(poll); super.onDestroy() }
}
