package com.vision.remote.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyItemScope
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.ConductorBoard
import com.vision.remote.core.ConductorItem
import com.vision.remote.core.ConductorItem.Stand
import com.vision.remote.core.ConductorJob
import com.vision.remote.core.ConductorState
import com.vision.remote.core.ConductorWords
import com.vision.remote.core.CrewAgent
import com.vision.remote.core.JobRef
import com.vision.remote.core.Linking
import com.vision.remote.core.Message
import com.vision.remote.core.ToolRow
import com.vision.remote.core.UpdatesLevel
import com.vision.remote.core.WorkDiff
import com.vision.remote.core.WorkLog
import com.vision.remote.core.WorkRow
import com.vision.remote.core.count
import com.vision.remote.net.ConductorDesk
import com.vision.remote.net.HttpError
import com.vision.remote.net.Pairing
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import java.io.IOException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest

// Activity: everything Conductor has going on, and the pages a worker's job opens to.

private val quiet: Color @Composable get() = MaterialTheme.colorScheme.onSurfaceVariant
private val small @Composable get() = MaterialTheme.typography.bodySmall
private val medium @Composable get() = MaterialTheme.typography.bodyMedium

@Composable
fun ActivitySheet(client: VisionClient, status: VisionClient.Status) {
    val route = LocalActivity.current
    val path = route.path
    if (path.isEmpty()) return
    val page = path.last()
    val title = when (page) {
        ActivityPage.All -> "Activity"
        ActivityPage.Computers -> "Computers"
        is ActivityPage.Job -> page.job.whereabouts.ifEmpty { "Job" }
        is ActivityPage.Session -> page.job.title.ifEmpty { "Session" }
        is ActivityPage.Changes -> "Changes"
        is ActivityPage.File -> Message.baseName(page.file.path)
    }
    Sheet(title, route::close, onBack = if (path.size > 1) route::back else null) {
        Slides(path, { it.size }, { it.lastOrNull().toString() }) { at ->
            when (val to = at.lastOrNull()) {
                null -> Unit
                ActivityPage.All -> Everything(client, status)
                ActivityPage.Computers -> ConductorComputers(client, status)
                is ActivityPage.Job -> JobPage(client, status, to)
                is ActivityPage.Session -> SessionPage(client, status, to)
                is ActivityPage.Changes -> ChangesPage(client, to)
                is ActivityPage.File -> FilePage(client, to)
            }
        }
    }
}

// -- the list

private const val FEW = 6

/** By what it asks of the user: what needs them, what is at work, what waits in the background, and what is done. */
@Composable
private fun Everything(client: VisionClient, status: VisionClient.Status) {
    val route = LocalActivity.current
    val desk = client.conductor
    val board by desk.board.collectAsStateWithLifecycle()
    val offer by desk.offer.collectAsStateWithLifecycle()
    val state = board.state
    var allBackground by rememberSaveable { mutableStateOf(false) }
    var allDone by rememberSaveable { mutableStateOf(false) }
    // Out of reach for a moment, not just for the blink of a reconnect.
    var away by remember { mutableStateOf(false) }
    LaunchedEffect(status.link) {
        if (status.link == Link.Online) away = false else {
            delay(2000)
            away = true
        }
    }
    fun LazyListScope.title(words: String) = item("title $words") { SectionTitle(words) }
    // By its section too: a thing that moves to another is another row there.
    fun LazyListScope.section(name: String, of: List<ConductorItem>, row: @Composable LazyItemScope.(ConductorItem) -> Unit) {
        if (of.isEmpty()) return
        title(name)
        items(of, key = { "$name ${it.id}" }) { Box(Modifier.animateItem()) { row(it) } }
    }
    LazyColumn(Modifier.fillMaxSize().navigationBarsPadding(), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 24.dp)) {
        val until = state?.pausedUntil
        val unreachable = state?.unreachable
        val notice = when {
            away -> "Can't reach the computer, so this is how things stood. If it is asleep, work goes on when it wakes."
            unreachable != null -> "${ConductorWords.away(unreachable)} This is how things stood."
            until != null -> if (until > 0) "Out of usage. Work goes on by itself, ${ConductorWords.goesOn(until)}." else "Out of usage. Work goes on by itself once there is more."
            else -> null
        }
        if (notice != null) item("notice") {
            Row(Modifier.padding(top = 4.dp).conductorCard().padding(14.dp), Arrangement.spacedBy(10.dp)) {
                Icon(if (until != null && !away && unreachable == null) Icons.Clock else Icons.Warning, null, Modifier.padding(top = 2.dp).size(16.dp), tint = Tone.Amber.colour)
                Text(notice, style = medium)
            }
        }
        section("Needs you", board.waiting) { ConductorCardRow(it, board, client) }
        val others = desk.apart(status, state)
        if (!offer.done && others.isNotEmpty() && unreachable == null) item("offer") {
            LinkOffer(others.map(Pairing::name), { route.open(ActivityPage.Computers) }, desk::offerDone)
        }
        section("Working", state?.working.orEmpty()) { item ->
            Box(Modifier.padding(bottom = 10.dp)) { WorkingRow(item, rowOpener(item, client)) }
        }
        val background = state?.background.orEmpty()
        section("In the background", if (allBackground) background else background.take(FEW)) { BackgroundRow(it, board, client) }
        if (background.size > FEW) item("more background") { More(allBackground, background.size) { allBackground = !allBackground } }
        val done = state?.done.orEmpty()
        val (today, before) = (if (allDone) done else done.take(FEW)).partition { ConductorWords.isToday(it.at) }
        section("Done today", today) { DoneRow(it, rowOpener(it, client)) }
        section("Done yesterday", before) { DoneRow(it, rowOpener(it, client)) }
        if (done.size > FEW) item("more done") { More(allDone, done.size) { allDone = !allDone } }
        if (state?.isEmpty != false) item("empty") {
            Column(Modifier.fillMaxWidth().padding(24.dp, 100.dp), Arrangement.spacedBy(12.dp), Alignment.CenterHorizontally) {
                ConductorMark(48.dp)
                Text("Nothing going on", style = MaterialTheme.typography.titleSmall)
                Text("Work you hand to Conductor shows up here while it runs, and what came of it after.", color = quiet, textAlign = TextAlign.Center, style = medium)
            }
        }
    }
}

@Composable
private fun ConductorCardRow(item: ConductorItem, board: ConductorBoard, client: VisionClient) =
    Box(Modifier.padding(bottom = 10.dp)) { ConductorCard(item, board.doing[item.id], board.refused[item.id], client) }

