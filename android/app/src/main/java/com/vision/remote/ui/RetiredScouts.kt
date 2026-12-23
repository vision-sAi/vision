package com.vision.remote.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Project
import com.vision.remote.net.VisionClient

/** The scouts that were retired: one can be brought back as it was, or deleted for good. */
@Composable
fun RetiredPage(client: VisionClient, load: Load<List<Project>>, onOpen: (Project) -> Unit) = Loaded(load) { scouts ->
    val doer = rememberDoer(client)
    var deleting by remember { mutableStateOf<Project?>(null) }
    if (scouts.isEmpty()) return@Loaded Nothing("No retired scouts")
    PageBody {
        for (scout in scouts) Group {
            Row(Modifier.fillMaxWidth().padding(16.dp, 12.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically) {
                Buddy(scout.look, Mood.Asleep, 38.dp, moving = false)
                Column(Modifier.weight(1f)) {
                    Text(scout.task, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
                    if (scout.look.name.isNotEmpty()) Text(scout.look.name, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                }
            }
            Between(inset = false)
            ActionRow("Bring back", Icons.Undo, enabled = !doer.busy) { doer.run { onOpen(client.bringBack(scout.id)) } }
            Between(inset = false)
            ActionRow("Delete for good", Icons.Trash, danger = true, enabled = !doer.busy) { deleting = scout }
        }
    }
    deleting?.let { scout ->
        Confirm(
            "Delete ${scout.name} for good?", "Its chat, threads and memory go. The folder it worked in is left alone.", "Delete", onClose = { deleting = null },
        ) {
            doer.run {
                val kept = client.deleteForGood(scout.id)
                load.value = scouts.filterNot { it.id == scout.id }
                kept.firstOrNull()?.let(client::toast)
            }
        }
    }
}
