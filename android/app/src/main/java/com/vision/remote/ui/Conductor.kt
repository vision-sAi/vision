package com.vision.remote.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.FlowRowScope
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.ConductorItem
import com.vision.remote.core.ConductorItem.Stand
import com.vision.remote.core.ConductorState
import com.vision.remote.core.ConductorWords
import com.vision.remote.core.JobRef
import com.vision.remote.core.JobUpdate
import com.vision.remote.core.WorkDiff
import com.vision.remote.net.VisionClient
import kotlinx.coroutines.delay

// Conductor in the chat and the drawer: its row, the strip on top of its chat, the cards under its replies and what its jobs
// say on the way. Activity, where all of it is listed, is in Activity.kt. ConductorViews.swift is the twin of both.

/** How a thing stands, in a colour: amber needs you, green is ready, violet is at work. */
enum class Tone(private val light: Long, private val dark: Long) {
    Amber(0xFFC88400, 0xFFFFC46B), Green(0xFF1FA86A, 0xFF5BE3A0), Red(0xFFD23F4A, 0xFFFF7B86), Violet(0xFF7C5CFF, 0xFF8B6CFF), Idle(0x993C3C43, 0x99EBEBF5);

    val colour: Color @Composable get() = Color(if (isSystemInDarkTheme()) dark else light)

    companion object {
        fun of(stand: Stand): Tone = when (stand) {
            Stand.Merge -> Green
            Stand.Question, Stand.Asking -> Amber
            Stand.Failed -> Red
            Stand.Working -> Violet
            else -> Idle
        }
    }
}

private val CONDUCTOR = Brush.linearGradient(listOf(Color(0xFF7C5CFF), Color(0xFF5B8CFF)))
private val CARD = RoundedCornerShape(20.dp)

val callout: TextStyle @Composable get() = MaterialTheme.typography.bodyLarge.copy(fontSize = 16.sp, lineHeight = 22.sp)
private val TextStyle.strong get() = copy(fontWeight = FontWeight.SemiBold)

/** A page of Activity's sheet. */
sealed interface ActivityPage {
    data object All : ActivityPage
    data class Job(val job: JobRef) : ActivityPage
    data class Session(val job: JobRef) : ActivityPage
    data class Changes(val job: JobRef) : ActivityPage
    data class File(val job: JobRef, val file: WorkDiff.File) : ActivityPage
    data object Computers : ActivityPage
}

/** Where Activity's sheet is: the pages from its list to the one on screen; empty while it is down. */
@Stable
class ActivityRoute {
    var path by mutableStateOf(emptyList<ActivityPage>())
        private set
    private val held = mutableMapOf<ActivityPage, Any>()

    /** On to these pages, from the chat with the sheet opened on them. */
    fun open(vararg pages: ActivityPage) { path = path.ifEmpty { listOf(ActivityPage.All) } + pages }

    fun back() {
        held.remove(path.last())
        path = path.dropLast(1)
    }

    /** Another page in this one's place, with what was opened from it gone. */
    fun swap(page: ActivityPage, next: ActivityPage) {
        val at = path.lastIndexOf(page)
        if (at >= 0) path = path.take(at) + next
    }

    fun close() {
        path = emptyList()
        held.clear()
    }

    /** What a page has read, kept while a page opened from it is up. */
    @Suppress("UNCHECKED_CAST")
    fun <T : Any> hold(page: ActivityPage, make: () -> T): T = held.getOrPut(page, make) as T
}

val LocalActivity = staticCompositionLocalOf { ActivityRoute() }

/** What a tap on a thing opens: a worker's page, or the chat it is about; null when it has neither. */
fun ActivityRoute.opener(item: ConductorItem, client: VisionClient): (() -> Unit)? {
    val job = item.job
    return if (job != null) ({ open(ActivityPage.Job(job)) })
    else if (!item.mine && item.chat.isNotEmpty()) ({ if (client.conductor.openChat(item)) close() })
    else null
}

/** Its sign on its tile. */
@Composable
fun ConductorMark(size: Dp = 40.dp) = Box(Modifier.size(size).clip(RoundedCornerShape(size * 0.28f)).background(CONDUCTOR), Alignment.Center) {
    Icon(Icons.Conductor, null, Modifier.size(size * 0.5f), tint = Color.White)
}

enum class Look { Merge, Accent, Quiet }

