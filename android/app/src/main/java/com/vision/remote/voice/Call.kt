package com.vision.remote.voice

import android.content.Context
import android.media.AudioManager
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.vision.remote.core.Outgoing
import com.vision.remote.core.Wav
import com.vision.remote.net.VisionClient
import com.vision.remote.net.explain
import java.io.IOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/**
 * Talking with Vision in the chat on screen: listen, write it down, send it, hear the answer, listen again. What is said
 * on both sides goes into the chat like anything typed, and typing works meanwhile. Talking over Vision stops it.
 *
 * The iPhone app's VoiceCallView.swift is its twin. Everything here is the main thread's.
 */
class Call(context: Context, private val scope: CoroutineScope, private val client: VisionClient) {
    enum class Phase { Off, Starting, Listening, Transcribing, Missed, Waiting, Speaking, Failed }

    var phase by mutableStateOf(Phase.Off)
        private set
    private var why by mutableStateOf("")
    val on: Boolean get() = phase != Phase.Off
    var since = 0L  // when it began, by the phone's clock
        private set

    val mic = Mic(scope, client::writeDown)
    private val route = Route(context)
    private val speaker = Speaker(scope, Route.CALL, onSpeaking = ::speakingChanged)

    private var chat: String? = null  // null until the first thing said opens one
    private var busy = false
    private var cutOff = false        // sentences of a reply that was stopped may still be on their way
    private var watch: Job? = null
    private var settle: Job? = null   // Vision's sentences come one at a time: a gap between two isn't the end
    private var passing: Job? = null  // a word about something that went wrong, for a moment
    private var recovery: Job? = null
    private val own = PhoneVoice(context)  // what a model on the phone answers in
    private var making: Job? = null
    private var unsaid = 0                  // its sentences still being made into sound

    /** Out loud, or (false) at the ear: the dock's speaker button. */
    var loud by mutableStateOf(true)
        private set

    fun loud(on: Boolean) {
        loud = on
        route.earpiece = !on
    }

    /** Where the call is, in the composer's empty field. */
    val hint: String
        get() = when (phase) {
            Phase.Off -> ""
            Phase.Starting -> "Starting…"
            Phase.Listening -> if (mic.muted) "Muted, type instead" else if (mic.hearing) "Listening…" else "Talk or type"
            Phase.Transcribing -> "Hearing you out…"
            Phase.Missed -> "Didn't catch that"
            Phase.Waiting -> "Thinking…"
            Phase.Speaking -> "Speaking…"
            Phase.Failed -> why
        }

    /** The microphone's permission has been given. */
    fun start() {
        if (on) return
        val state = client.talk.state.value
        chat = state.active?.id
        busy = state.active?.busy == true
        since = System.currentTimeMillis()
        phase = Phase.Starting
        client.talk.inCall = true
        client.onSpeech = { file -> if (!cutOff) Wav.from(file)?.let { speaker.say(Piece.Sound(it)) } }
        val sentences = Channel<String>(Channel.UNLIMITED)
        client.phone.chats.onSentence = { from, words ->
            if (!cutOff && from == client.talk.state.value.active?.id) {
                unsaid += 1
                sentences.trySend(words)
            }
        }
        making = scope.launch {
            for (words in sentences) {
                val sound = if (cutOff) null else own.make(words)
                unsaid -= 1
                if (sound != null && !cutOff) speaker.say(Piece.Sound(sound)) else if (phase == Phase.Waiting) phase = resting()
            }
        }
        mic.onUtterance = ::heard
        mic.onHold = {
            speaker.held = true  // even between two sentences, so the next one waits as well
            true
        }
        mic.onSettled = { you ->
            if (you) cutIn()
            letGo()
        }
        mic.onLost = { recover(250) }
        mic.mute(false)
        try {
            open()
            phase = Phase.Listening
        } catch (e: IOException) {
            fail(e)
        }
        watch = scope.launch {
            client.talk.state.map { it.active?.busy == true }.distinctUntilChanged().collect(::busyChanged)
        }
    }

    private fun open() {
        if (!route.take(::focusChanged)) throw IOException("Something else is using the phone's sound.")
        mic.start(call = true)
    }

    /** Hung up, or the chat it was in has gone from the screen. */
    fun end() {
        if (!on) return
        chat?.let(client.talk::hush)
        client.talk.inCall = false
        client.onSpeech = null
        client.phone.chats.onSentence = null
        unsaid = 0
        for (job in listOf(watch, settle, passing, recovery, making)) job?.cancel()
        phase = Phase.Off  // first: the speaker falling quiet is not the end of a reply
        speaker.stop()
        mic.stop()
        route.give()
        chat = null
        cutOff = false
    }

