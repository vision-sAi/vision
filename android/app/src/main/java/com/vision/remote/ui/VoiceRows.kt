package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.SpeechStatus
import com.vision.remote.core.Voices
import com.vision.remote.net.VisionClient
import com.vision.remote.net.explain
import com.vision.remote.voice.Aloud
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlinx.coroutines.delay

/** What the computer says about its speech, each null until it has answered. */
class Speech(val status: Load<SpeechStatus>, val voices: Load<Voices>, val rate: Load<Double>)

@Composable
fun rememberSpeech(client: VisionClient, computer: String?, online: Boolean): Speech {
    val state by client.talk.state.collectAsStateWithLifecycle()
    val status = rememberLoad(computer, online) { client.speechStatus() }
    val voices = rememberLoad(computer, online) { client.voices() }
    val rate = rememberLoad(computer, online) { client.voiceRate() }
    // The voice and the ears load in the background, after a start or the switch: followed until they are in, a couple of minutes at most.
    LaunchedEffect(status, state.voiceOn) {
        if (!online) return@LaunchedEffect
        repeat(40) {
            delay(if (it == 0) 500 else 3000)
            status.run()
            if (status.value?.loading != true) return@LaunchedEffect
        }
    }
    return Speech(status, voices, rate)
}

/** The voice's switch, then what the computer runs for speech in its own words, the voice it speaks as and how fast, and what is wrong. */
@Composable
fun speechRows(client: VisionClient, speech: Speech, onVoices: () -> Unit): List<@Composable () -> Unit> {
    val state by client.talk.state.collectAsStateWithLifecycle()
    val doer = rememberDoer(client)
    val switched = state.canSwitchVoice
    val status = speech.status.value
    val voices = speech.voices.value
    val several = (voices?.all?.size ?: 0) > 1
    val title = if (switched) "Speaks as" else "Voice"
    return buildList {
        if (switched) add {
            VoiceSwitch(state.voiceOn, !doer.busy) { on -> doer.run("Couldn't switch the voice") { client.setVoicePower(on) } }
        }
        val warm = state.voiceWarm
        if (switched && state.voiceOn && warm != null) add {
            KeepLoadedSwitch(warm, !doer.busy) { on -> doer.run("Couldn't change Keep voice loaded") { client.setVoiceWarm(on) } }
        }
        val speed: (@Composable () -> Unit)? = speech.rate.value?.let { now ->
            { Speed(now, !doer.busy) { to -> doer.run("Couldn't save the speaking speed") { speech.rate.value = client.saveVoiceRate(to) } } }
        }
        // Switched off, nothing is loaded, so the speech rows step aside.
        if (!switched || state.voiceOn) {
            for (row in status?.rows.orEmpty()) {
                if (row.label != "Voice") {
                    add { StatusRow(row) }
                    continue
                }
                add { StatusRow(row, title, voices?.name?.takeIf { several }, onVoices.takeIf { several }) }
                if (speed != null) add(speed)
            }
            // A Vision that reports no voice row still lets the voice and its speed be set.
            if (status?.rows.orEmpty().none { it.label == "Voice" }) {
                if (several) add {
                    TileRow(Icons.Waveform, Tint.Indigo.colour, title, onClick = onVoices) {
                        Text(voices?.name.orEmpty(), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyLarge)
                        Onward()
                    }
                }
                if (speed != null) add(speed)
            }
        }
        for (problem in status?.problems.orEmpty()) add { SelectionContainer(Modifier.padding(16.dp, 12.dp)) { Problem(problem) } }
    }
}

@Composable
private fun VoiceSwitch(on: Boolean, enabled: Boolean, onSwitch: (Boolean) -> Unit) = Box(
    Modifier.toggleable(on, enabled = enabled, role = Role.Switch, onValueChange = onSwitch),
) {
    val about = if (on) "Loaded on the computer's GPU" else "Off · the computer's GPU is free"
    TileRow(Icons.Waveform, Tint.Indigo.colour, "Voice", AnnotatedString(about)) { Toggle(on, enabled) }
}

@Composable
private fun KeepLoadedSwitch(on: Boolean, enabled: Boolean, onSwitch: (Boolean) -> Unit) = Box(
    Modifier.toggleable(on, enabled = enabled, role = Role.Switch, onValueChange = onSwitch),
) {
    val about = if (on) "Held in GPU memory · ready at once" else "Loads on use, unloads when idle"
    TileRow(Icons.Gauge, Tint.Teal.colour, "Keep voice loaded", AnnotatedString(about)) { Toggle(on, enabled) }
}

