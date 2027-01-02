package com.vision.remote.phone

import android.content.Context
import android.content.Intent
import android.media.AudioFormat
import android.os.Build
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import androidx.annotation.RequiresApi
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import com.vision.remote.core.Wav
import java.io.IOException
import java.util.Locale
import kotlin.concurrent.thread
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext

/** What was said, written down by the phone itself: nothing of it leaves. For a model on the phone, and for dictation where that is picked. */
class Listening(private val context: Context) {
    private val prefs = context.getSharedPreferences("listening", Context.MODE_PRIVATE)

    /** Dictation in a computer's chat is written down here too, not by the computer's Whisper. Calls with it still are. */
    var dictation by mutableStateOf(prefs.getBoolean("dictation", false))
        private set

    fun dictate(here: Boolean) {
        dictation = here
        prefs.edit { putBoolean("dictation", here) }
    }

    /** Android 13 is the first that takes a recording, and not every phone has a recogniser of its own. */
    val possible: Boolean get() = Build.VERSION.SDK_INT >= 33 && SpeechRecognizer.isOnDeviceRecognitionAvailable(context)

    /** The words in a recording; none when nothing was said. */
    suspend fun words(wav: ByteArray): String {
        if (Build.VERSION.SDK_INT < 33 || !possible) throw IOException("This phone can't write down what you say by itself.")
        val sound = Wav.from(wav) ?: return ""
        return withContext(Dispatchers.Main) { recognise(sound) }
    }

    @RequiresApi(33)
    private suspend fun recognise(sound: Wav): String {
        val recogniser = SpeechRecognizer.createOnDeviceSpeechRecognizer(context)
        val (from, into) = ParcelFileDescriptor.createPipe()
        try {
            return suspendCancellableCoroutine { waiting ->
                recogniser.setRecognitionListener(object : RecognitionListener {
                    private var parts = ""  // of a long one, which comes in pieces
                    private fun best(of: Bundle?) = of?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
                    private fun over(words: String) { if (waiting.isActive) waiting.resume(words.trim()) }

                    override fun onResults(results: Bundle?) = over(best(results))
                    override fun onSegmentResults(results: Bundle) { parts += " " + best(results) }
                    override fun onEndOfSegmentedSession() = over(parts)
                    override fun onError(error: Int) {
                        if (!waiting.isActive) return
                        when (error) {
                            SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> over("")
                            SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE, SpeechRecognizer.ERROR_LANGUAGE_NOT_SUPPORTED -> {
                                // Fetched for next time, where it can be.
                                if (error == SpeechRecognizer.ERROR_LANGUAGE_UNAVAILABLE) recogniser.triggerModelDownload(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).speaking())
                                waiting.resumeWithException(IOException("The phone doesn't have speech recognition for your language yet. Add it in the phone's settings."))
                            }
                            else -> waiting.resumeWithException(IOException("The phone couldn't make that out."))
                        }
                    }

                    override fun onReadyForSpeech(params: Bundle?) = Unit
                    override fun onBeginningOfSpeech() = Unit
                    override fun onRmsChanged(rmsdB: Float) = Unit
                    override fun onBufferReceived(buffer: ByteArray?) = Unit
                    override fun onEndOfSpeech() = Unit
                    override fun onPartialResults(partialResults: Bundle?) = Unit
                    override fun onEvent(eventType: Int, params: Bundle?) = Unit
                })
                recogniser.startListening(
                    Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).speaking()
                        .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE, from).putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_SAMPLING_RATE, sound.rate)
                        .putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_CHANNEL_COUNT, sound.channels).putExtra(RecognizerIntent.EXTRA_AUDIO_SOURCE_ENCODING, AudioFormat.ENCODING_PCM_16BIT)
                        .putExtra(RecognizerIntent.EXTRA_ENABLE_FORMATTING, RecognizerIntent.FORMATTING_OPTIMIZE_QUALITY)
                        .putExtra(RecognizerIntent.EXTRA_SEGMENTED_SESSION, RecognizerIntent.EXTRA_AUDIO_SOURCE)
                )
                // A pipe holds less than a sentence: it is filled as the recogniser empties it.
                thread(name = "recording") {
                    try { ParcelFileDescriptor.AutoCloseOutputStream(into).use { it.write(sound.sound) } } catch (_: IOException) { }  // it had heard enough
                }
            }
        } finally {
            recogniser.destroy()
            from.close()
        }
    }

    private fun Intent.speaking() = putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
        .putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault().toLanguageTag())
}
