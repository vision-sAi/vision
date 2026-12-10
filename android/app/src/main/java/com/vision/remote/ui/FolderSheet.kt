package com.vision.remote.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.core.FolderListing
import com.vision.remote.core.Place
import com.vision.remote.net.VisionClient
import com.vision.remote.net.explain
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import java.io.IOException

/** Walks the computer's folders to pick one: where work has been lately first, then down from the usual folder. */
@Composable
fun FolderSheet(client: VisionClient, pick: String, onPick: (Place) -> Unit, onClose: () -> Unit) = Sheet("Choose a folder", onClose, "Cancel") { close ->
    FolderPicker(client, pick) {
        onPick(it)
        close()
    }
}

@Composable
fun ColumnScope.FolderPicker(client: VisionClient, pick: String, onPick: (Place) -> Unit) {
    val start = rememberLoad(client) { client.folders(null) }
    var walked by remember { mutableStateOf<FolderListing?>(null) }
    val scope = rememberCoroutineScope()
    var going by remember { mutableStateOf<Job?>(null) }
    fun go(path: String) {
        going?.cancel()
        going = scope.launch {
            // A folder that can't be read is said so, and the one on screen stays.
            try { walked = client.folders(path) } catch (e: IOException) { client.toast(explain(e)) }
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
