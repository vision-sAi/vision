package com.vision.remote

import android.content.Context
import android.app.Application
import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.viewModelScope
import com.vision.remote.cards.Notices
import com.vision.remote.cards.ThreadsCard
import com.vision.remote.cards.VoiceService
import com.vision.remote.core.Destination
import com.vision.remote.core.PairingCode
import com.vision.remote.net.Composer
import com.vision.remote.net.Pairings
import com.vision.remote.net.VisionClient
import com.vision.remote.phone.Phone
import com.vision.remote.ui.App
import com.vision.remote.ui.VisionTheme
import com.vision.remote.voice.Voice
import com.vision.remote.widget.Refresh
import com.vision.remote.widget.offerPreviews
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/** What outlives the screen being turned: the connection, and what is being written. */
class AppModel(private val app: Application) : AndroidViewModel(app) {
    val client = VisionClient(viewModelScope, Pairings(app), Phone(app, viewModelScope))
    val composer = Composer(viewModelScope, app.contentResolver, client, app.getSharedPreferences("drafts", Context.MODE_PRIVATE))
    val voice = Voice(app, viewModelScope, client, composer)

    /** Where a tapped widget or card leads, until the app has gone there. */
    var bound by mutableStateOf<Destination?>(null)
    private var front = false

    init {
        // Used without a computer, it opens on a chat with the phone's own model.
        if (client.status.value.current == null) client.talk.startNewChat()
        viewModelScope.launch { for (message in client.returned) composer.takeBack(message) }
        // Uploads live on the computer they went to: another one knows nothing of them.
        viewModelScope.launch {
            client.status.map { it.current?.id }.distinctUntilChanged().drop(1).collect { composer.clear() }
        }
        // A command is for the chat it was begun in, and so is a call.
        viewModelScope.launch {
            client.talk.state.map { it.active?.id }.distinctUntilChanged().drop(1).collect {
                composer.shell = false
                voice.aloud.stop()
                voice.dictation.finish()
                voice.call.chatChanged(it)
            }
        }
        client.onMessage = voice.aloud::stop
        VoiceService.onButton = {
            when (it) {
                VoiceService.Button.Mute -> voice.call.mute(!voice.call.mic.muted)
                VoiceService.Button.HangUp -> voice.call.end()
                VoiceService.Button.Stop -> voice.aloud.stop()
            }
        }
        viewModelScope.launch { snapshotFlow { voice.card }.drop(1).collect { VoiceService.show(app, it) } }
        // One hung up from its card leaves nothing to stay connected for.
        viewModelScope.launch { snapshotFlow { voice.call.on }.drop(1).collect { if (!it && !front) client.pause() } }
        viewModelScope.launch { client.threads.drop(1).collect { ThreadsCard.show(app, it) } }
        // What is known now is no news later.
        viewModelScope.launch { client.status.map { it.current }.distinctUntilChanged().drop(1).collect { Refresh.start(app, quiet = true) } }
        viewModelScope.launch { offerPreviews(app, BuildConfig.VERSION_CODE) }
    }

    fun cameForward() {
        front = true
        Notices.inFront = true
        Notices.seen(app)
        client.phone.inFront = true
        client.phone.models.refresh()  // one may have come down meanwhile
        client.resume()
    }

    /** Behind another app now: a call goes on if the phone lets it, and keeps the connection. */
    fun left() {
        front = false
        Notices.inFront = false
        client.phone.inFront = false
        voice.left(hold = VoiceService.holding)
        if (!voice.call.on) client.pause()
        Refresh.start(app, quiet = true)  // what the widgets show has likely changed
    }

    override fun onCleared() {
        VoiceService.onButton = {}
        voice.close()
        VoiceService.show(app, null)
    }
}

class MainActivity : ComponentActivity() {
    private val model: AppModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent { VisionTheme { App(model.client, model.composer, model.voice, model.bound) { model.bound = null } } }
        if (savedInstanceState == null) take(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        take(intent)
    }

    override fun onStart() {
        super.onStart()
        model.cameForward()
    }

    override fun onStop() {
        super.onStop()
        if (!isChangingConfigurations) model.left()
    }

    private fun take(intent: Intent) {
        pairFrom(intent)
        // Opened again from the recent apps, it comes with the link it first had.
        if (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY == 0) intent.dataString?.let(Destination::parse)?.let { model.bound = it }
    }

    /**
     * Development builds only: `adb shell am start … --es pair '{"url": …, "token": …}'` pairs as a scanned code would;
     * `--es also '{…}'` saves another computer beside it without switching to it.
     */
    private fun pairFrom(intent: Intent) {
        if (!BuildConfig.DEBUG) return
        intent.getStringExtra("also")?.let(PairingCode::parse)?.let { lifecycleScope.launch { model.client.keep(it)?.let(model.client::toast) } }
        val code = intent.getStringExtra("pair")?.let(PairingCode::parse) ?: return
        lifecycleScope.launch { model.client.pair(code)?.let(model.client::toast) }
    }
}
