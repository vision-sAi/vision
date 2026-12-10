package com.vision.remote.core

import java.nio.ByteBuffer
import java.nio.ByteOrder

/** Sound as a WAV holds it: 16-bit samples, little end first. */
class Wav(val rate: Int, val channels: Int, val sound: ByteArray) {
    val frames: Int get() = sound.size / (2 * channels)

    /** The whole file, for the computer to listen to. */
    fun file(): ByteArray = ByteBuffer.allocate(HEADER + sound.size).order(ByteOrder.LITTLE_ENDIAN).apply {
        put("RIFF".toByteArray()).putInt(HEADER - 8 + sound.size).put("WAVEfmt ".toByteArray()).putInt(16)
        putShort(1).putShort(channels.toShort()).putInt(rate).putInt(rate * channels * 2).putShort((channels * 2).toShort()).putShort(16)
        put("data".toByteArray()).putInt(sound.size).put(sound)
    }.array()

    companion object {
        private const val HEADER = 44

        /** Null for anything but whole 16-bit PCM, which is all the computer makes. */
        fun from(file: ByteArray): Wav? {
            if (file.size < 12 || file.word(0) != "RIFF" || file.word(8) != "WAVE") return null
            val data = ByteBuffer.wrap(file).order(ByteOrder.LITTLE_ENDIAN)
            var rate = 0
            var channels = 0
            var at = 12
            while (at + 8 <= file.size) {
                val size = data.getInt(at + 4)
                val start = at + 8
                when (file.word(at)) {
                    "fmt " -> {
                        if (size < 16 || start + 16 > file.size || data.getShort(start + 14).toInt() != 16) return null
                        channels = data.getShort(start + 2).toInt()
                        rate = data.getInt(start + 4)
                    }
                    "data" -> {
                        if (channels !in 1..2 || rate !in 4_000..192_000) return null
                        // One written as it was made says more than there is.
                        val end = if (size < 0 || size > file.size - start) file.size else start + size
                        return Wav(rate, channels, file.copyOfRange(start, end - (end - start) % (2 * channels)))
                    }
                }
                if (size < 0 || size > file.size - start) return null
                at = start + size + size % 2
            }
            return null
        }

        private fun ByteArray.word(at: Int) = String(this, at, 4, Charsets.ISO_8859_1)
    }
}
