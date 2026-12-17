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
import androidx.compose.runtime.mutableIntStateOf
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
import com.vision.remote.net.explain
import java.io.IOException
import java.time.ZonedDateTime
import kotlinx.coroutines.delay

/** The files Vision remembers by: what it knows about you, in every conversation, and one for each area. Looked through by any words. */
@Composable
fun MemoryPage(client: VisionClient, onOpen: (MemoryFile) -> Unit) {
    val load = rememberLoad(client) { client.memory("") }
    val search = rememberTextFieldState()
    Loaded(load) { page ->
        PageBody(0.dp) {
            SearchField(search, "Search memory")
            val words = search.text.trim().toString()
            if (words.isNotEmpty()) return@PageBody Hits(client, words, page.files)
            Heading("You")
            Group { FileRow(PROFILE, onOpen) }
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

private val PROFILE = MemoryFile("", "Part of every conversation.", null)

/** The facts holding the words, under the file each is in. What was found stays up while the next words are looked for. */
@Composable
private fun Hits(client: VisionClient, words: String, files: List<MemoryFile>) {
    var found by remember { mutableStateOf<List<MemoryFact>?>(null) }
    var failed by remember { mutableStateOf("") }
    var changed by remember { mutableIntStateOf(0) }
    LaunchedEffect(words, changed) {
        delay(250)
        try {
            found = client.searchMemory(words)
            failed = ""
        } catch (e: IOException) {
            failed = explain(e)
        }
    }
    if (failed.isNotEmpty()) return Nothing("That didn't work", failed)
    val facts = found ?: return
    if (facts.isEmpty()) return Nothing("Nothing found", "No fact holds “$words”.")
    Column {
        for ((name, held) in facts.groupBy(MemoryFact::file)) {
            val file = if (name.isEmpty()) PROFILE else files.firstOrNull { it.name == name } ?: MemoryFile(name, "", null)
            Heading(file.title)
            FactRows(client, file, held) { changed += 1 }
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
    Loaded(load) { page ->
        PageBody {
            Group { ActionRow("Remember something", Icons.Add, enabled = !doer.busy) { adding = true } }
            if (page.facts.isEmpty()) Nothing("Nothing here yet", file.about) else FactRows(client, file, page.facts, load::run)
        }
    }
    if (adding) WordsDialog("Remember", "Filed under ${file.title}.", "", "A fact to keep", "Save", onClose = { adding = false }) { words ->
        doer.run {
            client.remember(words, file.name)
            load.run()
        }
    }
}

/** One file's facts together, each of which can be copied, reworded or forgotten. */
@Composable
private fun FactRows(client: VisionClient, file: MemoryFile, facts: List<MemoryFact>, onChanged: suspend () -> Unit) {
    val doer = rememberDoer(client)
    var editing by remember { mutableStateOf<MemoryFact?>(null) }
    Group {
        facts.forEachIndexed { i, fact ->
            if (i > 0) Between(inset = false)
            FactRow(fact, onEdit = { editing = fact }) {
                doer.run {
                    client.forget(fact, file.name)
                    onChanged()
                }
            }
        }
    }
    editing?.let { fact ->
        WordsDialog("Reword", "It keeps its date.", fact.text, "A fact to keep", "Save", onClose = { editing = null }) { words ->
            doer.run {
                client.reword(fact, words, file.name)
                onChanged()
            }
        }
    }
}

@Composable
fun FactRow(fact: MemoryFact, onEdit: (() -> Unit)?, onForget: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    val copy = rememberCopy()
    Box {
        Text(
            fact.text, Modifier.fillMaxWidth().press(label = if (onEdit == null) "Copy or forget" else "Copy, reword or forget", sink = 0.99f) { menu = true }.padding(16.dp, 12.dp),
            style = MaterialTheme.typography.bodyMedium,
        )
        Choices(menu, { menu = false }) {
            Choice("Copy", Icons.Copy) {
                menu = false
                copy(fact.text)
            }
            if (onEdit != null) Choice("Reword", Icons.Edit) {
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
