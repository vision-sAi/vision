package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Changes
import com.vision.remote.core.count
import com.vision.remote.core.relative
import com.vision.remote.net.VisionClient
import com.vision.remote.net.explain
import kotlinx.coroutines.launch
import java.io.IOException
import java.time.ZonedDateTime

/**
 * The Changes sheet, as the desktop's (desktop/src/changes.ts): what each of a computer chat's messages has changed in
 * its folder since it was sent, newest first. A message opens to its files, a file to its diff, and "Undo to here" puts
 * the folder back as it was before that message, after a yes. The folder as it was just before an Undo becomes the
 * newest checkpoint, so an Undo can be undone the same way. Opened from the top bar's Changes button.
 */
@Composable
fun ChangesSheet(client: VisionClient, chat: String, title: String, onClose: () -> Unit) = Sheet("Changes", onClose) {
    val load = rememberLoad(client, chat) { client.changes(chat) }
    val scope = rememberCoroutineScope()
    val open = remember(chat) { mutableStateListOf<String>() }   // the messages (checkpoint ids) shown with their files
    val shown = remember(chat) { mutableStateListOf<String>() }  // the files ("id/path") shown with their diffs
    var refused by remember(chat) { mutableStateOf("") }          // why the last Undo was turned down, in the computer's words
    var asking by remember(chat) { mutableStateOf<Changes.Checkpoint?>(null) }
    var undoing by remember(chat) { mutableStateOf("") }

    fun undo(cp: Changes.Checkpoint) {
        undoing = cp.id
        refused = ""
        scope.launch {
            try {
                client.rewind(chat, cp.id)
                open.clear()
                shown.clear()
                client.toast("Files put back as they were before “${short(cp.text)}”")
                load.run()
            } catch (e: IOException) {
                refused = explain(e).replace("`", "")
            } finally {
                undoing = ""
            }
        }
    }

    Loaded(load, Modifier.weight(1f)) { data ->
        PageBody {
            if (title.isNotEmpty()) Note(title)
            if (data.folder.isNotEmpty()) Row(Modifier.padding(horizontal = 16.dp), Arrangement.spacedBy(6.dp), Alignment.CenterVertically) {
                Icon(Icons.Folder, null, Modifier.size(13.dp), tint = LocalPanes.current.faint)
                Text(data.folder, color = LocalPanes.current.faint, maxLines = 1, overflow = TextOverflow.StartEllipsis, style = MaterialTheme.typography.bodySmall)
            }
            if (refused.isNotEmpty()) Banner(Icons.Alert, refused, LocalPanes.current.red)
            val changed = data.changed
            // No checkpoints (any folder, git or not), or none with changes since: nothing to show or undo yet.
            if (!data.enabled) return@PageBody Nothing("Checkpoints are off", "Turn them on in Vision's settings (checkpoints) to see and undo what each reply changes.")
            if (changed.isEmpty()) return@PageBody Nothing("No changes yet", "Once a reply changes files in this chat's folder, each message's changes show up here, with Undo.")
            if (data.busy) Banner(Icons.Clock, "Vision is replying: Undo is ready once it has finished.", LocalPanes.current.working)
            Note("Newest first. Each message shows what has changed in the folder since it was sent; Undo puts the files back as they were then.")
            for (cp in changed) Group {
                val opened = cp.id in open
                Message(cp, opened) { if (opened) open.remove(cp.id) else open.add(cp.id) }
                if (opened) {
                    if (cp.error.isNotEmpty()) Text(cp.error, Modifier.padding(16.dp, 4.dp), color = LocalPanes.current.red, style = MaterialTheme.typography.bodySmall)
                    for (file in cp.files) {
                        val key = "${cp.id}/${file.path}"
                        Between(inset = false)
                        FileRow(file, key in shown) { if (key in shown) shown.remove(key) else shown.add(key) }
                        if (key in shown) Column(Modifier.padding(12.dp, 0.dp, 12.dp, 10.dp)) {
                            if (file.hunks.isNotEmpty()) Diff(file.hunks, short = true)
                            else Text(
                                if (file.added > 0 || file.removed > 0) "Too long to show." else "Binary or renamed file.",
                                Modifier.padding(horizontal = 4.dp), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
                            )
                        }
                    }
                    if (cp.truncated) Text(
                        "Some of this diff was too long to send; the file list is whole.", Modifier.padding(16.dp, 6.dp),
                        color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
                    )
                    Between(inset = false)
                    ActionRow(if (undoing == cp.id) "Undoing…" else "Undo to here", Icons.Undo, danger = true, enabled = !data.busy && undoing.isEmpty()) {
                        refused = ""
                        asking = cp
                    }
                }
            }
        }
    }
    asking?.let { cp ->
        Confirm(
            "Undo to here?", "Put the files back as they were before “${short(cp.text)}”? Everything changed since is undone.", "Undo",
            onClose = { asking = null },
        ) { undo(cp) }
    }
}

/** What was asked, and the files changed since with their +/−, and when; a tap opens it. */
@Composable
private fun Message(cp: Changes.Checkpoint, opened: Boolean, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onClick).semantics { stateDescription = if (opened) "Open" else "Closed" }
        .heightIn(min = 56.dp).padding(16.dp, 10.dp),
    Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    val panes = LocalPanes.current
    Icon(if (opened) Icons.Down else Icons.Right, null, Modifier.size(13.dp), tint = panes.faint)
    Column(Modifier.weight(1f), Arrangement.spacedBy(3.dp)) {
        Text(cp.text.ifEmpty { "(no message)" }, maxLines = if (opened) 6 else 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            val small = MaterialTheme.typography.bodySmall
            if (cp.error.isNotEmpty() && cp.files.isEmpty()) Text("Couldn't read this one", color = panes.red, style = small)
            else Text(count(cp.files.size, "file"), color = MaterialTheme.colorScheme.onSurfaceVariant, style = small)
            if (cp.added > 0) Text("+${cp.added}", color = panes.green, style = small)
            if (cp.removed > 0) Text("−${cp.removed}", color = panes.red, style = small)
            if (cp.at > 0) Text(relative(cp.at, ZonedDateTime.now()), color = panes.faint, style = small)
        }
    }
}

@Composable
private fun FileRow(file: Changes.File, opened: Boolean, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onClick).semantics { stateDescription = if (opened) "Diff shown" else "Diff hidden" }
        .heightIn(min = 46.dp).padding(16.dp, 8.dp),
    Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    val panes = LocalPanes.current
    Icon(Icons.Changes, null, Modifier.size(15.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
    Text(file.path, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.StartEllipsis, style = MaterialTheme.typography.bodyMedium.copy(fontFamily = mono.fontFamily))
    if (file.added > 0) Text("+${file.added}", color = panes.green, style = MaterialTheme.typography.bodySmall)
    if (file.removed > 0) Text("−${file.removed}", color = panes.red, style = MaterialTheme.typography.bodySmall)
    Icon(if (opened) Icons.Down else Icons.Right, null, Modifier.size(13.dp), tint = panes.faint)
}

@Composable
private fun Banner(icon: ImageVector, words: String, tint: Color) = Row(
    Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(tint.copy(alpha = 0.14f)).padding(14.dp, 10.dp),
    Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    Icon(icon, null, Modifier.size(16.dp), tint = tint)
    Text(words, style = MaterialTheme.typography.bodyMedium)
}

private fun short(text: String): String {
    val t = text.replace(Regex("\\s+"), " ").trim()
    return if (t.length > 60) t.take(59) + "…" else t
}
