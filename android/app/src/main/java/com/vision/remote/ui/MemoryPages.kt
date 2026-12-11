package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.unit.dp
import com.vision.remote.core.MemoryFact
import com.vision.remote.core.MemoryFile
import com.vision.remote.core.relative
import com.vision.remote.net.VisionClient
import java.time.ZonedDateTime

/** The files Vision remembers by: what it knows about you, in every conversation, and one for each area. */
@Composable
fun MemoryPage(client: VisionClient, onOpen: (MemoryFile) -> Unit) {
    val load = rememberLoad(client) { client.memory("") }
    Loaded(load) { page ->
        PageBody(0.dp) {
            Heading("You")
            Group { FileRow(MemoryFile("", "Part of every conversation.", null), onOpen) }
            if (page.files.isNotEmpty()) {
                Heading("Areas")
                Group {
                    page.files.forEachIndexed { i, file ->
                        if (i > 0) Between(inset = false)
                        FileRow(file, onOpen)
                    }
                }
            }
        }
    }
}

@Composable
private fun FileRow(file: MemoryFile, onOpen: (MemoryFile) -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.98f) { onOpen(file) }.heightIn(min = 58.dp).padding(16.dp, 9.dp),
    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f)) {
        Text(file.title, style = MaterialTheme.typography.bodyLarge)
        val says = file.updated?.let { "Updated ${relative(it, ZonedDateTime.now())}" } ?: file.about
        if (says.isNotEmpty()) Text(says, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
    }
    Icon(Icons.Right, null, Modifier.size(16.dp), tint = LocalPanes.current.faint)
}

/** One file's facts. A tap on one offers to copy, reword or forget it. */
@Composable
fun FactsPage(client: VisionClient, file: MemoryFile) {
    val load = rememberLoad(client, file.name) { client.memory(file.name) }
    val doer = rememberDoer(client)
    var adding by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf<MemoryFact?>(null) }
    Loaded(load) { page ->
        PageBody {
            Group { ActionRow("Remember something", Icons.Add, enabled = !doer.busy) { adding = true } }
            if (page.facts.isEmpty()) Nothing("Nothing here yet", file.about) else Group {
                page.facts.forEachIndexed { i, fact ->
                    if (i > 0) Between(inset = false)
                    FactRow(fact, onEdit = { editing = fact }) {
                        doer.run {
                            client.forget(fact, file.name)
                            load.run()
                        }
                    }
                }
            }
        }
    }
    if (adding) WordsDialog("Remember", "Filed under ${file.title}.", "", { adding = false }) { words ->
        doer.run {
            client.remember(words, file.name)
            load.run()
        }
    }
    editing?.let { fact ->
        WordsDialog("Reword", "It keeps its date.", fact.text, { editing = null }) { words ->
            doer.run {
                client.reword(fact, words, file.name)
                load.run()
            }
        }
    }
}

@Composable
private fun FactRow(fact: MemoryFact, onEdit: () -> Unit, onForget: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    val copy = rememberCopy()
    Box {
        Text(
            fact.text, Modifier.fillMaxWidth().press(label = "Copy, reword or forget", sink = 0.99f) { menu = true }.padding(16.dp, 12.dp),
            style = MaterialTheme.typography.bodyMedium,
        )
        Choices(menu, { menu = false }) {
            Choice("Copy", Icons.Copy) {
                menu = false
                copy(fact.text)
            }
            Choice("Reword", Icons.Edit) {
                menu = false
                onEdit()
            }
            Choice("Forget", Icons.Trash, danger = true) {
                menu = false
                onForget()
            }
        }
    }
}

/** Asks for a fact's words. */
@Composable
private fun WordsDialog(title: String, note: String, start: String, onClose: () -> Unit, onSave: (String) -> Unit) {
    val words = rememberTextFieldState(start)
    val typing = remember { FocusRequester() }
    LaunchedEffect(Unit) { typing.requestFocus() }
    AlertDialog(
        onClose, containerColor = LocalPanes.current.group, shape = RoundedCornerShape(28.dp),
        confirmButton = {
            TextButton({
                onClose()
                onSave(words.text.trim().toString())
            }, enabled = words.text.isNotBlank() && words.text.toString() != start) { Text("Save") }
        },
        dismissButton = { TextButton(onClose) { Text("Cancel") } },
        title = { Text(title, style = MaterialTheme.typography.titleMedium) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(note, style = MaterialTheme.typography.bodyMedium)
                WordsField(words, "A fact to keep", Modifier.clip(RoundedCornerShape(16.dp)).background(LocalPanes.current.fill).focusRequester(typing), 2..8)
            }
        },
    )
}
