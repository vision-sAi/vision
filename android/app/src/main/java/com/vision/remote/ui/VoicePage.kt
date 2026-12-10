package com.vision.remote.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.SpeechStatus
import com.vision.remote.core.VoiceSetup
import com.vision.remote.core.Voices
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import com.vision.remote.net.explain
import com.vision.remote.voice.Aloud
import kotlin.math.abs
import kotlin.math.roundToInt
import kotlinx.coroutines.delay

/** Settings › Voice: giving the computer its voice, or what there is to choose about the one it has. */
@Composable
fun VoicePage(client: VisionClient, status: VisionClient.Status, aloud: Aloud) {
    val setup by client.voiceSetup.collectAsStateWithLifecycle()
    val isNew by client.voiceIsNew.collectAsStateWithLifecycle()
    val online = status.link == Link.Online
    LaunchedEffect(online) { if (online) client.refreshVoiceSetup() }
    DisposableEffect(Unit) {
        onDispose {
            aloud.stop()
            client.voiceSeen()
        }
    }
    val now = setup
    PageBody {
        if (now != null && now.underway) Underway(client, now, online)
        else if (now != null && now.state != "ready") Offer(client, now, online)
        else {
            if (isNew) SoundCheck(client, aloud, online)
            Speech(client, aloud, online)
        }
    }
}

/** Not set up: what it would run on, how big it is, and the button; or why it can't be. */
@Composable
private fun Offer(client: VisionClient, setup: VoiceSetup, online: Boolean) {
    val doer = rememberDoer(client)
    val possible = setup.state != "unavailable"
    Group {
        Column(Modifier.padding(16.dp), Arrangement.spacedBy(8.dp)) {
            Text("Talk to Vision and hear it answer", style = MaterialTheme.typography.titleSmall)
            val about = if (!possible) setup.reason.ifEmpty { "It can't be set up on this computer." }
            else "Speech runs on the computer${if (setup.hardware.isEmpty()) "" else ": ${setup.hardware}"}." +
                if (setup.download.isEmpty()) "" else " Setting it up downloads ${setup.download} there, nothing on this phone."
            Text(about.replace("`", ""), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
            if (setup.state == "failed") Problem("The voice didn't finish installing: ${setup.error}", Icons.Failed, LocalPanes.current.red)
            for (warning in setup.warnings) Problem(warning)
        }
    }
    if (!possible) return
    BigButton(if (setup.state == "failed") "Try again" else "Set up voice", enabled = online && !doer.busy) { doer.run { client.startVoiceSetup() } }
    Note("It can take a while. You can leave this page or close the app: the computer carries on.")
}

/** Its steps, with what has arrived of the one that is running and how long it has all taken. */
@Composable
private fun Underway(client: VisionClient, setup: VoiceSetup, online: Boolean) {
    val doer = rememberDoer(client)
    val panes = LocalPanes.current
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val restarting = setup.state == "restarting"
    Heading("Setting up on the computer")
    Group {
        val steps = VoiceSetup.STEPS.map { it.second } + if (restarting) listOf("Restarting Vision") else emptyList()
        steps.forEachIndexed { i, step ->
            val words = if (i < setup.at) "Done" else if (i == setup.at) "In progress" else "Not started"
            Row(
                Modifier.fillMaxWidth().heightIn(min = 51.dp).semantics(mergeDescendants = true) { stateDescription = words }.padding(16.dp, 10.dp),
                Arrangement.spacedBy(14.dp), Alignment.CenterVertically,
            ) {
                Box(Modifier.size(22.dp), Alignment.Center) {
                    if (i < setup.at) Icon(Icons.Done, null, Modifier.size(21.dp), tint = panes.green)
                    else if (i == setup.at) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.5.dp)
                    else Icon(Icons.Ring, null, Modifier.size(21.dp), tint = panes.faint)
                }
                Column {
                    Text(step, color = if (i <= setup.at) MaterialTheme.colorScheme.onSurface else quiet, style = MaterialTheme.typography.bodyLarge)
                    if (i == setup.at && !restarting) Text(setup.doing, color = quiet, maxLines = 2, style = MaterialTheme.typography.bodySmall)
                }
            }
            if (i < steps.lastIndex) Between(inset = false)
        }
    }
    if (restarting) return Note("It's in. Vision restarts once every reply has finished, and this phone reconnects by itself.")
    // The computer says how long now and then; the seconds between are counted here.
    var taken by remember { mutableLongStateOf(0L) }
    LaunchedEffect(setup.elapsed) {
        taken = setup.elapsed.toLong()
        while (true) {
            delay(1000)
            taken += 1
        }
    }
    Note("${taken / 60}:${"${taken % 60}".padStart(2, '0')} so far. You can leave this page or close the app: the computer carries on.")
    Group { ActionRow("Stop", Icons.Close, danger = true, enabled = online && !doer.busy) { doer.run { client.stopVoiceSetup() } } }
    Note("What it has downloaded is kept for next time.")
}