/** A worker of Conductor's opens its page; what belongs to another chat opens that chat, unless that is on a computer that is off. */
@Composable
private fun rowOpener(item: ConductorItem, client: VisionClient): (() -> Unit)? {
    val route = LocalActivity.current
    val job = item.job
    return if (job != null) ({ route.open(ActivityPage.Job(job)) })
    else if (item.chat.isEmpty() || item.away) null
    else ({ if (client.conductor.openChat(item)) route.close() })
}

@Composable
private fun SectionTitle(words: String, modifier: Modifier = Modifier.padding(start = 4.dp, end = 4.dp, top = 18.dp, bottom = 8.dp)) =
    Text(words, modifier.semantics { heading() }, quiet, style = MaterialTheme.typography.labelMedium)

@Composable
private fun More(all: Boolean, count: Int, onClick: () -> Unit) = Box(Modifier.press(onClick = onClick).heightIn(min = 44.dp).padding(start = 38.dp, end = 12.dp), Alignment.CenterStart) {
    Text(if (all) "Show fewer" else "Show all $count", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
}

/** A watch, a reminder or a scheduled prompt, with when it runs: a tap offers what can be done with it. */
@Composable
private fun BackgroundRow(item: ConductorItem, board: ConductorBoard, client: VisionClient) = Box {
    var open by remember { mutableStateOf(false) }
    val route = LocalActivity.current
    val watch = item.kind == ConductorItem.Kind.Watch
    fun pick(what: () -> Unit) {
        open = false
        what()
    }
    Column(Modifier.fillMaxWidth().press(sink = 0.98f) { open = true }.heightIn(min = 44.dp).padding(4.dp, 10.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(if (watch) Icons.Eye else if (item.kind == ConductorItem.Kind.Reminder) Icons.Bell else Icons.Clock, null, Modifier.size(22.dp, 18.dp), tint = quiet)
            Text(headed(item.headline, item.computer), Modifier.weight(1f), maxLines = 2, overflow = TextOverflow.Ellipsis, style = callout)
            val at = if (watch) "watching" else if (item.next > 0) ConductorWords.step(ConductorWords.at(item.next)) else ""
            Text(board.doing[item.id] ?: at, color = quiet, maxLines = 1, style = small)
        }
        board.refused[item.id]?.let { Refused(it, Modifier.padding(start = 34.dp)) }
    }
    Choices(open, { open = false }) {
        Text(item.line.ifEmpty { item.headline }, Modifier.widthIn(max = 260.dp).padding(16.dp, 8.dp), quiet, style = small)
        if (!item.away) {
            if (item.kind == ConductorItem.Kind.Prompt) Choice("Run it now", Icons.Play) { pick { client.conductor.go { runNow(item) } } }
            if (item.chat.isNotEmpty() && item.chat != board.state?.chat) Choice("Open its chat", Icons.Right) { pick { if (client.conductor.openChat(item)) route.close() } }
            Choice(if (watch) "Stop watching" else "Cancel it", Icons.Trash, danger = true) { pick { client.conductor.go { cancel(item) } } }
        }
    }
}

/** Something that ended, and when. */
@Composable
private fun DoneRow(item: ConductorItem, onOpen: (() -> Unit)?) = Row(
    (if (onOpen == null) Modifier else Modifier.press(sink = 0.98f, onClick = onOpen)).fillMaxWidth().heightIn(min = 44.dp).padding(4.dp, 10.dp),
    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    Icon(if (item.state == Stand.Stopped) Icons.Close else Icons.Check, item.ending ?: "Done", Modifier.size(22.dp, 14.dp), tint = quiet)
    Text(headed(item.headline, item.computer), Modifier.weight(1f), maxLines = 2, overflow = TextOverflow.Ellipsis, style = callout)
    Text(ConductorWords.time(item.at), color = quiet, maxLines = 1, style = small)
}

/** While Conductor works on one of the phone's computers only: once, until it is taken up or put away. */
@Composable
private fun LinkOffer(others: List<String>, onOpen: () -> Unit, onPutAway: () -> Unit) = Column(
    Modifier.padding(top = 18.dp, bottom = 10.dp).conductorCard().padding(start = 16.dp, end = 6.dp, top = 8.dp, bottom = 14.dp), Arrangement.spacedBy(8.dp),
) {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Column(Modifier.weight(1f).padding(top = 8.dp), Arrangement.spacedBy(6.dp)) {
            Text("Let Conductor work on ${ConductorWords.and(others)} too", style = callout.copy(fontWeight = FontWeight.SemiBold))
            Text("One Conductor for all your computers, the same whichever of them the app is on.", color = quiet, style = medium)
        }
        PutAway(onPutAway)
    }
    Pill("Set it up", Look.Accent, onClick = onOpen)
}

// -- a job

/** Reads a worker's session, over and over while it works; `brief`: without what the calls gave back. */
@Stable
class WorkFollower(private val limit: Int, private val brief: Boolean) {
    var log by mutableStateOf(WorkLog())
        private set
    var unknown by mutableStateOf(false)  // its Vision is from before sessions could be read
        private set
    var failed by mutableStateOf<String?>(null)
        private set
    private var fetching = false

    /** Until the page goes, or for the one time when its worker has stopped. */
    suspend fun follow(job: JobRef, desk: ConductorDesk, working: Boolean) {
        do {
            try {
                log = (if (log.loaded) log.follow(desk.session(job, maxOf(limit, 30), brief, since = log.rev)) else null) ?: WorkLog.begin(desk.session(job, limit, brief))
                failed = null
            } catch (e: IOException) {
                if (e is HttpError && (e.code == 405 || e.code == 404 && !log.loaded)) unknown = true else failed = ConductorDesk.why(e)
            }
            if (!working || unknown) return
            delay(2000)
        } while (true)
    }

    suspend fun earlier(job: JobRef, desk: ConductorDesk) {
        val first = log.rows.firstOrNull()?.id ?: return
        if (!log.hasEarlier || fetching) return
        fetching = true
        try { log = log.before(desk.session(job, limit, brief, before = first)) } catch (_: IOException) {} finally { fetching = false }  // again with the next scroll
    }
}

/** What a job's page has read, and what is asked of it. */
@Stable
private class JobHold {
    val follower = WorkFollower(8, brief = true)
    var full by mutableStateOf<ConductorJob?>(null)
    var missing by mutableStateOf<String?>(null)  // why the page couldn't be read
    var refused by mutableStateOf<String?>(null)  // why the last thing asked of it didn't work
    var stopping by mutableStateOf(false)
}

