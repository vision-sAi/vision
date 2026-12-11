package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Project
import com.vision.remote.core.ProjectThread
import com.vision.remote.core.ThreadDiff
import com.vision.remote.core.count
import com.vision.remote.core.relative
import com.vision.remote.core.tokens
import com.vision.remote.net.VisionClient
import java.io.IOException
import java.time.ZonedDateTime

/** One thread: what it asks or came back with, what it changed, and a place to talk to it. */
@Composable
fun ThreadPage(
    client: VisionClient, project: Project, thread: ProjectThread?, id: String, onMoved: (String) -> Unit, onFile: (ProjectThread, String) -> Unit,
    onTalk: (ProjectThread) -> Unit,
) {
    // The frames leave its runs out, so they are asked for again each time one starts or ends.
    val load = rememberLoad(client, id, thread?.state, thread?.run) { client.thread(project.id, id) }
    if (thread == null) return Loaded(load) {}
    val doer = rememberDoer(client)
    var asking by remember { mutableStateOf("") }  // "land", "close" or nothing
    fun act(what: String) = doer.run { client.act(project.id, id, what) }
    Column(Modifier.fillMaxSize().imePadding().navigationBarsPadding()) {
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 16.dp), Arrangement.spacedBy(14.dp)) {
            Head(thread)
            if (thread.waiting) Group {
                Column(Modifier.padding(16.dp, 13.dp), Arrangement.spacedBy(6.dp)) {
                    Text("It asks", color = LocalPanes.current.waiting, style = MaterialTheme.typography.labelMedium)
                    Markdown(thread.asks.ifEmpty { "It needs you to go on." })
                }
            }
            if (thread.error.isNotEmpty()) Text(thread.error, Modifier.padding(horizontal = 4.dp), color = LocalPanes.current.red, style = MaterialTheme.typography.bodyMedium)
            if (thread.note.isNotEmpty()) Note(thread.note)
            val result = thread.result
            if (result != null && result.summary.isNotEmpty()) Box(Modifier.padding(horizontal = 4.dp)) { Markdown(result.summary) }
            Made(client, thread)
            if (thread.branch.isNotEmpty() && thread.open && !thread.working) Changed(client, thread) { onFile(thread, it) }
            if (result != null) {
                Listed("What it did", result.changes)
                Listed("Checks", result.checks)
                Listed("Findings", result.findings)
                Listed("Decisions", result.decisions)
            }
            if (thread.objective.isNotEmpty() && thread.objective != thread.title) Fold("What it was asked") { Markdown(thread.objective) }
            if (thread.earlier.isNotEmpty()) Fold("Earlier runs · ${thread.earlier.size}") {
                for (run in thread.earlier) Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(run.about(ZonedDateTime.now()), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                    if (run.summary.isNotEmpty()) Text(run.summary, style = MaterialTheme.typography.bodyMedium)
                }
            }
            Fold("Details") { Details(thread) }
            Group {
                if (thread.hasTalk) {
                    ActionRow("Conversation", Icons.Chats) { onTalk(thread) }
                    if (thread.open) Between(inset = false)
                }
                if (thread.working && !thread.paused) {
                    ActionRow("Stop", Icons.Stop, enabled = !doer.busy) { act("stop") }
                    Between(inset = false)
                }
                if (thread.open) ActionRow("Close thread", Icons.Close, danger = true, enabled = !doer.busy) { asking = "close" }
            }
        }
        Foot(client, thread, doer, { asking = "land" }, onMoved)
    }
    when (asking) {
        "land" -> Confirm(
            "Land this?", "Its branch is merged into the project's folder and the thread closes. A conflict leaves everything as it was.", "Land", danger = false,
            onClose = { asking = "" },
        ) { act("land") }
        "close" -> Confirm(
            "Close this thread?", "It stops, if it is working, and leaves the project's open threads.", "Close thread", onClose = { asking = "" },
        ) { act("resolve") }
    }
}

