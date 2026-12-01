package com.stg.marketsync

import android.Manifest
import android.accessibilityservice.AccessibilityServiceInfo
import android.view.accessibility.AccessibilityManager
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val column = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(32, 32, 32, 32) }
        column.addView(TextView(this).apply {
            text = "EXPERIMENTAL — NOT VERIFIED ON QUOTEX\n\nAccessibility reads ONLY the specified market header view ID in the selected app while enabled. It does not capture screenshots or transmit raw text. A wrongly configured ID may expose unrelated text locally in memory. Incorrect view IDs, incomplete text and OCR can produce incorrect identity; use only a package and selected-header ID independently verified on your device. The service cannot infer NORMAL from missing OTC text. No price is sent and signals remain WAIT.\n\nUse private HTTPS and an API token; do not expose the backend publicly. For the same-phone Termux bridge, use https://127.0.0.1:8765 and enter the certificate SHA-256 shown by setup. For other HTTPS servers leave the pin blank and use a system-trusted certificate. No OCR or automatic trading."
            textSize = 15f
        })
        fun field(hintText: String, initial: String = "", secret: Boolean = false): EditText {
            val field = EditText(this).apply {
                hint = hintText; setText(initial); setSingleLine(true)
                if (secret) inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            }
            column.addView(field); return field
        }
        val pkg = field("Verified installed package name", BridgeConfig.packageName(this))
        val id = field("Exact selected header resource ID (package:id/name)", BridgeConfig.viewId(this))
        val endpoint = field("Private HTTPS backend URL", BridgeConfig.url(this))
        val pin = field("Same-phone certificate SHA-256 (loopback only)", BridgeConfig.certificatePin(this))
        val token = field("Backend API token (required on save)", secret = true)
        val feedback = TextView(this); column.addView(feedback)
        fun button(label: String, action: () -> Unit) {
            column.addView(Button(this).apply { text = label; setOnClickListener { action() } })
        }
        button("Save settings") {
            try {
                BridgeConfig.setEnabled(this, false)
                MarketState.update(MarketState.Snapshot())
                BackendBridge.submit(this, null, false)
                BridgeConfig.save(this, pkg.text.toString().trim(), id.text.toString().trim(), endpoint.text.toString().trim(), token.text.toString(), pin.text.toString())
                token.text.clear()
                feedback.text = "Saved securely. Enable the accessibility service in Android settings, then start monitoring."
            } catch (_: Exception) { feedback.text = "Invalid settings: use an exact package/resource ID, HTTPS URL and token. For 127.0.0.1, enter the 64-digit certificate SHA-256; remote HTTPS must use system trust without a pin." }
        }
        button("Open accessibility permission settings") { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) }
        button("Grant overlay permission") { startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName"))) }
        button("Allow notifications") {
            if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
            }
        }
        button("Start monitoring") {
            val accessibility = getSystemService(ACCESSIBILITY_SERVICE) as AccessibilityManager
            val serviceEnabled = accessibility.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)
                .any { it.resolveInfo.serviceInfo.packageName == packageName &&
                    it.resolveInfo.serviceInfo.name == MarketAccessibilityService::class.java.name }
            if (BridgeConfig.packageName(this).isEmpty() || BridgeConfig.viewId(this).isEmpty() || BridgeConfig.token(this) == null) {
                feedback.text = "Save valid settings first."
            } else if (!serviceEnabled) {
                feedback.text = "Enable Market Sync accessibility in Android settings before starting."
            } else {
                BridgeConfig.setEnabled(this, true)
                feedback.text = "Monitoring enabled only if accessibility permission is active. Open the configured app. WAIT is enforced."
                startForegroundService(Intent(this, FloatingBubbleService::class.java))
            }
        }
        button("Stop monitoring and overlay") {
            BridgeConfig.setEnabled(this, false)
            MarketState.update(MarketState.Snapshot())
            BackendBridge.submit(this, null, false)
            stopService(Intent(this, FloatingBubbleService::class.java))
            feedback.text = "Monitoring stopped."
        }
        button("Forget settings and encrypted token") {
            BridgeConfig.setEnabled(this, false)
            MarketState.update(MarketState.Snapshot())
            BackendBridge.submit(this, null, false)
            stopService(Intent(this, FloatingBubbleService::class.java))
            try {
                BridgeConfig.forget(this)
                pkg.text.clear(); id.text.clear(); endpoint.text.clear(); pin.text.clear(); token.text.clear()
                feedback.text = "Local settings removed. Backend detection may take up to its heartbeat timeout to expire."
            } catch (_: Exception) { feedback.text = "Unable to remove keystore key; retry or clear app data." }
        }
        setContentView(ScrollView(this).apply { addView(column) })
    }
}