private fun JobRef.carried(on: ConductorJob) = copy(agent = on.id, title = on.title.ifEmpty { title })

private val CrewAgent.paused get() = retryAt * 1000 > System.currentTimeMillis()

/**
 * One worker: what it was asked, what it is doing, what it came back with or waits to be told, and a field to tell it
 * something. The page follows it live and stays put when it ends: what it did takes the place of what it is doing.
 */
@Composable
private fun JobPage(client: VisionClient, status: VisionClient.Status, page: ActivityPage.Job) {
    val job = page.job
    val route = LocalActivity.current
    val desk = client.conductor
    val board by desk.board.collectAsStateWithLifecycle()
    val chats by client.talk.state.collectAsStateWithLifecycle()
    val hold = remember(page) { route.hold(page) { JobHold() } }
    val full = hold.full
    val live = chats.crew[job.chat]?.firstOrNull { it.id == job.agent }  // as its chat's frames keep it, ahead of what was fetched
    val item = board.state?.item(job.item)  // its row in the computer's list, which words how it stands
    // "" until it is known. The computer has one whose work it is merging as "working", which the worker isn't.
    val merging = live?.merging ?: full?.merging ?: false
    val merged = live?.merged == true || full?.merged == true
    val state = if (merging) "merging" else live?.state ?: full?.state.orEmpty()
    val working = state == "working"
    val toMerge = state == "review" && !merged && job.item !in board.settled
    val question = board.question(job)
    val away = board.isAway(job)
    val queued = working && (live?.queued ?: full?.queued ?: false)
    val retryAt = live?.retryAt ?: full?.retryAt ?: 0.0
    val paused = working && retryAt * 1000 > System.currentTimeMillis()
    val busy = working && !queued && !paused && !away
    val online = status.link == Link.Online
    LaunchedEffect(live?.state ?: item?.state, live?.queued, away, online) {
        try {
            hold.full = desk.job(job)
            hold.missing = null
        } catch (e: IOException) {
            hold.missing = ConductorDesk.why(e)
        }
    }
    LaunchedEffect(live?.state ?: item?.state, busy, away, online) { hold.follower.follow(job, desk, busy) }
    val typing = remember { FocusRequester() }

    val standing: Pair<String, Tone> = when {
        away && working && !item?.line.isNullOrEmpty() -> item.line to Tone.Idle  // "Waits for Mac mini to be back"
        merging || toMerge && job.item in board.doing -> "Merging" to Tone.Green
        question != null && !working -> "Has a question for you" to Tone.Amber
        // Conductor has it: it is looking at the question, or passing the answer on. Its list says which.
        state == "stopped" && full?.gone != true && (live?.question ?: full?.question.orEmpty()).isNotEmpty() ->
            if (item?.state == Stand.Working && item.line.isNotEmpty()) item.line to Tone.Violet else "Has a question" to Tone.Idle
        paused -> "Out of usage, goes on ${ConductorWords.goesOn(retryAt)}" to Tone.Idle
        queued -> "Waiting its turn" to Tone.Idle
        working -> "Working" to Tone.Violet
        state == "review" -> (if (toMerge) "Ready to merge" else "Merged") to Tone.Green
        state == "failed" -> "Got stuck" to Tone.Red
        state == "stopped" -> (if (full?.gone == true) "Closed" else "Stopped") to Tone.Idle
        else -> (if (merged) "Merged" else "Done") to Tone.Green
    }

    Column(Modifier.fillMaxSize().imePadding()) {
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp).padding(top = 4.dp, bottom = 24.dp), Arrangement.spacedBy(22.dp)) {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(full?.title?.ifEmpty { null } ?: job.title.ifEmpty { "Job" }, Modifier.semantics { heading() }, style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.Bold))
                if (state.isNotEmpty()) Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    val (words, tone) = standing
                    ToneDot(tone)
                    Text(words, Modifier.weight(1f, fill = false), if (tone == Tone.Idle) quiet else tone.colour, style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold))
                    if (working && !queued && !paused) Elapsed(live?.beganAt ?: full?.beganAt ?: 0.0, medium)
                    else if (!working && !merging && question == null && full != null && full.workedS >= 60) Text("took ${ConductorWords.clock(full.workedS)}", color = quiet, style = medium)
                }
            }
            if (question != null) ConductorCard(question, board.doing[question.id], board.refused[question.id], client, inWords = { typing.requestFocus() })
            if (full == null) hold.missing.let { missing ->
                if (missing != null) Text(missing, color = quiet, style = medium)
                else Box(Modifier.fillMaxWidth().padding(top = 40.dp), Alignment.Center) { CircularProgressIndicator(Modifier.size(26.dp), strokeWidth = 2.5.dp) }
            }
            if (full != null && !working) Report(full, state)
            JobActions(client, page, hold, board, item, question, toMerge, merging, merged, working, away)
            if (hold.follower.log.loaded) Doings(page, hold.follower.log, working, busy, state == "failed")
            else if (hold.follower.unknown || hold.follower.failed != null) Steps(live?.steps?.ifEmpty { null } ?: full?.steps.orEmpty(), busy, state == "failed")
            if (!full?.task.isNullOrEmpty()) AskedCard(full.task)
            if (full != null) Column(Modifier.padding(horizontal = 4.dp), Arrangement.spacedBy(8.dp)) {
                // Where and with what it works, small and last.
                val rows = listOf(Icons.Folder to full.folder, Icons.Branch to full.branch, Icons.Sparkles to listOf(full.model, full.effort).filter(String::isNotEmpty).joinToString(" · "))
                for ((icon, words) in rows) if (words.isNotEmpty()) Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(icon, null, Modifier.size(15.dp), tint = quiet)
                    Text(words, color = quiet, maxLines = 1, overflow = if (icon == Icons.Folder) TextOverflow.StartEllipsis else TextOverflow.MiddleEllipsis, style = small)
                }
            }
        }
        TellField(tellHint(board, job, working, toMerge || merging), board.isDeaf(job), typing, desk) { text ->
            hold.refused = null
            if (question != null) answer(question, text)  // why it couldn't be sent is on the question's card
            else try {
                val now = tell(job, text)
                // A word to one whose work was merged goes to a new worker that carries it on: its page takes this one's place.
                if (now.id == job.agent) hold.full = now else route.swap(page, ActivityPage.Job(job.carried(now)))
                true
            } catch (e: IOException) {
                hold.refused = ConductorDesk.why(e)
                false
            }
        }
    }
}

