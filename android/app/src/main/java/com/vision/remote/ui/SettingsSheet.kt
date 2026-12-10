package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.BuildConfig
import com.vision.remote.net.Pairing
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import kotlinx.coroutines.launch

/** The computers this phone is paired with, and whether the one in use and the app still fit each other. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsSheet(client: VisionClient, status: VisionClient.Status, onPair: () -> Unit, onClose: () -> Unit) {
    var removing by remember { mutableStateOf<Pairing?>(null) }
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val scope = rememberCoroutineScope()
    val panes = LocalPanes.current
    ModalBottomSheet(onClose, sheetState = sheet, containerColor = panes.sheet, shape = RoundedCornerShape(topStart = 36.dp, topEnd = 36.dp), dragHandle = null) {
        Box(Modifier.fillMaxWidth().padding(16.dp), Alignment.Center) {
            Text("Settings", Modifier.semantics { heading() }, style = MaterialTheme.typography.titleSmall)
            Box(
                Modifier.align(Alignment.CenterEnd).press {
                    scope.launch { sheet.hide() }.invokeOnCompletion { onClose() }
                }.height(42.dp).clip(CircleShape).background(panes.fill).padding(horizontal = 17.dp),
                Alignment.Center,
            ) { Text("Done", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.bodyLarge) }
        }
        Column(
            Modifier.fillMaxHeight(0.94f).fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).navigationBarsPadding(),
            Arrangement.spacedBy(28.dp), Alignment.CenterHorizontally,
        ) {
            Column(Modifier.padding(top = 18.dp), Arrangement.spacedBy(10.dp), Alignment.CenterHorizontally) {
                Scout(Mood.of(status.link), 77.dp)
                Text("Vision", style = MaterialTheme.typography.titleLarge)
            }
            status.staleness?.let {
                Group {
                    Column(Modifier.padding(16.dp), Arrangement.spacedBy(4.dp)) {
                        Text(it.title, style = MaterialTheme.typography.titleSmall)
                        Markdown(it.detail)
                    }
                }
            }
            Group {
                for (pairing in status.paired) Computer(
                    pairing, status.link.takeIf { pairing.id == status.current?.id }, onUse = { client.switchTo(pairing.id) }, onRemove = { removing = pairing },
                )
                Row(Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onPair).line(), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
                    Tile(Icons.Scan, Color(0xFF6E7BFF))
                    Text("Pair another computer", style = MaterialTheme.typography.bodyLarge)
                }
            }
            Text(
                "App ${BuildConfig.VERSION_NAME}", Modifier.padding(bottom = 24.dp), textAlign = TextAlign.Center,
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
    removing?.let { pairing ->
        AlertDialog(
            { removing = null }, containerColor = panes.group, shape = RoundedCornerShape(28.dp),
            confirmButton = {
                TextButton({
                    client.unpair(pairing.id)
                    removing = null
                }) { Text("Unpair", color = panes.red) }
            },
            dismissButton = { TextButton({ removing = null }) { Text("Cancel") } },
            title = { Text("Unpair ${pairing.name}?", style = MaterialTheme.typography.titleMedium) },
            text = { Text("Its chats stay on the computer. Scan its code again to come back.", style = MaterialTheme.typography.bodyMedium) },
        )
    }
}

private fun Modifier.line() = padding(horizontal = 16.dp, vertical = 11.dp).height(29.dp)

@Composable
private fun Group(rows: @Composable ColumnScope.() -> Unit) =
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(26.dp)).background(LocalPanes.current.group), content = rows)

@Composable
private fun Tile(icon: ImageVector, colour: Color) = Box(Modifier.size(29.dp).clip(RoundedCornerShape(7.dp)).background(colour), Alignment.Center) {
    Icon(icon, null, Modifier.size(18.dp), tint = Color.White)
}

/** One computer: what can be done with it is a tap away. `link` is null for one not in use. */
@Composable
private fun Computer(pairing: Pairing, link: Link?, onUse: () -> Unit, onRemove: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    val panes = LocalPanes.current
    Box {
        Row(
            Modifier.fillMaxWidth().press(label = "Use or unpair", sink = 0.98f) { menu = true }.line(), Arrangement.spacedBy(16.dp), Alignment.CenterVertically,
        ) {
            Tile(Icons.Globe, Color(0xFF1793FF))
            Text(pairing.name, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
            if (link != null) Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                val (colour, words) = when (link) {
                    Link.Online -> panes.green to ""
                    Link.Connecting -> panes.working to "Connecting"
                    Link.Offline -> panes.faint to "Not connected"
                    Link.Rejected -> panes.red to "Pair again"
                }
                if (words.isNotEmpty()) Text(words, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
                Box(Modifier.size(8.dp).clip(CircleShape).background(colour))
            }
            Icon(Icons.Right, null, Modifier.size(16.dp), tint = panes.faint)
        }
        Choices(menu, { menu = false }) {
            if (link == null) Choice("Use this computer", Icons.Check) {
                menu = false
                onUse()
            }
            Choice("Unpair", Icons.Close, danger = true) {
                menu = false
                onRemove()
            }
        }
    }
    HorizontalDivider(Modifier.padding(start = 61.dp, end = 16.dp), 0.75.dp, panes.line)
}
