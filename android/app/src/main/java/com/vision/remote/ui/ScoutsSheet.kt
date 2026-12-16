package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Approval
import com.vision.remote.core.ChatsState
import com.vision.remote.core.Need
import com.vision.remote.core.Place
import com.vision.remote.core.Project
import com.vision.remote.core.ScoutDraft
import com.vision.remote.core.line
import com.vision.remote.core.needs
import com.vision.remote.core.relative
import com.vision.remote.net.VisionClient
import kotlinx.coroutines.delay
import java.io.IOException
import java.time.ZonedDateTime

private enum class Scouting(val title: String, val from: Scouting? = null) {
    All("Scouts"), Needs("Needs you", All), New("New scout", All), Folder("Choose a folder", New);

    val depth: Int get() = 1 + (from?.depth ?: 0)
}

/** Every scout, what they wait on you for, and sending off a new one. */
@Composable
fun ScoutsSheet(client: VisionClient, state: ChatsState, onOpen: () -> Unit, onThread: (String, String?) -> Unit, onClose: () -> Unit) {
    var page by remember { mutableStateOf(Scouting.All) }
    // Here, so they are still there on the way back from the folders.
    val words = rememberTextFieldState()
    var folder by remember { mutableStateOf<Place?>(null) }
    Sheet(page.title, onClose, onBack = page.from?.let { { page = it } }) { close ->
        val go: (Project) -> Unit = {
            client.talk.openProject(it)
            onOpen()
            close()
        }
        Slides(page, Scouting::depth, Scouting::title) { at ->
            when (at) {
                Scouting.All -> AllScouts(state, go, { page = Scouting.Needs }) { page = Scouting.New }
                Scouting.Needs -> NeedsPage(client, state) { need ->
                    state.projects.firstOrNull { it.id == need.project }?.let(go)
                    if (need.kind != "approval") onThread(need.project, need.id)
                }
                Scouting.New -> NewScout(client, words, folder, { page = Scouting.Folder }, { folder = null }) {
                    onOpen()
                    close()
                }
                Scouting.Folder -> Column(Modifier.fillMaxSize()) {
                    FolderPicker(client, "Work here") {
                        folder = it
                        page = Scouting.New
                    }
                }
            }
        }
    }
}

@Composable
private fun AllScouts(state: ChatsState, onOpen: (Project) -> Unit, onNeeds: () -> Unit, onNew: () -> Unit) = PageBody {
    val scouts = state.projects.sortedWith(compareByDescending<Project> { it.needs(state.counts(it)) }.thenBy(String.CASE_INSENSITIVE_ORDER, Project::name))
    if (state.needs > 0) Group { PageRow(Icons.Bell, LocalPanes.current.waiting, "${state.needs} waiting on you", onClick = onNeeds) }
    if (scouts.isEmpty()) Nothing("Send your first scout", "Give it a goal; it works on it in the background and checks in.")
    else Group { for (scout in scouts) ScoutRow(scout, state) { onOpen(scout) } }
    BigButton("New scout", Icons.Add, onClick = onNew)
}

