package com.stg.marketsync

import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction

/** Bounded response parsing: no network response may allocate an unbounded string. */
object BoundedResponse {
    const val MAX_BYTES = 65536
    fun readUtf8(input: InputStream): String {
        val out = ByteArrayOutputStream()
        val buffer = ByteArray(4096)
        while (true) {
            val count = input.read(buffer)
            if (count < 0) break
            if (count == 0) {
                val one = input.read()
                if (one < 0) break
                require(out.size() < MAX_BYTES) { "Response too large" }
                out.write(one)
            } else {
                require(count <= MAX_BYTES - out.size()) { "Response too large" }
                out.write(buffer, 0, count)
            }
        }
        val decoder = Charsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
            .onUnmappableCharacter(CodingErrorAction.REPORT)
        return decoder.decode(ByteBuffer.wrap(out.toByteArray())).toString()
    }
}
