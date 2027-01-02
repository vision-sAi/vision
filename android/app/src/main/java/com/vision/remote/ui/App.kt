package com.vision.remote.ui

import android.Manifest
import android.content.Context
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.draw.clip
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
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import com.vision.remote.core.folderName
import kotlin.math.roundToInt
import com.vision.remote.core.of
import com.vision.remote.core.ringPercent
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.Color
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.ui.Modifier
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
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.cards.ThreadsCard
import com.vision.remote.cards.mayShow
import com.vision.remote.core.ChatInfo
import com.vision.remote.core.ChatsState
import com.vision.remote.core.Destination
import com.vision.remote.core.Message
import com.vision.remote.core.Project
import com.vision.remote.core.Role
import com.vision.remote.core.lastHolding
import com.vision.remote.core.reviews
import com.vision.remote.net.Composer
import com.vision.remote.net.Pairing
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import com.vision.remote.voice.Aloud
import com.vision.remote.voice.Voice
import kotlinx.coroutines.delay
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.text.input.setTextAndPlaceCursorAtEnd
import androidx.compose.ui.semantics.heading
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

@Composable
fun App(client: VisionClient, composer: Composer, voice: Voice, bound: Destination?, onArrived: () -> Unit) {
    val status by client.status.collectAsStateWithLifecycle()
    var page by rememberSaveable { mutableStateOf<Page?>(null) }
    val toasts = remember { ToastLines() }
    val models = client.phone.models
    var alone by rememberSaveable { mutableStateOf(models.alone && models.ready.isNotEmpty()) }  // used without a computer
    LaunchedEffect(client) { toasts.play(client.toasts) }
    CompositionLocalProvider(LocalContentColor provides MaterialTheme.colorScheme.onBackground, LocalToasts provides toasts) {
        Box(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            when {
                status.current == null && !alone -> PairScreen(client, onDone = { page = null }) {
                    alone = true
                    models.alone = true
                    client.talk.startNewChat()
                    if (models.ready.isEmpty()) page = Page.Models
                }
                else -> ChatPage(client, composer, voice, status, bound, onArrived) { page = it }
            }
            Toasts(Modifier.statusBarsPadding())
        }
        AskForCards(client)
        AskFor(client.phone.asking)
        val close = { page = null }
        if (status.current != null || alone) when (val at = page) {
            Page.Settings, Page.Library, Page.Usage, Page.ComingUp, Page.Models, Page.Accounts -> key(at) {
                SettingsSheet(client, status, voice.aloud, at, close)
            }
            Page.Folder -> FolderSheet(
                client, status, if (status.others.isEmpty()) "Choose a folder" else "New chat", "Start here", client.talk::moveTo, close,
                onPickOn = { on, folder -> client.startNewChat(on.id, folder) },
            )
            Page.Saved, null -> Unit  // the drawer's: ChatPage closes it when one is picked
        }
    }
}

/** What reads a reply out, where the computer can cut one into sentences. */
val LocalAloud = staticCompositionLocalOf<Aloud?> { null }

/** The first time a chat has been at work for a while, the phone asks whether Vision may show the card that follows it, and tell you things; once. */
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

/** What can be up over the chat. Library, Usage, ComingUp, Models and Accounts are pages in Settings' sheet, on their own. */
enum class Page { Settings, Library, Usage, ComingUp, Models, Accounts, Folder, Saved }

/** The bar's height under the clock, as the iPhone's. */
private val BAR = 52.dp