/** What it came back with: its summary, why it stopped, and its lists folded. */
@Composable
private fun Report(full: ConductorJob, state: String) {
    val error = full.error.takeIf { it.isNotEmpty() && it != full.summary && state == "failed" }
    if (error != null || full.summary.isNotEmpty()) SelectionContainer {
        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (error != null) Text(ConductorWords.sentence(error), color = Tone.Red.colour, style = MaterialTheme.typography.bodyLarge)
            if (full.summary.isNotEmpty()) Text(full.summary, style = MaterialTheme.typography.bodyLarge)
        }
    }
    if (full.lists.isNotEmpty()) Column(Modifier.conductorCard()) {
        full.lists.forEachIndexed { i, (title, items) ->
            if (i > 0) Between(inset = false)
            var open by rememberSaveable(title) { mutableStateOf(false) }
            Row(
                Modifier.fillMaxWidth().press(sink = 0.99f) { open = !open }.semantics { stateDescription = if (open) "Open" else "Folded" }.heightIn(min = 48.dp).padding(horizontal = 16.dp),
                Arrangement.spacedBy(8.dp), Alignment.CenterVertically,
            ) {
                Text(title, Modifier.weight(1f), style = MaterialTheme.typography.labelLarge)
                Text("${items.size}", color = quiet, style = medium)
                Icon(Icons.Right, null, Modifier.size(13.dp).rotate(if (open) 90f else 0f), tint = LocalPanes.current.faint)
            }
            AnimatedVisibility(open) {
                SelectionContainer {
                    Column(Modifier.padding(horizontal = 16.dp).padding(bottom = 16.dp), Arrangement.spacedBy(10.dp)) { for (words in items) Text(words, style = callout) }
                }
            }
        }
    }
}

/** Merge, See the changes and Stop, as they apply. */
@Composable
private fun JobActions(
    client: VisionClient, page: ActivityPage.Job, hold: JobHold, board: ConductorBoard, item: ConductorItem?, question: ConductorItem?,
    toMerge: Boolean, merging: Boolean, merged: Boolean, working: Boolean, away: Boolean,
) {
    val job = page.job
    val route = LocalActivity.current
    val desk = client.conductor
    // (A question that is the worker's own says it on its card.)
    val onCard = question?.id == job.item
    val doing = if (merging) "Merging…" else if (onCard) null else board.doing[job.item]
    val why = board.refused[job.item]?.takeUnless { onCard } ?: hold.refused ?: item?.whyNotMerged?.takeIf { toMerge && doing == null && it.isNotEmpty() }
    val changes = !hold.full?.branch.isNullOrEmpty() && !merged
    if (!toMerge && !merging && !working && !changes && why == null) return
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (doing != null) Doing(doing) else Pills {
            if (toMerge) Pill("Merge", Look.Merge, !away) { desk.go { merge(job) } }
            if (changes) Pill("See the changes", enabled = !away) { route.open(ActivityPage.Changes(job)) }
            // It hasn't begun there, so there is nothing to stop: it needn't begin at all.
            if (working && away && item?.state == Stand.Queued) Pill("Close the job") { desk.go { dismiss(item) } }
            else if (working) Pill(if (hold.stopping) "Stopping…" else "Stop", enabled = !away && !hold.stopping) {
                hold.stopping = true
                hold.refused = null
                desk.go {
                    try { hold.full = stop(job) } catch (e: IOException) { hold.refused = ConductorDesk.why(e) } finally { hold.stopping = false }
                }
            }
        }
        if (away && !working && !item?.line.isNullOrEmpty()) WaitsFor(item.line)
        if (why != null) Refused(why)
    }
}

/** What it is doing, in its own words: the last few things it said, and under each what it then ran, read and changed. All of it is a tap away. */
@Composable
private fun Doings(page: ActivityPage.Job, log: WorkLog, working: Boolean, busy: Boolean, failed: Boolean) {
    if (log.rows.isEmpty()) return
    val route = LocalActivity.current
    val said = remember(log) { log.parts.filter { it.who == WorkRow.Who.Worker } }
    // Once it is over its last words are its report, which is above.
    val parts = (if (working || said.lastOrNull()?.calls?.isNotEmpty() == true) said else said.dropLast(1)).takeLast(3)
    Column(Modifier.conductorCard()) {
        Column(Modifier.fillMaxWidth().animateContentSize().padding(16.dp), Arrangement.spacedBy(14.dp)) {
            SectionTitle(if (working) "What it's doing" else "What it did", Modifier)
            if (parts.isEmpty()) Text(if (working) "Getting started" else "It answered without running anything.", color = quiet, style = callout)
            parts.forEachIndexed { i, part ->
                val last = i == parts.lastIndex
                WorkStep(part, if (last && busy) Mark.Running else if (last && failed) Mark.Failed else Mark.Done, listed = working && last)
            }
            if (log.older.isNotEmpty()) Text("Update Vision on ${log.older} to see each step.", color = quiet, style = small)
        }
        Between(inset = false)
        Row(
            Modifier.fillMaxWidth().press(sink = 0.99f) { route.open(ActivityPage.Session(page.job)) }.heightIn(min = 48.dp).padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("See the whole session", Modifier.weight(1f), MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
            Icon(Icons.Right, null, Modifier.size(13.dp), tint = LocalPanes.current.faint)
        }
    }
}

private enum class Mark { Done, Running, Failed }

@Composable
private fun StepMark(look: Mark) = Box(Modifier.size(18.dp, 22.dp), Alignment.Center) {
    when (look) {
        Mark.Done -> Icon(Icons.Check, null, Modifier.size(14.dp), tint = Tone.Green.colour)
        Mark.Running -> CircularProgressIndicator(Modifier.size(13.dp), Tone.Violet.colour, strokeWidth = 2.dp)
        Mark.Failed -> Icon(Icons.Warning, "Got stuck", Modifier.size(15.dp), tint = Tone.Amber.colour)
    }
}

/** One thing a worker said it would do, and what it then did: a line that adds it up, or for the newest the last calls. */
@Composable
private fun WorkStep(part: WorkRow, look: Mark, listed: Boolean) = Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
    val shown = if (listed) part.calls.takeLast(3) else emptyList()
    val summed = part.calls.dropLast(shown.size)
    StepMark(look)
    Column(Modifier.weight(1f), Arrangement.spacedBy(7.dp)) {
        if (part.text.isNotEmpty()) Text(
            coded(part.text.replace("**", "")), color = MaterialTheme.colorScheme.onSurface.copy(alpha = if (listed) 1f else 0.8f), maxLines = if (listed) 6 else 3, overflow = TextOverflow.Ellipsis,
            style = if (listed) callout.copy(fontWeight = FontWeight.Medium) else callout,
        )
        if (summed.isNotEmpty()) Text(ToolRow.summary(summed), color = quiet, style = if (part.text.isEmpty()) callout else small)
        for (call in shown) Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            val ink = if (call.isError) Tone.Red.colour else if (call.done) quiet else MaterialTheme.colorScheme.onSurface.copy(alpha = 0.85f)
            Icon(icon(call), null, Modifier.size(14.dp), tint = ink)
            if (call.done) Text(call.line, color = ink, maxLines = 1, overflow = TextOverflow.MiddleEllipsis, style = small)
            else ScanText(call.line, look == Mark.Running, small, ink)
        }
    }
}

