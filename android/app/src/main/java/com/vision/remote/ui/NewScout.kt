package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Look
import com.vision.remote.core.Place
import com.vision.remote.core.ScoutDraft
import com.vision.remote.core.ScoutPick
import com.vision.remote.core.waitHint
import com.vision.remote.net.VisionClient
import java.io.IOException
import kotlinx.coroutines.delay

/** What a new scout is being told, and what was picked for it. */
@Stable
class NewScoutForm {
    val words = TextFieldState()
    val name = TextFieldState()  // left empty, it takes the one suggested
    val draft = mutableStateOf<ScoutDraft?>(null)
    var pick by mutableStateOf(ScoutPick())
    var folder by mutableStateOf<Place?>(null)
    var waits by mutableStateOf(true)
    var looking by mutableStateOf(false)  // Name and look is open
    val example = EXAMPLES.random()
}

/** Most are one job; only some come back by themselves. */
private val EXAMPLES = listOf(
    "Find the flakiest test and fix it", "Bring the dependencies up to date, one tidy PR at a time",
    "Every weekday at 7, give me the three tech stories worth reading", "Watch my homelab and tell me when something looks off, every 2 hours",
)

/** What the computer makes of a scout's words, schedule and all, asked for a moment after each change; null for none yet. */
@Composable
fun rememberDraft(client: VisionClient, words: String, kept: MutableState<ScoutDraft?> = remember { mutableStateOf(null) }): ScoutDraft? {
    var draft by kept
    LaunchedEffect(words) {
        if (words.isEmpty()) draft = null
        else {
            delay(250)
            // It only shows what would come of it: without it the words can still be sent.
            try { draft = client.draftScout(words) } catch (_: IOException) {}
        }
    }
    return draft
}

/** Say what it should do; it waits for Run now or its schedule. Under the words, what the computer makes of them, schedule and all. */
@Composable
fun NewScout(client: VisionClient, form: NewScoutForm, onFolder: () -> Unit, onMade: () -> Unit) {
    val doer = rememberDoer(client)
    val focus = LocalFocusManager.current
    val text = form.words.text.trim().toString()
    val draft = rememberDraft(client, text, form.draft)
    val shown = form.pick.over(draft?.look ?: Look())
    PageBody {
        Group(Modifier.padding(top = 8.dp)) { WordsField(form.words, "What should it do? e.g. ${form.example}", lines = 4..10) }
        Note(
            draft?.takeIf { text.isNotEmpty() && it.goal.isNotEmpty() }?.words?.ifEmpty { null }
                ?: "It runs when you start it. To repeat it, say when: every morning, weekdays at 9, every 2 hours.",
        )
        Group {
            PageRow(Icons.Folder, Color(0xFF1793FF), "Folder", form.folder?.label ?: "Pick one for code or files", onClick = onFolder)
            if (form.folder != null) {
                Between(inset = false)
                ActionRow("No folder", Icons.Close) { form.folder = null }
            }
            Between(inset = false)
            WaitRow(form.waits) { form.waits = it }
        }
        Group {
            PickRow("Name and look", if (form.looking) "" else form.name.text.trim().toString().ifEmpty { shown.name }, way = if (form.looking) Icons.ChevronUp else Icons.Down) {
                focus.clearFocus()
                form.looking = !form.looking
            }
            if (form.looking) {
                LookPicker(shown, Mood.Curious, true, Modifier.padding(bottom = 10.dp)) { form.pick = form.pick.picking(it, shown) }
                Between(inset = false)
                WordsField(form.name, shown.name.ifEmpty { "Name" })
            }
        }
        BigButton("Create scout", enabled = text.isNotEmpty() && !doer.busy) {
            doer.run {
                client.createScout(text, form.folder?.path, form.waits, form.pick.copy(name = form.name.text.toString()))
                onMade()
            }
        }
    }
}

/** Whether a scout stops with its work ready for you, and what that means as it is set. */
@Composable
fun WaitRow(on: Boolean, enabled: Boolean = true, onSwitch: (Boolean) -> Unit) = SwitchRow("Wait for review", waitHint(on), on, enabled, onSwitch)

/** A buddy, and the colours and tops it can have. */
@Composable
fun LookPicker(look: Look, mood: Mood, enabled: Boolean, modifier: Modifier = Modifier, onPick: (Look) -> Unit) = Column(
    modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp), Alignment.CenterHorizontally,
) {
    Buddy(look, mood, 116.dp)
    Row(Modifier.horizontalScroll(rememberScrollState()), Arrangement.spacedBy(10.dp)) {
        for (hue in Look.HUES) Box(
            Modifier.press(enabled) { onPick(look.copy(hue = hue)) }.size(36.dp)
                .then(if (hue == look.hue) Modifier.border(2.dp, MaterialTheme.colorScheme.onSurface, CircleShape) else Modifier).padding(5.dp)
                .clip(CircleShape).background(Color.hsl(hue.toFloat(), 0.56f, 0.62f)).semantics {
                    contentDescription = "Colour $hue"
                    selected = hue == look.hue
                },
        )
    }
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        for (trait in Look.TRAITS) Box(
            Modifier.press(enabled) { onPick(look.copy(trait = trait)) }.clip(CircleShape)
                .background(if (trait == look.trait) MaterialTheme.colorScheme.primary.copy(alpha = 0.3f) else LocalPanes.current.fill).padding(8.dp)
                .semantics {
                    contentDescription = trait
                    selected = trait == look.trait
                },
        ) { Buddy(look.copy(trait = trait), Mood.Curious, 40.dp, moving = false) }
    }
}
