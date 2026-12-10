package com.vision.remote.ui

import android.text.format.DateUtils
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.core.ChatInfo
import com.vision.remote.core.ChatsState
import com.vision.remote.net.VisionClient

/** Every chat open on the computer, pinned ones first, then the latest spoken in. */
@Composable
fun ChatsDrawer(client: VisionClient, state: ChatsState, status: VisionClient.Status, onSettings: () -> Unit, onClose: () -> Unit) {
    val panes = LocalPanes.current
    val chats = state.chats.sortedWith(compareByDescending(ChatInfo::pinned).thenByDescending(ChatInfo::updated))
    CompositionLocalProvider(LocalContentColor provides MaterialTheme.colorScheme.onSurface) {
        Column(
            Modifier.fillMaxHeight().widthIn(max = 340.dp).fillMaxWidth(0.86f).drawBehind {
                drawRect(panes.backdrop)
                val reach = maxOf(size.width, size.height)
                val top = Offset(-0.1f * size.width, -0.05f * size.height)
                val bottom = Offset(1.1f * size.width, 1.05f * size.height)
                drawRect(Brush.radialGradient(listOf(panes.glowTop, panes.glowTop.copy(alpha = 0f)), top, reach * 0.75f))
                drawRect(Brush.radialGradient(listOf(panes.glowBottom, panes.glowBottom.copy(alpha = 0f)), bottom, reach * 0.7f))
            }.systemBarsPadding().padding(horizontal = 12.dp),
        ) {
            Text(
                "Chats", Modifier.padding(start = 12.dp, top = 18.dp, bottom = 10.dp),
                style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold,
            )
            LazyColumn(Modifier.weight(1f)) {
                items(chats, key = ChatInfo::id) { chat ->
                    ChatRow(chat, state, client) {
                        client.talk.select(chat.id)
                        onClose()
                    }
                }
            }
            DrawerButton("New chat", Icons.Add) {
                client.talk.startNewChat()
                onClose()
            }
            DrawerButton(status.current?.name ?: "Settings", Icons.Computer) {
                onClose()
                onSettings()
            }
        }
    }
}

@Composable
private fun DrawerButton(label: String, icon: ImageVector, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).clickable(onClick = onClick).padding(12.dp),
    verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp),
) {
    Icon(icon, null, Modifier.size(20.dp))
    Text(label, maxLines = 1, overflow = TextOverflow.Ellipsis, fontWeight = FontWeight.Medium)
}

@Composable
private fun ChatRow(chat: ChatInfo, state: ChatsState, client: VisionClient, onOpen: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    val here = state.active?.id == chat.id
    Box {
        Row(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp))
                .background(if (here) MaterialTheme.colorScheme.primary.copy(alpha = 0.14f) else Color.Transparent)
                .combinedClickable(onLongClickLabel = "Pin or close", onLongClick = { menu = true }, onClick = onOpen)
                .padding(horizontal = 12.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Column(Modifier.weight(1f)) {
                Text(state.name(chat), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
                val under = listOf(
                    if (chat.source == "terminal") "in a terminal" else "",
                    chat.model,
                    if (chat.updated > 0) DateUtils.getRelativeTimeSpanString((chat.updated * 1000).toLong()).toString() else "",
                ).filter(String::isNotEmpty).joinToString(" · ")
                Text(
                    under, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            if (chat.pinned) Icon(Icons.Pin, "Pinned", Modifier.size(14.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
            if (chat.waiting) Dot(LocalPanes.current.waiting, "Needs you")
            else if (chat.busy) Dot(MaterialTheme.colorScheme.primary, "Working")
        }
        DropdownMenu(menu, { menu = false }) {
            DropdownMenuItem({ Text(if (chat.pinned) "Unpin" else "Pin") }, {
                menu = false
                client.talk.setPinned(chat.id, !chat.pinned)
            })
            DropdownMenuItem({ Text("Close") }, {
                menu = false
                client.talk.close(chat.id)
            })
        }
    }
}

@Composable
private fun Dot(colour: Color, says: String) =
    Box(Modifier.size(8.dp).clip(CircleShape).background(colour).semantics { contentDescription = says })
