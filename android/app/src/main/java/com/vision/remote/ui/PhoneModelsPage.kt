package com.vision.remote.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.RequestMultiplePermissions
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.background
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.ModelCheck
import com.vision.remote.core.PhoneModel
import com.vision.remote.core.fileSize
import com.vision.remote.phone.Actions
import com.vision.remote.phone.Asking
import com.vision.remote.phone.Models
import com.vision.remote.phone.Phone
import java.io.IOException
import kotlinx.coroutines.launch

/** The models on the phone itself: the ones there are, the ones there could be, and which a new chat uses. */
@Composable
fun PhoneModelsPage(phone: Phone) = PageBody {
    val all by phone.models.all.collectAsStateWithLifecycle()
    val usual by phone.models.usual.collectAsStateWithLifecycle()
    var adding by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf<Models.Entry?>(null) }
    val used by produceState(0L, all) { value = phone.models.used() }
    Text(
        "Chat with a model that runs on this phone. It needs no computer and no signal, and what you say stays here. Pick one in a new chat's model menu.",
        Modifier.padding(horizontal = 16.dp), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
    )
    if (!Models.possible) return@PageBody Nothing("Not on this phone", "The models need a phone with a 64-bit processor and system.")
    @Composable
    fun rows(of: List<Models.Entry>) = of.forEachIndexed { i, entry ->
        if (i > 0) Between(inset = false)
        ModelRow(phone, entry, usual == entry.model.id) { deleting = entry }
    }
    val (own, suggested) = all.partition(Models.Entry::added)
    Group { rows(suggested) }
    Note("They come from Hugging Face, over Wi-Fi, and carry on with Vision shut.${if (used > 0) " Using ${fileSize(used)}." else ""}")
    Heading("Your models")
    Group {
        rows(own)
        if (own.isNotEmpty()) Between(inset = false)
        ActionRow("Add a model", Icons.Add) { adding = true }
    }
    Note("Any text model on Hugging Face in LiteRT-LM form, by its name or link. litert-community has most of them.")
    Music(phone)
    if (adding) AddModel(phone) { adding = false }
    deleting?.let { entry ->
        Confirm("Delete ${entry.model.label}?", "It frees ${entry.model.size}. Chats that used it stay: download it again to carry on.", "Delete", onClose = { deleting = null }) { phone.delete(entry) }
    }
}

@Composable
private fun ModelRow(phone: Phone, entry: Models.Entry, usual: Boolean, onDelete: () -> Unit) {
    val model = entry.model
    val models = phone.models
    val panes = LocalPanes.current
    var menu by remember { mutableStateOf(false) }
    Box {
        Row(
            Modifier.fillMaxWidth().press(label = if (entry.ready) "Use or delete" else if (entry.got != null) "Stop the download" else "Download", sink = 0.98f) {
                if (entry.ready || entry.failed) menu = true else if (entry.got != null) models.cancel(model) else models.download(model)
            }.heightIn(min = 60.dp).padding(16.dp, 10.dp),
            Arrangement.spacedBy(14.dp), Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f), Arrangement.spacedBy(2.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(model.label, Modifier.weight(1f, fill = false), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
                    if (usual) Text(
                        "Default", Modifier.clip(CircleShape).background(MaterialTheme.colorScheme.primary.copy(alpha = 0.15f)).padding(horizontal = 8.dp, vertical = 2.dp),
                        color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelSmall,
                    )
                }
                Text(says(entry, models.fits(model)), color = if (entry.failed) panes.red else MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                entry.got?.let { got -> LinearProgressIndicator({ got }, Modifier.padding(top = 6.dp).fillMaxWidth(), trackColor = panes.fill) }
            }
            val (icon, ink) = when {
                entry.ready -> Icons.Done to panes.green
                entry.got != null -> Icons.Failed to MaterialTheme.colorScheme.onSurfaceVariant
                entry.failed -> Icons.Retry to MaterialTheme.colorScheme.primary
                else -> Icons.Download to MaterialTheme.colorScheme.primary
            }
            Icon(icon, if (entry.ready) "Ready" else null, Modifier.size(24.dp), tint = ink)
        }
        Choices(menu, { menu = false }) {
            if (entry.ready && !usual) Choice("Use for new chats", Icons.Check) {
                menu = false
                models.prefer(model)
            }
            if (entry.failed) Choice("Try again", Icons.Retry) {
                menu = false
                models.download(model)
            }
            if (entry.ready || entry.added) Choice(if (entry.ready) "Delete" else "Take off the list", Icons.Trash, danger = true) {
                menu = false
                if (entry.ready) onDelete() else models.delete(model)
            }
        }
    }
}

