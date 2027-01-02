package com.vision.remote.ui

import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.BuildConfig
import com.vision.remote.core.MemoryFile
import com.vision.remote.core.ModelCatalogue
import com.vision.remote.core.ScheduledTask
import com.vision.remote.core.Staleness
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import com.vision.remote.voice.Aloud

/** A page of this sheet, and the one it was opened from: null is Settings itself. */
private sealed class Behind(val title: String, val from: Behind? = null) {
    data object Addresses : Behind("Addresses")
    data object NewAddress : Behind("Add Vision", Addresses)
    data object Conductor : Behind("Conductor", Addresses)
    data object Updates : Behind("Updates on jobs")
    data object Notices : Behind("Notifications")
    data object Models : Behind("Models on this phone")
    data object Memory : Behind("Memory")
    class Facts(val file: MemoryFile) : Behind(file.title, Memory)
    data object Permissions : Behind("Permissions")
    data object Accounts : Behind("Accounts")
    data object VoiceSetup : Behind("Voice")
    data object Voices : Behind("Voice")

    // Not in Settings: opened on their own, from the drawer or a widget.
    data object Library : Behind("Library")
    data object Usage : Behind("Usage")

    // In Settings, and opened on its own from a widget.
    data object ComingUp : Behind("Coming up")
    class Task(val task: ScheduledTask) : Behind(if (task.isNew) "New reminder" else if (task.isReminder) "Edit reminder" else "Edit task", ComingUp)

    val depth: Int get() = 1 + (from?.depth ?: 0)
}

/** The iPhone's Settings, row for row, and Permissions; or one of the pages that stand alone, when `start` is one. */
@Composable
fun SettingsSheet(client: VisionClient, status: VisionClient.Status, aloud: Aloud, start: Page, onClose: () -> Unit) {
    val first = remember {
        when (start) {
            Page.Library -> Behind.Library
            Page.Usage -> Behind.Usage
            Page.ComingUp -> Behind.ComingUp
            Page.Models -> Behind.Models
            Page.Accounts -> Behind.Accounts
            else -> null
        }
    }
    var page by remember { mutableStateOf<Behind?>(first) }
    val scroll = rememberScrollState()
    val online = status.link == Link.Online
    // Asked for here, so they are still there on the way back from a page.
    val defaults = rememberLoad(status.current?.id, online) { client.defaults() }
    val version = rememberLoad(status.current?.id, online) { client.version() }
    val speech = rememberSpeech(client, status.current?.id, online)
    // The voice's row stays for the sound check until Settings closes.
    DisposableEffect(Unit) { onDispose { client.voiceSeen() } }
    Sheet(page?.title ?: "Settings", onClose, onBack = page?.takeIf { it != first }?.let { { page = it.from } }) {
        Slides(page, { it?.depth ?: 0 }, { it?.title.orEmpty() }) { at ->
            when (at) {
                null -> Main(client, status, defaults, speech, version.value.orEmpty(), scroll) { page = it }
                Behind.Addresses -> AddressesPage(client, status, { page = Behind.Conductor }) { page = Behind.NewAddress }
                Behind.Conductor -> ConductorComputers(client, status)
                Behind.Updates -> JobUpdatesPage(client)
                Behind.Notices -> NoticesPage()
                Behind.NewAddress -> NewAddressPage(client) { page = Behind.Addresses }
                Behind.Models -> PhoneModelsPage(client.phone)
                Behind.Memory -> MemoryPage(client) { page = Behind.Facts(it) }
                is Behind.Facts -> FactsPage(client, at.file)
                Behind.Permissions -> PermissionsPage(client)
                Behind.Accounts -> AccountsPage(client)
                Behind.VoiceSetup -> VoicePage(client, status, aloud)
                Behind.Voices -> VoicesPage(client, aloud, speech.voices)
                Behind.Library -> LibraryPage(client)
                Behind.Usage -> UsagePage(client)
                Behind.ComingUp -> ComingUpPage(client) { page = Behind.Task(it) }
                is Behind.Task -> {
                    val chats by client.talk.state.collectAsStateWithLifecycle()
                    val chat = chats.active?.takeIf { !it.onPhone && !it.isElsewhere }
                    TaskPage(client, at.task, chat, chat?.let(chats::name).orEmpty()) { page = Behind.ComingUp }
                }
            }
        }
    }
}