/** Its steps as a Vision from before sessions tells them: kinds of things, one after the other. */
@Composable
private fun Steps(steps: List<String>, busy: Boolean, failed: Boolean) {
    if (steps.isEmpty()) return
    Column(Modifier.padding(horizontal = 4.dp), Arrangement.spacedBy(12.dp)) {
        SectionTitle("Steps", Modifier)
        steps.takeLast(FEW).let { shown ->
            shown.forEachIndexed { i, step ->
                Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    StepMark(if (i < shown.lastIndex) Mark.Done else if (busy) Mark.Running else if (failed) Mark.Failed else Mark.Done)
                    Text(ConductorWords.step(step), maxLines = 3, overflow = TextOverflow.Ellipsis, style = callout)
                }
            }
        }
    }
}

/** What Conductor asked of a worker, which can run to a page: a few lines of it until a tap. */
@Composable
private fun AskedCard(text: String) = Column(Modifier.conductorCard().animateContentSize().padding(16.dp), Arrangement.spacedBy(6.dp)) {
    var open by rememberSaveable { mutableStateOf(false) }
    val long = text.length > 260 || text.count { it == '\n' } > 3
    SectionTitle("What Conductor asked for", Modifier)
    SelectionContainer { Text(text, maxLines = if (open || !long) Int.MAX_VALUE else 4, overflow = TextOverflow.Ellipsis, style = callout) }
    if (long) Box(Modifier.press { open = !open }.heightIn(min = 36.dp), Alignment.CenterStart) {
        Text(if (open) "Show less" else "Show more", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
    }
}

private fun tellHint(board: ConductorBoard, job: JobRef, working: Boolean, toMerge: Boolean): String = when {
    board.isDeaf(job) -> "Not until ${job.computer.ifEmpty { "its computer" }} is back"
    board.question(job) != null -> "Your answer"
    working -> "Tell this worker something"
    toMerge -> "Ask for changes"
    else -> "Ask it to carry on"
}

/** A word to a worker, at the foot of its page and of its session. `onSend` says whether it took the words: they stay in the field when it didn't. */
@Composable
private fun TellField(hint: String, off: Boolean, typing: FocusRequester, desk: ConductorDesk, onSend: suspend ConductorDesk.(String) -> Boolean) {
    val words = rememberTextFieldState()
    var sending by remember { mutableStateOf(false) }
    var told by remember { mutableStateOf(false) }  // said to it just now, for a moment
    val focus = LocalFocusManager.current
    LaunchedEffect(told) {
        if (told) {
            delay(3000)
            told = false
        }
    }
    Column(Modifier.navigationBarsPadding().padding(start = 12.dp, end = 12.dp, top = 6.dp, bottom = 8.dp)) {
        AnimatedVisibility(told) {
            Row(Modifier.padding(10.dp, 4.dp), Arrangement.spacedBy(6.dp), Alignment.CenterVertically) {
                Icon(Icons.Check, null, Modifier.size(13.dp), tint = quiet)
                Text("Sent", color = quiet, style = MaterialTheme.typography.labelMedium)
            }
        }
        if (off) return@Column Text(hint, Modifier.fillMaxWidth().alpha(0.5f).clip(RoundedCornerShape(22.dp)).background(LocalPanes.current.group).padding(16.dp, 13.dp), quiet, style = MaterialTheme.typography.bodyLarge)
        Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(22.dp)).background(LocalPanes.current.group), verticalAlignment = Alignment.Bottom) {
            WordsField(words, hint, Modifier.weight(1f).focusRequester(typing), 1..5)
            if (words.text.isNotBlank() || sending) Box(
                Modifier.padding(6.dp).press(!sending) {
                    val text = words.text.trim().toString()
                    sending = true
                    desk.go {
                        try {
                            if (onSend(text)) {
                                words.clearText()
                                focus.clearFocus()
                                told = true
                            }
                        } finally { sending = false }
                    }
                }.size(38.dp).clip(CircleShape).background(MaterialTheme.colorScheme.primary),
                Alignment.Center,
            ) {
                if (sending) CircularProgressIndicator(Modifier.size(18.dp), Color.White, strokeWidth = 2.dp)
                else Icon(Icons.Up, "Send", Modifier.size(18.dp), tint = Color.White)
            }
        }
    }
}

// -- its session

@Stable
private class SessionHold {
    val follower = WorkFollower(30, brief = false)
    /** What was said to it from here, and the last row there was then. */
    val told = mutableStateListOf<Pair<String, Int>>()
    var refused by mutableStateOf<String?>(null)
}

