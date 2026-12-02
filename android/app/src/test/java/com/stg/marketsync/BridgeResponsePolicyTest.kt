package com.stg.marketsync
import org.junit.Assert.*
import org.junit.Test

class BridgeResponsePolicyTest {
    @Test fun onlyWaitIsAccepted() {
        assertTrue(BridgeResponsePolicy.isWait("WAIT", "WAIT"))
        assertFalse(BridgeResponsePolicy.isWait("CALL", "CALL"))
        assertFalse(BridgeResponsePolicy.isWait("WAIT", "PUT"))
        assertFalse(BridgeResponsePolicy.isWait(null, "WAIT"))
        assertFalse(BridgeResponsePolicy.isWait("WAIT", null))
    }
    @Test fun malformedAndDirectionalStatesRemainRejected() {
        val invalid = listOf("wait", "WAIT ", " WAIT", "WAIT\n", "BLOCK", "UNKNOWN", "", "PUT", "CALL")
        invalid.forEach { value ->
            assertFalse(BridgeResponsePolicy.isWait("WAIT", value))
            assertFalse(BridgeResponsePolicy.isWait(value, "WAIT"))
        }
    }
    @Test fun sourceDoesNotRenderControlCharacters() {
        assertEquals("ExternalFeed", BridgeResponsePolicy.safeSource("External\nFeed"))
        assertEquals(80, BridgeResponsePolicy.safeSource("a".repeat(120)).length)
    }
}
