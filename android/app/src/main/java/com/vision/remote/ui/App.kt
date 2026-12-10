package com.vision.remote.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.SmallFloatingActionButton
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.R
import com.vision.remote.core.ChatsState
import com.vision.remote.core.Role
import com.vision.remote.net.Composer
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import kotlinx.coroutines.launch
import java.io.IOException

private enum class Page { Chat, Settings, Pair }

@Composable
fun App(client: VisionClient, composer: Composer) {
    val status by client.status.collectAsStateWithLifecycle()
    var page by rememberSaveable { mutableStateOf(Page.Chat) }
    val snackbar = remember { SnackbarHostState() }
    LaunchedEffect(client) {
        for (line in client.toasts) {
            snackbar.currentSnackbarData?.dismiss()  // the newest says what matters now
            launch { snackbar.showSnackbar(line) }
        }
    }
    Surface(color = MaterialTheme.colorScheme.background) {
        Box(Modifier.fillMaxSize()) {
            when {
                status.current == null -> PairScreen(client, onDone = { page = Page.Chat }, onBack = null)
                page == Page.Pair -> PairScreen(client, onDone = { page = Page.Chat }, onBack = { page = Page.Settings })
                page == Page.Settings -> SettingsScreen(client, status, onPair = { page = Page.Pair }, onBack = { page = Page.Chat })
                else -> ChatPage(client, composer, status) { page = Page.Settings }
            }
            SnackbarHost(snackbar, Modifier.align(Alignment.TopCenter).statusBarsPadding().padding(top = 56.dp))
        }
    }
}

@Composable
private fun ChatPage(client: VisionClient, composer: Composer, status: VisionClient.Status, onSettings: () -> Unit) {
    val state by client.talk.state.collectAsStateWithLifecycle()
    val drawer = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    var picking by rememberSaveable { mutableStateOf(false) }
    BackHandler(drawer.isOpen) { scope.launch { drawer.close() } }
    ModalNavigationDrawer(
        drawerState = drawer,
        drawerContent = { ChatsDrawer(client, state, status, onSettings) { scope.launch { drawer.close() } } },
    ) {
        Column(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing)) {
            TopBar(
                client, state, status,
                onMenu = {
                    focus.clearFocus()
                    scope.launch { drawer.open() }
                },
                onModel = { picking = true },
            )
            Trouble(status)
            BoxWithConstraints(Modifier.weight(1f)) {
                val room = maxHeight
                Column(Modifier.fillMaxSize()) {
                    if (state.messages.isEmpty()) EmptyChat(state, Modifier.weight(1f)) else Transcript(state, client, Modifier.weight(1f))
                    Box(Modifier.padding(horizontal = 12.dp).padding(bottom = 8.dp)) {
                        val form = state.form
                        if (form.isNotEmpty()) QuestionCard(form, room * 0.5f, client.talk::answer) else ComposerBar(composer, client, state)
                    }
                }
            }
        }
    }
    if (picking) ModelSheet(client, state) { picking = false }
}

@Composable
private fun TopBar(client: VisionClient, state: ChatsState, status: VisionClient.Status, onMenu: () -> Unit, onModel: () -> Unit) {
    val chat = state.active
    // With no chat open the computer is asked what the next one would run on.
    val nextModel by produceState("", chat == null, state.nextModel, state.nextEffort, status.link) {
        if (chat == null && status.link == Link.Online) value = try {
            client.models().let { it.label(it.current) ?: it.current }
        } catch (_: IOException) {
            ""
        }
    }
    Row(Modifier.fillMaxWidth().height(56.dp).padding(horizontal = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        IconButton(onMenu) { Icon(Icons.Menu, "Chats") }
        Column(
            Modifier.weight(1f).clip(RoundedCornerShape(12.dp))
                .clickable(enabled = status.link == Link.Online, onClickLabel = "Change the model", onClick = onModel)
                .padding(horizontal = 8.dp, vertical = 4.dp),
        ) {
            Text(
                chat?.let(state::name) ?: "New chat", maxLines = 1, overflow = TextOverflow.Ellipsis,
                style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
            )
            val model = if (chat != null) listOf(chat.model, chat.effort).filter(String::isNotEmpty).joinToString(" · ") else nextModel
            val under = when (status.link) {
                Link.Online -> model
                Link.Connecting -> "Connecting…"
                Link.Offline -> "Not connected"
                Link.Rejected -> "Pair again"
            }
            if (under.isNotEmpty()) Row(verticalAlignment = Alignment.CenterVertically) {
                Text(under, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (status.link == Link.Online) Icon(Icons.Down, null, Modifier.size(16.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        IconButton(client.talk::startNewChat, enabled = chat != null) { Icon(Icons.Add, "New chat") }
    }
}

/** Why there is no connection, when it takes more than a moment. */
@Composable
private fun Trouble(status: VisionClient.Status) {
    val words = if (status.link == Link.Rejected) {
        "The access key was rejected. Run `vision pair` on the computer and scan the code again, in Settings."
    } else status.trouble
    AnimatedVisibility(words != null) {
        Text(
            words.orEmpty().replace("`", ""), style = MaterialTheme.typography.bodySmall,
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp).clip(RoundedCornerShape(14.dp))
                .background(MaterialTheme.colorScheme.surfaceContainerHigh).padding(12.dp),
        )
    }
}

@Composable
private fun EmptyChat(state: ChatsState, modifier: Modifier) {
    Column(modifier.fillMaxWidth(), Arrangement.Center, Alignment.CenterHorizontally) {
        Image(painterResource(R.drawable.vision_face), null, Modifier.size(102.dp, 92.dp))
        val folder = state.active?.folder.orEmpty()
        if (folder.isNotEmpty()) {
            Spacer(Modifier.height(16.dp))
            Text(
                folder, Modifier.widthIn(max = 300.dp), maxLines = 1, overflow = TextOverflow.StartEllipsis,
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun Transcript(state: ChatsState, client: VisionClient, modifier: Modifier) {
    val chat = state.active?.id
    val messages = state.messages
    val list = remember(chat) { LazyListState() }
    // At the bottom the list follows the reply as it grows; scrolled up to read, it stays where it is.
    var follow by remember(chat) { mutableStateOf(true) }
    LaunchedEffect(list) {
        snapshotFlow { Triple(list.isScrollInProgress && list.lastScrolledBackward, list.canScrollForward, list.layoutInfo) }
            .collect { (goingUp, below, layout) ->
                if (!below) follow = true else if (goingUp) follow = false
                if (follow && below && layout.totalItemsCount > 0) list.scrollToItem(layout.totalItemsCount - 1, FAR)
            }
    }
    val sent = messages.lastOrNull { it.role == Role.User }?.id
    LaunchedEffect(sent) { follow = true }
    val scope = rememberCoroutineScope()
    Box(modifier) {
        LazyColumn(
            Modifier.fillMaxSize(), list, contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(20.dp),
        ) {
            items(messages, key = { it.id }, contentType = { it.role }) { MessageRow(it, client) }
        }
        if (!follow && list.canScrollForward) SmallFloatingActionButton(
            {
                follow = true
                scope.launch { list.scrollToItem(messages.lastIndex, FAR) }
            },
            Modifier.align(Alignment.BottomCenter).padding(bottom = 8.dp),
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh,
        ) { Icon(Icons.Down, "To the latest") }
    }
}

/** Further than any row is tall: the list stops at the bottom of its last one. */
private const val FAR = 1_000_000