/** All a worker said and did, as a chat reads, and followed while it works. It opens at its end and stays there as more comes, unless one has scrolled up to read. */
@Composable
private fun SessionPage(client: VisionClient, status: VisionClient.Status, page: ActivityPage.Session) {
    val job = page.job
    val route = LocalActivity.current
    val desk = client.conductor
    val board by desk.board.collectAsStateWithLifecycle()
    val chats by client.talk.state.collectAsStateWithLifecycle()
    val hold = remember(page) { route.hold(page) { SessionHold() } }
    val live = chats.crew[job.chat]?.firstOrNull { it.id == job.agent }
    val item = board.state?.item(job.item)
    val state = live?.state ?: if (item?.state == Stand.Working) "working" else if (item == null) "" else "stopped"
    val working = state == "working" && live?.merging != true
    val busy = working && live?.queued != true && live?.paused != true && !board.isAway(job)
    LaunchedEffect(state, busy, status.link == Link.Online) { hold.follower.follow(job, desk, busy) }
    val log = hold.follower.log
    val parts = remember(log) { log.parts }
    Column(Modifier.fillMaxSize().imePadding()) {
        Box(Modifier.weight(1f).fillMaxWidth()) {
            val failed = hold.follower.failed
            if (parts.isNotEmpty()) Session(hold, parts, busy, working) { hold.follower.earlier(job, desk) }
            else if (hold.follower.unknown) Middle("Update Vision on ${job.computer.ifEmpty { "the computer" }} to read a worker's session here.")
            else if (log.loaded) Middle(if (working) "Nothing yet. It is just starting." else "Its session isn't kept any more.")
            else if (failed != null) Middle(failed)
            else Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator(Modifier.size(26.dp), strokeWidth = 2.5.dp) }
        }
        hold.refused?.let { Refused(it, Modifier.padding(horizontal = 20.dp)) }
        TellField(tellHint(board, job, working, state == "review"), board.isDeaf(job), remember { FocusRequester() }, desk) { text ->
            hold.refused = null
            val question = client.conductor.board.value.question(job)
            if (question != null) answer(question, text).also { if (!it) hold.refused = desk.board.value.refused[question.id] }
            else try {
                val now = tell(job, text)
                if (now.id == job.agent) hold.told += text to (hold.follower.log.rows.lastOrNull()?.id ?: 0)
                else {
                    val next = ActivityPage.Job(job.carried(now))
                    val from = ActivityPage.Job(job)
                    route.swap(if (from in route.path) from else page, next)
                }
                true
            } catch (e: IOException) {
                hold.refused = ConductorDesk.why(e)
                false
            }
        }
    }
}

@Composable
private fun Session(hold: SessionHold, parts: List<WorkRow>, busy: Boolean, working: Boolean, onEarlier: suspend () -> Unit) {
    val log = hold.follower.log
    val list = rememberLazyListState()
    var follow by rememberSaveable { mutableStateOf(true) }
    LaunchedEffect(list) {
        snapshotFlow { Triple(list.isScrollInProgress && list.lastScrolledBackward, list.canScrollForward, list.layoutInfo) }.collect { (goingUp, below, layout) ->
            if (!below) follow = true else if (goingUp) follow = false
            if (follow && below && layout.totalItemsCount > 0) list.scrollToItem(layout.totalItemsCount - 1, 1_000_000)
        }
    }
    // Rows that come in above are found by their keys, so what is being read stays where it is.
    LaunchedEffect(list) { snapshotFlow { Triple(!follow && list.firstVisibleItemIndex < 3, hold.follower.log.rows.firstOrNull()?.id, list.isScrollInProgress) }.collectLatest { if (it.first) onEarlier() } }
    // Until it has taken it in, which is when it is in its session.
    val waiting = hold.told.filter { (text, after) -> log.rows.none { it.who == WorkRow.Who.Asked && it.id > after && text in it.text } }
    LazyColumn(Modifier.fillMaxSize(), list, contentPadding = PaddingValues(20.dp, 12.dp), verticalArrangement = Arrangement.spacedBy(18.dp)) {
        items(parts, key = WorkRow::id, contentType = WorkRow::who) { part ->
            when (part.who) {
                WorkRow.Who.Note -> Text(part.text, Modifier.fillMaxWidth(), quiet, textAlign = TextAlign.Center, style = small)
                WorkRow.Who.Asked -> if (part.id == 0) AskedCard(part.text) else Told(part.text)
                WorkRow.Who.Worker -> Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (part.text.isNotEmpty()) Markdown(part.text)
                    if (part.calls.isNotEmpty()) Tools(part.calls)
                }
            }
        }
        itemsIndexed(waiting, key = { i, _ -> "told $i" }) { _, (text, _) ->
            Column(Modifier.fillMaxWidth().alpha(0.7f), Arrangement.spacedBy(4.dp), Alignment.End) {
                Told(text)
                if (working) Text("It takes this in at its next step", color = quiet, style = MaterialTheme.typography.labelSmall)
            }
        }
        if (busy && parts.lastOrNull()?.let { it.who != WorkRow.Who.Worker || it.calls.isEmpty() } != false) item("working") { ScanText("Working…", true, medium, quiet) }
        if (log.older.isNotEmpty()) item("older") { Text("Update Vision on ${log.older} to see what it ran as well.", color = quiet, style = small) }
    }
}

@Composable
private fun Told(text: String) = Box(Modifier.fillMaxWidth().padding(start = 48.dp), Alignment.CenterEnd) {
    SelectionContainer {
        Text(
            text, Modifier.clip(RoundedCornerShape(22.dp)).background(Brush.linearGradient(LocalPanes.current.bubble)).padding(16.dp, 10.dp), Color.White, style = MaterialTheme.typography.bodyLarge,
        )
    }
}

@Composable
private fun Middle(words: String) = Box(Modifier.fillMaxSize().padding(32.dp), Alignment.Center) { Text(words, color = quiet, textAlign = TextAlign.Center, style = medium) }

// -- its changes

@Composable
private fun rememberDiff(client: VisionClient, page: ActivityPage, job: JobRef, path: String? = null): Load<WorkDiff> {
    val route = LocalActivity.current
    val load = remember(page) { route.hold(page) { Load(ConductorDesk::why) { client.conductor.changes(job, path) } } }
    LaunchedEffect(load) { if (load.value == null) load.run() }
    return load
}