private fun says(entry: Models.Entry, fits: Boolean): String {
    val model: PhoneModel = entry.model
    val got = entry.got
    return when {
        entry.failed -> entry.note
        got != null -> entry.note.ifEmpty { "Downloading" } + ", ${(got * 100).toInt()}% of ${model.size}"
        else -> "${model.blurb} ${model.size}.${if (fits) "" else " May be too big for this phone."}"
    }
}

/** Which app plays music when a model is asked to. */
@Composable
private fun Music(phone: Phone) {
    val context = LocalContext.current
    val players = remember { Actions.players(context) }
    if (players.size < 2) return
    var now by remember { mutableStateOf(phone.models.musicApp.orEmpty()) }
    Heading("Music")
    Group {
        DropRow("Music app", listOf("" to "The phone's choice") + players, now.takeIf { p -> players.any { it.first == p } }.orEmpty()) {
            now = it
            phone.models.musicApp = it.ifEmpty { null }
        }
    }
    Note("The one a model asks when you say \"Play…\".")
}

/** A name or link, looked at before anything downloads. */
@Composable
private fun AddModel(phone: Phone, onClose: () -> Unit) {
    val words = rememberTextFieldState()
    val typing = remember { FocusRequester() }
    val scope = rememberCoroutineScope()
    var checking by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(Unit) { typing.requestFocus() }
    AlertDialog(
        onClose, containerColor = LocalPanes.current.group, shape = RoundedCornerShape(28.dp),
        confirmButton = {
            if (checking) CircularProgressIndicator(Modifier.padding(12.dp).size(22.dp), strokeWidth = 2.5.dp)
            else TextButton({
                checking = true
                scope.launch {
                    problem = try {
                        phone.models.add(words.text.toString())
                        onClose()
                        null
                    } catch (e: ModelCheck.Refusal) {
                        e.message
                    } catch (e: IOException) {
                        e.message
                    }
                    checking = false
                }
            }, enabled = words.text.isNotBlank()) { Text("Add") }
        },
        dismissButton = { TextButton(onClose) { Text("Cancel") } },
        title = { Text("Add a model", style = MaterialTheme.typography.titleMedium) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                WordsField(
                    words, "litert-community/Qwen3-0.6B", Modifier.clip(RoundedCornerShape(16.dp)).background(LocalPanes.current.fill).focusRequester(typing), 1..3, plain = true,
                )
                Text(
                    problem ?: "Its name on Hugging Face, or its link. Vision checks that it can run it, then downloads it.",
                    color = if (problem == null) MaterialTheme.colorScheme.onSurfaceVariant else LocalPanes.current.red, style = MaterialTheme.typography.bodySmall,
                )
            }
        },
    )
}

/** Puts the phone's own question up when a tool needs to be let in somewhere. */
@Composable
fun AskFor(asking: Asking) {
    val ask by asking.wanted.collectAsStateWithLifecycle()
    val allow = rememberLauncherForActivityResult(RequestMultiplePermissions()) { asking.wanted.value?.answer?.complete(Unit) }
    LaunchedEffect(ask) {
        val now = ask ?: return@LaunchedEffect
        if (now.asked) return@LaunchedEffect  // the screen was turned while it was up
        now.asked = true
        allow.launch(now.permissions.toTypedArray())
    }
}
