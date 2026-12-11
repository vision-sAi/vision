package com.vision.remote.voice

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.vision.remote.core.SentenceCutter
import com.vision.remote.core.Wav
import com.vision.remote.net.VisionClient
import java.io.IOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch

/** Sound outside a call: a reply read aloud, or a voice tried out. One thing at a time. */
class Aloud(context: Context, private val scope: CoroutineScope, private val client: VisionClient) {
    /** What is on: the text of the reply being read (a bubble's id changes when its history is fetched again), or a name. */
    var playing by mutableStateOf<String?>(null)
        private set
    /** …and it can be heard, not only being made. */
    var sounding by mutableStateOf(false)
        private set

    /** A reply, rather than a voice tried out. */
    var reading by mutableStateOf(false)
        private set

    private val speaking = MutableStateFlow(false)
    private val phone = PhoneVoice(context)
    private val speaker = Speaker(scope, ASIDE, phone) {
        speaking.value = it
        if (it) sounding = true
    }
    private val audio = context.getSystemService(AudioManager::class.java)
    private val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(ASIDE)
        .setOnAudioFocusChangeListener { if (it == AudioManager.AUDIOFOCUS_LOSS || it == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) stop() }.build()
    private var job: Job? = null

    fun stop() {
        job?.cancel()
        job = null
        speaker.stop()
        if (playing == null) return
        playing = null
        reading = false
        sounding = false
        audio.abandonAudioFocusRequest(focus)
    }

    fun close() {
        stop()
        phone.close()
    }

    /**
     * Read a reply out, or stop reading it. In Vision's voice while the computer has that on; otherwise, and from wherever
     * that fails, in the phone's own.
     */
    fun read(text: String) {
        toggle(text, { if (it != null) client.toast("Couldn't read that aloud") }) {
            val here = client.talk.state.value.onPhone  // the computer may not even be there
            var own = here || !client.talk.state.value.voiceOn
            for (piece in if (here) SentenceCutter.plain(text).lines().filter(String::isNotBlank) else client.speakable(text)) {
                val wav = if (own) null else try { Wav.from(client.speak(piece)) } catch (_: IOException) { null }
                if (wav == null) own = true
                speaker.say(if (wav == null) Piece.Words(piece) else Piece.Sound(wav))
            }
        }
        reading = playing == text
    }

    /** Play one sound the computer makes. `onEnd`: it has been heard, or why it can't be; not told when it is stopped. */
    fun play(name: String, onEnd: (IOException?) -> Unit, sound: suspend () -> ByteArray) = toggle(name, onEnd) {
        speaker.say(Piece.Sound(Wav.from(sound()) ?: throw IOException("This phone couldn't play it.")))
    }

    private fun toggle(name: String, onEnd: (IOException?) -> Unit, say: suspend () -> Unit) {
        val wasThis = playing == name
        stop()
        if (wasThis) return
        playing = name
        audio.requestAudioFocus(focus)
        job = scope.launch {
            val failure = try {
                say()
                speaking.first { !it }
                null
            } catch (e: IOException) {
                e
            }
            stop()
            onEnd(failure)
        }
    }

    private companion object {
        val ASIDE: AudioAttributes = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
    }
}
