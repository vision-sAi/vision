package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.core.FolderListing
import com.vision.remote.core.Place
import com.vision.remote.net.Pairing
import com.vision.remote.net.VisionClient
import com.vision.remote.net.explain
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import java.io.IOException

/**
 * Walks the computer's folders to pick one: where work has been lately first, then down from the usual folder.
 * `onPickOn`: a new chat, with the paired computers along the top when there are several; a folder picked on another one
 * starts the chat there. `on`: the folders are another computer's (Continue on), and there is no choosing.
 */
@Composable
fun FolderSheet(
    client: VisionClient, status: VisionClient.Status, title: String, pick: String, onPick: (Place) -> Unit, onClose: () -> Unit,
    on: Pairing? = null, onPickOn: ((Pairing, Place) -> Unit)? = null,
) = Sheet(title, onClose, "Cancel") { close ->
    var target by remember { mutableStateOf(on ?: status.current) }
    val chooses = onPickOn != null && status.others.isNotEmpty()
    if (chooses) Computers(status, target?.id) { target = it }
    val there = target
    key(there?.id) {
        val elsewhere = there != null && there.id != status.current?.id
        FolderPicker(client, if (elsewhere && on == null) "Start on ${there!!.name}" else pick, fetch = { path ->
            if (elsewhere) client.folders(path, there!!) else client.folders(path)
        }) {
            if (elsewhere && onPickOn != null) onPickOn(there!!, it) else onPick(it)
            close()
        }
    }
}

/** The paired computers as a row of chips, the one in use first; the one whose folders show is lit. */
@Composable
private fun Computers(status: VisionClient.Status, picked: String?, onPick: (Pairing) -> Unit) = Row(
    Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(horizontal = 20.dp, vertical = 4.dp), Arrangement.spacedBy(8.dp),
) {
    for (pairing in listOfNotNull(status.current) + status.others) {
        val lit = pairing.id == picked
        val ink = if (lit) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurface
        Row(
            Modifier.clip(CircleShape).background(if (lit) MaterialTheme.colorScheme.primary else LocalPanes.current.fill)
                .press(sink = 0.96f) { onPick(pairing) }.semantics { selected = lit }.height(36.dp).padding(horizontal = 14.dp),
            Arrangement.spacedBy(7.dp), Alignment.CenterVertically,
        ) {
            Icon(Icons.Computer, null, Modifier.size(16.dp), tint = ink)
            Text(pairing.name, color = ink, maxLines = 1, style = MaterialTheme.typography.labelLarge)
        }
    }
}

@Composable
fun ColumnScope.FolderPicker(
    client: VisionClient, pick: String, fetch: suspend (String?) -> FolderListing = { client.folders(it) }, onPick: (Place) -> Unit,
) {
    val start = rememberLoad(client) { fetch(null) }
    var walked by remember { mutableStateOf<FolderListing?>(null) }
    val scope = rememberCoroutineScope()
    var going by remember { mutableStateOf<Job?>(null) }
    fun go(path: String) {
        going?.cancel()
        going = scope.launch {
            // A folder that can't be read is said so, and the one on screen stays.
            try { walked = fetch(path) } catch (e: IOException) { client.toast(explain(e)) }
        }
    }
    Loaded(start, Modifier.weight(1f)) { first ->
        val at = walked ?: first
        val recent = if (walked == null) at.recent.filter { it.path != at.here.path } else emptyList()
        Column(Modifier.weight(1f)) {
            val list = remember(at.here.path) { androidx.compose.foundation.lazy.LazyListState() }
            LazyColumn(Modifier.weight(1f), list, contentPadding = PaddingValues(16.dp, 4.dp, 16.dp, 20.dp)) {
                if (recent.isNotEmpty()) {
                    item("recent") { Heading("Recent") }
                    item("places") {
                        Group { recent.forEachIndexed { i, place -> if (i > 0) Between(); FolderRow(Icons.Clock, place.label) { onPick(place) } } }
                    }
                }
                item("here") { Heading(at.here.label) }
                if (at.parent.isNotEmpty()) item("up") { Group(Modifier.padding(bottom = 10.dp)) { FolderRow(Icons.Up, "Up one level") { go(at.parent) } } }
                itemsIndexed(at.folders, key = { _, f -> f.path }) { _, folder -> FolderRow(Icons.Folder, folder.label, opens = true) { go(folder.path) } }
                if (at.folders.isEmpty()) item("none") { Quiet("No folders in here") }
                if (at.more > 0) item("more") { Quiet("and ${at.more} more, too many to list") }
            }
            Box(Modifier.padding(16.dp, 8.dp).navigationBarsPadding()) { BigButton(pick, Icons.Folder) { onPick(at.here) } }
        }
    }
}

@Composable
private fun Quiet(words: String) = Text(words, Modifier.padding(16.dp, 12.dp), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)

/** What a group of rows is about, over it. */
@Composable
fun Heading(words: String) = Text(
    words, Modifier.padding(start = 16.dp, end = 16.dp, top = 18.dp, bottom = 8.dp).semantics { heading() }, maxLines = 1, overflow = TextOverflow.StartEllipsis,
    color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.labelMedium,
)

@Composable
private fun FolderRow(icon: ImageVector, name: String, opens: Boolean = false, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onClick).heightIn(min = 50.dp).padding(horizontal = 16.dp),
    Arrangement.spacedBy(16.dp), Alignment.CenterVertically,
) {
    Icon(icon, null, Modifier.size(21.dp), tint = MaterialTheme.colorScheme.primary)
    Text(name, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.StartEllipsis, style = MaterialTheme.typography.bodyLarge)
    if (opens) Icon(Icons.Right, null, Modifier.size(16.dp), tint = LocalPanes.current.faint)
}