/** What merging a job would bring in: its files, each opening to its lines, with Merge at the foot while it waits for it. */
@Composable
private fun ChangesPage(client: VisionClient, page: ActivityPage.Changes) {
    val job = page.job
    val route = LocalActivity.current
    val desk = client.conductor
    val board by desk.board.collectAsStateWithLifecycle()
    val item = board.state?.item(job.item)
    Column(Modifier.fillMaxSize().navigationBarsPadding()) {
        Loaded(rememberDiff(client, page, job), Modifier.weight(1f)) { diff ->
            if (diff.files.isEmpty()) Box(Modifier.weight(1f)) { Middle("Nothing changed yet.") }
            else Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(16.dp), Arrangement.spacedBy(12.dp)) {
                Column(Modifier.padding(horizontal = 4.dp), Arrangement.spacedBy(2.dp)) {
                    Text(headed(listOf(job.whereabouts, job.title).filter(String::isNotEmpty).joinToString(": "), job.computer), style = MaterialTheme.typography.titleSmall)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(count(diff.files.size + diff.more, "file"), color = quiet, style = medium)
                        Counts(diff.files.sumOf { it.added.coerceAtLeast(0) }, diff.files.sumOf { it.removed.coerceAtLeast(0) }, medium)
                    }
                }
                Column(Modifier.conductorCard()) {
                    diff.files.forEachIndexed { i, file ->
                        if (i > 0) Between(inset = false)
                        FileRow(file) { route.open(ActivityPage.File(job, file)) }
                    }
                    if (diff.more > 0) {
                        Between(inset = false)
                        Text("${count(diff.more, "more file")} not listed here", Modifier.fillMaxWidth().padding(16.dp, 13.dp), quiet, textAlign = TextAlign.Center, style = small)
                    }
                }
            }
        }
        // Merge stays at the foot while it is being merged: refused, this is where it says why.
        if (item != null && job.item !in board.settled && (item.state == Stand.Merge || item.isMerging)) Column(Modifier.padding(16.dp, 8.dp), Arrangement.spacedBy(6.dp)) {
            val doing = board.doing[job.item] ?: if (item.isMerging && job.item !in board.refused) "Merging…" else null
            (board.refused[job.item] ?: item.whyNotMerged).takeIf { doing == null && it.isNotEmpty() }?.let { Refused(it, Modifier.padding(horizontal = 6.dp)) }
            Pill(doing ?: "Merge", Look.Merge, doing == null && !board.isAway(job), Modifier.fillMaxWidth()) {
                desk.go { if (merge(job) && route.path.lastOrNull() == page) route.back() }  // the page it came from says so
            }
        }
    }
}

@Composable
private fun FileRow(file: WorkDiff.File, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.99f, onClick = onClick).heightIn(min = 50.dp).padding(16.dp, 9.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f)) {
        Text(Message.baseName(file.path), maxLines = 1, overflow = TextOverflow.MiddleEllipsis, style = MaterialTheme.typography.labelLarge)
        val folder = file.path.substringBeforeLast('/', "")
        if (folder.isNotEmpty()) Text(folder, color = quiet, maxLines = 1, overflow = TextOverflow.StartEllipsis, style = MaterialTheme.typography.labelSmall)
    }
    if (file.added < 0) Text("binary", color = quiet, style = MaterialTheme.typography.labelMedium) else Counts(file.added, file.removed)
    Icon(Icons.Right, null, Modifier.size(13.dp), tint = LocalPanes.current.faint)
}

/** One file's change: each part under a quiet "Line N", added lines on green, removed ones on red, wrapped to the screen. */
@Composable
private fun FilePage(client: VisionClient, page: ActivityPage.File) = Loaded(rememberDiff(client, page, page.job, page.file.path)) { diff ->
    val lines = remember(diff) { diff.lines }
    if (lines.isEmpty()) return@Loaded Middle(if (page.file.added < 0) "Not a text file, so there are no lines to show." else "No changed lines to show.")
    val code = mono.copy(fontSize = 12.sp, lineHeight = 17.sp)
    val (green, red) = Tone.Green.colour to Tone.Red.colour
    val ink = MaterialTheme.colorScheme.onSurface
    LazyColumn(Modifier.fillMaxSize().navigationBarsPadding(), contentPadding = PaddingValues(vertical = 8.dp)) {
        itemsIndexed(lines) { i, line ->
            if (line.kind == WorkDiff.Kind.Hunk) Text(line.text, Modifier.padding(start = 16.dp, top = if (i == 0) 4.dp else 18.dp, bottom = 6.dp), quiet, style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold))
            else {
                val tone = when (line.kind) {
                    WorkDiff.Kind.Added -> green
                    WorkDiff.Kind.Removed -> red
                    else -> null
                }
                Row(Modifier.fillMaxWidth().background(tone?.copy(alpha = 0.12f) ?: Color.Transparent).padding(12.dp, 1.5.dp), Arrangement.spacedBy(8.dp)) {
                    Text(if (line.kind == WorkDiff.Kind.Added) "+" else if (tone != null) "−" else " ", Modifier.width(10.dp), tone ?: Color.Transparent, style = code)
                    Text(line.text.ifEmpty { " " }, Modifier.weight(1f), if (tone == null) ink.copy(alpha = 0.6f) else ink, style = code)
                }
            }
        }
        if (diff.cut) item { Text("The rest is too long to show here.", Modifier.padding(16.dp), quiet, style = small) }
    }
}

// -- its computers

/**
 * Which computers Conductor works on. Until they are linked: which one it is to live on, which others it works on, and what
 * the user agrees to, said before anything is done. After that, how each of them is, and a way to let one go.
 */