@OptIn(ExperimentalLayoutApi::class)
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
    var continuing by remember { mutableStateOf<Pair<ChatInfo, Pairing>?>(null) }  // a chat, and the computer it goes on on
    val scope = rememberCoroutineScope()  // outlives the sheet that starts the carrying over
    var looking by rememberSaveable { mutableStateOf<Pair<String, String?>?>(null) }  // a project's page, and the thread in it
    val typing = remember { FocusRequester() }
    val activity = remember { ActivityRoute() }
    // Apart from the rest of its list, which can change each second and would redraw the page.
    val conductor by remember(client) { client.conductor.board.map { b -> (b.state?.isEmpty == false) to ((b.state?.needsCount ?: 0) > 0) }.distinctUntilChanged() }
        .collectAsStateWithLifecycle(false to false)
    val strip = state.onConductor && conductor.first && !voice.call.on
    // Each chat keeps what was typed in it and not sent: switching away puts it by, switching back brings it back.
    val owner = if (state.drafting) "new" else state.active?.id ?: "new"
    LaunchedEffect(owner) { composer.follow(owner) }
    val keyboard = LocalSoftwareKeyboardController.current
    val talk = rememberMicrophone(client, card = true, voice::startCall)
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
        activity.close()
        // Started by the tap, the app hasn't heard yet what there is.
        fun known() = client.talk.state.value.let { s ->
            when (to) {
                is Destination.Chat -> s.chats.any { it.id == to.id }
                Destination.Conductor -> s.conductorChat != null
                Destination.Talk -> s.onPhone
                else -> true
            }
        }
        // On another computer: that one comes into use, with the chat once it has said hello.
        val there = (to as? Destination.Chat)?.let { chat -> status.others.firstOrNull { chat.on.isNotEmpty() && (it.id == chat.on || it.machine == chat.on) } }
        if (to is Destination.Chat && there != null) {
            slide.settle(false)
            client.openChat(there.id, to.id)
            return@LaunchedEffect onArrived()
        }
        if (!known()) withTimeoutOrNull(15_000) { client.status.first { it.link == Link.Online || known() } }
        slide.settle(to == Destination.Chats || to is Destination.Chat && !known())
        when (to) {
            Destination.Usage -> onPage(Page.Usage)
            Destination.Scheduled -> onPage(Page.ComingUp)
            Destination.Chats -> Unit
            is Destination.Chat -> if (known()) client.talk.select(to.id)
            Destination.Conductor -> client.talk.openConductor()
            Destination.Talk -> client.talk.state.value.let { now ->
                if (voice.call.on) Unit
                else if (!now.onPhone && client.status.value.link != Link.Online) client.toast("Can't reach the computer, so there is nobody to talk to yet.")
                else if (if (now.onPhone) !client.phone.listening.possible else !now.canTranscribe) client.toast("The voice isn't set up on the computer. Settings has Set up voice.")
                else if (!now.onPhone && !now.voiceOn) client.toast("The voice is off on the computer. Turn it on in Settings.")
                else talk()
            }
            Destination.Compose -> if (client.talk.state.value.let { it.form.isEmpty() || it.plan != null } && !voice.call.on) {  // a form has the composer's place
                withFrameNanos {}
                typing.requestFocus()
                keyboard?.show()
            }
        }
        onArrived()
    }
    fun type() {
        typing.requestFocus()
        keyboard?.show()
    }
    // A question of Conductor's answered in words: what was being typed waits until that is over.
    LaunchedEffect(state.answering?.id, owner) {
        if (state.answering == null) composer.endAnswer() else {
            composer.beginAnswer()
            activity.close()
            withFrameNanos {}
            type()
        }
    }
    val again = remember(state.canRewrite) {
        Again(if (!state.canRewrite) null else { message ->
            composer.reword(message)
            type()
        }, { client.talk.state.value.asked(it) != null }, client.talk::retry)
    }
    CompositionLocalProvider(LocalActivity provides activity) { SideDrawer(
        slide, pulls = picker.open == null && !menu.open,
        drawer = { ChatsDrawer(client, state, status, onPage, { saved = true }, { scouts = true }, { find = it }, { activity.open(ActivityPage.Computers) }, { chat, to -> continuing = chat to to }) {
            focus.clearFocus()
            slide.settle(false)
        } },
    ) {
        Box(Modifier.fillMaxSize().chatBackground()) {
            var foot by remember { mutableIntStateOf(0) }
            val below = with(LocalDensity.current) { foot.toDp() }
            val sides = Modifier.windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal))
            if (state.messages.none { !it.queued }) {
                if (state.onConductor) Box(sides.fillMaxSize().pointerInput(Unit) { detectTapGestures { focus.clearFocus() } }.statusBarsPadding().padding(top = BAR, bottom = below), Alignment.Center) {
                    // Once it is known that nothing has been said. Short of room, the examples go.
                    if (state.active?.id in state.transcripts) ConductorWelcome(client, status.link == Link.Online, !WindowInsets.isImeVisible) {
                        composer.text.setTextAndPlaceCursorAtEnd(it)
                        type()
                    }
                } else EmptyChat(client, state, status, picker, sides.padding(bottom = below), onPage)
            }
            else CompositionLocalProvider(LocalAloud provides voice.aloud.takeIf { (state.canReadAloud || state.onPhone) && !voice.call.on }, LocalAgain provides again) { Transcript(state, client, PaddingValues(16.dp, WindowInsets.statusBars.asPaddingValues().calculateTopPadding() + BAR + (if (strip) STRIP + 8.dp else 0.dp) + 8.dp, 16.dp, below + 14.dp), sides, find) { find = "" } }
            StatusBarFade(if (state.onConductor) BAR + (if (strip) STRIP else 0.dp) else 6.dp)
            TopBar(client, state, status, voice.call.on, strip, conductor.second && !state.onConductor, sides, { looking = it.id to null }, { onPage(it) }) {
                focus.clearFocus()
                slide.settle(true)
            }
            Column(
                Modifier.align(Alignment.BottomCenter).widthIn(max = 720.dp).fillMaxWidth().onSizeChanged { foot = it.height }
                    .windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Bottom + WindowInsetsSides.Horizontal))
                    .padding(horizontal = 12.dp).padding(top = 8.dp, bottom = 6.dp),
                Arrangement.spacedBy(8.dp),
            ) {
                Queued(state.messages.filter { it.queued }, client)
                if (!voice.call.on) state.active?.let { chat ->
                    if (!state.onConductor) CrewStrip(state)  // its workers are in Activity
                    AgentsStrip(chat, state.liveAgents[chat.id].orEmpty(), client)
                    chat.goal?.let { GoalStrip(it, client.talk::clearGoal) }
                }
                val form = state.form
                val plan = state.plan
                if (form.isNotEmpty() && plan == null) {
                    if (voice.call.on) Row(Modifier.align(Alignment.End)) { CallControls(voice.call) }
                    QuestionCard(form, client.talk::answer)
                } else {
                    if (plan != null) PlanBar({
                        client.talk.answer(mapOf(plan.question to "No"))
                        if (!voice.call.on) type()
                    }) { client.talk.answer(mapOf(plan.question to "Yes")) }
                    if (state.rewriting != null) RewriteBar(composer::leaveAsItWas)
                    state.answering?.let { AnsweringBar(it) { client.talk.answerInWords(null) } }
                    if (state.onConductor && !voice.call.on) ConductorAwayBar(client)
                    ComposerBar(composer, client, voice, state, status, picker, menu, typing)
                    val folder = state.active?.folder.orEmpty()
                    if (state.messages.isNotEmpty() && !state.onPhone && !state.onConductor && !voice.call.on) folderName(folder)?.let { name ->
                        Text(
                            name, Modifier.align(Alignment.CenterHorizontally).semantics { contentDescription = "Working in $folder" }, MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelSmall,
                        )
                    }
                }
            }
            AttachCard(menu, composer, client, state)
        }
    }
    ActivitySheet(client, status) }
    continuing?.let { (chat, target) ->
        // The folder it works in over there: the paths here mean nothing on the other computer.
        FolderSheet(client, status, "Continue on ${target.name}", "Continue here", { folder ->
            scope.launch {
                val problem = client.continueChat(chat, target, folder.path)
                if (problem != null) client.toast(problem) else slide.settle(false)
            }
        }, { continuing = null }, on = target)
    }
    ModelSheet(picker, state, client) { onPage(Page.Accounts) }
    if (saved) SavedChatsSheet(client, status, onOpen = { slide.settle(false) }) { saved = false }
    if (scouts) ScoutsSheet(client, state, onOpen = { slide.settle(false) }, onThread = { project, thread -> looking = project to thread }) { scouts = false }
    looking?.let { (id, thread) ->
        val project = state.projects.firstOrNull { it.id == id }
        if (project == null) LaunchedEffect(Unit) { looking = null }
        else ProjectSheet(client, state, status, project, thread) { looking = null }
    }
}

