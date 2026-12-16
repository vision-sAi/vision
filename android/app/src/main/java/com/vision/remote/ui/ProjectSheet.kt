package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.core.ChatsState
import com.vision.remote.core.Look
import com.vision.remote.core.MemoryFact
import com.vision.remote.core.Project
import com.vision.remote.core.ProjectThread
import com.vision.remote.core.Reports
import com.vision.remote.core.line
import com.vision.remote.core.oneLine
import com.vision.remote.core.relative
import com.vision.remote.core.tokens
import com.vision.remote.core.words
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import java.time.DayOfWeek
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.format.TextStyle
import java.util.Locale

/** A page of a project's, and the one it was opened from. */
private sealed class Within(val title: String, val from: Within?, val key: String = title) {
    data object Overview : Within("", null)
    class Thread(val id: String) : Within("Thread", Overview, "thread $id")
    class Changes(val thread: ProjectThread, val path: String, from: Within) : Within(path.substringAfterLast('/'), from)
    class Talk(val thread: ProjectThread, from: Within) : Within("Conversation", from)
    data object NewThread : Within("New thread", Overview)
    data object Settings : Within("Settings", Overview)
    data object Schedule : Within("Status reports", Settings)
    data object Alone : Within("What it may do alone", Settings)
    data object Running : Within("How it runs", Settings)
    class Model(val role: String, title: String) : Within(title, Running)

    val depth: Int get() = 1 + (from?.depth ?: 0)
}

private enum class Tab { Threads, Library, Memory }

