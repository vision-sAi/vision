package com.vision.remote.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.text.AnnotatedString
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.ConductorWords
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.ContextCompat
import com.vision.remote.core.Address
import com.vision.remote.core.PairingCode
import com.vision.remote.net.Pairing
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import kotlinx.coroutines.launch

/** The connection as a small light: green when connected, orange when it can't get through. */
@Composable
fun ConnectionLight(status: VisionClient.Status) = when {
    status.link == Link.Online -> Light(LocalPanes.current.green, "Connected")
    status.link == Link.Rejected || status.trouble != null -> Light(Tint.Orange.colour, "Can't reach it")
    status.link == Link.Connecting -> Light(null, "Connecting")
    else -> Light(MaterialTheme.colorScheme.onSurfaceVariant, "Not connected")
}

/** Every Vision this phone has paired with: tap one to switch to it, hold it to rename or remove it, or add another. */
@Composable
fun AddressesPage(client: VisionClient, status: VisionClient.Status, onConductor: () -> Unit, onType: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var scanning by remember { mutableStateOf(false) }
    var checking by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf<String?>(null) }
    var removing by remember { mutableStateOf<Pairing?>(null) }
    var renaming by remember { mutableStateOf<Pairing?>(null) }
    val camera = rememberLauncherForActivityResult(RequestPermission()) { allowed ->
        if (allowed) scanning = true
        else problem = "Vision can't use the camera. Allow it in the phone's settings, or type the address instead."
    }
    PageBody(0.dp) {
        if (status.paired.isNotEmpty()) {
            Heading("Saved")
            Group {
                status.paired.forEachIndexed { i, saved ->
                    if (i > 0) Between(inset = false)
                    Saved(saved, status.takeIf { saved.id == status.current?.id }, onRename = { renaming = saved }, onRemove = { removing = saved }) {
                        problem = null
                        client.switchTo(saved.id)
                    }
                }
            }
        }
        val conductor = client.conductor.board.collectAsStateWithLifecycle().value.state
        if (conductor?.home != null && (conductor.isShared || status.others.isNotEmpty())) {
            Group(Modifier.padding(top = 28.dp)) {
                val about = if (conductor.isShared) "Works on ${ConductorWords.and(conductor.computers.map { it.name })}" else "One for each computer"
                TileRow(Icons.Conductor, Tint.Purple.colour, "Conductor", AnnotatedString(about), onClick = onConductor) { Onward() }
            }
            if (!conductor.isShared) Box(Modifier.padding(top = 8.dp)) { Note("Link your computers and they share one Conductor, which can work on all of them.") }
        }
        Heading(if (status.paired.isEmpty()) "Add a Vision" else "Add another")
        Group {
            TileRow(Icons.Scan, Tint.Indigo.colour, "Scan pairing code", enabled = !checking, onClick = {
                problem = null
                val allowed = ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
                if (allowed) scanning = true else camera.launch(Manifest.permission.CAMERA)
            }) { if (checking) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp) }
            Between()
            TileRow(Icons.Keyboard, Tint.Gray.colour, "Enter address manually", onClick = onType) { Onward() }
            problem?.let {
                Between()
                Box(Modifier.padding(16.dp, 12.dp)) { Problem(it) }
            }
        }
    }
    AsksForOneConductor(client, status, onConductor)
    DisposableEffect(Unit) { onDispose(client.conductor::askedAboutAdded) }  // later it would come out of nowhere
    if (scanning) Dialog({ scanning = false }, DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        Scanner(onClose = { scanning = false }) { payload ->
            scanning = false
            val code = PairingCode.parse(payload)
            problem = if (code == null) "That isn't a Vision pairing code. Scan the one `vision serve` shows." else Address.problem(code.url)
            if (code != null && problem == null) {
                checking = true
                scope.launch { try { problem = client.pair(code) } finally { checking = false } }
            }
        }
    }
    removing?.let { saved ->
        val safe = "Your chats stay safe on the computer running Vision."
        Confirm("Remove ${saved.name}?", if (saved.id == status.current?.id) "You'll be disconnected. $safe" else safe, "Remove", onClose = { removing = null }) {
            problem = null
            client.unpair(saved.id)
        }
    }
    renaming?.let { saved ->
        WordsDialog("Rename", "", saved.name, "Name", "Save", lines = 1..1, blank = true, onClose = { renaming = null }) { client.rename(saved.id, it) }
    }
}

/** A saved address: its name over its host. `status` is the connection's, for the one in use alone. */
@Composable
private fun Saved(saved: Pairing, status: VisionClient.Status?, onRename: () -> Unit, onRemove: () -> Unit, onUse: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Box {
        Row(
            Modifier.fillMaxWidth().combinedClickable(
                onClickLabel = if (status == null) "Use this one" else null, onLongClickLabel = "Rename or remove", onLongClick = { menu = true },
            ) { if (status == null) onUse() }.heightIn(min = 51.dp).padding(16.dp, 8.dp),
            Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
        ) {
            Box(Modifier.size(14.dp)) { if (status != null) ConnectionLight(status) }
            Column(Modifier.weight(1f)) {
                Text(saved.name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
                Text(Address.host(saved.url) ?: saved.url, color = quiet, maxLines = 1, overflow = TextOverflow.MiddleEllipsis, style = MaterialTheme.typography.bodySmall)
            }
            if (status != null) Text("Selected", color = quiet, style = MaterialTheme.typography.bodyLarge)
        }
        Choices(menu, { menu = false }) {
            Choice("Rename", Icons.Edit) {
                menu = false
                onRename()
            }
            Choice("Remove", Icons.Trash, danger = true) {
                menu = false
                onRemove()
            }
        }
    }
}

/** An address and access key typed by hand: saved with the others, and only the first one connects. */
@Composable
fun NewAddressPage(client: VisionClient, onSaved: () -> Unit) {
    val scope = rememberCoroutineScope()
    val address = rememberTextFieldState()
    val key = remember { TextFieldState() }  // a secret: not kept in the saved state
    var checking by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf<String?>(null) }
    PageBody(0.dp) {
        Heading("Address")
        Group { WordsField(address, "https://vision.example.com", plain = true, keyboard = KeyboardType.Uri) }
        Heading("Access key")
        Group { WordsField(key, "Access key", style = MaterialTheme.typography.bodyLarge.copy(fontFamily = FontFamily.Monospace), plain = true, keyboard = KeyboardType.Password) }
        problem?.let { Box(Modifier.padding(16.dp, 12.dp)) { Problem(it) } }
        Box(Modifier.padding(top = 28.dp)) {
            BigButton(if (checking) "Connecting…" else "Save", enabled = !checking && address.text.isNotBlank() && key.text.isNotBlank()) {
                checking = true
                scope.launch {
                    val code = PairingCode(address.text.trim().toString(), key.text.trim().toString(), null, null)
                    try { problem = client.keep(code) } finally { checking = false }
                    if (problem == null) onSaved()
                }
            }
        }
    }
}