@Composable
private fun Head(thread: ProjectThread) = Column(Modifier.padding(horizontal = 4.dp), Arrangement.spacedBy(6.dp)) {
    Text(thread.name, Modifier.semantics { heading() }, maxLines = 4, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleMedium)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        ThreadMark(thread)
        val ago = if (thread.updated > 0) relative(thread.updated, ZonedDateTime.now()) else ""
        Text(listOf(thread.stage, ago).filter(String::isNotEmpty).joinToString(" · "), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
    }
    if (thread.atWork) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        ScanText(thread.line, true, MaterialTheme.typography.bodyMedium, MaterialTheme.colorScheme.onSurface, Modifier.weight(1f, fill = false))
        if (thread.tools > 0) Text(count(thread.tools, "step"), color = LocalPanes.current.faint, style = MaterialTheme.typography.bodyMedium)
    }
}

/** The pictures it made for you to look at. */
@Composable
private fun Made(client: VisionClient, thread: ProjectThread) {
    val made = rememberLoad(client, thread.id, thread.state) {
        client.library(thread.project).filter { it.thread == thread.id && it.source == "thread" && it.kind == "image" }.sortedBy { it.time }
    }.value.orEmpty()
    if (made.isNotEmpty()) Row(Modifier.horizontalScroll(rememberScrollState()), Arrangement.spacedBy(10.dp)) {
        for (item in made) Box(Modifier.size(150.dp)) { Picture(item.path, "", sent = false, client, Modifier.size(150.dp), ContentScale.Crop) }
    }
}

