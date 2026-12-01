package com.stg.marketsync

import org.junit.Assert.*
import org.junit.Test

class MarketHeaderParserTest {
    @Test fun explicitlyTypedPairs() {
        assertEquals(MarketHeaderParser.Candidate("EUR/USD", "NORMAL"), MarketHeaderParser.parse("EUR/USD NORMAL"))
        assertEquals(MarketHeaderParser.Candidate("GBP/USD", "OTC"), MarketHeaderParser.parse("GBP/USD (OTC)"))
        assertEquals(MarketHeaderParser.Candidate("USD/JPY", "NORMAL"), MarketHeaderParser.parse("USD/JPY NORMAL"))
    }
    @Test fun ambiguityOrPartialOcrMustFailClosed() {
        listOf("EUR/USD", "EUR/USD NORMAL GBP/USD NORMAL", "USD/JPY (O?C)", "EUR/USD NORMAL OTC", "balance 100 EUR/USD NORMAL", "BAD/XYZ NORMAL").forEach {
            assertNull(MarketHeaderParser.parse(it))
        }
    }
}
