package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

class NumericOcrPolicyTest {
    @Test fun onlySingleUnambiguousUnsignedDotDecimal() {
        assertEquals("1.2345", NumericOcrPolicy.select(listOf(" 1.2345 "), 0.95f))
        assertEquals("123", NumericOcrPolicy.select(listOf("123"), 0.9f))
        assertNull(NumericOcrPolicy.select(listOf("123"), 0.89f))
        assertNull(NumericOcrPolicy.select(listOf("123"), Float.NaN))
        assertNull(NumericOcrPolicy.select(listOf("123"), 1.1f))
        for (items in listOf(emptyList(), listOf("1", "2"), listOf("1,234"), listOf("1,5"), listOf("-2"), listOf("0"), listOf("1.2.3"), listOf("1e4"), listOf("NaN"), listOf("123456789")))
            assertNull(NumericOcrPolicy.select(items, 0.95f))
    }
}
