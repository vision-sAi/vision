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
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.VoiceSetup
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import com.vision.remote.net.explain
import com.vision.remote.voice.Aloud
import kotlinx.coroutines.delay

/** Settings › Set up voice: giving the computer its voice, then a line to hear. */
@Composable
fun VoicePage(client: VisionClient, status: VisionClient.Status, aloud: Aloud) {
    val setup by client.voiceSetup.collectAsStateWithLifecycle()
    val online = status.link == Link.Online
    LaunchedEffect(online) { if (online) client.refreshVoiceSetup() }
    DisposableEffect(Unit) { onDispose { aloud.stop() } }
    val now = setup ?: return
    val computer = status.current?.name ?: "the computer"
    PageBody {
        if (now.underway) Underway(client, now, online, computer)
        else if (now.state != "ready") Offer(client, now, online, computer)
        else SoundCheck(client, aloud, online)
    }
}

/** Not set up: what it would run on, how big it is, and the button; or why it can't be. */
@Composable
private fun Offer(client: VisionClient, setup: VoiceSetup, online: Boolean, computer: String) {
    val doer = rememberDoer(client)
    val possible = setup.state != "unavailable"
    Group {
        Column(Modifier.padding(16.dp), Arrangement.spacedBy(8.dp)) {
            Text("Talk to Vision and hear it answer", style = MaterialTheme.typography.titleSmall)
            val about = if (!possible) setup.reason.ifEmpty { "It can't be set up on this computer." }
            else "Speech runs on $computer${if (setup.hardware.isEmpty()) "" else ": ${setup.hardware}"}." +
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
private fun Underway(client: VisionClient, setup: VoiceSetup, online: Boolean, computer: String) {
    val doer = rememberDoer(client)
    val panes = LocalPanes.current
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val restarting = setup.state == "restarting"
    Heading("Setting up on $computer")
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
                    Check.Ask -> if (!state.voiceOn) "The voice is switched off in Settings." else "Vision says a line through this phone."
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

/** Something wrong, saying what to do about it. */
@Composable
fun Problem(words: String, icon: ImageVector = Icons.Warning, tint: Color = LocalPanes.current.working) =
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Icon(icon, null, Modifier.padding(top = 1.dp).size(17.dp), tint = tint)
        Text(words.replace("`", ""), style = MaterialTheme.typography.bodySmall)
    }

private const val CHECK = "sound check"
