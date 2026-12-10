package com.vision.remote.ui

import android.Manifest
import android.content.Context
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.BlurredEdgeTreatment
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.compositeOver
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.cards.ThreadsCard
import com.vision.remote.cards.mayShow
import com.vision.remote.core.ChatsState
import com.vision.remote.core.Destination
import com.vision.remote.core.Project
import com.vision.remote.core.Role
import com.vision.remote.core.lastHolding
import com.vision.remote.core.needs
import com.vision.remote.net.Composer
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import com.vision.remote.voice.Aloud
import com.vision.remote.voice.Voice
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

@Composable
fun App(client: VisionClient, composer: Composer, voice: Voice, bound: Destination?, onArrived: () -> Unit) {
    val status by client.status.collectAsStateWithLifecycle()
    var pairing by rememberSaveable { mutableStateOf(false) }
    var page by rememberSaveable { mutableStateOf<Page?>(null) }
    val toasts = remember { ToastLines() }
    val models = client.phone.models
    var alone by rememberSaveable { mutableStateOf(models.alone && models.ready.isNotEmpty()) }  // used without a computer
    LaunchedEffect(client) { toasts.play(client.toasts) }
    CompositionLocalProvider(LocalContentColor provides MaterialTheme.colorScheme.onBackground, LocalToasts provides toasts) {
        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            when {
                status.current == null && !alone -> PairScreen(client, onDone = {}, onBack = null) {
                    alone = true
                    models.alone = true
                    client.talk.startNewChat()
                    if (models.ready.isEmpty()) page = Page.Models
                }
                pairing -> PairScreen(client, onDone = { pairing = false }, onBack = { pairing = false })
                else -> ChatPage(client, composer, voice, status, bound, onArrived) { page = it }
            }
            Toasts(Modifier.statusBarsPadding())
        }
        AskForCards(client)
        AskFor(client.phone.asking)
        LaunchedEffect(bound) { if (bound != null) pairing = false }
        val close = { page = null }
        if (status.current != null || alone) when (val at = page) {
            Page.Settings, Page.Usage, Page.ComingUp, Page.Models -> key(at) {
                SettingsSheet(client, status, voice.aloud, at, onPair = {
                    page = null
                    pairing = true
                }, close)
            }
            Page.Folder -> FolderSheet(client, "Start here", client.talk::moveTo, close)
            Page.Saved, null -> Unit  // the drawer's: ChatPage closes it when one is picked
        }
    }
}

/** What reads a reply out, where the computer can cut one into sentences. */
val LocalAloud = staticCompositionLocalOf<Aloud?> { null }

/** The first time there are threads to follow, the phone asks whether Vision may show the card that does; once. */
@Composable
private fun AskForCards(client: VisionClient) {
    val context = LocalContext.current
    val threads by client.threads.collectAsStateWithLifecycle()
    val allow = rememberLauncherForActivityResult(RequestPermission()) { if (it) ThreadsCard.show(context, client.threads.value) }
    val wanted = threads?.active == true && !mayShow(context)
    LaunchedEffect(wanted) {
        val asked = context.getSharedPreferences("asked", Context.MODE_PRIVATE)
        if (!wanted || asked.getBoolean("cards", false)) return@LaunchedEffect
        asked.edit { putBoolean("cards", true) }
        allow.launch(Manifest.permission.POST_NOTIFICATIONS)
    }
}

/** What can be up over the chat. Usage, ComingUp and Models are pages of Settings with a way straight to them. */
enum class Page { Settings, Usage, ComingUp, Models, Folder, Saved }

/** The bar's height under the clock, as the iPhone's. */
private val BAR = 52.dp