@Composable
fun ConductorComputers(client: VisionClient, status: VisionClient.Status) {
    val desk = client.conductor
    val board by desk.board.collectAsStateWithLifecycle()
    var picked by rememberSaveable { mutableStateOf<String?>(null) }  // the computer it is to live on (null: the one in use)
    var without by remember { mutableStateOf(emptySet<String>()) }    // …and those it isn't to work on
    var leaving by remember { mutableStateOf<ConductorState.Computer?>(null) }
    DisposableEffect(Unit) {
        desk.offerSeen()
        onDispose { desk.linkingRead() }
    }
    val computers = board.state?.computers.orEmpty()
    val home = board.state?.home
    val linking = board.linking
    val working = linking is Linking.Working
    val linked = computers.isNotEmpty() && home != null
    // The computer to ask. One this phone isn't paired with is asked through the one in use.
    val lives = (if (linked) desk.paired(home.machine, home.name) else status.paired.firstOrNull { it.id == picked }) ?: status.current
    val livesName = if (linked) home.name else lives?.name ?: "this computer"
    val apart = status.paired.filter { saved ->
        saved.id != lives?.id && if (saved.machine == null) computers.none { it.name == saved.name } else saved.machine != lives?.machine && computers.none { it.machine == saved.machine }
    }
    val others = apart.filter { it.id !in without }
    val names = ConductorWords.and(others.map(Pairing::name))
    val failed = linking as? Linking.Failed
    PageBody(0.dp) {
        if (linking is Linking.Done) Group(Modifier.padding(top = 8.dp)) { for (words in linking.joined) Said(words, Icons.Done, Tone.Green) }
        if (home == null) return@PageBody Nothing("Update Vision on ${status.current?.name ?: "the computer"} first.")
        if (!linked) {
            Heading("Where should Conductor live?")
            Group {
                status.paired.forEachIndexed { i, saved ->
                    if (i > 0) Between(inset = false)
                    Tick(saved.name, "", saved.id == lives?.id, !working) {
                        picked = saved.id
                        desk.linkingRead()
                    }
                }
            }
            Under("Pick the one that is usually on. What the others have going joins it there.")
        } else {
            Heading("Works on")
            Group {
                computers.forEachIndexed { i, computer ->
                    if (i > 0) Between(inset = false)
                    Row(Modifier.fillMaxWidth().heightIn(min = 51.dp).padding(start = 16.dp, top = 8.dp, bottom = 8.dp, end = 8.dp), Arrangement.spacedBy(10.dp), Alignment.CenterVertically) {
                        Light(if (computer.online) LocalPanes.current.green else LocalPanes.current.working, if (computer.online) "Online" else "Can't be reached")
                        Column(Modifier.weight(1f)) {
                            Text(computer.name, style = MaterialTheme.typography.bodyLarge)
                            Text(computer.standing, color = quiet, style = small)
                        }
                        if (!computer.home) {
                            val can = !working && status.link == Link.Online
                            Box(Modifier.alpha(if (can) 1f else 0.5f).press(can, "Unlink ${computer.name}") { leaving = computer }.heightIn(min = 40.dp).padding(horizontal = 8.dp), Alignment.Center) {
                                Text("Unlink", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.bodyLarge)
                            }
                        }
                    }
                }
                if (apart.isEmpty() && linking is Linking.Working) Box(Modifier.padding(horizontal = 16.dp)) { Doing(linking.words) }
            }
            Under("It is the same Conductor whichever of them the app is on. Work runs on the computer its project is on.")
        }
        if (apart.size > 1) {
            Heading(if (linked) "Not linked yet" else "Works on these too")
            Group {
                apart.forEachIndexed { i, saved ->
                    if (i > 0) Between(inset = false)
                    SwitchRow(saved.name, "", saved.id !in without, !working) { on -> without = if (on) without - saved.id else without + saved.id }
                }
            }
        }
        if (others.isNotEmpty()) {
            Heading("What that means")
            Group {
                Text(
                    "Conductor on $livesName can then start work, run commands and read files on $names, and ask you before it merges, pushes or deletes, as it does now. " +
                        "Apps connected to $names show the same Conductor.",
                    Modifier.padding(16.dp, 13.dp), style = medium,
                )
            }
            if (linking is Linking.Working) Box(Modifier.padding(16.dp, 10.dp)) { Doing(linking.words) }
            else {
                if (failed?.again == true) Said(failed.why, Icons.Warning, Tone.Amber)
                Box(Modifier.padding(top = 16.dp)) { BigButton(if (failed?.again == true) "Try again" else "Link $names", enabled = lives != null) { lives?.let { desk.go { link(it, others) } } } }
            }
        }
        if (failed != null && (others.isEmpty() || !failed.again)) Said(failed.why, Icons.Warning, Tone.Amber)
    }
    leaving?.let { computer ->
        Confirm(
            "Unlink ${computer.name}?", "Conductor on $livesName stops working there, and ${computer.name} has its own Conductor back as it was.", "Unlink", onClose = { leaving = null },
        ) { desk.go { unlink(computer) } }
    }
}

@Composable
private fun Under(words: String) = Box(Modifier.padding(top = 8.dp)) { Note(words) }

@Composable
private fun Said(words: String, icon: ImageVector, tone: Tone) = Row(Modifier.padding(16.dp, 12.dp), Arrangement.spacedBy(12.dp)) {
    Icon(icon, null, Modifier.size(19.dp), tint = tone.colour)
    Text(words, style = medium)
}

/** One of a few, with a tick on the one it is. */
@Composable
private fun Tick(label: String, note: String, on: Boolean, enabled: Boolean = true, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(enabled, sink = 0.98f, onClick = onClick).semantics { stateDescription = if (on) "Selected" else "" }.heightIn(min = 51.dp).padding(16.dp, 9.dp),
    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f)) {
        Text(label, style = MaterialTheme.typography.bodyLarge)
        if (note.isNotEmpty()) Text(note, color = quiet, style = small)
    }
    if (on) Icon(Icons.Check, null, Modifier.size(17.dp), tint = MaterialTheme.colorScheme.primary)
}

/** Asked where computers are added, right after another one was. "Not now" leaves the line in the drawer and the offer in Activity. */
@Composable
fun AsksForOneConductor(client: VisionClient, status: VisionClient.Status, onSetUp: () -> Unit) {
    val desk = client.conductor
    val board by desk.board.collectAsStateWithLifecycle()
    val offer by desk.offer.collectAsStateWithLifecycle()
    val added by desk.added.collectAsStateWithLifecycle()
    var asks by remember { mutableStateOf(false) }
    val apart = desk.apart(status, board.state)
    // Not before the new one has said which computer it is, and the one in use how its Conductor stands.
    val due = added && !offer.done && board.state?.isShared == false && apart.isNotEmpty()
    LaunchedEffect(due) {
        if (!due) return@LaunchedEffect
        delay(700)  // the camera, or the page it was typed on, goes first
        asks = true
        desk.askedAboutAdded()
    }
    val names = listOfNotNull(status.current?.name) + apart.map(Pairing::name)
    val two = names.size == 2
    if (asks) Confirm(
        if (two) "Use one Conductor for ${ConductorWords.and(names)}?" else "Use one Conductor for all your computers?",
        "It lives on one of them and works on the other${if (two) "" else "s"} too. Every app shows the same one.", "Set it up", danger = false, onClose = { asks = false }, onConfirm = onSetUp,
    )
}

/** How much Conductor's jobs say in its chat while they are at work. */
@Composable
fun JobUpdatesPage(client: VisionClient) {
    val board by client.conductor.board.collectAsStateWithLifecycle()
    val doer = rememberDoer(client)
    PageBody(0.dp) {
        Heading("While a job is at work, Conductor's chat shows")
        Group {
            UpdatesLevel.entries.forEachIndexed { i, level ->
                if (i > 0) Between(inset = false)
                Tick(level.label, level.says, board.state?.updates == level) { doer.run("Couldn't change it") { client.conductor.setUpdates(level) } }
            }
        }
        Under("None of it makes your phone buzz. For one job, tell Conductor: “keep me posted on this one”, or “quiet until it's done”.")
    }
}
