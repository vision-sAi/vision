package com.vision.remote.core

import java.io.ByteArrayOutputStream
import kotlin.math.log10
import kotlin.math.max
import kotlin.math.sqrt

/**
 * Decides when you are talking: the microphone goes in, 16 kHz mono in small pieces, and whole utterances come out, cut
 * on silence. The numbers are the iPhone app's (VoiceEngine.swift), so a call feels the same on both.
 *
 * While Vision talks, its own voice comes back into the microphone, and what the phone's echo canceller leaves of it can
 * pass for yours. So starting to talk then only holds Vision's voice ([Heard.held]). Keep going into the silence that
 * leaves and it was you ([Heard.confirmed]); go quiet with it and it was an echo ([Heard.dismissed]).
 *
 * `halfDuplex`: no echo canceller, so nothing is heard while Vision talks. Times are in seconds, from any clock.
 */
class Ear(private val halfDuplex: Boolean = false) {
    /** What one piece of sound changed. */
    class Heard(
        val level: Double,                  // 0…1, for the meter
        val began: Boolean = false,
        val held: Boolean = false,          // it began over Vision's voice: hold that, don't stop it yet
        val confirmed: Boolean = false,
        val ended: Boolean = false,
        val dismissed: Boolean = false,     // ended, and it was only an echo
        val utterance: ByteArray? = null,   // ended, and worth hearing out
    )

    private var muted = false
    private var paused = false
    private var speakingOut = false
    private var speakingSince = LONG_AGO  // when Vision's voice last started from quiet
    private var speakingEnded = LONG_AGO
    private var level = 0.0

    private val samples = ByteArrayOutputStream()
    private val before = ArrayDeque<ByteArray>()  // the moments before an utterance, so its first word isn't clipped
    private var talking = false
    private var loud = 0.0       // loud time before the utterance starts
    private var gap = 0.0        // quiet time inside that, over Vision's voice
    private var quiet = 0.0      // since the last loud piece
    private var spoken = 0.0     // loud time inside the utterance
    private var unsure = false   // began over Vision's voice, and isn't confirmed yet
    private var heldAt: Double? = null
    private var proof = 0.0      // loud time since then

    private fun reset() {
        samples.reset()
        before.clear()
        talking = false
        loud = 0.0
        gap = 0.0
        quiet = 0.0
        spoken = 0.0
        unsure = false
        heldAt = null
        proof = 0.0
    }

    /** Muting right after a sentence lands inside the wait for silence: what was said so far is finished, not lost. */
    fun mute(on: Boolean): ByteArray? {
        val said = if (on) soFar().takeIf { !unsure && spoken >= SHORTEST } else null
        muted = on
        reset()
        return said
    }

    /** Nothing is heard meanwhile: the utterance before this one is still being dealt with. */
    fun pause(on: Boolean) {
        paused = on
        reset()
    }

    /** The utterance being spoken, as it stands. */
    fun soFar(): ByteArray? = if (talking) samples.toByteArray() else null

    /** Vision's voice started or stopped coming out of the phone. */
    fun speaking(on: Boolean, now: Double) {
        speakingOut = on
        if (!on) speakingEnded = now
        // Sentences back to back keep the echo canceller trained; only a real silence resets it.
        else if (now - speakingEnded > QUIET_BEFORE_WARM_UP) speakingSince = now
    }

    /** Vision's voice was held for the utterance just begun. False when that is already over. */
    fun hold(now: Double): Boolean {
        if (!unsure) return false
        heldAt = now
        speakingOut = false
        return true
    }

    /** …and carries on. */
    fun release() {
        speakingOut = true
    }

    fun hear(piece: ShortArray, count: Int, now: Double): Heard {
        val seconds = count / RATE.toDouble()
        val instant = loudness(piece, count)
        level = max(instant, level * 0.72)  // up at once, down slowly
        if (muted || paused || (halfDuplex && speakingOut)) {
            level = 0.0
            return Heard(0.0)
        }
        // Vision's voice is in the room while it plays, and rings on for a moment after.
        val over = speakingOut || now - speakingEnded < ECHO_TAIL
        val bar = if (!over) BAR else if (speakingOut && now - speakingSince < WARM_UP) BAR_WARMING_UP else BAR_OVER_SPEECH
        val isLoud = instant > bar
        val bytes = bytes(piece, count)

        if (!talking) {
            before.addLast(bytes)
            while (before.sumOf(ByteArray::size) > KEPT_BEFORE * BYTES_PER_SECOND) before.removeFirst()
            if (isLoud) {
                loud += seconds
                gap = 0.0
            } else {
                gap += seconds
                if (!over || gap > GAP_FORGIVEN) loud = 0.0
            }
            if (loud < (if (over) STARTS_OVER_SPEECH else STARTS) - TINY) return Heard(level)
            talking = true
            before.forEach(samples::write)
            before.clear()
            spoken = loud
            quiet = 0.0
            unsure = over && !halfDuplex
            return Heard(level, began = true, held = unsure)
        }

        samples.write(bytes)
        if (isLoud) {
            spoken += seconds
            quiet = 0.0
        } else quiet += seconds
        var confirmed = false
        val since = heldAt
        if (unsure && since != null && isLoud && now - since > SETTLES) {
            proof += seconds
            if (proof >= PROOF - TINY) {
                unsure = false
                confirmed = true
            }
        }
        if (quiet < ENDS - TINY && samples.size() < LONGEST * BYTES_PER_SECOND) return Heard(level, confirmed = confirmed)
        val echo = unsure
        val said = if (!echo && spoken >= SHORTEST - TINY) samples.toByteArray() else null
        reset()
        return Heard(level, confirmed = confirmed, ended = true, dismissed = echo, utterance = said)
    }

    companion object {
        const val RATE = 16_000
        private const val BYTES_PER_SECOND = RATE * 2
        private const val LONG_AGO = -1e9
        private const val TINY = 1e-6  // sums of pieces' lengths fall a hair short

        /** Loud enough to be speech; higher over Vision's voice, and higher still while the canceller learns the room. */
        private const val BAR = 0.16
        private const val BAR_OVER_SPEECH = 0.38
        private const val BAR_WARMING_UP = 0.46
        private const val WARM_UP = 0.8
        private const val QUIET_BEFORE_WARM_UP = 2.0
        private const val ECHO_TAIL = 0.35
        private const val STARTS = 0.10
        private const val STARTS_OVER_SPEECH = 0.25
        private const val GAP_FORGIVEN = 0.08
        private const val ENDS = 0.75
        private const val SETTLES = 0.15
        private const val PROOF = 0.2
        private const val SHORTEST = 0.25  // less is a cough, or a door
        private const val LONGEST = 30
        private const val KEPT_BEFORE = 0.35

        /** 0 at −50 dB and under, 1 at full scale. */
        private fun loudness(piece: ShortArray, count: Int): Double {
            if (count == 0) return 0.0
            var sum = 0.0
            for (i in 0 until count) sum += (piece[i] / 32768.0).let { it * it }
            return ((20 * log10(max(sqrt(sum / count), 1e-7)) + 50) / 50).coerceIn(0.0, 1.0)
        }

        private fun bytes(piece: ShortArray, count: Int) = ByteArray(count * 2) { i ->
            (piece[i / 2].toInt() shr (if (i % 2 == 0) 0 else 8)).toByte()
        }
    }
}
