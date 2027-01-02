package com.vision.remote.voice

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.vision.remote.net.Composer
import com.vision.remote.net.VisionClient
import com.vision.remote.net.explain
import java.io.IOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch

/** Speaking instead of typing: each sentence lands in the composer as the computer (or the phone, where that is picked) makes it out, to put right and send. */
class Dictation(scope: CoroutineScope, private val client: VisionClient, private val composer: Composer) {
    var on by mutableStateOf(false)
        private set
    private var left by mutableIntStateOf(0)
    /** The last of it is still being made out. */
    val finishing: Boolean get() = !on && left > 0

    val mic = Mic(scope, client::dictated)
    private val said = Channel<ByteArray>(Channel.UNLIMITED)
    private var told = false

    init {
        mic.onUtterance = {
            left += 1
            mic.keepWords()
            said.trySend(it)
        }
        mic.onLost = {
            finish()
            client.toast("The microphone stopped.")
        }
        scope.launch {
            for (wav in said) {  // one after another, so they land in the order they were said
                try {
                    val words = client.dictated(wav)
                    if (words.isNotEmpty()) composer.add(words)
                } catch (e: IOException) {
                    if (!told) client.toast("Some of that was lost. ${explain(e)}")
                    told = true
                }
                left -= 1
                if (left == 0 && !mic.hearing) mic.clearWords()
            }
        }
    }

    /** The microphone's permission has been given. */
    fun start() {
        if (on) return
        told = false
        try {
            mic.mute(false)
            mic.start(call = false)
            on = true
        } catch (e: IOException) {
            client.toast(explain(e))
        }
    }

    /** Done talking: what was being said still counts. */
    fun finish() {
        if (!on) return
        on = false
        mic.mute(true)
        mic.stop()
    }
}