@Composable
private fun ChatPage(client: VisionClient, composer: Composer, voice: Voice, status: VisionClient.Status, bound: Destination?, onArrived: () -> Unit, onPage: (Page?) -> Unit) {
    val state by client.talk.state.collectAsStateWithLifecycle()
    val slide = rememberDrawerSlide()
    val focus = LocalFocusManager.current
    val picker = rememberPicker(client, state, status)
    val menu = remember { AttachMenu() }
    var find by remember { mutableStateOf("") }
    var saved by rememberSaveable { mutableStateOf(false) }
    var scouts by rememberSaveable { mutableStateOf(false) }
    var looking by rememberSaveable { mutableStateOf<Pair<String, String?>?>(null) }  // a project's page, and the thread in it
    val typing = remember { FocusRequester() }
    val keyboard = LocalSoftwareKeyboardController.current
    LaunchedEffect(bound) {
        val to = bound ?: return@LaunchedEffect
        // Whatever is open over the chat makes way.
        focus.clearFocus()
        onPage(null)
        saved = false
        scouts = false
        looking = null
        picker.open = null
        menu.open = false
        // Started by the tap, the app hasn't heard yet what there is.
        fun known() = client.talk.state.value.let { s -> if (to is Destination.Chat) s.chats.any { it.id == to.id } else to !is Destination.Project || s.projects.any { it.id == to.id } }
        if (!known()) withTimeoutOrNull(15_000) { client.status.first { it.link == Link.Online || known() } }
        slide.settle(to == Destination.Chats || to is Destination.Chat && !known())
        when (to) {
            Destination.Usage -> onPage(Page.Usage)
            Destination.Scheduled -> onPage(Page.ComingUp)
            Destination.Chats -> Unit
            is Destination.Chat -> if (known()) client.talk.select(to.id)
            Destination.Projects -> scouts = true
            is Destination.Project -> client.talk.state.value.projects.firstOrNull { it.id == to.id }?.let(client.talk::openProject) ?: run { scouts = true }
            Destination.Compose -> if (client.talk.state.value.form.isEmpty()) {  // a form has the composer's place
                withFrameNanos {}
                typing.requestFocus()
                keyboard?.show()
            }
        }
        onArrived()
    }
    SideDrawer(
        slide, pulls = picker.open == null && !menu.open,
        drawer = { ChatsDrawer(client, state, status, { onPage(Page.Settings) }, { saved = true }, { scouts = true }, { find = it }) {
            focus.clearFocus()
            slide.settle(false)
        } },
    ) {
        Box(Modifier.fillMaxSize().chatBackground()) {
            var foot by remember { mutableIntStateOf(0) }
            val below = with(LocalDensity.current) { foot.toDp() }
            val sides = Modifier.windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal))
            if (state.messages.none { !it.queued }) EmptyChat(client, state, status, picker, sides.padding(bottom = below), onPage)
            else CompositionLocalProvider(LocalAloud provides voice.aloud.takeIf { (state.canReadAloud || state.onPhone) && !voice.call.on }) { Transcript(state, client, PaddingValues(16.dp, WindowInsets.statusBars.asPaddingValues().calculateTopPadding() + BAR + 8.dp, 16.dp, below + 14.dp), sides, find) { find = "" } }
            StatusBarFade()
            TopBar(client, state, status, sides, { looking = it.id to null }) {
                focus.clearFocus()
                slide.settle(true)
            }
            val blur by animateDpAsState(if (picker.open == null) 0.dp else 10.dp, label = "under the slider")
            Column(
                Modifier.align(Alignment.BottomCenter).widthIn(max = 720.dp).fillMaxWidth().onSizeChanged { foot = it.height }
                    .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal))
                    .padding(horizontal = 12.dp).padding(top = 8.dp, bottom = 6.dp).then(if (blur > 0.dp) Modifier.blur(blur, BlurredEdgeTreatment.Unbounded) else Modifier),
                Arrangement.spacedBy(8.dp),
            ) {
                state.project?.let { scout -> scout.approvals.firstOrNull()?.let { ApprovalCard(client, scout, it) } }
                Queued(state.messages.filter { it.queued }, client)
                val form = state.form
                if (form.isNotEmpty()) {
                    if (voice.call.on) Row(Modifier.align(Alignment.End)) { CallControls(voice.call) }
                    QuestionCard(form, client.talk::answer)
                } else ComposerBar(composer, client, voice, state, status, picker, menu, typing)
            }
            AttachCard(menu, composer, client, state)
            PickerOverlay(picker)
        }
    }
    if (saved) SavedChatsSheet(client, onOpen = { slide.settle(false) }) { saved = false }
    if (scouts) ScoutsSheet(client, state, onOpen = { slide.settle(false) }, onThread = { project, thread -> looking = project to thread }) { scouts = false }
    looking?.let { (id, thread) ->
        val project = state.projects.firstOrNull { it.id == id }
        if (project == null) LaunchedEffect(Unit) { looking = null }
        else ProjectSheet(client, state, status, project, thread) { looking = null }
    }
}