/** One of Conductor's buttons: green to merge, the accent for the answer a tap most likely wants, grey for the rest. */
@Composable
fun Pill(label: String, look: Look = Look.Quiet, enabled: Boolean = true, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val dark = isSystemInDarkTheme()
    val shape = RoundedCornerShape(18.dp)
    val ground = when (look) {
        Look.Merge -> Modifier.background(Color(if (dark) 0xFF5BE3A0 else 0xFF14804D))
        Look.Accent -> Modifier.background(CONDUCTOR)
        Look.Quiet -> Modifier.background(MaterialTheme.colorScheme.onSurface.copy(alpha = 0.08f))
    }
    val ink = when (look) {
        Look.Merge -> if (dark) Color(0xFF0C2417) else Color.White
        Look.Accent -> Color.White
        Look.Quiet -> MaterialTheme.colorScheme.onSurface
    }
    Box(
        Modifier.alpha(if (enabled) 1f else 0.4f).press(enabled, onClick = onClick).padding(vertical = 3.dp).then(modifier).clip(shape).then(ground).heightIn(min = 36.dp).padding(15.dp, 8.dp),
        Alignment.Center,
    ) { Text(label, color = ink, textAlign = TextAlign.Center, style = MaterialTheme.typography.labelLarge.strong) }
}

@Composable
fun Pills(content: @Composable FlowRowScope.() -> Unit) = FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(2.dp), content = content)

/** The card everything of Conductor's sits on. */
@Composable
fun Modifier.conductorCard(): Modifier =
    fillMaxWidth().clip(CARD).background(LocalPanes.current.group).border(1.dp, MaterialTheme.colorScheme.onSurface.copy(alpha = 0.08f), CARD)

