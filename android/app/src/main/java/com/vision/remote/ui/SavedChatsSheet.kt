package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.TextButton
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.core.SavedChat
import com.vision.remote.net.VisionClient
import com.vision.remote.net.explain
import java.io.IOException
import kotlinx.coroutines.launch
import java.time.ZonedDateTime

/**
 * Every conversation the paired computers have kept, by when it was last used: each is asked at the same time, and its own
 * join the list as it answers. A tap brings one back as a chat, on its computer.
 */
@Composable
fun SavedChatsSheet(client: VisionClient, status: VisionClient.Status, onOpen: () -> Unit, onClose: () -> Unit) = Sheet("Conversations", onClose) { close ->
    val computers = status.paired
    val found = remember { mutableStateMapOf<String, List<SavedChat>>() }
    val waiting = remember { mutableStateMapOf<String, Boolean>() }
    val failed = remember { mutableStateMapOf<String, String>() }
    var again by remember { mutableIntStateOf(0) }
    LaunchedEffect(computers.map { it.id }, again) {
        computers.forEach { waiting[it.id] = true }
        for (computer in computers) launch {
            try {
                found[computer.id] = client.savedChats(computer)
                failed.remove(computer.id)
            } catch (e: IOException) {
                failed[computer.id] = explain(e).replace("`", "")
            }
            waiting.remove(computer.id)
        }
    }
    val search = rememberTextFieldState()
    var provider by remember { mutableStateOf("") }
    var on by remember { mutableStateOf<String?>(null) }
    val several = computers.size > 1
    val all = computers.filter { on == null || it.id == on }.flatMap { found[it.id].orEmpty() }
    val asking = computers.any { (on == null || it.id == on) && waiting[it.id] == true }
    val silent = computers.filter { (on == null || it.id == on) && it.id in failed && it.id !in waiting }
    Column(Modifier.fillMaxSize()) {
        val words = search.text.trim()
        val shown = all.filter { (provider.isEmpty() || it.provider == provider) && it.title.contains(words, ignoreCase = true) }
        val now = remember(all) { ZonedDateTime.now() }
        val groups = remember(shown) { SavedChat.grouped(shown, now) }
        // The picked one keeps its chip where there is none of it, so that it can be taken off again.
        val providers = (all.map(SavedChat::provider) + provider).filter(String::isNotEmpty).distinct().sorted()
        Box(Modifier.padding(horizontal = 12.dp)) { SearchField(search, "Search conversations") }
        if (several) Row(Modifier.horizontalScroll(rememberScrollState()).padding(16.dp, 12.dp, 16.dp, 0.dp), Arrangement.spacedBy(8.dp)) {
            Chip("All computers", on == null) { on = null }
            for (computer in computers) Chip(computer.name, on == computer.id) { on = computer.id }
        }
        if (providers.size > 1 || provider.isNotEmpty()) Row(Modifier.horizontalScroll(rememberScrollState()).padding(16.dp, 12.dp, 16.dp, 0.dp), Arrangement.spacedBy(8.dp)) {
            Chip("All", provider.isEmpty()) { provider = "" }
            for (name in providers) Chip(name.replaceFirstChar(Char::uppercase), provider == name) { provider = name }
        }
        if (silent.isNotEmpty() && all.isNotEmpty()) Text(
            "Couldn't load: ${silent.joinToString { it.name }}", Modifier.press { again += 1 }.padding(28.dp, 10.dp, 28.dp, 0.dp),
            MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
        )
        if (all.isEmpty()) {
            if (asking) Box(Modifier.fillMaxWidth().padding(56.dp), Alignment.Center) { CircularProgressIndicator(Modifier.size(26.dp), strokeWidth = 2.5.dp) }
            else if (silent.isNotEmpty()) {
                Nothing("Couldn't reach ${silent.joinToString(" or ") { it.name }}", if (several) "It may be asleep or offline." else failed[silent[0].id].orEmpty())
                TextButton({ again += 1 }, Modifier.align(Alignment.CenterHorizontally)) { Text("Try again") }
            } else Nothing("No earlier conversations", "Chats you have with Vision, here or on the computer, show up in this list.")
            return@Column
        }
        LazyColumn(
            contentPadding = PaddingValues(16.dp, 4.dp, 16.dp, 24.dp + WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()),
        ) {
            if (shown.isEmpty()) item("none") { Nothing("Nothing matches") }
            for ((title, chats) in groups) {
                if (title.isNotEmpty()) item("title $title") { Heading(title) }
                // Rows of their own, not one card: a long list would otherwise be laid out whole.
                itemsIndexed(chats, key = { _, c -> c.key }) { i, chat ->
                    val top = if (i == 0) 22.dp else 0.dp
                    val bottom = if (i == chats.lastIndex) 22.dp else 0.dp
                    Column(Modifier.clip(RoundedCornerShape(top, top, bottom, bottom)).background(LocalPanes.current.group)) {
                        if (i > 0) Between(inset = false)
                        SavedRow(chat, now, several) {
                            client.resume(chat)
                            onOpen()
                            close()
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SavedRow(chat: SavedChat, now: ZonedDateTime, several: Boolean, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onClick).heightIn(min = 58.dp).padding(horizontal = 16.dp, vertical = 9.dp),
    Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.weight(1f), Arrangement.spacedBy(2.dp)) {
        Text(chat.title, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
        Row(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(
                listOf(if (several) chat.machineName else "", chat.brain, chat.stamp(now)).filter(String::isNotEmpty).joinToString(" · "), Modifier.weight(1f, fill = false),
                maxLines = 1, overflow = TextOverflow.Ellipsis, color = quiet, style = MaterialTheme.typography.bodySmall,
            )
            if (chat.hasAttachment) Icon(Icons.Paperclip, "Attachment", Modifier.size(13.dp), tint = quiet)
        }
    }
    if (chat.open) Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
        Dot(LocalPanes.current.green, "")
        Text("Open", color = quiet, style = MaterialTheme.typography.labelSmall)
    }
}
