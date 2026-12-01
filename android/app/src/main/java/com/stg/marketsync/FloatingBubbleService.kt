package com.stg.marketsync

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.graphics.Color
import android.graphics.PixelFormat
import android.os.IBinder
import android.provider.Settings
import android.view.Gravity
import android.view.MotionEvent
import android.view.WindowManager
import android.widget.TextView
import kotlin.math.abs

/** WAIT-only indicator: detected identity is explicitly marked unverified. */
class FloatingBubbleService : Service() {
    private var bubble: TextView? = null
    private var manager: WindowManager? = null
    private var expanded = false
    private val handler = android.os.Handler(android.os.Looper.getMainLooper())
    private val freshnessCheck = object : Runnable {
        override fun run() {
            val captured = MarketState.capture()
            val current = captured.value
            if (current.pair.isNotEmpty() && (System.currentTimeMillis() - current.timestamp > 15000 ||
                    System.currentTimeMillis() < current.timestamp - 5000)) {
                MarketState.updateIfCurrent(captured, MarketState.Snapshot(detection = "MARKET UNKNOWN · STALE", backend = "OFFLINE"))
            }
            handler.postDelayed(this, 1000)
        }
    }
    private val stateListener: (MarketState.Snapshot) -> Unit = { render(it) }
    private fun render(state: MarketState.Snapshot) {
        val display = BubblePresentation.render(BubblePresentation.Input(state.pair, state.type, state.detection,
            state.timestamp, state.backend, state.dataStatus, state.dataSource), System.currentTimeMillis())
        bubble?.text = if (expanded) display.expanded else display.compact
        val manager = getSystemService(NotificationManager::class.java)
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val notification = Notification.Builder(this, "indicator").setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(display.compact).setContentText(display.notification)
            .setContentIntent(open).setOngoing(true).build()
        try { manager.notify(1001, notification) } catch (_: SecurityException) {
            // A denied Android notification permission must not crash the overlay.
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        val notifications = getSystemService(NotificationManager::class.java)
        notifications.createNotificationChannel(NotificationChannel("indicator", "Market Sync indicator", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val notification = Notification.Builder(this, "indicator")
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Market Sync inactive")
            .setContentText("No market detection or signals are connected. Tap to stop or configure.")
            .setContentIntent(open)
            .setOngoing(true)
            .build()
        startForeground(1001, notification)
        MarketState.subscribe(stateListener)
        handler.post(freshnessCheck)
        if (!Settings.canDrawOverlays(this)) return // Notification-only fallback.
        val windowManager = getSystemService(WINDOW_SERVICE) as WindowManager
        manager = windowManager
        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
            PixelFormat.TRANSLUCENT
        ).apply { gravity = Gravity.TOP or Gravity.START; x = 20; y = 200 }
        val view = TextView(this).apply {
            text = "INACTIVE · WAIT"
            textSize = 14f
            setTextColor(Color.WHITE)
            setBackgroundColor(Color.rgb(25, 38, 56))
            setPadding(20, 14, 20, 14)
        }
        var downX = 0f; var downY = 0f; var startX = 0; var startY = 0; var downTime = 0L
        view.setOnTouchListener { _, event ->
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> { downX = event.rawX; downY = event.rawY; startX = params.x; startY = params.y; downTime = android.os.SystemClock.elapsedRealtime(); true }
                MotionEvent.ACTION_MOVE -> {
                    params.x = startX + (event.rawX - downX).toInt()
                    params.y = startY + (event.rawY - downY).toInt()
                    windowManager.updateViewLayout(view, params); true
                }
                MotionEvent.ACTION_UP -> {
                    if (abs(event.rawX - downX) < 8 && abs(event.rawY - downY) < 8) {
                        if (android.os.SystemClock.elapsedRealtime() - downTime >= 800) {
                            BridgeConfig.setEnabled(this, false)
                            MarketState.update(MarketState.Snapshot())
                            BackendBridge.submit(this, null, false)
                            stopSelf()
                        } else {
                            expanded = !expanded
                            render(MarketState.current)
                        }
                    }
                    true
                }
                else -> false
            }
        }
        try { windowManager.addView(view, params); bubble = view; render(MarketState.current) } catch (_: RuntimeException) { stopSelf() }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int) = START_NOT_STICKY
    override fun onDestroy() {
        handler.removeCallbacks(freshnessCheck)
        MarketState.unsubscribe(stateListener)
        bubble?.let { manager?.removeView(it) }
        bubble = null
        super.onDestroy()
    }
}