/** What landing it would bring in, file by file. */
@Composable
private fun Changed(client: VisionClient, thread: ProjectThread, onFile: (String) -> Unit) {
    var diff by remember(thread.id) { mutableStateOf<ThreadDiff?>(null) }
    LaunchedEffect(thread.id, thread.run, thread.state) {
        // A branch that is gone, or a folder that has no git, has nothing to show.
        diff = try { client.threadDiff(thread) } catch (_: IOException) { null }
    }
    val now = diff?.takeIf { it.files.isNotEmpty() } ?: return
    Column {
        Heading("What changed · ${now.about}")
        Group {
            now.files.forEachIndexed { i, file ->
                if (i > 0) Between(inset = false)
                FileLine(file) { onFile(file.path) }
            }
            if (now.more > 0) Text(
                "and ${count(now.more, "more file")}", Modifier.padding(16.dp, 12.dp), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

@Composable
private fun FileLine(file: ThreadDiff.File, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onClick).heightIn(min = 46.dp).padding(16.dp, 8.dp), Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    val panes = LocalPanes.current
    Text(file.path, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.StartEllipsis, style = MaterialTheme.typography.bodyMedium)
    if (file.added < 0) Text("binary", color = panes.faint, style = MaterialTheme.typography.bodySmall)
    if (file.added > 0) Text("+${file.added}", color = panes.green, style = MaterialTheme.typography.bodySmall)
    if (file.removed > 0) Text("−${file.removed}", color = panes.red, style = MaterialTheme.typography.bodySmall)
    Icon(Icons.Right, null, Modifier.size(14.dp), tint = panes.faint)
}

/** A card that opens to what is in it. */
@Composable
private fun Fold(title: String, content: @Composable ColumnScope.() -> Unit) {
    var open by rememberSaveable(title) { mutableStateOf(false) }
    Group {
        Row(
            Modifier.fillMaxWidth().press(sink = 0.98f) { open = !open }.semantics { stateDescription = if (open) "Open" else "Closed" }.heightIn(min = 48.dp).padding(horizontal = 16.dp),
            Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
        ) {
            Text(title, Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
            Icon(if (open) Icons.ChevronUp else Icons.Down, null, Modifier.size(14.dp), tint = LocalPanes.current.faint)
        }
        if (open) Column(Modifier.padding(16.dp, 0.dp, 16.dp, 14.dp), Arrangement.spacedBy(10.dp), content = content)
    }
}

@Composable
private fun Listed(title: String, lines: List<String>) {
    if (lines.isNotEmpty()) Fold("$title · ${lines.size}") { Markdown(lines.joinToString("\n") { "- ${it.replace("\n", " ")}" }) }
}

@Composable
private fun Details(thread: ProjectThread) {
    val rows = listOf(
        "Started" to if (thread.created > 0) relative(thread.created, ZonedDateTime.now()) else "",
        "Model" to listOf(thread.model, thread.effort).filter(String::isNotEmpty).joinToString(" "),
        "Branch" to thread.branch, "Folder" to thread.folder, "Edits files" to if (thread.edits) "Yes" else "No, it only reads",
        "Written" to if (thread.tokens > 0) "${tokens(thread.tokens)} tokens" else "",
    )
    for ((label, value) in rows) if (value.isNotEmpty()) Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(label, Modifier.weight(0.3f), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
        Text(value, Modifier.weight(0.7f), style = MaterialTheme.typography.bodyMedium)
    }
}

/** Land it, or say something to it: an answer, a change of course or more to do. */
@Composable
private fun Foot(client: VisionClient, thread: ProjectThread, doer: Doer, onLand: () -> Unit, onMoved: (String) -> Unit) = Column(
    Modifier.fillMaxWidth().padding(16.dp, 8.dp), Arrangement.spacedBy(10.dp),
) {
    if (thread.state == "landing") return@Column
    val words = rememberTextFieldState()
    if (thread.canLand && words.text.isEmpty()) BigButton("Land", Icons.Check, !doer.busy, onLand)
    Row(Modifier.clip(RoundedCornerShape(24.dp)).background(LocalPanes.current.group).padding(end = 6.dp), verticalAlignment = Alignment.Bottom) {
        val hint = when {
            thread.waiting -> "Your answer"
            thread.canLand -> "Ask for changes"
            !thread.open -> "Carry it on in a new thread"
            else -> "Tell it something"
        }
        WordsField(words, hint, Modifier.weight(1f), 1..6)
        val ready = words.text.isNotBlank() && !doer.busy
        Box(
            Modifier.padding(bottom = 6.dp).press(ready) {
                doer.run {
                    val now = client.tell(thread, words.text.trim().toString())
                    words.clearText()
                    if (now.id != thread.id) onMoved(now.id)
                }
            }.size(38.dp).clip(CircleShape).background(if (ready) MaterialTheme.colorScheme.primary else LocalPanes.current.fill),
            Alignment.Center,
        ) { Icon(Icons.Up, "Send", Modifier.size(20.dp), tint = if (ready) Color.White else LocalPanes.current.faint) }
    }
}

/** One file's changes. */
@Composable
fun ThreadChanges(client: VisionClient, thread: ProjectThread, path: String) {
    val load = rememberLoad(client, thread.id, path) { client.threadDiff(thread, path) }
    Loaded(load) { diff ->
        PageBody {
            Note(path)
            if (diff.patch.isEmpty()) Nothing("Nothing to show as text") else Diff(diff.patch, short = false)
            if (diff.cut) Note("The rest is too long to show here.")
        }
    }
}

/** What was said in it, Vision's side and its own. */
@Composable
fun ThreadTalk(client: VisionClient, thread: ProjectThread) {
    val load = rememberLoad(client, thread.id, thread.run) { client.threadTalk(thread) }
    Loaded(load) { said ->
        if (said.isEmpty()) return@Loaded Nothing("Nothing to show", "Its provider's record of it can't be read; the runs tell its story.")
        PageBody(16.dp) {
            for ((who, words) in said) if (who == "user") Column(
                Modifier.padding(start = 32.dp).clip(RoundedCornerShape(18.dp)).background(LocalPanes.current.fill).padding(14.dp, 10.dp),
            ) { Markdown(words) } else Markdown(words)
        }
    }
}

@Composable
fun NewThread(client: VisionClient, project: Project, onStarted: (String) -> Unit) {
    val doer = rememberDoer(client)
    val objective = rememberTextFieldState()
    val title = rememberTextFieldState()
    var edits by remember { mutableStateOf(true) }
    PageBody {
        Group(Modifier.padding(top = 8.dp)) {
            WordsField(objective, "What should it do?", lines = 4..12)
            Between(inset = false)
            WordsField(title, "Name (optional)")
        }
        Group { SwitchRow("Read only", "It looks into it and reports, and changes nothing.", !edits, !doer.busy) { edits = !it } }
        BigButton("Start", enabled = objective.text.isNotBlank() && !doer.busy) {
            doer.run { onStarted(client.startThread(project.id, objective.text.trim().toString(), title.text.trim().toString(), edits).id) }
        }
        if (project.paused) Note("${project.name} is paused: it starts once you resume it.")
    }
}