@Composable
private fun Main(
    client: VisionClient, status: VisionClient.Status, defaults: Load<ModelCatalogue>, speech: Speech, version: String, scroll: ScrollState,
    onOpen: (Behind) -> Unit,
) {
    val setup by client.voiceSetup.collectAsStateWithLifecycle()
    val isNew by client.voiceIsNew.collectAsStateWithLifecycle()
    val updates = client.conductor.board.collectAsStateWithLifecycle().value.state?.updates  // null from a Vision whose jobs say nothing on the way
    val online = status.link == Link.Online
    LaunchedEffect(online) { if (online) client.refreshVoiceSetup() }
    val missing = setup?.let { it.state != "ready" } ?: false
    Column(
        Modifier.fillMaxSize().verticalScroll(scroll).padding(horizontal = 16.dp).navigationBarsPadding(),
        Arrangement.spacedBy(34.dp), Alignment.CenterHorizontally,
    ) {
        Column(Modifier.padding(top = 36.dp, bottom = 4.dp), Arrangement.spacedBy(13.dp), Alignment.CenterHorizontally) {
            Scout(Mood.of(status.link), 77.dp)
            Text("Vision", style = MaterialTheme.typography.titleLarge)
            if (status.current == null) Text("Not paired yet", color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
        }
        Group {
            TileRow(Icons.Globe, Tint.Blue.colour, status.current?.name ?: "Not connected", onClick = { onOpen(Behind.Addresses) }) {
                ConnectionLight(status)
                Onward()
            }
        }
        Group {
            if (status.current != null) {
                PageRow(Icons.Bell, Tint.Pink.colour, "Notifications", noticesState()) { onOpen(Behind.Notices) }
                Between()
            }
            TileRow(Icons.Phone, Tint.Indigo.colour, "Models on this phone", onClick = { onOpen(Behind.Models) }) { Onward() }
        }
        status.staleness?.takeIf { online }?.let { Drift(it) }
        if (online) Group {
            TileRow(Icons.Brain, Tint.Pink.colour, "Memory", onClick = { onOpen(Behind.Memory) }) { Onward() }
            Between()
            TileRow(Icons.Shield, Tint.Gray.colour, "Permissions", onClick = { onOpen(Behind.Permissions) }) { Onward() }
            Between()
            // A Vision from before accounts names no provider on its tabs, and has no list to give.
            if (defaults.value?.tabs.orEmpty().any { it.provider != null }) {
                TileRow(Icons.People, Tint.Blue.colour, "Accounts", onClick = { onOpen(Behind.Accounts) }) { Onward() }
                Between()
            }
            TileRow(Icons.Clock, Tint.Orange.colour, "Coming up", onClick = { onOpen(Behind.ComingUp) }) { Onward() }
            updates?.let {
                Between()
                PageRow(Icons.Conductor, Tint.Purple.colour, "Updates on jobs", it.label) { onOpen(Behind.Updates) }
            }
        }
        // Until the computer has its voice, the way to give it one. It outlasts the computer's restart.
        setup?.takeIf { isNew || it.underway || (online && missing) }?.let {
            Group { TileRow(Icons.Waveform, Tint.Indigo.colour, "Set up voice", AnnotatedString(it.summary), onClick = { onOpen(Behind.VoiceSetup) }) { Onward() } }
        }
        if (online) {
            val rows = (if (missing) emptyList() else speechRows(client, speech) { onOpen(Behind.Voices) }) + defaultRows(client, defaults)
            if (rows.isNotEmpty()) Group {
                rows.forEachIndexed { i, row ->
                    if (i > 0) Between()
                    row()
                }
            }
        }
        // What writes dictation down, kept on the phone for every computer.
        val listening = client.phone.listening
        if (status.current != null && (listening.possible || listening.dictation)) Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Group {
                MenuRow(
                    Icons.Mic, Tint.Orange.colour, "Transcription", listOf("" to listOf("" to "Whisper", "phone" to "This phone")), if (listening.dictation) "phone" else "",
                ) { listening.dictate(here = it == "phone") }
            }
            Note(
                if (listening.dictation) "Dictation is written down on this phone, and the recording never leaves it. Calls with your computer still use Whisper."
                else "Whisper writes dictation down on the connected computer.",
            )
        }
        val versions = listOf("App ${BuildConfig.VERSION_NAME}", if (version.isEmpty()) "" else "Vision $version").filter(String::isNotEmpty)
        Text(
            versions.joinToString(" · "), Modifier.padding(bottom = 24.dp), textAlign = TextAlign.Center,
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

/** The app and the computer's Vision don't fit, or an update waits there. */
@Composable
private fun Drift(now: Staleness) = Group {
    val update = now is Staleness.Update
    Row(Modifier.fillMaxWidth().heightIn(min = 51.dp).padding(16.dp, 11.dp), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
        Icon(if (update) Icons.Download else Icons.Warning, null, Modifier.padding(horizontal = 3.dp).size(23.dp), tint = (if (update) Tint.Blue else Tint.Orange).colour)
        Column {
            Text(now.title, style = MaterialTheme.typography.bodyLarge)
            Text(coded(now.detail), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
        }
    }
}

/** The model and effort every new chat starts on. Chats already open keep their own. */
@Composable
private fun defaultRows(client: VisionClient, defaults: Load<ModelCatalogue>): List<@Composable () -> Unit> {
    val doer = rememberDoer(client)
    val now = defaults.value ?: return emptyList()
    fun save(model: String, effort: String) = doer.run("Couldn't save the default") { defaults.value = client.saveDefaults(mapOf("model" to model, "effort" to effort)) }
    return buildList {
        add {
            MenuRow(
                Icons.Stars, Tint.Purple.colour, "Default model",
                now.tabs.filter { it.models.isNotEmpty() }.map { tab -> tab.name to tab.models.map { it.id to it.label } }, now.current, !doer.busy,
            ) { save(it, now.effort) }
        }
        if (now.efforts.any { it.id.isNotEmpty() }) add {
            MenuRow(
                Icons.Dial, Tint.Teal.colour, "Default effort", listOf("" to now.efforts.map { it.id to Picker.title(it.id) }), now.effort, !doer.busy,
            ) { save(now.current, it) }
        }
    }
}