/** The page's own colour with a violet wash at its top. */
@Composable
private fun Modifier.chatBackground(): Modifier {
    val page = MaterialTheme.colorScheme.background
    val wash = MaterialTheme.colorScheme.primary.copy(alpha = 0.13f)
    return drawBehind {
        drawRect(page)
        val reach = 260.dp.toPx()
        drawRect(Brush.verticalGradient(listOf(wash, wash.copy(alpha = 0f)), 0f, reach), size = Size(size.width, reach))
    }
}

/** Messages go under the clock and the battery without running into them. */
@Composable
private fun BoxScope.StatusBarFade() {
    val colour = MaterialTheme.colorScheme.primary.copy(alpha = 0.13f).compositeOver(MaterialTheme.colorScheme.background)
    val height = WindowInsets.statusBars.asPaddingValues().calculateTopPadding()
    Box(
        Modifier.align(Alignment.TopCenter).fillMaxWidth().height(height + 6.dp)
            .background(Brush.verticalGradient(0f to colour, 0.6f to colour.copy(alpha = 0.92f), 1f to colour.copy(alpha = 0f)))
    )
}

/** …and fade out behind the composer. */
@Composable
private fun BoxScope.FootFade(height: Dp) {
    val page = MaterialTheme.colorScheme.background
    Box(
        Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(height)
            .background(Brush.verticalGradient(0f to page.copy(alpha = 0f), 0.5f to page.copy(alpha = 0.85f), 1f to page))
    )
}

@Composable
private fun TopBar(client: VisionClient, state: ChatsState, status: VisionClient.Status, modifier: Modifier, onProject: (Project) -> Unit, onMenu: () -> Unit) {
    val panes = LocalPanes.current
    val others = state.chats.filter { it.id != state.active?.id }
    val badge = if (others.any { it.waiting } || state.needs > (state.project?.let { it.needs(state.counts(it)) } ?: 0)) panes.waiting else if (others.any { it.busy }) panes.working else null
    Column(modifier.statusBarsPadding(), horizontalAlignment = Alignment.CenterHorizontally) {
        Row(Modifier.fillMaxWidth().height(BAR).padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
            GlassButton(Icons.Chats, "Chats", badge = badge, onClick = onMenu)
            Box(Modifier.weight(1f), Alignment.Center) {
                val words = if (state.onPhone || status.current == null) null else when (status.link) {
                    Link.Online -> null
                    Link.Connecting -> "Connecting…"
                    Link.Offline -> "Not connected"
                    Link.Rejected -> "Pair again"
                }
                // With nothing said yet the scout's face tells it.
                val scout = state.project
                if (words != null && state.messages.isNotEmpty()) Capsule(words) else if (scout != null) ScoutPill(scout, state) { onProject(scout) }
            }
            val chat = state.active
            if (status.current != null) GlassButton(
                Icons.Computer, "Open on computer", enabled = status.link == Link.Online && chat != null && !chat.onPhone && chat.source != "terminal", glyph = 23.dp,
            ) { client.talk.openOnComputer() }
        }
        val trouble = if (state.onPhone) null else if (status.link == Link.Rejected) {
            "The access key was rejected. Run `vision pair` on the computer and scan the code again, in Settings."
        } else status.trouble
        AnimatedVisibility(trouble != null) {
            Capsule(trouble.orEmpty().replace("`", ""), Modifier.padding(horizontal = 24.dp, vertical = 6.dp))
        }
    }
}

