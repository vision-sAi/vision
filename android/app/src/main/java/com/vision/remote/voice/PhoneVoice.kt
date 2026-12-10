package com.vision.remote.voice

import android.content.Context
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import com.vision.remote.core.Wav
import java.io.File
import java.io.IOException
import java.util.concurrent.atomic.AtomicLong
import kotlin.coroutines.resume
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext

/** The phone's own voice, as it is set up in the phone's settings: for a reply read aloud while the computer's is off. */
class PhoneVoice(private val context: Context) {
    private var engine: TextToSpeech? = null
    private val ready = CompletableDeferred<Boolean>()
    private val ids = AtomicLong()

    private suspend fun engine(): TextToSpeech? = withContext(Dispatchers.Main) {
        val speech = engine ?: TextToSpeech(context) { ready.complete(it == TextToSpeech.SUCCESS) }.also { engine = it }
        speech.takeIf { ready.await() }
    }

    /** Back once it has been said, or at once when the phone has no voice. */
    suspend fun say(text: String) {
        val speech = engine() ?: return
        val id = "${ids.incrementAndGet()}"
        waitFor(speech, id) { speech.speak(text.take(TextToSpeech.getMaxSpeechInputLength()), TextToSpeech.QUEUE_FLUSH, null, id) }
    }

    /** The same as sound, to be played like the computer's; null when the phone can't make it. */
    suspend fun make(text: String): Wav? {
        val speech = engine() ?: return null
        val id = "${ids.incrementAndGet()}"
        val file = File(context.cacheDir, "said-$id.wav")
        try {
            val made = waitFor(speech, id) { speech.synthesizeToFile(text.take(TextToSpeech.getMaxSpeechInputLength()), null, file, id) }
            return if (made) withContext(Dispatchers.IO) { Wav.from(file.readBytes()) } else null
        } catch (_: IOException) {
            return null
        } finally {
            file.delete()
        }
    }

    /** True once the engine is through with it, false if it failed. */
    private suspend fun waitFor(speech: TextToSpeech, id: String, begin: () -> Int): Boolean = suspendCancellableCoroutine { waiting ->
        fun over(said: String?, well: Boolean) { if (said == id && waiting.isActive) waiting.resume(well) }
        speech.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) = Unit
            override fun onDone(utteranceId: String?) = over(utteranceId, true)
            override fun onStop(utteranceId: String?, interrupted: Boolean) = over(utteranceId, false)
            override fun onError(utteranceId: String?, errorCode: Int) = over(utteranceId, false)
            @Deprecated("Deprecated in Java") override fun onError(utteranceId: String?) = over(utteranceId, false)
        })
        waiting.invokeOnCancellation { speech.stop() }
        if (begin() != TextToSpeech.SUCCESS) over(id, false)
    }

    fun close() {
        engine?.shutdown()
        engine = null
    }
}