private enum class Check { Ask, Played, Heard, Silent, Failed }

/** A line in the new voice, made by the computer and played by this phone, and whether it was heard. */
@Composable
private fun SoundCheck(client: VisionClient, aloud: Aloud, online: Boolean) {
    val state by client.talk.state.collectAsStateWithLifecycle()
    var stage by remember { mutableStateOf(Check.Ask) }
    var why by remember { mutableStateOf("") }
    val busy = aloud.playing == CHECK
    Group {
        Column(Modifier.padding(16.dp), Arrangement.spacedBy(6.dp)) {
            Text(
                if (busy) "Your voice is ready" else when (stage) {
                    Check.Played -> "Did you hear Vision?"
                    Check.Heard -> "You're set"
                    else -> "Your voice is ready"
                },
                style = MaterialTheme.typography.titleSmall,
            )
            Text(
                if (busy) { if (aloud.sounding) "Playing…" else "The first line can take half a minute, while the voice loads." } else when (stage) {
                    Check.Ask -> if (!state.voiceOn) "Switch the voice on below first." else "Vision says a line through this phone."
                    Check.Played -> "It played through this phone."
                    Check.Heard -> "The waveform button in a chat starts a call."
                    Check.Silent -> "Turn this phone's volume up, check it isn't playing to headphones or a speaker, then play it again."
                    Check.Failed -> "It couldn't be played: $why"
                },
                color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium,
            )
        }
        Between(inset = false)
        if (stage == Check.Played && !busy) {
            ActionRow("Yes", Icons.Check) { stage = Check.Heard }
            Between(inset = false)
            ActionRow("No", Icons.Close) { stage = Check.Silent }
        } else ActionRow(if (stage == Check.Ask) "Play" else "Play again", Icons.Play, enabled = online && !busy && state.voiceOn) {
            aloud.play(CHECK, { failure ->
                stage = if (failure == null) Check.Played else Check.Failed
                why = failure?.let { explain(it) }.orEmpty()
            }) { client.speak("Hello. This is Vision. If you can hear me, the voice is working.", 180) }
        }
    }
}

/** The switch, the voices, how fast they speak, and how the computer's speech is doing. */
@Composable
private fun Speech(client: VisionClient, aloud: Aloud, online: Boolean) {
    val state by client.talk.state.collectAsStateWithLifecycle()
    val doer = rememberDoer(client)
    val speech = rememberLoad(online) { client.speechStatus() }
    val voices = rememberLoad(online) { client.voices() }
    val rate = rememberLoad(online) { client.voiceRate() }
    // The voice and the ears load in the background, after a start or the switch: followed until they are in.
    LaunchedEffect(state.voiceOn, speech.value?.loading) {
        do {
            speech.run()
            delay(3000)
        } while (speech.value?.loading == true)
    }
    if (state.canSwitchVoice) Group {
        SwitchRow("Voice", if (state.voiceOn) "Loaded on the computer" else "Off. The computer's GPU is free", state.voiceOn, online && !doer.busy) { on ->
            aloud.stop()
            doer.run { client.setVoicePower(on) }
        }
    }
    if (state.voiceOn) {
        voices.value?.takeIf { it.all.isNotEmpty() }?.let { list ->
            VoiceList(client, aloud, list, online && !doer.busy) { picked -> doer.run { voices.value = client.saveVoice(picked) } }
        }
        rate.value?.let { now -> Speed(now, online && !doer.busy) { to -> doer.run { rate.value = client.saveVoiceRate(to) } } }
    }
    val status = speech.value ?: return
    val rows = if (state.voiceOn) status.rows else emptyList()
    if (rows.isEmpty() && status.problems.isEmpty()) return
    Heading("On the computer")
    Group {
        rows.forEachIndexed { i, row ->
            if (i > 0) Between(inset = false)
            StatusRow(row)
        }
        if (status.problems.isNotEmpty()) Column(Modifier.padding(16.dp), Arrangement.spacedBy(10.dp)) { status.problems.forEach { Problem(it) } }
    }
}