@Composable
private fun EmptyChat(client: VisionClient, state: ChatsState, status: VisionClient.Status, picker: Picker, modifier: Modifier, onPage: (Page) -> Unit) {
    val focus = LocalFocusManager.current
    Column(
        modifier.fillMaxSize().pointerInput(Unit) { detectTapGestures { focus.clearFocus() } }.statusBarsPadding(),
        Arrangement.Center, Alignment.CenterHorizontally,
    ) {
        val scout = state.project
        if (scout == null) Scout(if (state.onPhone) Mood.of(Link.Online) else Mood.of(status.link), 99.dp)
        else Buddy(scout.look, if (status.link == Link.Online) Mood.of(scout.mood) else Mood.of(status.link), 141.dp)
        val chat = state.active
        val folder = chat?.folder ?: state.nextFolder?.label ?: picker.catalogue?.folder.orEmpty()
        val ink = MaterialTheme.colorScheme.onSurfaceVariant
        if (state.onPhone) {
            val model = chat?.model ?: state.phoneModels.firstOrNull { it.id == state.nextModel }?.label.orEmpty()
            Row(Modifier.padding(top = 22.dp).height(40.dp), Arrangement.spacedBy(7.dp), Alignment.CenterVertically) {
                Icon(Icons.Phone, null, Modifier.size(16.dp), tint = ink)
                Text("$model on this phone", style = MaterialTheme.typography.bodySmall, color = ink)
            }
        } else if (status.link != Link.Online && chat == null && (state.phoneModels.isNotEmpty() || status.current == null)) {
            Spacer(Modifier.height(22.dp))
            if (state.phoneModels.isEmpty()) TextButton({ onPage(Page.Models) }) { Text("Get a model for this phone") }
            else TextButton({ client.talk.startOnPhone() }) { Text("Chat on this phone instead") }
        } else if (status.link == Link.Online && folder.isNotEmpty()) {
            Spacer(Modifier.height(22.dp))
            // A project's folder is the project's, so there is nothing to pick.
            val fixed = chat?.project?.isNotEmpty() == true
            Row(
                Modifier.padding(horizontal = 36.dp).press(!fixed, "Choose another folder") { onPage(Page.Folder) }.height(40.dp),
                Arrangement.spacedBy(7.dp), Alignment.CenterVertically,
            ) {
                Icon(Icons.Folder, null, Modifier.size(16.dp), tint = ink)
                Text(folder, Modifier.weight(1f, fill = false), maxLines = 1, overflow = TextOverflow.StartEllipsis, style = MaterialTheme.typography.bodySmall, color = ink)
                if (!fixed) Icon(Icons.Down, null, Modifier.size(12.dp), tint = ink)
            }
        }
    }
}

@Composable
private fun Transcript(state: ChatsState, client: VisionClient, room: PaddingValues, modifier: Modifier, find: String, onFound: () -> Unit) {
    val chat = state.active?.id
    val messages = remember(state.messages) { state.messages.filterNot { it.queued } }
    val focus = LocalFocusManager.current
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
    // Opened from a search: to the newest message holding the words, once it has loaded, or not at all.
    LaunchedEffect(find, messages) {
        val at = if (find.isEmpty()) -1 else messages.lastHolding(find)
        if (at >= 0) {
            follow = false
            list.scrollToItem(at)
            onFound()
        }
    }
    LaunchedEffect(find) {
        if (find.isNotEmpty()) {
            delay(5000)
            onFound()
        }
    }
    val sent = messages.lastOrNull { it.role == Role.User }?.id
    LaunchedEffect(sent) { if (find.isEmpty()) follow = true }  // not the one a search just scrolled to
    val scope = rememberCoroutineScope()
    Box(modifier.fillMaxSize()) {
        LazyColumn(
            Modifier.fillMaxSize().pointerInput(Unit) { detectTapGestures { focus.clearFocus() } }, list, contentPadding = room,
            verticalArrangement = Arrangement.spacedBy(16.dp), horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            items(messages, key = { it.id }, contentType = { it.role }) {
                Box(Modifier.widthIn(max = 720.dp).fillMaxWidth()) { MessageRow(it, client) }
            }
        }
        FootFade(room.calculateBottomPadding())
        AnimatedVisibility(
            !follow && list.canScrollForward, Modifier.align(Alignment.BottomCenter).padding(bottom = room.calculateBottomPadding()),
            enter = scaleIn(initialScale = 0.85f) + fadeIn(), exit = scaleOut(targetScale = 0.85f) + fadeOut(),
        ) {
            GlassButton(Icons.ArrowDown, "Jump to latest", size = 38.dp, glyph = 18.dp) {
                follow = true
                scope.launch { list.scrollToItem(messages.lastIndex, FAR) }
            }
        }
    }
}

/** Further than any row is tall: the list stops at the bottom of its last one. */
private const val FAR = 1_000_000
