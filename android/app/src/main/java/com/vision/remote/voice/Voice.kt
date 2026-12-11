package com.vision.remote.voice

import android.content.Context
import com.vision.remote.cards.VoiceCard
import com.vision.remote.net.Composer
import com.vision.remote.net.VisionClient
import kotlinx.coroutines.CoroutineScope

/** Everything that listens or speaks: one of them at a time has the phone's sound. */
class Voice(context: Context, scope: CoroutineScope, client: VisionClient, composer: Composer) {
    val call = Call(context, scope, client)
    val aloud = Aloud(context, scope, client)
    val dictation = Dictation(scope, client, composer)

    fun startCall() {
        aloud.stop()
        dictation.finish()
        call.start()
    }

    fun startDictating() {
        if (call.on) return
        aloud.stop()
        dictation.start()
    }

    /** What is going on, for the card that keeps it going behind other apps. */
    val card: VoiceCard?
        get() = if (call.on) VoiceCard(if (call.phase != Call.Phase.Listening) call.hint else if (call.mic.muted) "Muted" else "Listening", call.mic.muted, call.since)
        else if (aloud.reading) VoiceCard("Reading aloud") else null

    /** The app has gone behind another. `hold`: its card is up, so the phone leaves a call its microphone. */
    fun left(hold: Boolean) {
        if (!hold) call.end()
        dictation.finish()
    }

    fun close() {
        left(hold = false)
        call.close()
        aloud.close()
    }
}