@Composable
private fun VoiceList(client: VisionClient, aloud: Aloud, voices: Voices, enabled: Boolean, onPick: (String) -> Unit) {
    Heading("Speaks as")
    Group {
        voices.all.forEachIndexed { i, voice ->
            if (i > 0) Between(inset = false)
            Row(
                Modifier.fillMaxWidth().press(enabled && voice.id != voices.now, "Speak as ${voice.name}", sink = 0.98f) { onPick(voice.id) }
                    .heightIn(min = 51.dp).padding(start = 16.dp, end = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f).padding(vertical = 8.dp)) {
                    Text(voice.name, style = MaterialTheme.typography.bodyLarge)
                    if (voice.note.isNotEmpty()) Text(
                        voice.note.replaceFirstChar(Char::uppercase), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
                    )
                }
                if (voice.id == voices.now) Icon(Icons.Check, "Picked", Modifier.padding(horizontal = 8.dp).size(18.dp), tint = MaterialTheme.colorScheme.primary)
                if (voice.hasSample) {
                    val name = "sample of ${voice.id}"
                    val on = aloud.playing == name
                    Box(
                        Modifier.press(onClick = { aloud.play(name, { failure -> failure?.let { client.toast(explain(it)) } }) { client.voiceSample(voice.id) } }).size(42.dp),
                        Alignment.Center,
                    ) {
                        if (on && !aloud.sounding) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                        else Icon(if (on) Icons.Stop else Icons.Play, if (on) "Stop" else "Play ${voice.name}", Modifier.size(20.dp), tint = MaterialTheme.colorScheme.primary)
                    }
                }
            }
        }
    }
    if (voices.all.any { it.hasSample }) Note("Play is the clip each voice was made from.")
}

@Composable
private fun Speed(now: Double, enabled: Boolean, onSet: (Double) -> Unit) {
    var rate by remember(now) { mutableDoubleStateOf(now) }
    Heading("Speaking speed")
    Group {
        Column(Modifier.padding(16.dp, 10.dp)) {
            Row(Modifier.fillMaxWidth().heightIn(min = 34.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("${said(rate)}×", Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
                if (abs(rate - 1) > 0.001) Chip("Reset to normal", picked = false, enabled = enabled) {
                    rate = 1.0
                    onSet(1.0)
                }
            }
            Slider(
                rate.toFloat(), { rate = (it * 20).roundToInt() / 20.0 },
                Modifier.semantics {
                    contentDescription = "Speaking speed"
                    stateDescription = "${said(rate)} times"
                },
                enabled, 0.5f..2f, onValueChangeFinished = { if (abs(rate - now) > 0.001) onSet(rate) },
            )
        }
    }
}

/** "1.15", "0.5", "1". */
private fun said(rate: Double) = "${(rate * 100).roundToInt() / 100.0}".removeSuffix(".0")

@Composable
private fun StatusRow(row: SpeechStatus.Row) = Row(
    Modifier.fillMaxWidth().semantics(mergeDescendants = true) { stateDescription = row.state }.heightIn(min = 51.dp).padding(16.dp, 8.dp),
    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    val panes = LocalPanes.current
    Column(Modifier.weight(1f)) {
        Text(row.label, style = MaterialTheme.typography.bodyLarge)
        if (row.value.isNotEmpty()) Text(row.value, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
    }
    when (row.state) {
        "loading" -> CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
        "ready" -> Icon(Icons.Done, null, Modifier.size(19.dp), tint = panes.green)
        "failed" -> Icon(Icons.Failed, null, Modifier.size(19.dp), tint = panes.red)
    }
}

/** Something wrong, saying what to do about it. */
@Composable
private fun Problem(words: String, icon: ImageVector = Icons.Warning, tint: Color = LocalPanes.current.working) =
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Icon(icon, null, Modifier.padding(top = 1.dp).size(17.dp), tint = tint)
        Text(words.replace("`", ""), style = MaterialTheme.typography.bodySmall)
    }

private const val CHECK = "sound check"