/** A scout's project: its threads, what they made, what it remembers, and how it is set up. */
@Composable
fun ProjectSheet(client: VisionClient, state: ChatsState, status: VisionClient.Status, project: Project, thread: String?, onClose: () -> Unit) {
    var page by remember { mutableStateOf<Within>(thread?.let(Within::Thread) ?: Within.Overview) }
    var tab by remember { mutableStateOf(Tab.Threads) }
    val threads = rememberLoad(client, project.id, status.link == Link.Online) { client.threads(project.id) }
    val save: suspend (Array<out Pair<String, Any?>>) -> Unit = { client.saveProject(project.id, *it) }
    Sheet(page.title.ifEmpty { project.name }, onClose, onBack = page.from?.let { { page = it } }) { close ->
        Slides(page, Within::depth, Within::key) { at ->
            when (at) {
                Within.Overview -> Column(Modifier.fillMaxSize()) {
                    Row(Modifier.horizontalScroll(rememberScrollState()).padding(16.dp, 0.dp, 16.dp, 12.dp), Arrangement.spacedBy(8.dp)) {
                        for (t in Tab.entries) Chip(t.name, tab == t) { tab = t }
                    }
                    when (tab) {
                        Tab.Threads -> Overview(client, state, project, threads) { page = it }
                        Tab.Library -> LibraryPage(client, project.id)
                        Tab.Memory -> ProjectMemory(client, project)
                    }
                }
                is Within.Thread -> ThreadPage(
                    client, project, state.threads[project.id].orEmpty().firstOrNull { it.id == at.id }, at.id, { page = Within.Thread(it) },
                    { t, path -> page = Within.Changes(t, path, at) }, { page = Within.Talk(it, at) },
                )
                is Within.Changes -> ThreadChanges(client, at.thread, at.path)
                is Within.Talk -> ThreadTalk(client, at.thread)
                Within.NewThread -> NewThread(client, project) { page = Within.Thread(it) }
                Within.Settings -> ProjectSettingsPage(client, project, save, { page = it }, close)
                Within.Schedule -> SchedulePage(client, project)
                Within.Alone -> AlonePage(client, project, save)
                Within.Running -> RunningPage(client, project, save) { role, title -> page = Within.Model(role, title) }
                is Within.Model -> {
                    val list = rememberLoad(client) { client.catalogue(project.settings["${at.role}_model"]) }
                    val doer = rememberDoer(client)
                    Loaded(list) { models ->
                        ModelPage(models, "The chat's own", project.settings["${at.role}_model"]) { model ->
                            doer.run {
                                // Another model's effort levels may not be this one's.
                                save(arrayOf("settings" to mapOf("${at.role}_model" to model, "${at.role}_effort" to "")))
                                page = Within.Running
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun Overview(client: VisionClient, state: ChatsState, project: Project, load: Load<Unit>, onGo: (Within) -> Unit) = PageBody {
    val doer = rememberDoer(client)
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.fillMaxWidth(), Arrangement.spacedBy(4.dp), Alignment.CenterHorizontally) {
        Buddy(project.look, Mood.of(project.mood), 116.dp)
        Text(project.line(state.counts(project), ZonedDateTime.now()), color = quiet, style = MaterialTheme.typography.bodyMedium)
        if (project.goal.isNotEmpty()) Text(
            project.goal, Modifier.padding(16.dp, 6.dp), textAlign = TextAlign.Center, maxLines = 4, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge,
        )
        Row(Modifier.padding(top = 4.dp), Arrangement.spacedBy(8.dp)) {
            Chip("New thread", true) { onGo(Within.NewThread) }
            Chip(if (project.reporting) "Reporting…" else "Status report", false, !project.reporting && !doer.busy) {
                doer.run {
                    client.reportNow(project.id)
                    client.toast("${project.name} is looking. Its report comes in the chat.")
                }
            }
            Chip("Settings", false) { onGo(Within.Settings) }
        }
    }
    for (approval in project.approvals) ApprovalCard(client, project.copy(approvals = listOf(approval)), approval)
    val threads = state.threads[project.id].orEmpty()
    if (project.id !in state.listed && threads.isEmpty()) return@PageBody Loaded(load, Modifier.padding(top = 20.dp)) {}
    if (threads.isEmpty()) return@PageBody Nothing("No threads yet", "Talk to ${project.name} in the chat and it starts them, or start one yourself.")
    val stages = threads.sortedByDescending(ProjectThread::updated).groupBy(ProjectThread::stage)
    for (stage in ProjectThread.STAGES + (stages.keys - ProjectThread.STAGES.toSet())) {
        val here = stages[stage] ?: continue
        // The closed ones only pile up: the latest, until asked for.
        var all by remember(stage) { mutableStateOf(stage != "Closed" || here.size <= 4) }
        Column {
            Heading(if (here.size > 1) "$stage · ${here.size}" else stage)
            Group {
                (if (all) here else here.take(3)).forEachIndexed { i, thread ->
                    if (i > 0) Between(inset = false)
                    ThreadRow(thread) { onGo(Within.Thread(thread.id)) }
                }
                if (!all) {
                    Between(inset = false)
                    ActionRow("Show all ${here.size}", Icons.Down) { all = true }
                }
            }
        }
    }
}

/** What the project has learnt, which its coordinator and every thread see. */
@Composable
private fun ProjectMemory(client: VisionClient, project: Project) {
    val load = rememberLoad(client, project.id) { client.projectMemory(project.id) }
    val doer = rememberDoer(client)
    var adding by remember { mutableStateOf(false) }
    Loaded(load) { facts ->
        PageBody {
            Group { ActionRow("Remember something", Icons.Add, enabled = !doer.busy) { adding = true } }
            if (facts.isEmpty()) Nothing("Nothing here yet", "Threads add what they decide, and you can add to it.") else {
                Group {
                    facts.forEachIndexed { i, line ->
                        if (i > 0) Between(inset = false)
                        FactRow(MemoryFact(line, line.replace(DATED, "")), onEdit = null) { doer.run { load.value = client.forgetIn(project.id, i) } }
                    }
                }
                Note("Its coordinator and every thread see these.")
            }
        }
    }
    if (adding) WordsDialog("Remember", "For ${project.name} and all its threads.", "", "A fact to keep", "Save", onClose = { adding = false }) { words ->
        doer.run { load.value = client.rememberIn(project.id, words) }
    }
}

private val DATED = Regex("""^- (\d{4}-\d\d-\d\d: )?""")

private typealias Save = suspend (Array<out Pair<String, Any?>>) -> Unit

@Composable
private fun ProjectSettingsPage(client: VisionClient, project: Project, save: Save, onGo: (Within) -> Unit, onRetired: () -> Unit) {
    val doer = rememberDoer(client)
    val name = rememberTextFieldState(project.look.name)
    val goal = rememberTextFieldState(project.goal)
    val title = rememberTextFieldState(project.title)
    val instructions = rememberTextFieldState(project.instructions)
    var retiring by remember { mutableStateOf(false) }
    val changed = listOfNotNull(
        ("scout" to mapOf("name" to name.text.trim().toString())).takeIf { name.text.trim().toString() != project.look.name && name.text.isNotBlank() },
        ("goal" to goal.text.trim().toString()).takeIf { goal.text.trim().toString() != project.goal && goal.text.isNotBlank() },
        ("title" to title.text.trim().toString()).takeIf { title.text.trim().toString() != project.title && title.text.isNotBlank() },
        ("instructions" to instructions.text.trim().toString()).takeIf { instructions.text.trim().toString() != project.instructions },
    )
    PageBody {
        LookPicker(project.look, Mood.of(project.mood), !doer.busy) { look -> doer.run { save(arrayOf("scout" to mapOf("hue" to look.hue, "trait" to look.trait))) } }
        Column {
            Heading("Scout's name")
            Group { WordsField(name, "Name") }
            Heading("Goal")
            Group { WordsField(goal, "What's the end result?", lines = 2..8) }
            Heading("Project name")
            Group { WordsField(title, "Project name") }
            Heading("Instructions (optional)")
            Group { WordsField(instructions, "How to work, what to avoid", lines = 2..10) }
        }
        if (changed.isNotEmpty()) BigButton("Save", enabled = !doer.busy) {
            doer.run {
                save(changed.toTypedArray())
                client.toast("Saved")
            }
        }
        Group {
            PickRow("Status reports", project.reports.words(LocalLocale.current.platformLocale), way = Icons.Right) { onGo(Within.Schedule) }
            Between(inset = false)
            PickRow("What it may do alone", if (project.asks) "Asks first" else "Doesn't ask", way = Icons.Right) { onGo(Within.Alone) }
            Between(inset = false)
            PickRow("How it runs", "", way = Icons.Right) { onGo(Within.Running) }
        }
        val about = listOf(if (project.folder.isEmpty()) "" else "Works in ${project.folder}", if (project.tokens > 0) "${tokens(project.tokens)} tokens written" else "")
            .filter(String::isNotEmpty)
        if (about.isNotEmpty()) Note(about.joinToString(" · "))
        Group {
            if (project.paused) ActionRow("Resume", Icons.Play, enabled = !doer.busy) { doer.run { client.pauseProject(project.id, false) } }
            else ActionRow("Pause", Icons.Stop, enabled = !doer.busy) { doer.run { client.pauseProject(project.id, true) } }
            Between(inset = false)
            ActionRow("Retire scout", Icons.Trash, danger = true, enabled = !doer.busy) { retiring = true }
        }
        Note(if (project.paused) "Paused: nothing new starts." else "Paused, nothing new starts until you resume it.")
    }
    if (retiring) Confirm(
        "Retire ${project.name}?", "It leaves Scouts and its chat carries on as an ordinary one. Nothing is deleted.", "Retire", onClose = { retiring = false },
    ) {
        doer.run {
            client.retire(project.id)
            onRetired()
        }
    }
}

@Composable
private fun LookPicker(look: Look, mood: Mood, enabled: Boolean, onPick: (Look) -> Unit) = Column(
    Modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp), Alignment.CenterHorizontally,
) {
    Buddy(look, mood, 116.dp)
    Row(Modifier.horizontalScroll(rememberScrollState()), Arrangement.spacedBy(10.dp)) {
        for (hue in Look.HUES) Box(
            Modifier.press(enabled) { onPick(look.copy(hue = hue)) }.size(36.dp)
                .then(if (hue == look.hue) Modifier.border(2.dp, MaterialTheme.colorScheme.onSurface, CircleShape) else Modifier).padding(5.dp)
                .clip(CircleShape).background(Color.hsl(hue.toFloat(), 0.56f, 0.62f)).semantics {
                    contentDescription = "Colour $hue"
                    selected = hue == look.hue
                },
        )
    }
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        for (trait in Look.TRAITS) Box(
            Modifier.press(enabled) { onPick(look.copy(trait = trait)) }.clip(CircleShape)
                .background(if (trait == look.trait) MaterialTheme.colorScheme.primary.copy(alpha = 0.3f) else LocalPanes.current.fill).padding(8.dp)
                .semantics {
                    contentDescription = trait
                    selected = trait == look.trait
                },
        ) { Buddy(look.copy(trait = trait), Mood.Curious, 40.dp, moving = false) }
    }
}

private val REPEATS = listOf("off" to "Only when asked", "daily" to "Every day", "weekdays" to "Weekdays", "weekly" to "Every week", "every" to "Every few hours")

/** When it looks over its project and reports by itself. Each change is saved as it is made. */
@Composable
private fun SchedulePage(client: VisionClient, project: Project) {
    val doer = rememberDoer(client)
    var asking by remember { mutableStateOf(false) }
    val locale = LocalLocale.current.platformLocale
    val now = project.reports?.takeIf(Reports::enabled)
    fun set(to: Reports?) = doer.run { client.setReports(project.id, to) }
    PageBody {
        Group(Modifier.padding(top = 8.dp)) {
            DropRow("Reports", REPEATS, now?.repeat ?: "off", enabled = !doer.busy) { repeat ->
                set(if (repeat == "off") null else (project.reports ?: Reports(repeat, weekday = ZonedDateTime.now().dayOfWeek.ordinal)).copy(repeat = repeat))
            }
            if (now?.repeat == "weekly") {
                Between(inset = false)
                DropRow("On", DayOfWeek.entries.map { "${it.ordinal}" to it.getDisplayName(TextStyle.FULL, locale) }, "${now.weekday}", enabled = !doer.busy) { set(now.copy(weekday = it.toInt())) }
            }
            if (now?.repeat == "every") {
                Between(inset = false)
                // One set by asking in the chat may be any number of minutes.
                val hours = listOf(60, 120, 180, 240, 360, 480, 720).map { "$it" to if (it == 60) "Hour" else "${it / 60} hours" }
                val odd = if (hours.none { it.first == "${now.everyMinutes}" }) listOf("${now.everyMinutes}" to "${now.everyMinutes} min") else emptyList()
                DropRow("Every", odd + hours, "${now.everyMinutes}", enabled = !doer.busy) { set(now.copy(everyMinutes = it.toInt())) }
            } else if (now != null) {
                Between(inset = false)
                PickRow("At", now.clock.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(locale)), enabled = !doer.busy) { asking = true }
            }
        }
        Note("It looks at what changed, works on its goal and reports in its chat.")
        project.lastReport?.let { Note("Last one ${relative(it, ZonedDateTime.now())}.") }
    }
    if (asking && now != null) TimeDialog(now.clock, { asking = false }) { set(now.copy(time = it.format(DateTimeFormatter.ofPattern("HH:mm", Locale.ROOT)))) }
}

/** What a rule about a scout can say. */
val RULES = listOf("does" to "Does it", "asks" to "Asks first", "never" to "Never does it")

@Composable
private fun AlonePage(client: VisionClient, project: Project, save: Save) {
    val doer = rememberDoer(client)
    fun set(vararg settings: Pair<String, Any?>) = doer.run { save(arrayOf("settings" to mapOf(*settings))) }
    PageBody {
        Group(Modifier.padding(top = 8.dp)) {
            SwitchRow(
                "Ask before pushing or merging", if (project.asks) "" else "Off, it pushes, deletes and merges without asking.", project.asks, !doer.busy,
            ) { set("leash" to if (it) "checkins" else "autonomous") }
        }
        if (project.rules.isNotEmpty()) Group {
            project.rules.forEachIndexed { i, rule ->
                if (i > 0) Between(inset = false)
                val back = if (rule.set) listOf("default" to "As usual") else emptyList()
                DropRow(rule.label, RULES + back, rule.rule, if (rule.set) "Set by you" else "", !doer.busy) { set("rules" to mapOf(rule.action to it)) }
            }
        }
        Note("Editing files on its own branch, running tests and committing there are always fine.")
    }
}

@Composable
private fun RunningPage(client: VisionClient, project: Project, save: Save, onModel: (String, String) -> Unit) {
    val doer = rememberDoer(client)
    fun set(key: String, value: Any) = doer.run { save(arrayOf("settings" to mapOf(key to value))) }
    PageBody(0.dp) {
        Heading("Coordinating")
        Group {
            DropRow(
                "Reports in the chat", listOf("all" to "Everything", "milestones" to "Milestones", "needs_you" to "Only when needed"), project.settings["updates"],
                enabled = !doer.busy,
            ) { set("updates", it) }
            Between(inset = false)
            ModelRows(client, project, "coordinator", doer.busy, { onModel("coordinator", "Coordinator's model") }) { set("coordinator_effort", it) }
        }
        Heading("Threads")
        Group {
            DropRow("At once", (1..8).map { "$it" to "$it" }, "${project.settings.threadsAtOnce}", enabled = !doer.busy) { set("max_threads", it.toInt()) }
            Between(inset = false)
            DropRow(
                "Each go runs", listOf("short" to "Up to 25 min", "normal" to "Up to 45 min", "long" to "Up to 2 hours"), project.settings["length"], enabled = !doer.busy,
            ) { set("length", it) }
            Between(inset = false)
            DropRow(
                "Each editing thread", listOf("worktree" to "Gets its own branch", "shared" to "Shares the folder"), project.settings["isolation"], enabled = !doer.busy,
            ) { set("isolation", it) }
            Between(inset = false)
            ModelRows(client, project, "thread", doer.busy, { onModel("thread", "Threads' model") }) { set("thread_effort", it) }
        }
        Box(Modifier.padding(top = 8.dp)) { Note("A thread is asked to wrap up near its limit and stopped at it. A cheaper thread model makes several threads go further.") }
    }
}

/** A model, and its effort when it has levels of it. */
@Composable
private fun ModelRows(client: VisionClient, project: Project, role: String, busy: Boolean, onModel: () -> Unit, onEffort: (String) -> Unit) {
    val model = project.settings["${role}_model"]
    val effort = project.settings["${role}_effort"]
    val list = rememberLoad(client, model) { client.catalogue(model) }
    PickRow("Model", if (model.isEmpty()) "The chat's own" else list.value?.label(model) ?: model, enabled = !busy, way = Icons.Right, onClick = onModel)
    val levels = list.value?.efforts.orEmpty().filter { it.id.isNotEmpty() }
    if (model.isEmpty() || (levels.isEmpty() && effort.isEmpty())) return
    Between(inset = false)
    DropRow("Effort", listOf("" to "The model's own") + levels.map { it.id to Picker.title(it.id) }, effort, enabled = !busy, onPick = onEffort)
}

/** Where a thread is, as a mark. */
@Composable
fun ThreadMark(thread: ProjectThread) {
    val panes = LocalPanes.current
    val (icon, colour) = when {
        thread.waiting -> Icons.Alert to panes.waiting
        thread.state == "ready_for_review" -> Icons.Done to panes.green
        thread.atWork -> Icons.Sparkles to panes.working
        thread.error.isNotEmpty() && thread.open -> Icons.Failed to panes.red
        thread.working -> Icons.Clock to panes.faint
        thread.open -> Icons.Stop to panes.faint
        else -> Icons.Check to panes.faint
    }
    Icon(icon, thread.stage, Modifier.size(20.dp), tint = colour)
}

@Composable
private fun ThreadRow(thread: ProjectThread, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onClick).padding(16.dp, 11.dp), Arrangement.spacedBy(13.dp), Alignment.CenterVertically,
) {
    ThreadMark(thread)
    Column(Modifier.weight(1f), Arrangement.spacedBy(1.dp)) {
        Text(thread.name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
        val quiet = MaterialTheme.colorScheme.onSurfaceVariant
        if (thread.atWork) ScanText(thread.line, true, MaterialTheme.typography.bodySmall, quiet)
        else Text(oneLine(thread.line), color = quiet, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
    }
    if (thread.updated > 0) Text(relative(thread.updated, ZonedDateTime.now()), color = LocalPanes.current.faint, style = MaterialTheme.typography.labelSmall)
}
