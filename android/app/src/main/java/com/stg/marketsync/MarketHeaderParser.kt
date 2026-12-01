package com.stg.marketsync

/** No whole-screen parsing: accepts only a single explicitly typed market header. */
object MarketHeaderParser {
    data class Candidate(val pair: String, val type: String)
    private val known = setOf("EUR/USD", "GBP/USD", "USD/JPY", "USD/CHF", "AUD/USD", "NZD/USD", "USD/CAD", "EUR/GBP", "EUR/JPY", "GBP/JPY", "CHF/JPY", "AUD/JPY", "NZD/JPY", "CAD/JPY", "EUR/AUD", "GBP/AUD", "EUR/CAD", "GBP/CAD", "AUD/CAD", "EUR/CHF", "GBP/CHF", "AUD/CHF", "NZD/CHF", "EUR/NZD", "GBP/NZD", "AUD/NZD", "CAD/CHF", "USD/TRY", "USD/MXN", "USD/ZAR", "USD/SGD", "USD/HKD", "USD/SEK", "USD/NOK", "USD/DKK", "USD/BRL", "USD/INR", "USD/PKR", "USD/BDT", "USD/ARS", "USD/COP", "USD/EGP", "USD/IDR", "USD/NGN", "XAU/USD", "XAG/USD", "BTC/USD", "ETH/USD", "SOL/USD", "BNB/USD", "XRP/USD", "ADA/USD", "DOGE/USD", "LTC/USD")
    private val pattern = Regex("^\\s*([A-Z]{3})\\s*/\\s*([A-Z]{3,4})\\s*(?:\\(\\s*(NORMAL|OTC)\\s*\\)|(NORMAL|OTC))\\s*$")
    fun parse(text: String): Candidate? {
        if (text.length > 48) return null
        val match = pattern.matchEntire(text.uppercase(java.util.Locale.ROOT)) ?: return null
        val pair = "${match.groupValues[1]}/${match.groupValues[2]}"
        if (pair !in known) return null
        return Candidate(pair, match.groupValues[3].ifEmpty { match.groupValues[4] })
    }
}
