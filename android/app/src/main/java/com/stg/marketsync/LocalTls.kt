package com.stg.marketsync

import java.net.URI
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.Locale
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.X509TrustManager

/** Optional certificate pin is allowed only for the exact same-phone loopback host. */
object LocalTls {
    fun normalizePin(value: String): String = value.trim().replace(":", "").lowercase(Locale.ROOT)

    fun valid(endpoint: String, pin: String): Boolean {
        val uri = try { URI(endpoint) } catch (_: Exception) { return false }
        if (uri.scheme != "https" || uri.host == null || uri.userInfo != null || uri.query != null ||
            uri.fragment != null || (!uri.path.isNullOrEmpty() && uri.path != "/")) return false
        val local = uri.host == "127.0.0.1"
        val normalized = normalizePin(pin)
        // A loopback certificate must be pinned; a remote endpoint uses normal system trust only.
        return if (local) normalized.matches(Regex("[0-9a-f]{64}")) else normalized.isEmpty()
    }

    fun socketFactory(pin: String): SSLSocketFactory {
        val normalized = normalizePin(pin)
        require(normalized.matches(Regex("[0-9a-f]{64}")))
        val expected = normalized.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
        val manager = object : X509TrustManager {
            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
            override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                throw CertificateException("Client certificates are not accepted")
            }
            override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                val cert = chain?.firstOrNull() ?: throw CertificateException("Missing server certificate")
                cert.checkValidity()
                val actual = MessageDigest.getInstance("SHA-256").digest(cert.encoded)
                if (!MessageDigest.isEqual(expected, actual)) throw CertificateException("Certificate pin mismatch")
            }
        }
        return SSLContext.getInstance("TLS").apply { init(null, arrayOf(manager), null) }.socketFactory
    }
}
