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
import androidx.compose.runtime.Composable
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
import java.time.ZonedDateTime

/** Every conversation the computer has kept, by when it was last used. A tap brings one back as a chat. */
@Composable
fun SavedChatsSheet(client: VisionClient, onOpen: () -> Unit, onClose: () -> Unit) = Sheet("Conversations", onClose) { close ->
    val load = rememberLoad(client) { client.savedChats() }
    val search = rememberTextFieldState()
    var provider by remember { mutableStateOf("") }
    Loaded(load) { all ->
        if (all.isEmpty()) return@Loaded Nothing("No earlier conversations", "Chats you have with Vision, here or on the computer, show up in this list.")
        val words = search.text.trim()
        val shown = all.filter { (provider.isEmpty() || it.provider == provider) && it.title.contains(words, ignoreCase = true) }
        val now = remember(all) { ZonedDateTime.now() }
        val groups = remember(all, provider, words.toString()) { SavedChat.grouped(shown, now) }
        val providers = remember(all) { all.map(SavedChat::provider).filter(String::isNotEmpty).distinct().sorted() }
        Box(Modifier.padding(horizontal = 12.dp)) { SearchField(search, "Search conversations") }
        if (providers.size > 1) Row(Modifier.horizontalScroll(rememberScrollState()).padding(16.dp, 12.dp, 16.dp, 0.dp), Arrangement.spacedBy(8.dp)) {
            Chip("All", provider.isEmpty()) { provider = "" }
            for (name in providers) Chip(name.replaceFirstChar(Char::uppercase), provider == name) { provider = name }
        }
        LazyColumn(
            contentPadding = PaddingValues(16.dp, 4.dp, 16.dp, 24.dp + WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()),
        ) {
            if (shown.isEmpty()) item("none") { Nothing("Nothing matches") }
            for ((title, chats) in groups) {
                if (title.isNotEmpty()) item("title $title") { Heading(title) }
                // Rows of their own, not one card: a long list would otherwise be laid out whole.
                itemsIndexed(chats, key = { _, c -> "${c.provider}:${c.id}" }) { i, chat ->
                    val top = if (i == 0) 22.dp else 0.dp
                    val bottom = if (i == chats.lastIndex) 22.dp else 0.dp
                    Column(Modifier.clip(RoundedCornerShape(top, top, bottom, bottom)).background(LocalPanes.current.group)) {
                        if (i > 0) Between(inset = false)
                        SavedRow(chat, now) {
                            client.talk.resume(chat)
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
private fun SavedRow(chat: SavedChat, now: ZonedDateTime, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onClick).heightIn(min = 58.dp).padding(horizontal = 16.dp, vertical = 9.dp),
    Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.weight(1f), Arrangement.spacedBy(2.dp)) {
        Text(chat.title, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
        Row(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(
                listOf(chat.brain, chat.stamp(now)).filter(String::isNotEmpty).joinToString(" · "), Modifier.weight(1f, fill = false),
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
