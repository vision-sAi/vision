package com.vision.remote.voice

import android.content.Context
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

    /** The app has gone behind another, where the phone gives it silence for a microphone. */
    fun left() {
        call.end()
        dictation.finish()
    }

    fun close() {
        left()
        aloud.close()
    }
}
