package com.vision.remote.ui

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.BuildConfig
import com.vision.remote.core.MemoryFile
import com.vision.remote.core.ModelCatalogue
import com.vision.remote.core.ScheduledTask
import com.vision.remote.net.Pairing
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link

/** A page behind Settings, and the one it was opened from: null is Settings itself. */
private sealed class Behind(val title: String, val from: Behind? = null) {
    data object Library : Behind("Library")
    data object Memory : Behind("Memory")
    class Facts(val file: MemoryFile) : Behind(file.title, Memory)
    data object ComingUp : Behind("Coming up")
    class Task(val task: ScheduledTask) : Behind(if (task.isReminder) "Edit reminder" else "Edit task", ComingUp)
    data object Usage : Behind("Usage")
    data object Permissions : Behind("Permissions")
    data object Model : Behind("New chats' model")
    data object Folder : Behind("New chats' folder")

    val depth: Int get() = 1 + (from?.depth ?: 0)
}

private typealias Changes = Map<String, String>

/** The computers this phone is paired with, and the pages about the one in use. */
@Composable
fun SettingsSheet(client: VisionClient, status: VisionClient.Status, onPair: () -> Unit, onClose: () -> Unit) {
    var page by remember { mutableStateOf<Behind?>(null) }
    val scroll = rememberScrollState()
    val online = status.link == Link.Online
    // Asked for here, so they are still there on the way back from a page.
    val defaults = rememberLoad(status.current?.id, online) { client.defaults() }
    val version = rememberLoad(status.current?.id, online) { client.version() }
    val doer = rememberDoer(client)
    val save: (Changes) -> Unit = { changes -> doer.run { defaults.value = client.saveDefaults(changes) } }
    Sheet(page?.title ?: "Settings", onClose, onBack = page?.let { { page = it.from } }) {
        AnimatedContent(
            page, Modifier.weight(1f),
            transitionSpec = {
                val way = if ((targetState?.depth ?: 0) >= (initialState?.depth ?: 0)) 1 else -1
                (slideInHorizontally { way * it / 4 } + fadeIn()) togetherWith (slideOutHorizontally { -way * it / 4 } + fadeOut())
            },
            label = "page",
        ) { at ->
            when (at) {
                null -> Main(client, status, defaults.value, version.value.orEmpty(), scroll, doer.busy, onPair, save) { page = it }
                Behind.Library -> LibraryPage(client)
                Behind.Memory -> MemoryPage(client) { page = Behind.Facts(it) }
                is Behind.Facts -> FactsPage(client, at.file)
                Behind.ComingUp -> ComingUpPage(client) { page = Behind.Task(it) }
                is Behind.Task -> TaskPage(client, at.task) { page = Behind.ComingUp }
                Behind.Usage -> UsagePage(client)
                Behind.Permissions -> PermissionsPage(client)
                Behind.Model -> ModelPage(defaults.value) { model ->
                    save(mapOf("model" to model, "effort" to defaults.value?.effort.orEmpty()))
                    page = null
                }
                Behind.Folder -> Column(Modifier.fillMaxSize()) {
                    FolderPicker(client, "Start new chats here") {
                        save(mapOf("workdir" to it.path))
                        page = null
                    }
                }
            }
        }
    }
}

