package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

class LocalTlsTest {
    private val pin = "ab".repeat(32)

    @Test fun localEndpointRequiresValidPin() {
        assertTrue(LocalTls.valid("https://127.0.0.1:8765", pin))
        assertTrue(LocalTls.valid("https://127.0.0.1:8765", pin.uppercase().chunked(2).joinToString(":")))
        assertFalse(LocalTls.valid("https://127.0.0.1:8765", ""))
        assertFalse(LocalTls.valid("https://127.0.0.1:8765", "g".repeat(64)))
    }
    @Test fun remoteEndpointsNeverUseCustomPin() {
        assertTrue(LocalTls.valid("https://example.com", ""))
        assertFalse(LocalTls.valid("https://example.com", pin))
        assertFalse(LocalTls.valid("http://127.0.0.1:8765", pin))
        assertFalse(LocalTls.valid("https://someone@127.0.0.1:8765", pin))
        assertFalse(LocalTls.valid("https://127.0.0.1:8765/path", pin))
    }
}
