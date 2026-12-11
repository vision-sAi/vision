package com.vision.remote.voice

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.os.Handler
import android.os.Looper
import android.os.Process
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.vision.remote.core.Ear
import com.vision.remote.core.Wav
import java.io.IOException
import kotlin.concurrent.thread
import kotlin.math.max
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * The microphone, open until it is stopped, and whole utterances out of it as WAVs for the computer to write down. What
 * has been said so far goes there too, every second or so, for words to show meanwhile.
 *
 * Everything here is the main thread's but the reading itself.
 */
class Mic(private val scope: CoroutineScope, private val listen: suspend (wav: ByteArray, preview: Boolean) -> String) {
    var level by mutableDoubleStateOf(0.0)
        private set
    /** You are talking: from the start of an utterance until it is cut on silence. */
    var hearing by mutableStateOf(false)
        private set
    var words by mutableStateOf("")
        private set
    var muted by mutableStateOf(false)
        private set

    var onUtterance: (wav: ByteArray) -> Unit = {}
    /** You may be talking over Vision: hold its voice. True once it is held. */
    var onHold: () -> Boolean = { false }
    /** …and you were (true), or it was only an echo. */
    var onSettled: (you: Boolean) -> Unit = {}
    var onLost: () -> Unit = {}

    private val main = Handler(Looper.getMainLooper())
    private var session: Session? = null
    private var preview: Job? = null
    private var paused = false

    private inner class Session(val record: AudioRecord, val canceller: AcousticEchoCanceler?, halfDuplex: Boolean) {
        val ear = Ear(halfDuplex)
        @Volatile var open = true
        @Volatile var heardAnything = false

        fun read() {
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
            val piece = ShortArray(Ear.RATE / 50)
            var shown = 0.0
            while (open) {
                val count = record.read(piece, 0, piece.size)
                if (!open) break
                if (count < 0) {
                    main.post { if (session === this) onLost() }
                    break
                }
                heardAnything = true
                val now = now()
                val heard = synchronized(ear) { ear.hear(piece, count, now) }
                if (heard.began || heard.ended || heard.confirmed || now - shown > 0.05) {
                    shown = now
                    main.post { if (session === this) take(heard) }
                }
            }
            canceller?.release()
            record.release()
        }
    }

    /** `call`: with Vision's voice cancelled out of it. The caller has asked for the permission. */
    @SuppressLint("MissingPermission")
    fun start(call: Boolean) {
        if (session != null) return
        val least = AudioRecord.getMinBufferSize(Ear.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val source = if (call) MediaRecorder.AudioSource.VOICE_COMMUNICATION else MediaRecorder.AudioSource.VOICE_RECOGNITION
        val record = try {
            AudioRecord(source, Ear.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, max(least, Ear.RATE * 2 / 5))
        } catch (e: IllegalArgumentException) {
            throw IOException(GONE, e)
        } catch (e: SecurityException) {
            throw IOException(GONE, e)
        }
        if (record.state != AudioRecord.STATE_INITIALIZED) {
            record.release()
            throw IOException(GONE)
        }
        val canceller = if (call && AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(record.audioSessionId)?.apply { enabled = true } else null
        record.startRecording()
        if (record.recordingState != AudioRecord.RECORDSTATE_RECORDING) {  // another app has it
            canceller?.release()
            record.release()
            throw IOException(GONE)
        }
        val opened = Session(record, canceller, halfDuplex = call && canceller == null)
        session = opened
        opened.ear.mute(muted)
        opened.ear.pause(paused)
        thread(name = "microphone") { opened.read() }
        main.postDelayed({ if (session === opened && !opened.heardAnything) onLost() }, 1500)
    }

    fun stop() {
        session?.let {
            it.open = false
            try { it.record.stop() } catch (_: IllegalStateException) { }  // lets go of a read that is waiting; its thread does the rest
        }
        session = null
        paused = false
        hearing = false
        level = 0.0
        clearWords()
    }

    /** What was being said when it was muted still counts. */
    fun mute(on: Boolean) {
        muted = on
        val said = ear { it.mute(on) }
        if (!on) return
        level = 0.0
        hearing = false
        if (said == null) clearWords() else onUtterance(wav(said))
    }

    fun pause(on: Boolean) {
        paused = on
        ear { it.pause(on) }
        if (on) hearing = false
    }

    /** Vision's voice started or stopped coming out of the phone. */
    fun speaking(on: Boolean) { ear { it.speaking(on, now()) } }

    /** It was held, and carries on. */
    fun release() { ear { it.release() } }

    /** The words shown stay as they are while the computer makes its mind up about them. */
    fun keepWords() { preview?.cancel() }

    fun clearWords() {
        preview?.cancel()
        words = ""
    }

    private fun <T> ear(ask: (Ear) -> T): T? = session?.ear?.let { synchronized(it) { ask(it) } }

    private fun take(heard: Ear.Heard) {
        level = heard.level
        if (heard.began) {
            hearing = true
            startPreview()
            if (heard.held && onHold()) ear { it.hold(now()) }
        }
        if (heard.confirmed) onSettled(true)
        if (!heard.ended) return
        hearing = false
        if (heard.dismissed) onSettled(false)
        if (heard.utterance == null) clearWords() else onUtterance(wav(heard.utterance))
    }

    /** One at a time: a slow answer means fewer of them, never a queue. */
    private fun startPreview() {
        clearWords()
        preview = scope.launch {
            var sent = 0
            while (true) {
                delay(800)
                val said = ear { it.soFar() } ?: continue
                if (said.size <= sent) continue
                sent = said.size
                // Refused, or failed: no more of them for this utterance.
                val heard = try { listen(wav(said), true) } catch (_: IOException) { return@launch }
                if (heard.isNotEmpty()) words = heard
            }
        }
    }

    private companion object {
        const val GONE = "The microphone isn't available."

        fun now() = SystemClock.elapsedRealtimeNanos() / 1e9
        fun wav(sound: ByteArray) = Wav(Ear.RATE, 1, sound).file()
    }
}