/** One part's name over the computer's words for it, its light at the end. `picked` takes the place of the first of those words. */
@Composable
private fun StatusRow(row: SpeechStatus.Row, title: String = row.label, picked: String? = null, onClick: (() -> Unit)? = null) {
    val accent = MaterialTheme.colorScheme.primary
    val words = if (picked == null) AnnotatedString(row.value) else buildAnnotatedString {
        withStyle(SpanStyle(accent)) { append(picked) }
        row.value.split(" · ").drop(1).forEach { append(" · $it") }
    }
    TileRow(if (row.label == "Voice") Icons.Waveform else Icons.Ear, Tint.Indigo.colour, title, words, onClick = onClick) {
        when (row.state) {
            "ready" -> Light(LocalPanes.current.green, "Ready")
            "loading" -> Light(null, "Loading")
            "failed" -> Light(Tint.Orange.colour, "Failed")
            else -> Light(MaterialTheme.colorScheme.onSurfaceVariant, "Not loaded yet")
        }
        if (onClick != null) Onward()
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Speed(now: Double, enabled: Boolean, onSet: (Double) -> Unit) {
    val slide = remember(now) { SliderState(value = now.toFloat(), trackRange = 0.5f..2f) }
    val rate = (slide.value * 20).roundToInt() / 20.0
    LaunchedEffect(enabled) { if (enabled) slide.value = now.toFloat() }  // a save that failed goes back
    val accent = MaterialTheme.colorScheme.primary
    Column(Modifier.padding(bottom = 10.dp)) {
        TileRow(Icons.Dial, Tint.Orange.colour, "Speaking speed") {
            Text("${said(rate)}×", color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyLarge)
        }
        Row(Modifier.padding(horizontal = 16.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
            Slider(
                slide, onValueChange = { slide.value = (it * 20).roundToInt() / 20f },
                modifier = Modifier.weight(1f).semantics {
                    contentDescription = "Speaking speed"
                    stateDescription = "${said(rate)} times"
                },
                enabled = enabled,
                onValueChangeFinished = { ((slide.value * 20).roundToInt() / 20.0).let { if (abs(it - now) > 0.001) onSet(it) } },
                thumb = { Box(Modifier.shadow(3.dp, CircleShape).size(38.dp, 24.dp).background(Color.White, CircleShape)) },
                track = {
                    Box(Modifier.fillMaxWidth().height(6.dp).clip(CircleShape).background(LocalPanes.current.fill)) {
                        Box(Modifier.fillMaxWidth(((rate - 0.5) / 1.5).toFloat()).height(6.dp).background(accent))
                    }
                },
            )
            // Faded at normal speed, so the slider never changes width.
            val off = abs(rate - 1) > 0.001
            Text(
                "Reset to normal",
                Modifier.alpha(if (off) 1f else 0.4f).press(enabled && off, "Reset to normal speed") {
                    slide.value = 1f
                    onSet(1.0)
                }.clip(CircleShape).background(accent.copy(alpha = 0.15f)).padding(12.dp, 6.dp),
                accent, maxLines = 1, style = MaterialTheme.typography.labelMedium,
            )
        }
    }
}

/** "1.15", "0.5", "1". */
private fun said(rate: Double) = "${(rate * 100).roundToInt() / 100.0}".removeSuffix(".0")

private val Voices.name: String get() = all.firstOrNull { it.id == now }?.name ?: now.replaceFirstChar(Char::uppercase)

/** The voices made on the computer: a tap on one speaks in it from the next reply on, and its play button plays the clip it was made from. */
@Composable
fun VoicesPage(client: VisionClient, aloud: Aloud, voices: Load<Voices>) {
    val doer = rememberDoer(client)
    var saving by remember { mutableStateOf("") }
    DisposableEffect(Unit) { onDispose { aloud.stop() } }
    Loaded(voices) { list ->
        PageBody {
            Group {
                list.all.forEachIndexed { i, voice ->
                    if (i > 0) Between(inset = false)
                    Row(
                        Modifier.fillMaxWidth().press(!doer.busy && voice.id != list.now, "Speak as ${voice.name}", sink = 0.98f) {
                            saving = voice.id
                            doer.run("Couldn't change the voice") { voices.value = client.saveVoice(voice.id) }
                        }.heightIn(min = 51.dp).padding(start = 16.dp, end = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(Modifier.weight(1f).padding(vertical = 8.dp).alpha(if (doer.busy) 0.5f else 1f)) {
                            Text(voice.name, style = MaterialTheme.typography.bodyLarge)
                            if (voice.note.isNotEmpty()) Text(
                                voice.note.replaceFirstChar(Char::uppercase), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
                            )
                        }
                        if (doer.busy && saving == voice.id) CircularProgressIndicator(Modifier.padding(horizontal = 8.dp).size(18.dp), strokeWidth = 2.dp)
                        else if (voice.id == list.now) Icon(Icons.Check, "Picked", Modifier.padding(horizontal = 8.dp).size(18.dp), tint = MaterialTheme.colorScheme.primary)
                        if (voice.hasSample) {
                            val name = "sample of ${voice.id}"
                            val on = aloud.playing == name
                            Box(
                                Modifier.press(onClick = {
                                    aloud.play(name, { failure ->
                                        failure?.let { client.toast("Couldn't play that voice: ${explain(it).replace("`", "")}") }
                                    }) { client.voiceSample(voice.id) }
                                }).size(42.dp),
                                Alignment.Center,
                            ) {
                                if (on && !aloud.sounding) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                                else Icon(
                                    if (on) Icons.Stop else Icons.Play, if (on) "Stop ${voice.name}" else "Hear ${voice.name}", Modifier.size(20.dp),
                                    tint = MaterialTheme.colorScheme.primary,
                                )
                            }
                        }
                    }
                }
            }
            if (list.all.any { it.hasSample }) Note("Play is the clip each voice was made from.")
        }
    }
}
