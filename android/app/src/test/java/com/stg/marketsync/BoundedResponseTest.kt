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
    @Test fun acceptsBoundedExpandedCandidateDiagnosticsWithoutChangingWaitPolicy() {
        val candidates = (0 until 8).joinToString(",") { "{\"visual_index\":$it,\"identity\":\"UNKNOWN\",\"closure\":\"UNKNOWN\"}" }
        val observations = (0 until 16).joinToString(",") { "{\"frame_id\":$it}" }
        val response = "{\"state\":\"WAIT\",\"signal\":\"WAIT\",\"candidate_series\":{\"status\":\"UNANCHORED\",\"candidates\":[$candidates],\"observations\":[$observations]}}"
        assertEquals(response, BoundedResponse.readUtf8(ByteArrayInputStream(response.toByteArray(Charsets.UTF_8))))
        assertTrue(BridgeResponsePolicy.isWait("WAIT", "WAIT"))
        assertFalse(BridgeResponsePolicy.isWait("WAIT", "CALL"))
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
