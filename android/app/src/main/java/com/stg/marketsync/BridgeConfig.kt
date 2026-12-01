package com.stg.marketsync

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.spec.GCMParameterSpec

/** AndroidKeyStore protects the token; preferences contain only ciphertext. */
object BridgeConfig {
    private const val ALIAS = "market_sync_bridge_v1"
    private fun prefs(context: Context) = context.getSharedPreferences("market_sync", Context.MODE_PRIVATE)
    fun enabled(context: Context) = prefs(context).getBoolean("enabled", false)
    fun setEnabled(context: Context, enabled: Boolean) = prefs(context).edit().putBoolean("enabled", enabled).apply()
    fun packageName(context: Context) = prefs(context).getString("package", "") ?: ""
    fun viewId(context: Context) = prefs(context).getString("view_id", "") ?: ""
    fun url(context: Context) = prefs(context).getString("url", "") ?: ""

    private fun key(): java.security.Key {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        store.getKey(ALIAS, null)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        return generator.generateKey()
    }
    @Synchronized fun save(context: Context, pkg: String, id: String, url: String, token: String) {
        require(pkg.matches(Regex("[a-zA-Z][a-zA-Z0-9_]*(\\.[a-zA-Z][a-zA-Z0-9_]*)+")))
        require(id.startsWith("$pkg:id/") && id.substringAfter(":id/").matches(Regex("[a-zA-Z0-9_]+")))
        val uri = java.net.URI(url)
        require(uri.scheme == "https" && uri.host != null && uri.userInfo == null && uri.query == null && uri.fragment == null && (uri.path.isNullOrEmpty() || uri.path == "/"))
        require(token.length >= 32)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val encrypted = cipher.iv + cipher.doFinal(token.toByteArray(Charsets.UTF_8))
        prefs(context).edit().putString("package", pkg).putString("view_id", id)
            .putString("url", url.trimEnd('/')).putString("token", Base64.encodeToString(encrypted, Base64.NO_WRAP)).apply()
    }
    @Synchronized fun forget(context: Context) {
        prefs(context).edit().clear().apply()
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        if (store.containsAlias(ALIAS)) store.deleteEntry(ALIAS)
    }
    @Synchronized fun connection(context: Context): Pair<String, String>? {
        val endpoint = url(context)
        val secret = token(context) ?: return null
        if (endpoint.isEmpty()) return null
        return endpoint to secret
    }
    @Synchronized fun token(context: Context): String? = try {
        val encrypted = Base64.decode(prefs(context).getString("token", ""), Base64.NO_WRAP)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, encrypted.copyOfRange(0, 12)))
        String(cipher.doFinal(encrypted.copyOfRange(12, encrypted.size)), Charsets.UTF_8)
    } catch (_: Exception) { null }
}
