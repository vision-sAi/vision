package com.vision.remote.core

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceTest {
    private var ear = Ear()
    private var now = 100.0

    /** `seconds` of sound at a level on the meter's 0…1, in 20 ms pieces; all that came of it. */
    private fun play(level: Double, seconds: Double): List<Ear.Heard> {
        val loud = if (level == 0.0) 0.0 else Math.pow(10.0, (level * 50 - 50) / 20) * 32768
        return List(Math.round(seconds / 0.02).toInt()) {
            now += 0.02
            ear.hear(ShortArray(320) { i -> (if (i % 2 == 0) loud else -loud).toInt().toShort() }, 320, now)
        }
    }

    private fun List<Ear.Heard>.seconds() = single { it.utterance != null }.utterance!!.size / 32_000.0

    @Test fun `an utterance is cut on silence, with the moment before it`() {
        play(0.0, 1.0)
        val said = play(0.5, 1.0)
        assertEquals(1, said.count { it.began })
        assertFalse(said.any { it.held || it.ended })
        assertNull(play(0.0, 0.5).firstOrNull { it.ended })  // a breath is not the end
        play(0.5, 0.5)
        val end = play(0.0, 1.0)
        assertEquals(0.25 + 1.0 + 0.5 + 0.5 + 0.75, end.seconds(), 0.03)
        assertFalse(play(0.0, 1.0).any { it.began || it.ended })
    }

    @Test fun `a cough is dropped, and so is a click`() {
        assertFalse(play(0.5, 0.06).any { it.began })
        play(0.0, 0.2)
        assertTrue(play(0.5, 0.16).any { it.began })
        val end = play(0.0, 1.0).single { it.ended }
        assertNull(end.utterance)
        assertFalse(end.dismissed)
    }

    @Test fun `half a minute is the longest`() {
        assertEquals(30.0, play(0.5, 31.0).filter { it.ended }.seconds(), 0.03)
    }

    @Test fun `talking over Vision holds its voice, and stops it once you keep going`() {
        ear.speaking(true, now)
        play(0.0, 1.0)
        assertFalse(play(0.3, 1.0).any { it.began })  // what the canceller leaves behind
        assertTrue(play(0.5, 0.4).any { it.began && it.held })
        assertTrue(ear.hold(now))
        val more = play(0.5, 0.6)
        assertEquals(1, more.count { it.confirmed })
        ear.speaking(false, now)
        assertTrue(play(0.0, 1.0).seconds() > 1)
    }

    @Test fun `an echo goes quiet with the voice it came from`() {
        ear.speaking(true, now)
        play(0.0, 1.0)
        assertTrue(play(0.5, 0.3).any { it.held })
        ear.hold(now)
        val end = play(0.0, 1.0).single { it.ended }
        assertTrue(end.dismissed)
        assertNull(end.utterance)
        assertFalse(ear.hold(now))
        ear.release()
        assertTrue(play(0.5, 0.3).any { it.held })  // still talking, so still careful
    }

    @Test fun `the bar is highest as Vision's voice starts, and the room rings on after it`() {
        ear.speaking(true, now)
        assertFalse(play(0.42, 0.7).any { it.began })
        play(0.0, 0.3)
        assertTrue(play(0.42, 0.3).any { it.began })
        ear = Ear()
        ear.speaking(true, now)
        play(0.0, 1.0)
        ear.speaking(false, now)
        assertFalse(play(0.3, 0.3).any { it.began })
        play(0.0, 0.1)
        assertTrue(play(0.3, 0.3).any { it.began })
    }

    @Test fun `without an echo canceller nothing is heard over Vision`() {
        ear = Ear(halfDuplex = true)
        ear.speaking(true, now)
        assertTrue(play(0.9, 1.0).all { !it.began && it.level == 0.0 })
        ear.speaking(false, now)
        play(0.0, 0.4)
        assertTrue(play(0.5, 0.3).any { it.began && !it.held })
    }

    @Test fun `muting finishes what was being said`() {
        play(0.5, 1.0)
        assertNotNull(ear.soFar())
        assertEquals(1.0, ear.mute(true)!!.size / 32_000.0, 0.03)
        assertFalse(play(0.5, 1.0).any { it.began })
        assertNull(ear.mute(false))
        play(0.5, 0.14)
        assertNull(ear.mute(true))  // too little to be words
    }

    @Test fun `a pause drops what is heard meanwhile`() {
        ear.pause(true)
        assertFalse(play(0.5, 1.0).any { it.began })
        ear.pause(false)
        assertTrue(play(0.5, 0.2).any { it.began })
    }

    @Test fun `a WAV comes back as it went`() {
        val sound = ByteArray(640) { it.toByte() }
        val back = Wav.from(Wav(16_000, 1, sound).file())!!
        assertEquals(16_000, back.rate)
        assertEquals(1, back.channels)
        assertEquals(320, back.frames)
        assertArrayEquals(sound, back.sound)
    }

    @Test fun `a WAV with more in it is read, and a broken one is not`() {
        val file = Wav(24_000, 1, ByteArray(100)).file()
        val noted = file.copyOfRange(0, 36) + "LIST".toByteArray() + byteArrayOf(3, 0, 0, 0, 1, 2, 3, 0) + file.copyOfRange(36, file.size)
        assertEquals(50, Wav.from(noted)!!.frames)
        assertEquals(40, Wav.from(file.copyOf(file.size - 20))!!.frames)  // cut short: what there is
        assertNull(Wav.from(file.copyOf(40)))
        assertNull(Wav.from(ByteArray(3)))
        assertNull(Wav.from("not a sound at all, only words".toByteArray()))
        assertNull(Wav.from(file.also { it[34] = 24 }))
    }

    @Test fun `a voice setup says where it is`() {
        fun setup(json: String) = VoiceSetup.from(parseObject(json)!!)!!
        assertEquals(1, setup("""{"state":"installing","step":"models","fetched":1260000000}""").at)
        assertEquals("1.2 GB of speech models so far", setup("""{"state":"installing","step":"models","fetched":1260000000}""").doing)
        assertEquals("Starting…", setup("""{"state":"installing","step":"packages","detail":""}""").doing)
        assertEquals(4, setup("""{"state":"restarting"}""").at)
        assertTrue(setup("""{"state":"restarting"}""").underway)
        assertEquals(listOf("No GPU"), setup("""{"state":"offered","warnings":["No GPU"]}""").warnings)
        assertNull(VoiceSetup.from(parseObject("""{"type":"voice_setup","state":""}""")!!))
    }

    @Test fun `the speech status is read out of the health`() {
        val status = SpeechStatus.from(parseObject("""{"version":"1","status":{"rows":[{"label":"Voice","value":"ryan","state":"loading"}],"problems":["x"]}}""")!!)
        assertTrue(status.loading)
        assertEquals(listOf("x"), status.problems)
        assertEquals(SpeechStatus(emptyList(), emptyList()), SpeechStatus.from(parseObject("{}")!!))
    }
}
