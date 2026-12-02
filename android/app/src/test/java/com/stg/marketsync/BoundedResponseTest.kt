package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test
import java.io.ByteArrayInputStream
import java.nio.charset.CharacterCodingException

class BoundedResponseTest {
    @Test fun acceptsCurrentStatusSizeAndUtf8() {
        assertEquals("WAIT — UNKNOWN", BoundedResponse.readUtf8(ByteArrayInputStream("WAIT — UNKNOWN".toByteArray(Charsets.UTF_8))))
        val limit = ByteArray(BoundedResponse.MAX_BYTES) { 65 }
        assertEquals(BoundedResponse.MAX_BYTES, BoundedResponse.readUtf8(ByteArrayInputStream(limit)).length)
    }
    @Test fun rejectsOversizeAndMalformedUtf8() {
        try {
            BoundedResponse.readUtf8(ByteArrayInputStream(ByteArray(BoundedResponse.MAX_BYTES + 1)))
            fail("oversized response accepted")
        } catch (_: IllegalArgumentException) { }
        try {
            BoundedResponse.readUtf8(ByteArrayInputStream(byteArrayOf(0xC3.toByte(), 0x28)))
            fail("invalid UTF-8 accepted")
        } catch (_: CharacterCodingException) { }
    }
}
