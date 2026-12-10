package com.vision.remote.voice

import android.content.Context
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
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
        suspendCancellableCoroutine { waiting ->
            val over = { said: String? -> if (said == id && waiting.isActive) waiting.resume(Unit) }
            speech.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(utteranceId: String?) = Unit
                override fun onDone(utteranceId: String?) = over(utteranceId)
                override fun onStop(utteranceId: String?, interrupted: Boolean) = over(utteranceId)
                override fun onError(utteranceId: String?, errorCode: Int) = over(utteranceId)
                @Deprecated("Deprecated in Java") override fun onError(utteranceId: String?) = over(utteranceId)
            })
            waiting.invokeOnCancellation { speech.stop() }
            val words = text.take(TextToSpeech.getMaxSpeechInputLength())
            if (speech.speak(words, TextToSpeech.QUEUE_FLUSH, null, id) != TextToSpeech.SUCCESS) over(id)
        }
    }

    fun close() {
        engine?.shutdown()
        engine = null
    }
}