    fun close() {
        end()
        own.close()
    }

    fun mute(on: Boolean) {
        letGo()  // a cut-in that hadn't proved itself can't now
        mic.mute(on)
    }

    /** The Stop button: the voice and the reply both, also where the phone can't hear you over them. */
    fun silence() {
        settle?.cancel()
        cutOff = busy || unsaid > 0
        if (busy) client.talk.cancel()
        speaker.stop()
        if (phase == Phase.Speaking) phase = resting()
    }

    /** Another chat is on screen: the end of the call, unless its own first words opened that one. */
    fun chatChanged(id: String?) {
        if (!on || id == chat) return
        if (chat == null && id != null && id == client.talk.opened) chat = id else end()
    }

    private fun fail(e: IOException) {
        why = explain(e)
        phase = Phase.Failed
    }

    /** Something is wrong for a moment, not for good. */
    private fun pass(to: Phase, millis: Long) {
        phase = to
        passing?.cancel()
        passing = scope.launch {
            delay(millis)
            if (phase == to) phase = resting()
        }
    }

    private fun resting() = if (speaker.speaking) Phase.Speaking else if (busy || unsaid > 0) Phase.Waiting else Phase.Listening

    private fun heard(wav: ByteArray) {
        if (phase == Phase.Transcribing) return
        phase = Phase.Transcribing
        mic.pause(true)
        mic.keepWords()
        val shown = mic.words
        scope.launch {
            var failure: IOException? = null
            // The last words it made out on the way are better than none.
            val words = try { client.writeDown(wav) } catch (e: IOException) { shown.also { if (it.isEmpty()) failure = e } }
            if (phase != Phase.Transcribing) return@launch
            mic.clearWords()
            mic.pause(false)  // listening again before anything else
            val wrong = failure
            if (wrong != null) {
                why = explain(wrong)
                pass(Phase.Failed, 1800)
            } else if (words.isEmpty()) pass(Phase.Missed, 1200)
            else {
                cutOff = false
                // Not sent, its toast has said so.
                if (client.talk.send(Outgoing(words, spoken = true))) busy = true
                phase = resting()
            }
        }
    }

    /**
     * You kept talking, so it stops: the voice, and the reply too if it is still being written. Over only the "Hmm." before
     * its first words the reply carries on, and what you are saying waits behind it.
     */
    private fun cutIn() {
        if (!speaker.speaking) return
        settle?.cancel()
        if (client.talk.replyStarted) silence() else speaker.stop()
        phase = Phase.Listening
    }

    private fun letGo() {
        if (!speaker.held) return
        speaker.held = false
        if (speaker.speaking) mic.release()
    }

    private fun speakingChanged(speaking: Boolean) {
        mic.speaking(speaking && !speaker.held)
        settle?.cancel()
        if (!on) return
        if (speaking) {
            if (phase != Phase.Transcribing) phase = Phase.Speaking
        } else if (phase == Phase.Speaking) settle = scope.launch {
            delay(600)
            if (phase == Phase.Speaking) phase = resting()
        }
    }

    private fun busyChanged(now: Boolean) {
        busy = now
        if (now) cutOff = false
        else if (phase == Phase.Waiting) phase = resting()
    }

    private fun focusChanged(change: Int) {
        if (!on) return
        when (change) {
            AudioManager.AUDIOFOCUS_GAIN -> recover(100)
            AudioManager.AUDIOFOCUS_LOSS -> {
                end()
                client.toast("The call ended: another app took the sound.")
            }
            AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> {  // a phone call, or an alarm
                recovery?.cancel()
                phase = Phase.Failed
                why = "Interrupted"
                speaker.stop()
                mic.stop()
            }
        }
    }

    /** The microphone went away: the phone gets a moment to finish whatever it is changing, then three goes. */
    private fun recover(millis: Long) {
        recovery?.cancel()
        phase = Phase.Starting
        speaker.stop()
        mic.stop()
        recovery = scope.launch {
            delay(millis)
            for (go in 1..3) try {
                open()
                phase = resting()
                return@launch
            } catch (e: IOException) {
                if (go == 3) return@launch fail(e)
                delay(250L * go)
            }
        }
    }
}