/** Over the composer while one of your messages is being reworded: what sending it does, and the way out. */
@Composable
private fun RewriteBar(onStop: () -> Unit) {
    val panes = LocalPanes.current
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Row(
        Modifier.fillMaxWidth().clip(CircleShape).background(panes.group).border(0.75.dp, panes.glassEdge, CircleShape).padding(start = 16.dp, end = 4.dp),
        Arrangement.spacedBy(9.dp), Alignment.CenterVertically,
    ) {
        Icon(Icons.Edit, null, Modifier.size(15.dp), tint = quiet)
        Text("Sends as a new chat from here", Modifier.weight(1f), style = MaterialTheme.typography.labelLarge)
        Box(Modifier.press(onClick = onStop).size(38.dp), Alignment.Center) { Icon(Icons.Close, "Stop editing", Modifier.size(15.dp), tint = quiet) }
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
private fun BoxScope.StatusBarFade(more: Dp) {
    val colour = MaterialTheme.colorScheme.primary.copy(alpha = 0.13f).compositeOver(MaterialTheme.colorScheme.background)
    val height = WindowInsets.statusBars.asPaddingValues().calculateTopPadding()
    Box(
        Modifier.align(Alignment.TopCenter).fillMaxWidth().height(height + more)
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
private fun TopBar(
    client: VisionClient, state: ChatsState, status: VisionClient.Status, inCall: Boolean, strip: Boolean, conductorNeeds: Boolean, modifier: Modifier, onProject: (Project) -> Unit, onPage: (Page) -> Unit,
    onMenu: () -> Unit,
) {
    val panes = LocalPanes.current
    val others = state.chats.filter { it.id != state.active?.id }
    val elsewhere = state.toReview - (state.project?.let { reviews(state.counts(it)) } ?: 0)  // another scout's work to review
    val badge = if (conductorNeeds || others.any { it.waiting && !state.isConductor(it) }) panes.waiting else if (elsewhere > 0) panes.green else if (others.any { it.busy }) panes.working else null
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
                if (words != null && (state.messages.isNotEmpty() || state.onConductor)) Capsule(words)
                else if (state.onConductor) Text("Conductor", Modifier.semantics { heading() }, style = MaterialTheme.typography.titleSmall)
                else if (scout != null) ScoutPill(scout, state) { onProject(scout) }
            }
            // How much of the brain's limits is spent, a tap away from Usage; mid-call the corner is the voice's settings.
            if (status.current != null) {
                if (inCall) GlassButton(Icons.Settings, "Settings") { onPage(Page.Settings) }
                else UsageRing(client, state, status) { onPage(Page.Usage) }
            }
        }
        if (strip) ConductorStrip(client, status.link == Link.Online)
        val trouble = if (state.onPhone) null else if (status.link == Link.Rejected) {
            "The access key was rejected. Run `vision pair` on the computer and scan the code again, in Settings."
        } else status.trouble
        AnimatedVisibility(trouble != null) {
            Capsule(trouble.orEmpty().replace("`", ""), Modifier.padding(horizontal = 24.dp, vertical = 6.dp))
        }
    }
}

/** The line under the scout on a fresh chat: one pick per launch, so it holds still between chats. */
private val greeting = listOf("What are we on?", "What's next?", "Where were we?", "What can I do?").random()

/**
 * The top bar's usage ring: the percent used inside a ring that fills to it, green under 60, yellow under 85 and red past
 * that, as the widgets have it. A dash until the computer's usage has been read; it moves as a reply ends when
 * the reply says its limits, else is read again, at most once a minute.
 */
@Composable
private fun UsageRing(client: VisionClient, state: ChatsState, status: VisionClient.Status, onClick: () -> Unit) {
    val cards by client.usageSeen.collectAsStateWithLifecycle()
    val online = status.link == Link.Online
    val busy = state.active?.busy == true
    LaunchedEffect(online, busy, status.current?.id, state.provider, state.account(state.provider)) { if (online && !busy) client.refreshUsage(state.provider) }
    val percent = cards?.let { ringPercent(it.of(state::account), state.provider) }
    val fraction by animateFloatAsState(((percent ?: 0.0) / 100).toFloat().coerceIn(0f, 1f), label = "usage")
    val panes = LocalPanes.current
    val tint = when {
        (percent ?: 0.0) >= 85 -> panes.red
        (percent ?: 0.0) >= 60 -> Color(0xFFFFCC00)
        else -> panes.green
    }
    val track = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.14f)
    Glass(percent?.let { "Usage, ${it.roundToInt()} percent used" } ?: "Usage", onClick = onClick) {
        Box(
            Modifier.size(30.dp).drawBehind {
                val line = Stroke(2.dp.toPx(), cap = StrokeCap.Round)
                val inset = 1.dp.toPx()
                drawCircle(track, size.minDimension / 2 - inset, style = line)
                drawArc(tint, -90f, 360 * fraction, false, Offset(inset, inset), Size(size.width - 2 * inset, size.height - 2 * inset), style = line)
            },
            Alignment.Center,
        ) {
            Text(
                percent?.let { "${it.roundToInt()}" } ?: "–", color = MaterialTheme.colorScheme.onSurface, maxLines = 1,
                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Bold, fontFeatureSettings = "tnum"),
            )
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
        val chat = state.active
        // Opened from another computer's row: its title holds the screen while that computer says hello.
        val opening = chat?.takeIf { it.id == state.landing && status.link != Link.Offline }
        if (scout == null) Scout(if (opening != null) Mood.Focused else if (state.onPhone) Mood.of(Link.Online) else Mood.of(status.link), 99.dp, pettable = true)
        else Buddy(scout.look, if (status.link == Link.Online) Mood.of(scout.mood) else Mood.of(status.link), 141.dp)
        val ink = MaterialTheme.colorScheme.onSurfaceVariant
        val fresh = scout == null && opening == null && (status.current != null || state.onPhone)
        if (fresh && (state.onPhone || status.link == Link.Online || status.link == Link.Connecting)) Text(
            greeting, Modifier.padding(top = 16.dp).padding(horizontal = 36.dp), textAlign = TextAlign.Center, style = MaterialTheme.typography.titleLarge,
        )
        if (opening != null) Column(Modifier.padding(top = 18.dp).padding(horizontal = 36.dp), Arrangement.spacedBy(6.dp), Alignment.CenterHorizontally) {
            Text(state.name(opening), textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleMedium)
            Text("Opening on ${status.current?.name ?: "the other computer"}…", color = ink, style = MaterialTheme.typography.bodySmall)
        } else if (state.onPhone && status.others.isEmpty()) {
            val model = chat?.model ?: state.phoneModels.firstOrNull { it.id == state.nextModel }?.label.orEmpty()
            Row(Modifier.padding(top = 14.dp).height(40.dp), Arrangement.spacedBy(7.dp), Alignment.CenterVertically) {
                Icon(Icons.Phone, null, Modifier.size(16.dp), tint = ink)
                Text("$model on this phone", style = MaterialTheme.typography.bodySmall, color = ink)
            }
        } else if (!state.onPhone && status.link != Link.Online && chat == null && (state.phoneModels.isNotEmpty() || status.current == null)) {
            Spacer(Modifier.height(14.dp))
            if (state.phoneModels.isEmpty()) TextButton({ onPage(Page.Models) }) { Text("Get a model for this phone") }
            else TextButton({ client.talk.startOnPhone() }) { Text("Chat on this phone instead") }
        } else if (scout == null) PlaceLine(state, status, picker) { onPage(Page.Folder) }
    }
}

