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
    @Test fun onlyAllowlistedWaitReasonsAreRendered() {
        assertEquals("No verified broker price or live feed", BridgeResponsePolicy.waitReason("NO VERIFIED BROKER PRICE OR LIVE FEED"))
        assertEquals("OTC market unverified; signals disabled", BridgeResponsePolicy.waitReason("OTC SIGNALS DISABLED — MARKET UNVERIFIED"))
        assertEquals("Market unknown or stale", BridgeResponsePolicy.waitReason("MARKET UNKNOWN OR STALE"))
        assertEquals("Evidence unavailable or unverified", BridgeResponsePolicy.waitReason("CALL\nverified"))
        assertEquals("Evidence unavailable or unverified", BridgeResponsePolicy.waitReason(null))
    }
    @Test fun blockerGuidanceUsesOnlyAllowlistedIdsAndNeverSignalsReadiness() {
        assertEquals("উৎস যাচাই হয়নি · টাইমফ্রেম যাচাই হয়নি · ক্যান্ডেল যাচাই হয়নি",
            BridgeResponsePolicy.waitBlockers(listOf("CANDLE_INTEGRITY", "TIMEFRAME_VERIFIED", "SOURCE_QUALITY", "FINAL_RESCAN")))
        assertEquals("গেট যাচাই অসম্পূর্ণ", BridgeResponsePolicy.waitBlockers(null))
        assertEquals("গেট যাচাই অসম্পূর্ণ", BridgeResponsePolicy.waitBlockers(emptyList()))
        assertEquals("গেট যাচাই অসম্পূর্ণ", BridgeResponsePolicy.waitBlockers(listOf("CALL")))
        assertEquals("গেট যাচাই অসম্পূর্ণ", BridgeResponsePolicy.waitBlockers(listOf("SOURCE_QUALITY", "SOURCE_QUALITY")))
        assertEquals("নিরাপত্তা শর্ত পূরণ হয়নি", BridgeResponsePolicy.waitBlockers(listOf("STRUCTURE")))
    }
    @Test fun screenMetadataContractIsBoundedAndCannotClaimVerification() {
        val id = "a".repeat(32)
        assertTrue(BridgeResponsePolicy.screenMetadataAllowed(id, 1, 5, 1000, "PARTIAL", 4, "OCR_ESTIMATE"))
        assertFalse(BridgeResponsePolicy.screenMetadataAllowed("bad", 1, 5, 1000, "PARTIAL", 4, "OCR_ESTIMATE"))
        assertFalse(BridgeResponsePolicy.screenMetadataAllowed(id, 0, 5, 1000, "PARTIAL", 4, "OCR_ESTIMATE"))
        assertFalse(BridgeResponsePolicy.screenMetadataAllowed(id, 1, 0, 1000, "PARTIAL", 4, "OCR_ESTIMATE"))
        assertFalse(BridgeResponsePolicy.screenMetadataAllowed(id, 1, 5, 1000, "VERIFIED", 4, "OCR_ESTIMATE"))
        assertFalse(BridgeResponsePolicy.screenMetadataAllowed(id, 1, 5, 1000, "PARTIAL", 129, "OCR_ESTIMATE"))
        assertFalse(BridgeResponsePolicy.screenMetadataAllowed(id, 1, 5, 1000, "PARTIAL", 4, "VERIFIED"))
    }
    @Test fun candleTrackingSyncNeverPromotesIdentityOrClosure() {
        fun sync(status: String?, identity: String? = "UNKNOWN", timeframe: String? = "UNKNOWN", scale: String? = "UNKNOWN",
                 closure: String? = "UNKNOWN", decision: String? = "WAIT", geometry: String = "PARTIAL", estimate: Boolean = true) =
            BridgeResponsePolicy.screenCandleTracking(status, identity, timeframe, scale, closure, decision, geometry, estimate)
        assertEquals("UNANCHORED", sync("UNANCHORED"))
        assertEquals("UNKNOWN", sync("UNANCHORED", estimate = false))
        assertEquals("UNKNOWN", sync("UNANCHORED", closure = "CLOSED"))
        assertEquals("UNKNOWN", sync("UNANCHORED", identity = "VERIFIED"))
        assertEquals("UNKNOWN", sync("UNANCHORED", scale = "VERIFIED"))
        assertEquals("UNKNOWN", sync("UNANCHORED", timeframe = "60"))
        assertEquals("UNKNOWN", sync("UNANCHORED", decision = "CALL"))
        assertEquals("UNKNOWN", sync(null))
        assertEquals("UNKNOWN", sync("INVALID"))
        assertEquals("INVALID", sync("INVALID", geometry = "BLANK_FRAME", estimate = false))
        assertEquals("UNKNOWN", sync("VERIFIED"))
    }
    @Test fun singleFrameResearchIsBoundedUnconfirmedAndSameFrameOnly() {
        fun count(status: String = "SINGLE_FRAME_UNVERIFIED", source: String = "SCREEN_ESTIMATED",
                  identity: String = "UNKNOWN", closure: String = "UNKNOWN", confirmation: String = "UNCONFIRMED",
                  decision: String = "BLOCK", indicators: String = "UNKNOWN", zones: String = "UNKNOWN",
                  mtf: String = "UNKNOWN", frame: Long = 4, expected: Long = 4,
                  shapes: List<String>? = listOf("DOJI"), estimate: Boolean = true) =
            BridgeResponsePolicy.screenResearchCount(status, source, identity, closure, confirmation, decision,
                indicators, zones, mtf, frame, expected, shapes, estimate)
        assertEquals(1, count())
        assertEquals(0, count(shapes = emptyList()))
        assertNull(count(frame = 3)); assertNull(count(estimate = false)); assertNull(count(closure = "CLOSED"))
        assertNull(count(identity = "VERIFIED")); assertNull(count(confirmation = "CONFIRMED"))
        assertNull(count(decision = "CALL")); assertNull(count(source = "VERIFIED_FEED"))
        assertNull(count(indicators = "READY")); assertNull(count(zones = "READY")); assertNull(count(mtf = "AGREE"))
        assertNull(count(shapes = listOf("BULLISH_ENGULFING"))) // requires prior candle
        assertNull(count(shapes = listOf("DOJI", "DOJI"))); assertNull(count(shapes = null))
    }
    @Test fun geometryContractRequiresSameFrameAndUnverifiedResponse() {
        val claim = BridgeResponsePolicy.GeometryAssociation(4, "12345678-1234-4abc-8def-123456789abc", 2, 1000, 3)
        assertTrue(BridgeResponsePolicy.screenGeometryAllowed(claim, 4, "PARTIAL", 2, "NOT_SAMPLED"))
        assertFalse(BridgeResponsePolicy.screenGeometryAllowed(claim, 5, "PARTIAL", 2, "NOT_SAMPLED"))
        assertFalse(BridgeResponsePolicy.screenGeometryAllowed(claim, 4, "INVALID", 2, "NOT_SAMPLED"))
        assertFalse(BridgeResponsePolicy.screenGeometryAllowed(claim, 4, "PARTIAL", 1, "NOT_SAMPLED"))
        assertFalse(BridgeResponsePolicy.screenGeometryAllowed(claim, 4, "PARTIAL", 2, "OCR_UNKNOWN"))
        assertFalse(BridgeResponsePolicy.screenGeometryAllowed(claim.copy(samples = 5), 4, "PARTIAL", 2, "OCR_ESTIMATE"))
        assertFalse(BridgeResponsePolicy.screenGeometryAllowed(claim.copy(segmentId = "bad"), 4, "PARTIAL", 2, "OCR_ESTIMATE"))
        fun response(status: String = "UNANCHORED", reason: String = "CONSECUTIVE_CLIENT_CLAIMS", validation: String = "CLIENT_CLAIM",
                     identity: String = "UNKNOWN", closure: String = "UNKNOWN", decision: String = "WAIT", frame: Long = 4,
                     segment: String = claim.segmentId, generation: Int = 2, delivered: Int = 2) =
            BridgeResponsePolicy.screenGeometryResponse(claim, status, reason, validation, identity, closure, decision, frame, segment, generation, delivered)
        assertTrue(response()); assertTrue(response(reason = "DELIVERY_GAP", delivered = 1))
        assertFalse(response(frame = 3)); assertFalse(response(segment = "bad")); assertFalse(response(generation = 3))
        assertFalse(response(status = "VERIFIED")); assertFalse(response(closure = "CLOSED")); assertFalse(response(decision = "CALL"))
        assertFalse(response(reason = "DELIVERY_GAP", delivered = 2)); assertFalse(response(reason = "CONSECUTIVE_CLIENT_CLAIMS", delivered = 1))
    }
    @Test fun interveningBadFramesBreakContinuityBeforeQueueCoalescing() {
        for (ocr in listOf("DISABLED", "NOT_SAMPLED", "OCR_ESTIMATE"))
            assertFalse(BridgeResponsePolicy.screenFrameBreaksContinuity("PARTIAL", ocr))
        for (ocr in listOf("OCR_UNKNOWN", "OCR_FAILED", "MALFORMED"))
            assertTrue(BridgeResponsePolicy.screenFrameBreaksContinuity("PARTIAL", ocr))
        for (geometry in listOf("INVALID", "MISSING", "BLANK_FRAME", "UNCHANGED_UNVERIFIED", "UNKNOWN"))
            assertTrue(BridgeResponsePolicy.screenFrameBreaksContinuity(geometry, "OCR_ESTIMATE"))
    }
    @Test fun chartSessionRequiresUuidTimeframeAndEligibleGeometry() {
        val id = "12345678-1234-4abc-8def-123456789abc"
        assertTrue(BridgeResponsePolicy.screenChartSessionAllowed(null, null, "INVALID"))
        assertTrue(BridgeResponsePolicy.screenChartSessionAllowed(id, 60, "PARTIAL"))
        assertFalse(BridgeResponsePolicy.screenChartSessionAllowed(id, null, "PARTIAL"))
        assertFalse(BridgeResponsePolicy.screenChartSessionAllowed(id, 60, "INVALID"))
        assertFalse(BridgeResponsePolicy.screenChartSessionAllowed(id, 61, "PARTIAL"))
        assertFalse(BridgeResponsePolicy.screenChartSessionAllowed(id.uppercase(), 60, "PARTIAL"))
    }
    @Test fun timeframeClaimsAreBoundedAndRequirePartialFrame() {
        assertTrue(BridgeResponsePolicy.screenTimeframeAllowed(null, "INVALID"))
        assertTrue(BridgeResponsePolicy.screenTimeframeAllowed(300, "PARTIAL"))
        assertTrue(BridgeResponsePolicy.screenTimeframeAllowed(14400, "PARTIAL"))
        assertFalse(BridgeResponsePolicy.screenTimeframeAllowed(14400, "INVALID"))
        assertFalse(BridgeResponsePolicy.screenTimeframeAllowed(300, "INVALID"))
        assertFalse(BridgeResponsePolicy.screenTimeframeAllowed(301, "PARTIAL"))
        assertFalse(BridgeResponsePolicy.screenTimeframeAllowed(-1, "PARTIAL"))
    }
    @Test fun rescanResponseNeverAcceptsDirectionalOrMismatchedFrames() {
        assertTrue(BridgeResponsePolicy.screenRescanAllowed("WAIT", "CLIENT_CLAIM", 10, 11, 10, 11))
        assertFalse(BridgeResponsePolicy.screenRescanAllowed("CALL", "CLIENT_CLAIM", 10, 11, 10, 11))
        assertFalse(BridgeResponsePolicy.screenRescanAllowed("WAIT", "VERIFIED", 10, 11, 10, 11))
        assertFalse(BridgeResponsePolicy.screenRescanAllowed("WAIT", "CLIENT_CLAIM", 10, 10, 10, 10))
        assertFalse(BridgeResponsePolicy.screenRescanAllowed("WAIT", "CLIENT_CLAIM", 10, 12, 10, 11))
    }
    @Test fun screenEstimateMustBeBoundedOhlcAndOnlyInPartialGeometry() {
        val valid = mapOf("open" to "1.125", "high" to "1.200", "low" to "1.000", "close" to "1.175")
        assertTrue(BridgeResponsePolicy.screenEstimateAllowed(null, "MISSING"))
        assertTrue(BridgeResponsePolicy.screenEstimateAllowed(valid, "PARTIAL"))
        assertFalse(BridgeResponsePolicy.screenEstimateAllowed(valid, "BLANK_FRAME"))
        assertFalse(BridgeResponsePolicy.screenEstimateAllowed(valid + ("high" to "0.9"), "PARTIAL"))
        assertFalse(BridgeResponsePolicy.screenEstimateAllowed(valid + ("open" to "NaN"), "PARTIAL"))
        assertFalse(BridgeResponsePolicy.screenEstimateAllowed(valid + ("extra" to "1"), "PARTIAL"))
    }
    @Test fun forgedLiveAndFinalEvidenceNeverPromotesScreenDiagnostics() {
        for (claim in listOf("VERIFIED", "CLOSED", "ELIGIBLE", "PASS", "CONFIRMED", "SOURCE_AUTHENTICATED")) {
            assertEquals("UNKNOWN", BridgeResponsePolicy.screenCandleTracking(
                "UNANCHORED", claim, "UNKNOWN", "UNKNOWN", "UNKNOWN", "WAIT", "PARTIAL", true))
            assertEquals("UNKNOWN", BridgeResponsePolicy.screenCandleTracking(
                "UNANCHORED", "UNKNOWN", "UNKNOWN", "UNKNOWN", claim, "WAIT", "PARTIAL", true))
            assertFalse(BridgeResponsePolicy.screenRescanAllowed("WAIT", claim, 10, 11, 10, 11))
        }
        for (decision in listOf("PASS", "CALL", "PUT", "ELIGIBLE", "CONFIRMED")) {
            assertFalse(BridgeResponsePolicy.isWait("WAIT", decision))
            assertFalse(BridgeResponsePolicy.screenRescanAllowed(decision, "CLIENT_CLAIM", 10, 11, 10, 11))
        }
    }
    @Test fun sourceDoesNotRenderControlCharacters() {
        assertEquals("ExternalFeed", BridgeResponsePolicy.safeSource("External\nFeed"))
        assertEquals(80, BridgeResponsePolicy.safeSource("a".repeat(120)).length)
    }
}
