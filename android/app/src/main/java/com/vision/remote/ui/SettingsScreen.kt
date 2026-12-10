package com.vision.remote.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.BuildConfig
import com.vision.remote.net.Pairing
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link

/** The computers this phone is paired with, and whether the one in use and the app still fit each other. */
@Composable
fun SettingsScreen(client: VisionClient, status: VisionClient.Status, onPair: () -> Unit, onBack: () -> Unit) {
    var removing by remember { mutableStateOf<Pairing?>(null) }
    BackHandler(onBack = onBack)
    Column(
        Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(onBack) { Icon(Icons.Back, "Back") }
            Text("Settings", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
        }
        status.staleness?.let {
            Column(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.primaryContainer).padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Text(it.title, fontWeight = FontWeight.SemiBold)
                Markdown(it.detail)
            }
        }
        Text("Computers", Modifier.padding(start = 8.dp, top = 12.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
        for (pairing in status.paired) {
            val here = pairing.id == status.current?.id
            Row(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerHigh)
                    .selectable(here, role = Role.RadioButton) { client.switchTo(pairing.id) }.padding(start = 16.dp, top = 8.dp, bottom = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text(pairing.name, fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    val link = when (status.link) {
                        Link.Online -> "Connected"
                        Link.Connecting -> "Connecting…"
                        Link.Offline -> "Not connected"
                        Link.Rejected -> "Access key rejected: pair again"
                    }
                    Text(
                        if (here) link else pairing.url, style = MaterialTheme.typography.bodySmall, maxLines = 1,
                        overflow = TextOverflow.Ellipsis, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                if (here) Icon(Icons.Check, "In use", Modifier.size(20.dp), tint = MaterialTheme.colorScheme.primary)
                IconButton({ removing = pairing }) { Icon(Icons.Close, "Unpair ${pairing.name}", Modifier.size(18.dp)) }
            }
        }
        TextButton(onPair) { Text("Pair another computer") }
        Text(
            "Vision for Android ${BuildConfig.VERSION_NAME}", Modifier.padding(8.dp), style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
    removing?.let { pairing ->
        AlertDialog(
            { removing = null },
            confirmButton = {
                TextButton({
                    client.unpair(pairing.id)
                    removing = null
                }) { Text("Unpair") }
            },
            dismissButton = { TextButton({ removing = null }) { Text("Cancel") } },
            title = { Text("Unpair ${pairing.name}?") },
            text = { Text("Its chats stay on the computer. Scan its code again to come back.") },
        )
    }
}