/** A scout with what it is doing; a tap opens its chat. */
@Composable
fun ScoutRow(scout: Project, state: ChatsState, modifier: Modifier = Modifier, onOpen: () -> Unit) {
    val here = state.active?.project == scout.id
    val accent = MaterialTheme.colorScheme.primary
    val shape = RoundedCornerShape(14.dp)
    val counts = state.counts(scout)
    Row(
        modifier.padding(vertical = 1.dp).fillMaxWidth().press(sink = 0.98f, onClick = onOpen).clip(shape)
            .then(if (here) Modifier.background(accent.copy(alpha = 0.16f)).border(1.dp, accent.copy(alpha = 0.35f), shape) else Modifier)
            .semantics { selected = here }.padding(horizontal = 12.dp).heightIn(min = 58.dp),
        Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
    ) {
        val mood = Mood.of(scout.mood)
        Buddy(scout.look, mood, 38.dp, moving = mood.stirring)
        Column(Modifier.weight(1f), Arrangement.spacedBy(1.dp)) {
            Text(scout.name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
            Text(
                scout.line(counts, ZonedDateTime.now()), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall,
                color = if (scout.needs(counts) > 0) LocalPanes.current.waiting else MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

/** Over a scout's chat: who it is and what it is up to. A tap opens its project. */
@Composable
fun ScoutPill(scout: Project, state: ChatsState, onClick: () -> Unit) {
    val panes = LocalPanes.current
    val counts = state.counts(scout)
    Row(
        Modifier.padding(horizontal = 10.dp).press(label = "Open its project", sink = 0.97f, onClick = onClick)
            .dropShadow(CircleShape, Shadow(10.dp, Color.Black, offset = DpOffset(0.dp, 3.dp), alpha = 0.12f))
            .height(46.dp).clip(CircleShape).background(panes.glass).border(0.75.dp, panes.glassEdge, CircleShape).padding(start = 9.dp, end = 15.dp),
        Arrangement.spacedBy(8.dp), Alignment.CenterVertically,
    ) {
        val mood = Mood.of(scout.mood)
        Buddy(scout.look, mood, 32.dp, moving = mood.stirring)
        Column(Modifier.widthIn(max = 170.dp)) {
            Text(scout.name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
            Text(
                scout.line(counts, ZonedDateTime.now()), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelSmall,
                color = if (scout.needs(counts) > 0) panes.waiting else MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

/** Leave to run something, asked for in the scout's own chat. */
@Composable
fun ApprovalCard(client: VisionClient, scout: Project, approval: Approval) {
    val panes = LocalPanes.current
    val shape = RoundedCornerShape(24.dp)
    Column(
        Modifier.fillMaxWidth().dropShadow(shape, Shadow(14.dp, Color.Black, offset = DpOffset(0.dp, 4.dp), alpha = 0.16f)).clip(shape)
            .background(panes.glass).border(0.75.dp, panes.glassEdge, shape).padding(16.dp, 13.dp),
        Arrangement.spacedBy(10.dp),
    ) {
        Text("${approval.title.ifEmpty { scout.name }} asks to run", maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
        Deciding(client, scout.id, approval.id, approval.tool, approval.command)
        if (scout.approvals.size > 1) Text(
            "and ${scout.approvals.size - 1} more after it", color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
        )
    }
}

/** What is to be run, and yes, yes with a change, or no. */
@Composable
private fun Deciding(client: VisionClient, project: String, approval: String, tool: String, command: String, onDone: suspend () -> Unit = {}) {
    val doer = rememberDoer(client)
    var editing by remember(approval) { mutableStateOf(false) }
    fun decide(yes: Boolean, instead: String? = null) = doer.run {
        client.decide(project, approval, yes, instead)
        onDone()
    }
    Text(command, maxLines = 8, overflow = TextOverflow.Ellipsis, style = mono, color = MaterialTheme.colorScheme.onSurfaceVariant)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Chip("Approve", true, !doer.busy) { decide(true) }
        // Only a command is words to change: any other tool's call is more than what is shown of it.
        if (tool == "Bash") Chip("Edit", false, !doer.busy) { editing = true }
        Chip("Deny", false, !doer.busy) { decide(false) }
    }
    if (editing) WordsDialog("Edit the command", "It runs exactly what you approve, once.", command, "", "Approve", plain = true, onClose = { editing = false }) {
        decide(true, it)
    }
}

/** Everything the scouts wait on you for, to deal with in one go. */
@Composable
private fun NeedsPage(client: VisionClient, state: ChatsState, onOpen: (Need) -> Unit) {
    val load = rememberLoad(client) { client.needs() }
    // What they ask changes with the projects and their threads.
    LaunchedEffect(state.projects, state.threads) { if (load.value != null) load.run() }
    Loaded(load) { needs ->
        if (needs.isEmpty()) return@Loaded Nothing("Nothing needs you", "Your scouts are getting on with it. Anything that needs a yes lands here.")
        PageBody { for (need in needs) key(need.kind, need.project, need.id) { NeedCard(client, need, load::run) { onOpen(need) } } }
    }
}

@Composable
private fun NeedCard(client: VisionClient, need: Need, onDone: suspend () -> Unit, onOpen: () -> Unit) = Group {
    val doer = rememberDoer(client)
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.padding(16.dp, 13.dp), Arrangement.spacedBy(10.dp)) {
        Row(Modifier.fillMaxWidth().press(label = "Open ${need.look.name}", sink = 0.98f, onClick = onOpen), Arrangement.spacedBy(11.dp), Alignment.CenterVertically) {
            Buddy(need.look, Mood.NeedsYou, 38.dp, moving = false)
            Column(Modifier.weight(1f)) {
                Text(need.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleSmall)
                val who = listOf(need.look.name, if (need.at > 0) relative(need.at, ZonedDateTime.now()) else "").filter(String::isNotEmpty).joinToString(" · ")
                Text(who, color = quiet, style = MaterialTheme.typography.bodySmall)
            }
            Icon(Icons.Right, null, Modifier.size(16.dp), tint = LocalPanes.current.faint)
        }
        when (need.kind) {
            "approval" -> Deciding(client, need.project, need.id, need.tool, need.text, onDone)
            "question" -> {
                Markdown(need.text)
                val answer = rememberTextFieldState()
                Box(Modifier.clip(RoundedCornerShape(16.dp)).background(LocalPanes.current.fill)) { WordsField(answer, "Your answer", lines = 1..5) }
                Chip("Send", true, answer.text.isNotBlank() && !doer.busy) {
                    doer.run {
                        client.act(need.project, need.id, "message", "text" to answer.text.trim().toString())
                        onDone()
                    }
                }
            }
            else -> {
                if (need.text.isNotEmpty()) Markdown(need.text)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (need.canApply) Chip("Apply", true, !doer.busy) {
                        doer.run {
                            client.act(need.project, need.id, "land")
                            onDone()
                        }
                    }
                    Chip("Look at it", false, onClick = onOpen)
                }
            }
        }
    }
}

/** One sentence makes a scout: what it would be shows as you type. */
@Composable
private fun NewScout(client: VisionClient, words: TextFieldState, folder: Place?, onFolder: () -> Unit, onNoFolder: () -> Unit, onMade: () -> Unit) {
    val doer = rememberDoer(client)
    var draft by remember { mutableStateOf<ScoutDraft?>(null) }
    val text = words.text.trim().toString()
    LaunchedEffect(text) {
        if (text.isEmpty()) draft = null
        else {
            delay(250)
            // It only shows what would come of it: without it the scout can still be sent.
            try { draft = client.draftScout(text) } catch (_: IOException) {}
        }
    }
    PageBody {
        Group(Modifier.padding(top = 8.dp)) { WordsField(words, "What should it do? e.g. Keep the tests green, and report weekdays at 7", lines = 4..10) }
        draft?.let {
            Row(Modifier.padding(horizontal = 8.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
                Buddy(it.look, Mood.Curious, 48.dp)
                Text(it.line, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
            }
        }
        Group {
            PageRow(Icons.Folder, Color(0xFF1793FF), "Folder", folder?.label ?: "Your usual one", onClick = onFolder)
            if (folder != null) {
                Between(inset = false)
                ActionRow("Use your usual folder", Icons.Close, onClick = onNoFolder)
            }
        }
        BigButton("Send scout", enabled = text.isNotEmpty() && !doer.busy) {
            doer.run {
                client.createScout(text, folder?.path)
                onMade()
            }
        }
        Note("It asks before pushing or merging. Its name, its schedule and what it may do alone can all be changed once it's off.")
    }
}