@Composable
private fun Main(
    client: VisionClient, status: VisionClient.Status, defaults: ModelCatalogue?, version: String, scroll: ScrollState, saving: Boolean,
    onPair: () -> Unit, onSave: (Changes) -> Unit, onOpen: (Behind) -> Unit,
) {
    var removing by remember { mutableStateOf<Pairing?>(null) }
    Column(
        Modifier.fillMaxSize().verticalScroll(scroll).padding(horizontal = 16.dp).navigationBarsPadding(),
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
            PageRow(Icons.Scan, Color(0xFF6E7BFF), "Pair another computer", way = null, onClick = onPair)
        }
        if (status.link == Link.Online) {
            Group {
                PageRow(Icons.Photo, Color(0xFFFF9230), "Library") { onOpen(Behind.Library) }
                Between()
                PageRow(Icons.Clock, Color(0xFF34B8C9), "Coming up") { onOpen(Behind.ComingUp) }
                Between()
                PageRow(Icons.Book, Color(0xFFFF4F79), "Memory") { onOpen(Behind.Memory) }
                Between()
                PageRow(Icons.Gauge, Color(0xFF34C759), "Usage") { onOpen(Behind.Usage) }
                Between()
                PageRow(Icons.Shield, Color(0xFF8E8E93), "Permissions") { onOpen(Behind.Permissions) }
            }
            if (defaults != null) Column {
                Heading("New chats")
                Defaults(defaults, saving, onSave, onOpen)
            }
        }
        val versions = listOf("App ${BuildConfig.VERSION_NAME}", if (version.isEmpty()) "" else "Vision $version").filter(String::isNotEmpty)
        Text(
            versions.joinToString(" · "), Modifier.padding(bottom = 24.dp), textAlign = TextAlign.Center,
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
    removing?.let { pairing ->
        Confirm("Unpair ${pairing.name}?", "Its chats stay on the computer. Scan its code again to come back.", "Unpair", onClose = { removing = null }) {
            client.unpair(pairing.id)
        }
    }
}

/** What a new chat starts with. Chats already open keep their own. */
@Composable
private fun Defaults(now: ModelCatalogue, saving: Boolean, onSave: (Changes) -> Unit, onOpen: (Behind) -> Unit) = Group {
    PageRow(Icons.Sparkles, Color(0xFFAF52DE), "Model", now.label(now.current) ?: now.current, !saving) { onOpen(Behind.Model) }
    if (now.efforts.any { it.id.isNotEmpty() }) {
        Between()
        MenuRow(Icons.Gauge, Color(0xFF30B0C7), "Effort", now.efforts.map { it.id to Picker.title(it.id) }, now.effort, !saving) {
            onSave(mapOf("model" to now.current, "effort" to it))
        }
    }
    if (now.folder.isNotEmpty()) {
        Between()
        PageRow(Icons.Folder, Color(0xFF1793FF), "Folder", now.folder, !saving) { onOpen(Behind.Folder) }
    }
    if (now.mode.isNotEmpty()) {
        Between()
        MenuRow(Icons.Plan, Color(0xFF34C759), "Mode", listOf("auto" to "Auto", "plan" to "Plan"), now.mode, !saving) { onSave(mapOf("mode" to it)) }
    }
}

/** A row whose few values drop down from it. */
@Composable
private fun MenuRow(
    icon: ImageVector, colour: Color, label: String, values: List<Pair<String, String>>, now: String, enabled: Boolean,
    onPick: (String) -> Unit,
) {
    var open by remember { mutableStateOf(false) }
    Box(Modifier.fillMaxWidth()) {
        PageRow(icon, colour, label, values.firstOrNull { it.first == now }?.second ?: now, enabled, Icons.Down) { open = true }
        Box(Modifier.align(Alignment.BottomEnd)) {
            Choices(open, { open = false }) {
                for ((id, name) in values) Choice(name, if (id == now) Icons.Check else null) {
                    open = false
                    if (id != now) onPick(id)
                }
            }
        }
    }
}

@Composable
private fun ModelPage(list: ModelCatalogue?, onPick: (String) -> Unit) = PageBody(0.dp) {
    for (provider in list?.tabs.orEmpty().filter { it.models.isNotEmpty() }) {
        Heading(provider.name)
        Group {
            provider.models.forEachIndexed { i, model ->
                if (i > 0) Between(inset = false)
                Row(
                    Modifier.fillMaxWidth().press(sink = 0.98f) { onPick(model.id) }.heightIn(min = 51.dp).padding(16.dp, 8.dp),
                    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
                ) {
                    Column(Modifier.weight(1f)) {
                        Text(model.label, style = MaterialTheme.typography.bodyLarge)
                        if (model.description.isNotEmpty()) Text(
                            model.description, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    if (model.id == list?.current) Icon(Icons.Check, "Picked", Modifier.size(18.dp), tint = MaterialTheme.colorScheme.primary)
                }
            }
        }
    }
}

/** One computer: what can be done with it is a tap away. `link` is null for one not in use. */
@Composable
private fun Computer(pairing: Pairing, link: Link?, onUse: () -> Unit, onRemove: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    val panes = LocalPanes.current
    Box {
        Row(
            Modifier.fillMaxWidth().press(label = "Use or unpair", sink = 0.98f) { menu = true }.padding(horizontal = 16.dp, vertical = 11.dp).height(29.dp),
            Arrangement.spacedBy(16.dp), Alignment.CenterVertically,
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
    Between()
}
