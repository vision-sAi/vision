package com.vision.remote

import android.app.Application
import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.viewModelScope
import com.vision.remote.core.PairingCode
import com.vision.remote.net.Composer
import com.vision.remote.net.Pairings
import com.vision.remote.net.VisionClient
import com.vision.remote.ui.App
import com.vision.remote.ui.VisionTheme
import com.vision.remote.voice.Voice
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/** What outlives the screen being turned: the connection, and what is being written. */
class AppModel(app: Application) : AndroidViewModel(app) {
    val client = VisionClient(viewModelScope, Pairings(app))
    val composer = Composer(viewModelScope, app.contentResolver, client)
    val voice = Voice(app, viewModelScope, client, composer)

    init {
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
    }

    override fun onCleared() = voice.close()
}

class MainActivity : ComponentActivity() {
    private val model: AppModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent { VisionTheme { App(model.client, model.composer, model.voice) } }
        if (savedInstanceState == null) pairFrom(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        pairFrom(intent)
    }

    override fun onStart() {
        super.onStart()
        model.client.resume()
    }

    override fun onStop() {
        super.onStop()
        if (isChangingConfigurations) return
        model.voice.left()
        model.client.pause()
    }

    /** Development builds only: `adb shell am start … --es pair '{"url": …, "token": …}'` pairs as a scanned code would. */
    private fun pairFrom(intent: Intent) {
        if (!BuildConfig.DEBUG) return
        val code = intent.getStringExtra("pair")?.let(PairingCode::parse) ?: return
        lifecycleScope.launch { model.client.pair(code)?.let(model.client::toast) }
    }
}