/**
 * Where a fresh chat runs and works, one plain line under the greeting: "● Laptop · src ›". The computer is named when
 * several are paired, with its state as a dot; a tap picks another folder, or computer. Gone once something is said.
 */
@Composable
private fun PlaceLine(state: ChatsState, status: VisionClient.Status, picker: Picker, onTap: () -> Unit) {
    val chat = state.active
    val several = status.others.isNotEmpty() && (state.drafting || chat == null)
    val folder = (chat?.folder ?: state.nextFolder?.label ?: picker.catalogue?.folder).orEmpty().takeIf { status.link == Link.Online && !state.onPhone && it.isNotEmpty() }
    if (!several && folder == null) return
    val ink = MaterialTheme.colorScheme.onSurfaceVariant
    val panes = LocalPanes.current
    val dot = when (status.link) {
        Link.Online -> panes.green
        Link.Connecting -> panes.working
        else -> ink.copy(alpha = 0.5f)
    }
    Row(
        Modifier.padding(top = 10.dp).padding(horizontal = 36.dp).press(sink = 0.96f, label = "Choose another computer or folder", onClick = onTap).height(40.dp).padding(horizontal = 12.dp),
        Arrangement.spacedBy(7.dp), Alignment.CenterVertically,
    ) {
        if (state.onPhone) {
            Icon(Icons.Computer, null, Modifier.size(15.dp), tint = ink)
            Text("Run on a computer", style = MaterialTheme.typography.bodyMedium)
        } else if (several) {
            Box(Modifier.size(7.dp).clip(CircleShape).background(dot))
            Text(status.current?.name.orEmpty(), maxLines = 1, style = MaterialTheme.typography.bodyMedium)
            if (folder != null) Text("·", color = ink.copy(alpha = 0.6f))
        }
        if (folder != null) {
            Icon(Icons.Folder, null, Modifier.size(15.dp), tint = ink)
            Text(Message.baseName(folder).ifEmpty { folder }, Modifier.weight(1f, fill = false), ink, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
        }
        Icon(Icons.Right, null, Modifier.size(12.dp), tint = ink.copy(alpha = 0.6f))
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
    // …or to the very one, where the computer told which.
    LaunchedEffect(state.found, messages) {
        val at = messages.indexOfFirst { it.id == (state.found ?: return@LaunchedEffect) }
        if (at >= 0) {
            follow = false
            list.scrollToItem(at)
            client.talk.foundSeen()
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
    LaunchedEffect(sent) { if (find.isEmpty() && state.found == null) follow = true }  // not the one a search just scrolled to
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