/** A button at work: what it is doing stands in its place. */
@Composable
fun Doing(words: String) = Row(Modifier.heightIn(min = 42.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
    CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
    Text(words, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.labelLarge)
}

@Composable
fun Refused(why: String, modifier: Modifier = Modifier) = Text(why, modifier, Tone.Red.colour, style = MaterialTheme.typography.bodySmall)

/** Beside the first line of words of this height. */
@Composable
fun ToneDot(tone: Tone, line: Dp = 22.dp) = Box(Modifier.size(8.dp, line), Alignment.Center) { Box(Modifier.size(8.dp).clip(CircleShape).background(tone.colour)) }

/** What a thing is headed with, the computer it is on kept quiet beside its project. */
@Composable
fun headed(words: String, computer: String): AnnotatedString {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val whose = " · $computer"
    val at = if (computer.isEmpty()) -1 else words.indexOf(whose)
    return if (at < 0) AnnotatedString(words) else buildAnnotatedString {
        append(words.take(at))
        withStyle(SpanStyle(quiet, fontWeight = FontWeight.Normal)) { append(whose) }
        append(words.drop(at + whose.length))
    }
}

// -- the drawer

/** On top of the drawer: what is at work under its name, and how many things need the user. `machine`: whose it is, where each computer has its own. */
@Composable
fun ConductorRow(client: VisionClient, machine: String?, onClick: () -> Unit) {
    val board by client.conductor.board.collectAsStateWithLifecycle()
    val state = board.state
    val needs = if (state?.unreachable == null) state?.needsCount ?: 0 else 0  // not reached, its counts are old news
    val glance = listOf(if (state?.isShared == true) "" else machine.orEmpty(), ConductorWords.glance(state)).filter(String::isNotEmpty).joinToString(" · ")
    Row(
        Modifier.padding(top = 12.dp).fillMaxWidth().press(sink = 0.98f, onClick = onClick).heightIn(min = 60.dp).padding(12.dp, 8.dp), Arrangement.spacedBy(14.dp), Alignment.CenterVertically,
    ) {
        ConductorMark()
        Column(Modifier.weight(1f)) {
            Text("Conductor", style = MaterialTheme.typography.titleSmall)
            Text(glance, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
        }
        if (needs > 0) Text(
            ConductorWords.needs(needs), Modifier.clip(CircleShape).background(Color(if (isSystemInDarkTheme()) 0xFFFFC46B else 0xFFFFD28A)).padding(10.dp, 4.dp),
            Color(0xFF3A2500), maxLines = 1, style = MaterialTheme.typography.labelMedium,
        )
    }
}

/** Under that row while the phone has a computer Conductor doesn't work on: the way to where that is set up. Looked into or put away, it is gone for good. */
@Composable
fun ConductorOffer(client: VisionClient, status: VisionClient.Status, onOpen: () -> Unit) {
    val board by client.conductor.board.collectAsStateWithLifecycle()
    val offer by client.conductor.offer.collectAsStateWithLifecycle()
    if (offer.done || offer.seen || client.conductor.apart(status, board.state).isEmpty()) return
    Row(Modifier.padding(start = 12.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.weight(1f).press(onClick = onOpen).heightIn(min = 40.dp), Alignment.CenterStart) {
            Text("Use one Conductor for all your computers", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelMedium)
        }
        PutAway(client.conductor::offerDone)
    }
}

/** The cross on an offer. */
@Composable
fun PutAway(onClick: () -> Unit) = Box(Modifier.press(onClick = onClick).size(40.dp), Alignment.Center) {
    Icon(Icons.Close, "Don't offer this again", Modifier.size(13.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
}

// -- its chat

/** Under the top bar of its chat: how much needs the user and how much is at work. A tap opens Activity. */
@Composable
fun ConductorStrip(client: VisionClient, online: Boolean) {
    val board by client.conductor.board.collectAsStateWithLifecycle()
    val state = board.state?.takeUnless(ConductorState::isEmpty) ?: return
    val route = LocalActivity.current
    val panes = LocalPanes.current
    val parts = buildList {
        if (state.needsCount > 0) add(Tone.Amber to ConductorWords.needs(state.needsCount))
        val until = state.pausedUntil
        if (until != null) add(Tone.Idle to if (until > 0) "Paused until ${ConductorWords.at(until)}" else "Paused")
        else if (state.workingCount > 0) add(Tone.Violet to "${state.workingCount} working")
    }
    Row(
        Modifier.padding(horizontal = 20.dp).fillMaxWidth().press(label = "Show everything going on", sink = 0.98f) { route.open() }.height(STRIP)
            .clip(CircleShape).background(panes.glass).border(0.75.dp, panes.glassEdge, CircleShape).padding(horizontal = 16.dp).alpha(if (online && state.unreachable == null) 1f else 0.55f),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Row(Modifier.weight(1f), Arrangement.spacedBy(18.dp), Alignment.CenterVertically) {
            for ((tone, words) in parts) Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                ToneDot(tone)
                Text(words, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
            }
            if (parts.isEmpty()) Text(
                if (state.needs.isEmpty()) "All caught up" else "${state.needs.size} for later", color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.labelLarge,
            )
        }
        Icon(Icons.Down, null, Modifier.size(13.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

val STRIP = 40.dp

/** The cards under a reply of Conductor's, each drawn as its thing stands now. */
@Composable
fun ConductorCards(cards: List<ConductorItem>, client: VisionClient) {
    val board by client.conductor.board.collectAsStateWithLifecycle()
    Column(Modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp)) {
        for (card in cards) ConductorCard(board.current(card), board.doing[card.id], board.refused[card.id], client)
    }
}

private const val NEWS = 4  // lines shown before the older ones fold away

/** What Conductor's jobs said on the way: each job's name once, its lines and when they were said. Quiet, as nobody has to do anything about it; a tap opens the job. */
@Composable
fun JobNews(updates: List<JobUpdate>, client: VisionClient) {
    var unfolded by rememberSaveable { mutableStateOf(false) }
    val route = LocalActivity.current
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val ink = MaterialTheme.colorScheme.onSurface
    val folded = if (unfolded || updates.size <= NEWS + 1) 0 else updates.size - NEWS  // (a fold of one line would take the room of that line)
    val runs = remember(updates, folded) {
        buildList<MutableList<JobUpdate>> { for (one in updates.drop(folded)) if (lastOrNull()?.last()?.agent == one.agent) last() += one else add(mutableListOf(one)) }
    }
    Column(Modifier.fillMaxWidth().animateContentSize().padding(vertical = 2.dp), Arrangement.spacedBy(12.dp)) {
        if (folded > 0) Row(
            Modifier.press(label = "Show what was said before") { unfolded = true }.padding(start = 30.dp, top = 6.dp, bottom = 6.dp), Arrangement.spacedBy(6.dp), Alignment.CenterVertically,
        ) {
            Icon(Icons.ChevronUp, null, Modifier.size(12.dp), tint = quiet)
            Text("$folded earlier", color = quiet, style = MaterialTheme.typography.labelMedium)
        }
        for (run in runs) Row(
            // (The computer's list knows whose computer it is on, too.)
            Modifier.fillMaxWidth().press(label = "Open the job", sink = 0.98f) {
                val job = run[0].job
                route.open(ActivityPage.Job(client.conductor.board.value.state?.item(job.item)?.job ?: job))
            }.height(IntrinsicSize.Min).padding(start = 11.dp, end = 4.dp),
            Arrangement.spacedBy(17.dp),
        ) {
            Box(Modifier.width(2.dp).fillMaxHeight().background(Tone.Violet.colour.copy(alpha = 0.45f)))
            Column(Modifier.weight(1f), Arrangement.spacedBy(5.dp)) {
                val (place, title) = run[0].place to run[0].title.takeIf { it != run[0].place }.orEmpty()
                Text(
                    buildAnnotatedString {
                        withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) { append(place.ifEmpty { title }) }
                        if (place.isNotEmpty() && title.isNotEmpty()) append("  $title")
                    },
                    color = quiet, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall,
                )
                for (one in run) Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    // The last thing said stands out, and a turning point over a step or a word that it is still at it.
                    val point = one.kind == JobUpdate.Kind.Point
                    val tone = if (one == updates.last()) ink.copy(alpha = if (point) 0.9f else 0.72f) else quiet.copy(alpha = if (point) 1f else 0.8f)
                    Text(one.text, Modifier.weight(1f).alignByBaseline(), tone, style = MaterialTheme.typography.bodyMedium)
                    Text(ConductorWords.said(one.at), Modifier.alignByBaseline(), LocalPanes.current.faint, maxLines = 1, style = MaterialTheme.typography.labelSmall)
                }
            }
        }
    }
}

/**
 * One thing that needs the user, with what can be done about it: a job to merge, a question, a worker that got stuck, another
 * chat that waits. A job where it was started shows how it goes. Settled, or needing nobody, it is one quiet line.
 * `inWords`: on the page of the job it is about, whose own field takes an answer in words; the card is only what it asks there.
 */
@Composable
fun ConductorCard(item: ConductorItem, doing: String?, refused: String?, client: VisionClient, inWords: (() -> Unit)? = null) {
    val route = LocalActivity.current
    val opener = if (inWords == null) route.opener(item, client) else null
    val closed = item.away && item.job == null  // its page has nothing to show without its computer: another chat's own screen is there
    Box(Modifier.fillMaxWidth().animateContentSize()) {
        if (item.isUnderWay) WorkingRow(item, opener.takeUnless { closed })
        else if (!item.needsYou || item.isSettled || item.started > 0) ConductorLine(item, opener.takeUnless { closed })
        else if (item.later && inWords == null) Later(item, refused) { client.conductor.go { putOff(item, false) } }
        else OpenCard(item, doing, refused, client, inWords, opener.takeUnless { closed }, hasOpener = opener != null)
    }
}

@Composable
private fun OpenCard(
    item: ConductorItem, doing: String?, refused: String?, client: VisionClient, inWords: (() -> Unit)?, opener: (() -> Unit)?, hasOpener: Boolean,
) = Column(Modifier.conductorCard().padding(16.dp), Arrangement.spacedBy(10.dp)) {
    val route = LocalActivity.current
    val desk = client.conductor
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    // A question's own words, or the computer's line on anything else. Why it couldn't be merged is said once: under the
    // buttons when they have just been told, else here.
    val words = if (item.whyNotMerged.isNotEmpty() && refused?.startsWith("Not merged") == true) "" else item.text.ifEmpty { item.line }
    Column(if (opener == null) Modifier else Modifier.press(sink = 0.99f, onClick = opener), Arrangement.spacedBy(6.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            if (inWords == null) ToneDot(Tone.of(item.state))
            Text(
                if (inWords == null) headed(item.cardTitle, item.computer) else AnnotatedString(words), Modifier.weight(1f), style = if (inWords == null) callout.strong else callout.copy(fontWeight = FontWeight.Medium),
                maxLines = if (inWords == null) 3 else Int.MAX_VALUE, overflow = TextOverflow.Ellipsis,
            )
            if (item.state == Stand.Question) QuestionMenu(item, doing == null, client, onJob = inWords != null)
        }
        if (inWords == null && words.isNotEmpty()) Text(words, color = MaterialTheme.colorScheme.onSurface.copy(alpha = 0.85f), style = callout)
        item.files?.takeIf { it.n > 0 }?.let { FileCount(it) }
        if (item.away && words != item.line && item.line.isNotEmpty()) WaitsFor(item.line)
    }
    @Composable
    fun NotYet() = Pill("Not yet") { desk.go { putOff(item, true) } }
    if (doing != null) Doing(doing) else when (item.state) {
        // A worker's question is answered by that worker, one of Conductor's own by Conductor.
        Stand.Question -> Answers(item, !(item.away && item.kind == ConductorItem.Kind.Job), { desk.go { answer(item, it) } }) { if (inWords != null) inWords() else client.talk.answerInWords(item) }
        Stand.Merge -> Pills {
            item.worker?.let { work ->
                Pill("Merge", Look.Merge, !item.away) { desk.go { merge(work) } }
                Pill("See the changes", enabled = !item.away) { item.job?.let { route.open(ActivityPage.Job(it), ActivityPage.Changes(it)) } ?: route.open(ActivityPage.Changes(work)) }
            }
            NotYet()
        }
        Stand.Failed -> Pills {
            item.worker?.let { work -> Pill("Try again", Look.Accent, !item.away) { desk.go { tryAgain(work) } } }
            if (hasOpener) Pill(if (item.job == null) "Open the chat" else "What happened", enabled = opener != null) { opener?.invoke() }
            NotYet()
        }
        else -> Pills {
            if (hasOpener) Pill("Open the chat", Look.Accent, opener != null) { opener?.invoke() }
            NotYet()
        }
    }
    if (refused != null) Refused(refused)
}

/** A question's options: pills when they are short, rows when they are long or say more under their name. Something else hands it to the composer. */
@Composable
private fun Answers(item: ConductorItem, enabled: Boolean, onAnswer: (String) -> Unit, onWords: () -> Unit) {
    if (item.options.size <= 4 && item.options.all { it.detail.isEmpty() && it.label.length <= 26 }) Pills {
        item.options.forEachIndexed { i, option -> Pill(option.label, if (i == 0) Look.Accent else Look.Quiet, enabled) { onAnswer(option.label) } }
        if (item.options.isEmpty()) Pill("Answer", Look.Accent, enabled, onClick = onWords) else Pill("Something else", enabled = enabled, onClick = onWords)
    } else Column(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp)) {
        for (option in item.options) Column(
            Modifier.alpha(if (enabled) 1f else 0.4f).fillMaxWidth().press(enabled, sink = 0.98f) { onAnswer(option.label) }.clip(RoundedCornerShape(14.dp))
                .background(MaterialTheme.colorScheme.onSurface.copy(alpha = 0.06f)).heightIn(min = 44.dp).padding(14.dp, 10.dp),
            Arrangement.spacedBy(2.dp, Alignment.CenterVertically),
        ) {
            Text(option.label, style = MaterialTheme.typography.labelLarge.strong)
            if (option.detail.isNotEmpty()) Text(option.detail, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
        }
        Pill("Something else", enabled = enabled, onClick = onWords)
    }
}

/** What is rarely wanted of a question, out of the answers' way. One that is a worker's own is closed with its job. */
@Composable
private fun QuestionMenu(item: ConductorItem, enabled: Boolean, client: VisionClient, onJob: Boolean) = Box {
    var open by remember { mutableStateOf(false) }
    val route = LocalActivity.current
    Box(Modifier.press(enabled) { open = true }.size(36.dp, 22.dp), Alignment.Center) { Icon(Icons.More, "More", Modifier.size(20.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant) }
    Choices(open, { open = false }) {
        if (!onJob) {
            item.worker?.let { worker ->
                Choice("Open the job", Icons.Right) {
                    open = false
                    route.open(ActivityPage.Job(worker))
                }
            }
            Choice("Answer later", Icons.Clock) {
                open = false
                client.conductor.go { putOff(item, true) }
            }
        }
        Choice(if (item.kind == ConductorItem.Kind.Job) "Close the job" else "Close the question", Icons.Close) {
            open = false
            client.conductor.go { dismiss(item) }
        }
    }
}

/** Put off: one line that brings it back. */
@Composable
private fun Later(item: ConductorItem, refused: String?, onShow: () -> Unit) = Row(
    Modifier.fillMaxWidth().heightIn(min = 40.dp).padding(horizontal = 4.dp), Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    Icon(Icons.Clock, null, Modifier.size(16.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
    Column(Modifier.weight(1f)) {
        Text(lined(item.headline, "For later"), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
        if (refused != null) Refused(refused)
    }
    Box(Modifier.press(label = "Show ${item.headline}", onClick = onShow).heightIn(min = 40.dp).padding(horizontal = 6.dp), Alignment.Center) {
        Text("Show", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge.strong)
    }
}

@Composable
private fun lined(name: String, standing: String): AnnotatedString {
    val faint = LocalPanes.current.faint
    return buildAnnotatedString {
        append(name)
        if (standing.isNotEmpty()) withStyle(SpanStyle(faint)) { append(" · $standing") }
    }
}

/** Why a card's buttons are off, where its own words say something else: "Waits for Mac mini to be back". */
@Composable
fun WaitsFor(line: String) = Row(horizontalArrangement = Arrangement.spacedBy(7.dp), verticalAlignment = Alignment.CenterVertically) {
    Icon(Icons.Clock, null, Modifier.size(13.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
    Text(line, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
}

/** "2 files +18 −4". */
@Composable
private fun FileCount(files: ConductorItem.Files) = Row(
    Modifier.clearAndSetSemantics { contentDescription = "${files.words}, ${files.added} lines added, ${files.removed} removed" }, Arrangement.spacedBy(6.dp),
) {
    Text(files.words, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.labelMedium)
    Counts(files.added, files.removed)
}

@Composable
fun Counts(added: Int, removed: Int, style: TextStyle = MaterialTheme.typography.labelMedium) {
    if (added > 0) Text("+$added", color = Tone.Green.colour, style = style)
    if (removed > 0) Text("−$removed", color = Tone.Red.colour, style = style)
}

/** A thing that needs nobody: at work, done, merged, answered. */
@Composable
fun ConductorLine(item: ConductorItem, onOpen: (() -> Unit)?) = Row(
    (if (onOpen == null) Modifier else Modifier.press(sink = 0.98f, onClick = onOpen)).fillMaxWidth().heightIn(min = 36.dp).padding(horizontal = 4.dp),
    Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Box(Modifier.width(16.dp), Alignment.Center) {
        if (item.ending == null) ToneDot(Tone.of(item.state), 8.dp)
        else if (item.settled.startsWith("Came back with a question")) Text("?", color = quiet, style = MaterialTheme.typography.labelLarge.strong)
        else Icon(if (item.cameToNothing) Icons.Close else Icons.Check, null, Modifier.size(13.dp), tint = quiet)
    }
    Text(lined(item.headline, item.ending ?: item.line), Modifier.weight(1f, fill = false), quiet, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
    if (onOpen != null) Icon(Icons.Right, null, Modifier.size(11.dp), tint = LocalPanes.current.faint)
}

/** How long something has been going, kept by the phone's own clock. */
@Composable
fun Elapsed(since: Double, style: TextStyle) {
    if (since <= 0) return
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(20_000)
            now = System.currentTimeMillis()
        }
    }
    Text(ConductorWords.clock(now / 1000.0 - since), color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, style = style)
}

/** Something at work: where, what, for how long, and what it is doing now. */
@Composable
fun WorkingRow(item: ConductorItem, onOpen: (() -> Unit)?) = Row(
    (if (onOpen == null) Modifier else Modifier.press(sink = 0.98f, onClick = onOpen)).conductorCard().padding(16.dp), Arrangement.spacedBy(10.dp),
) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val title = item.title.ifEmpty { item.chatTitle }
    ToneDot(Tone.of(item.state))
    Column(Modifier.weight(1f), Arrangement.spacedBy(3.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(
                buildAnnotatedString {
                    val alone = item.place.isEmpty() || title == item.place
                    withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) { append(if (alone) title.ifEmpty { item.place } else item.place) }
                    withStyle(SpanStyle(quiet)) {
                        if (item.computer.isNotEmpty()) append(" · ${item.computer}")
                        if (!alone && title.isNotEmpty()) append("  $title")
                    }
                },
                Modifier.weight(1f).alignByBaseline(), maxLines = 2, overflow = TextOverflow.Ellipsis, style = callout,
            )
            Box(Modifier.alignByBaseline()) {
                if (item.state == Stand.Usage && item.next > 0) Text(ConductorWords.at(item.next), color = quiet, style = MaterialTheme.typography.bodySmall)
                else if (item.state != Stand.Queued) Elapsed(if (item.since > 0) item.since else item.began, MaterialTheme.typography.bodySmall)
            }
        }
        // Another chat's worker says whose it is.
        val whose = if (item.mine || item.kind == ConductorItem.Kind.Chat || item.chatTitle == item.title) "" else item.chatTitle
        val under = listOf(whose, item.line).filter(String::isNotEmpty).joinToString(" · ")
        if (under.isNotEmpty()) Text(under, color = quiet, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
    }
}

// -- over the composer

/** Over the composer while it answers a question of Conductor's: which one, and a way out. */
@Composable
fun AnsweringBar(question: ConductorItem, onStop: () -> Unit) {
    val panes = LocalPanes.current
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Row(
        Modifier.fillMaxWidth().clip(CircleShape).background(panes.group).border(0.75.dp, panes.glassEdge, CircleShape).padding(start = 16.dp, end = 4.dp),
        Arrangement.spacedBy(9.dp), Alignment.CenterVertically,
    ) {
        Icon(Icons.Reply, null, Modifier.size(15.dp), tint = quiet)
        Text("Answering: ${question.text.ifEmpty { question.headline }}", Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
        Box(Modifier.press(onClick = onStop).size(38.dp), Alignment.Center) { Icon(Icons.Close, "Stop answering", Modifier.size(15.dp), tint = quiet) }
    }
}

/** …and while the computer Conductor lives on can't be reached from the one in use: nothing sent would arrive. */
@Composable
fun ConductorAwayBar(client: VisionClient) {
    val board by client.conductor.board.collectAsStateWithLifecycle()
    val name = board.state?.unreachable
    AnimatedVisibility(name != null) {
        val shape = RoundedCornerShape(18.dp)
        Row(
            Modifier.fillMaxWidth().clip(shape).background(LocalPanes.current.group).border(0.75.dp, LocalPanes.current.glassEdge, shape).padding(16.dp, 9.dp),
            Arrangement.spacedBy(9.dp), Alignment.CenterVertically,
        ) {
            Icon(Icons.Warning, null, Modifier.size(15.dp), tint = Tone.Amber.colour)
            Text(ConductorWords.away(name.orEmpty()), style = MaterialTheme.typography.labelMedium)
        }
    }
}

/** Its chat before anything has been said in it: what it is for, and a few things to ask, which a tap puts in the composer. */
@Composable
fun ConductorWelcome(client: VisionClient, online: Boolean, examples: Boolean, onExample: (String) -> Unit) {
    var place by rememberSaveable { mutableStateOf<String?>(null) }  // a project it knows by name
    LaunchedEffect(online) { if (online && place == null) place = client.conductor.place() }
    Column(Modifier.widthIn(max = 420.dp).padding(horizontal = 24.dp), Arrangement.spacedBy(24.dp), Alignment.CenterHorizontally) {
        Column(verticalArrangement = Arrangement.spacedBy(14.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            ConductorMark(64.dp)
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("One chat to run the rest", Modifier.fillMaxWidth().semantics { heading() }, textAlign = TextAlign.Center, style = MaterialTheme.typography.titleMedium)
                Text(
                    "Ask for anything, in any project. Conductor puts workers on it, checks what they did, and comes to you when something needs you.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodyMedium,
                )
            }
        }
        val asks: List<Pair<ImageVector, String>> = listOf(
            Icons.Wrench to (place?.let { "Look over $it and fix what's broken" } ?: "Find what's broken in my project and fix it"),
            Icons.Clock to "Every weekday at 8, sum up what happened yesterday",
            Icons.Eye to "Tell me when my site is back up",
        )
        if (examples) Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            for ((icon, words) in asks) Row(
                Modifier.press(label = "Put it in the message box", sink = 0.98f) { onExample(words) }.conductorCard().heightIn(min = 46.dp).padding(14.dp, 11.dp),
                Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
            ) {
                Icon(icon, null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.primary)
                Text(words, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}
