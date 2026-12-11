package com.vision.remote.voice

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import com.vision.remote.core.Wav
import kotlin.math.max
import kotlin.math.min
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/** Something to say: a sentence the computer made, or words for the phone's own voice. */
sealed interface Piece {
    class Sound(val wav: Wav) : Piece
    class Words(val text: String) : Piece
}

/**
 * Says pieces strictly in the order they come. Used from the main thread, where [onSpeaking] is told when it starts and
 * when it has run out; the sound itself is fed from another one, which alone touches the track.
 */
class Speaker(
    private val scope: CoroutineScope, private val attributes: AudioAttributes, private val phone: PhoneVoice? = null,
    private val onSpeaking: (Boolean) -> Unit,
) {
    /** Paused where it is, with what is queued kept: somebody may be cutting in. */
    @Volatile var held = false

    @Volatile private var left = 0  // pieces not said to their end; changed on the main thread alone
    private var queue = Channel<Piece>(Channel.UNLIMITED)
    private var job: Job? = null

    val speaking: Boolean get() = left > 0

    fun say(piece: Piece) {
        left += 1
        if (left == 1) onSpeaking(true)
        if (job?.isActive != true) {
            val pieces = Channel<Piece>(Channel.UNLIMITED)
            queue = pieces
            job = scope.launch(Dispatchers.Default) { run(pieces) }
        }
        queue.trySend(piece)
    }

    /** Drop what is being said and everything after it. */
    fun stop() {
        job?.cancel()
        job = null
        held = false
        if (left == 0) return
        left = 0
        onSpeaking(false)
    }

    private suspend fun run(pieces: Channel<Piece>) {
        var out: Out? = null
        try {
            for (piece in pieces) {
                when (piece) {
                    is Piece.Sound -> {
                        if (out?.suits(piece.wav) != true) {
                            out?.drain { false }
                            out?.track?.release()
                            out = open(piece.wav)
                        }
                        out?.write(piece.wav.sound)
                        if (left <= 1) out?.drain { left > 1 }
                    }
                    is Piece.Words -> {
                        out?.drain { false }
                        phone?.say(piece.text)
                    }
                }
                withContext(Dispatchers.Main) {
                    left -= 1
                    if (left == 0) onSpeaking(false)
                }
            }
        } finally {
            out?.track?.release()
        }
    }

    /** Null when the phone has no track to give: that sentence goes unsaid, and the next one tries again. */
    private fun open(wav: Wav): Out? = try {
        val shape = if (wav.channels == 1) AudioFormat.CHANNEL_OUT_MONO else AudioFormat.CHANNEL_OUT_STEREO
        val format = AudioFormat.Builder().setSampleRate(wav.rate).setChannelMask(shape).setEncoding(AudioFormat.ENCODING_PCM_16BIT).build()
        val least = AudioTrack.getMinBufferSize(wav.rate, shape, AudioFormat.ENCODING_PCM_16BIT)
        val track = AudioTrack.Builder().setAudioAttributes(attributes).setAudioFormat(format)
            .setBufferSizeInBytes(max(least, wav.rate * wav.channels * 2 / 5)).setTransferMode(AudioTrack.MODE_STREAM).build()
        Out(track, wav.rate, wav.channels)
    } catch (_: UnsupportedOperationException) {
        null
    } catch (_: IllegalArgumentException) {
        null
    }

    private inner class Out(val track: AudioTrack, private val rate: Int, private val channels: Int) {
        private val frame = channels * 2
        private val silence = ByteArray(rate / 50 * frame)
        private var written = 0L
        private var playing = false

        fun suits(wav: Wav) = wav.rate == rate && wav.channels == channels

        private fun follow() {
            if (playing == !held) return
            if (held) track.pause() else track.play()
            playing = !held
        }

        suspend fun write(sound: ByteArray) {
            var at = 0
            while (at < sound.size) {
                follow()
                val took = if (held) 0 else track.write(sound, at, min(sound.size - at, silence.size), AudioTrack.WRITE_NON_BLOCKING)
                if (took < 0) return  // the track died under it
                at += took
                written += took / frame
                if (took == 0) delay(10)
            }
        }

        /**
         * Wait until it has all been heard, or there is `more` to write. Silence goes in after it: a track doesn't start
         * until its buffer is full, which a short sentence alone may never do.
         */
        suspend fun drain(more: () -> Boolean) {
            val end = written
            var last = -1
            var still = 0
            while (!more()) {
                val heard = track.playbackHeadPosition
                if (heard >= end || still > STUCK) {
                    track.pause()
                    track.flush()  // which puts its position back to nothing
                    written = 0
                    playing = false
                    return
                }
                follow()
                if (!held) {
                    still = if (heard == last) still + 1 else 0
                    last = heard
                    written += max(0, track.write(silence, 0, silence.size, AudioTrack.WRITE_NON_BLOCKING)) / frame
                }
                delay(10)
            }
        }
    }

    private companion object {
        const val STUCK = 300  // three seconds without moving: it never will
    }
}
