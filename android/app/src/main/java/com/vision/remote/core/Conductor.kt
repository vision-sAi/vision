package com.vision.remote.core

import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale
import kotlin.math.roundToLong
import kotlinx.serialization.json.JsonObject

// Conductor is the one chat that runs the rest: it hands work to workers, keeps track of it and asks when something needs
// the user (vision/conductor.py). This file is what the computer says about it and what a tap is doing about it; the screens
// are in ui/Conductor.kt and ui/Activity.kt, the requests in net/ConductorDesk.kt. Conductor.swift is its twin.

/**
 * One thing going on, as the computer keeps it: a worker's job, a question, another chat, a watch, a reminder or a
 * scheduled prompt. A row of Activity and a card under a reply are the same shape.
 */
data class ConductorItem(
    val id: String,
    val kind: Kind = Kind.Other,
    val place: String = "",       // the project it is about ("" when none)
    val title: String = "",
    val state: Stand = Stand.Other,
    val line: String = "",        // one short line in plain words, ready to show
    val chat: String = "",
    val chatTitle: String = "",
    val agent: String = "",
    val mine: Boolean = true,     // Conductor's own; false for another chat's worker, or another chat replying or waiting
    val began: Double = 0.0,
    val at: Double = 0.0,
    val next: Double = 0.0,       // when it runs or goes on (0: nothing set)
    val files: Files? = null,
    val text: String = "",        // a question's words
    val options: List<Option> = emptyList(),
    val later: Boolean = false,   // the user said Not yet: still open, no longer counted
    /** On a card: how it ended ("Merged", "Answered: Follow the phone"); "" while it is open. "Merging" is no ending yet. */
    val settled: String = "",
    /** Whose it is, the machine and the name to show; "" both while Conductor knows only the computer it lives on. */
    val machine: String = "",
    val computer: String = "",
    val away: Boolean = false,    // its computer can't be reached now: nothing can be asked of it until it is back
    val since: Double = 0.0,      // when this go of a job began (`began` is the job's own start); 0 when it isn't at work
    /** On the card of a job under the reply that started it: when that was. Such a card shows how the job goes, and then how it went. */
    val started: Double = 0.0,
) {
    enum class Kind { Job, Question, Chat, Watch, Reminder, Prompt, Other }

    enum class Stand {
        Merge, Question, Failed, Asking,  // needs you
        Working, Queued, Usage,           // at work, waiting its turn, or out of usage
        Watching, Scheduled,              // in the background
        Done, Merged, Stopped,
        Other,                            // from a newer Vision: its own line says what it is
    }

    data class Files(val n: Int, val added: Int, val removed: Int) {
        val words: String get() = count(n, "file")
    }

    data class Option(val label: String, val detail: String)

    /** "Website: Login bug", and with several computers whose it is: "Website · Mac mini: Login bug". */
    val headline: String
        get() {
            val whose = if (computer.isEmpty()) "" else " · $computer"
            // A question or a reminder about no project is of no computer in particular.
            if (place.isEmpty()) return title.ifEmpty { chatTitle } + if (kind == Kind.Job || kind == Kind.Chat) whose else ""
            return if (title.isEmpty() || title == place) place + whose else "$place$whose: $title"
        }

    /** The same on its open card. A question about no job has its own first words for a title, and they are right under it there. */
    val cardTitle: String
        get() {
            if (kind != Kind.Question || agent.isNotEmpty() || title.isEmpty()) return headline
            if (!text.trim().replace(Regex("\\s+"), " ").startsWith(title.removeSuffix("…"))) return headline
            return if (place.isEmpty()) "A question for you" else if (computer.isEmpty()) place else "$place · $computer"
        }

    val needsYou: Boolean get() = state in NEEDS

    /** Its work is on its way in. The computer has it among what is at work meanwhile; refused, it needs the user again. */
    val isMerging: Boolean get() = if (settled.isEmpty()) state == Stand.Working && line == "Merging" else settled == "Merging"

    /** On a card: over, and staying as it is. */
    val isSettled: Boolean get() = settled.isNotEmpty() && settled != "Merging"

    /** A job's card where it was started, and the job still at it (or Conductor, going over what it came back with). */
    val isUnderWay: Boolean get() = started > 0 && settled.isEmpty()

    val isAtWork: Boolean get() = state in AT_WORK && !isMerging

    /** How a go at a job went, by where it stands after it; the computer's own words for it come with the history in a moment. */
    val wentLikeThis: String
        get() = when (state) {
            Stand.Question -> "Came back with a question"
            Stand.Failed -> "Couldn't finish"
            Stand.Stopped -> "Stopped"
            else -> "Finished"
        }

    /** The computer's line on a merge it couldn't do says why; "" on anything else. */
    val whyNotMerged: String get() = if (state == Stand.Merge && line.startsWith("Couldn't be merged")) ConductorWords.sentence(line) else ""

    /** How it ended, once it has; null while it is open or under way. */
    val ending: String?
        get() = if (isSettled) settled else when (state) {
            Stand.Merged -> "Merged"
            Stand.Stopped -> "Stopped"
            Stand.Done -> "Done"
            else -> null
        }

    /** Over without coming to anything: a cross, where the rest get a tick. */
    val cameToNothing: Boolean
        get() = state == Stand.Stopped || listOf("Closed", "Stopped", "Put aside", "No longer needed", "Couldn't finish").any(settled::startsWith)

    /** The worker it is about, whichever chat started it: what Merge and See the changes act on. */
    val worker: JobRef? get() = if (agent.isEmpty() || chat.isEmpty()) null else JobRef(chat, agent, place, if (kind == Kind.Job) title else "", machine, computer)

    /** The same for a job of Conductor's own, which opens to its page; another chat's opens that chat. */
    val job: JobRef? get() = if (kind == Kind.Job && mine) worker else null

    /** A watch's or a scheduled task's own id, without the prefix that says which it is. */
    val ownId: String get() = id.substringAfter(':')

    companion object {
        private val NEEDS = setOf(Stand.Merge, Stand.Question, Stand.Failed, Stand.Asking)
        private val AT_WORK = setOf(Stand.Working, Stand.Queued, Stand.Usage)

        fun from(o: JsonObject): ConductorItem? = o.string("id")?.ifEmpty { null }?.let { id ->
            ConductorItem(
                id, named(o.string("kind"), Kind.Other), o.string("place").orEmpty(), o.string("title").orEmpty(), named(o.string("state"), Stand.Other),
                o.string("line").orEmpty(), o.string("chat").orEmpty(), o.string("chat_title").orEmpty(), o.string("agent").orEmpty(), o.bool("mine") ?: true,
                o.double("began") ?: 0.0, o.double("at") ?: 0.0, o.double("next") ?: 0.0,
                o.obj("files")?.let { Files(it.int("n") ?: 0, it.int("added") ?: 0, it.int("removed") ?: 0) }, o.string("text").orEmpty(),
                o.objects("options").mapNotNull { at -> at.string("label")?.let { Option(it, at.string("detail").orEmpty()) } },
                o.bool("later") ?: false, o.string("settled").orEmpty(), o.string("machine").orEmpty(), o.string("computer").orEmpty(),
                o.bool("away") ?: false, o.double("since") ?: 0.0, o.double("started") ?: 0.0,
            )
        }

        fun list(o: JsonObject, key: String): List<ConductorItem> = o.objects(key).mapNotNull(::from)
    }
}

private inline fun <reified T : Enum<T>> named(word: String?, other: T): T = enumValues<T>().firstOrNull { it.name.equals(word, ignoreCase = true) } ?: other

/**
 * One thing a job of Conductor's said, or its computer about it, while it is at work (vision/posted.py). No model of
 * Conductor's wrote it and no notification goes out for it.
 */
data class JobUpdate(val agent: String, val chat: String, val place: String, val title: String, val text: String, val at: Double, val kind: Kind) {
    /** A turning point; each new step, for who wants to hear everything; out of usage or back; nothing heard for a while. */
    enum class Kind { Point, Step, Wait, Still }

    /** Which one it is, in a frame and in the chat's history alike. */
    val key: String get() = "$agent ${(at * 10).roundToLong()} $text"

    /** "Website, Menu: Found the cause": one line, where it isn't drawn. */
    val line: String get() = listOf(place, title).filter(String::isNotEmpty).joinToString(", ").let { if (it.isEmpty()) text else "$it: $text" }

    val job: JobRef get() = JobRef(chat, agent, place, title)

    companion object {
        fun from(o: JsonObject?): JobUpdate? = o?.string("text")?.ifEmpty { null }?.let {
            JobUpdate(
                o.string("agent").orEmpty(), o.string("chat").orEmpty(), o.string("place").orEmpty(), o.string("title").orEmpty(), it,
                o.double("at") ?: 0.0, named(o.string("kind"), Kind.Point),
            )
        }
    }
}

/** How much of that comes into the chat (`[conductor] updates`). */
enum class UpdatesLevel(val id: String, val label: String, val says: String) {
    All("all", "Everything", "Each new step as well, in the worker's own words."),
    Points("points", "Turning points", "When it has found the cause, has the main part done or the tests have run, and when something takes longer."),
    End("end", "Only the end", "Nothing in between. The card under the reply still shows what it is on."),
}

/** Everything going on (`hello.conductor`, GET /conductor and the `conductor` frame). */
data class ConductorState(
    val chat: String,
    /** Null from a Vision too old to share its Conductor: each computer has its own then, and nothing offers to link them. */
    val home: Home? = null,
    /** Every computer it works on, the one it lives on first; empty while that is the only one. */
    val computers: List<Computer> = emptyList(),
    val needs: List<ConductorItem> = emptyList(),
    val working: List<ConductorItem> = emptyList(),
    val background: List<ConductorItem> = emptyList(),
    val done: List<ConductorItem> = emptyList(),  // today's and yesterday's, newest first
    val needsCount: Int = needs.count { !it.later },
    val workingCount: Int = working.size,
    /** How much its jobs say in the chat on the way; null from a Vision from before they said anything. */
    val updates: UpdatesLevel? = null,
) {
    /** The computer Conductor lives on. `here`: the one the app is connected to; not `online`: all else here is as last known. */
    data class Home(val machine: String, val name: String, val here: Boolean, val online: Boolean)

    /** One of the computers it works on. `trouble`: why it can't be used right now, a sentence ready to show. */
    data class Computer(val machine: String, val name: String, val home: Boolean, val online: Boolean, val trouble: String, val places: Int) {
        val standing: String
            get() {
                if (trouble.isNotEmpty()) return trouble
                if (!online) return "Can't be reached right now."
                val projects = if (places == 0) "No projects yet" else count(places, "project")
                return if (home) "Conductor lives here · $projects" else projects
            }
    }

    private val all: List<ConductorItem> get() = needs + working + background + done

    fun item(id: String): ConductorItem? = all.firstOrNull { it.id == id }

    val isEmpty: Boolean get() = all.isEmpty()

    /** One Conductor for several computers. */
    val isShared: Boolean get() = computers.isNotEmpty()

    /** The same Conductor is there on that computer too. */
    fun worksOn(machine: String?): Boolean = !machine.isNullOrEmpty() && computers.any { it.machine == machine }

    /** The name of the computer it lives on while that one can't be reached; null when all is well. */
    val unreachable: String? get() = home?.takeIf { !it.online }?.let { it.name.ifEmpty { "The other computer" } }

    /** Everything at work has run out of usage: when it goes on (0: not known). Null while anything still runs. */
    val pausedUntil: Double?
        get() = if (working.isEmpty() || working.any { it.state != ConductorItem.Stand.Usage }) null
        else working.map(ConductorItem::next).filter { it > 0 }.minOrNull() ?: 0.0

    companion object {
        /** Null when there is no Conductor in it. */
        fun from(o: JsonObject?): ConductorState? = o?.string("chat")?.let { chat ->
            val needs = ConductorItem.list(o, "needs")
            val working = ConductorItem.list(o, "working")
            val counts = o.obj("counts")
            ConductorState(
                chat, o.obj("home")?.let { Home(it.string("machine").orEmpty(), it.string("name").orEmpty(), it.bool("here") ?: true, it.bool("online") ?: true) },
                computers(o), needs, working, ConductorItem.list(o, "background"), ConductorItem.list(o, "done"),
                counts?.int("needs") ?: needs.count { !it.later }, counts?.int("working") ?: working.size,
                UpdatesLevel.entries.firstOrNull { it.id == o.string("updates") },
            )
        }

        fun computers(o: JsonObject): List<Computer> = o.objects("computers").mapNotNull { c ->
            c.string("machine")?.ifEmpty { null }?.let {
                Computer(it, c.string("name").orEmpty(), c.bool("home") ?: false, c.bool("online") ?: true, c.string("trouble").orEmpty(), c.int("places") ?: 0)
            }
        }
    }
}

/** A worker's job by where it is, with what to call its page until it has loaded. */
data class JobRef(
    val chat: String, val agent: String, val place: String = "", val title: String = "",
    val machine: String = "", val computer: String = "",  // the one it runs on: "" both while there is only one
) {
    /** "Website · Mac mini", or as much of it as there is. */
    val whereabouts: String get() = listOf(place, computer).filter(String::isNotEmpty).joinToString(" · ")

    /** Its id in the computer's lists. */
    val item: String get() = "job:$chat/$agent"
}

/** A worker in full (GET /chats/{chat}/agents/{agent}): its brief, its steps and what it came back with. */
data class ConductorJob(
    val id: String, val title: String,
    val state: String,            // "working", "review" (work waiting to be merged), "finished", "failed" or "stopped"
    val queued: Boolean, val model: String, val effort: String, val task: String, val steps: List<String>,
    val beganAt: Double, val workedS: Double, val retryAt: Double, val branch: String, val folder: String,
    val merged: Boolean, val merging: Boolean,
    val gone: Boolean,            // closed without merging
    val error: String,
    val question: String,         // it stopped with this to ask ("" when it asks nothing)
    val summary: String, val lists: List<Pair<String, List<String>>>,
) {
    companion object {
        fun from(o: JsonObject): ConductorJob? = o.string("id")?.let { id ->
            val report = o.obj("result")
            fun part(title: String, key: String) = title to report?.strings(key).orEmpty().map { if (key == "artifacts") Message.baseName(it) else it }
            ConductorJob(
                id, o.string("title").orEmpty(), o.string("state") ?: "working", o.bool("queued") ?: false, o.string("model").orEmpty(),
                o.string("effort").orEmpty(), o.string("task").orEmpty(), o.strings("steps"), o.double("began_at") ?: 0.0, o.double("worked_s") ?: 0.0,
                o.double("retry_at") ?: 0.0, o.string("branch").orEmpty(), o.string("folder").orEmpty(), o.bool("merged") ?: false,
                o.bool("merging") ?: false, o.bool("gone") ?: false, o.string("error").orEmpty(), o.string("question").orEmpty(), report?.string("summary").orEmpty(),
                listOf(
                    part("What changed", "changes"), part("What it checked", "checks"), part("What it found", "findings"),
                    part("What it decided", "decisions"), part("Files it made", "artifacts"),
                ).filter { it.second.isNotEmpty() },
            )
        }
    }
}

/** What merging a worker's copy would bring in (GET …/diff): its files, and with a path asked for that file's patch. */
data class WorkDiff(val files: List<File>, val more: Int, val patch: String, val cut: Boolean) {
    /** Lines added and removed; -1 for a binary file. */
    data class File(val path: String, val added: Int, val removed: Int)

    enum class Kind { Added, Removed, Context, Hunk }
    data class Line(val kind: Kind, val text: String)

    /** The patch line by line, git's own headers left out; a hunk's becomes "Line N". */
    val lines: List<Line>
        get() = buildList {
            var inHunk = false
            for (raw in patch.split("\n")) {
                if (raw.startsWith("diff --git")) inHunk = false
                else if (raw.startsWith("@@")) {
                    inHunk = true
                    add(Line(Kind.Hunk, raw.substringAfter('+', "").takeWhile(Char::isDigit).let { if (it.isEmpty()) "" else "Line $it" }))
                } else if (inHunk && raw.isNotEmpty() && raw[0] != '\\') {
                    add(Line(when (raw[0]) { '+' -> Kind.Added; '-' -> Kind.Removed; else -> Kind.Context }, raw.drop(1)))
                }
            }
        }

    companion object {
        fun from(o: JsonObject) = WorkDiff(
            o.objects("files").mapNotNull { f -> f.string("path")?.let { File(it, f.int("added") ?: 0, f.int("removed") ?: 0) } },
            o.int("more") ?: 0, o.string("patch").orEmpty(), o.bool("cut") ?: false,
        )
    }
}

/** One thing a worker said, or was told, and the calls it then made (GET …/agents/{agent}/session). `id`: its place in the session. */
data class WorkRow(val id: Int, val who: Who, val text: String, val calls: List<ToolRow>) {
    enum class Who(val role: String) { Asked("user"), Worker("assistant"), Note("note") }

    companion object {
        fun from(o: JsonObject): WorkRow? {
            val who = Who.entries.firstOrNull { it.role == o.string("role") } ?: return null
            val text = o.string("text").orEmpty()
            return WorkRow(o.int("n") ?: return null, who, text, o.objects("tools").mapNotNull { t -> t.string("id")?.let { ToolRow(it, text.codePointLength()).apply(t) } })
        }
    }
}

/** A worker's session as a page holds it: its newest rows, the earlier ones once they are asked for, and while it works what is new. */
data class WorkLog(
    val rows: List<WorkRow> = emptyList(), val rev: Int = 0, val session: String = "",
    val older: String = "",       // the computer it works on, when its Vision is too old to tell more than the words
    val loaded: Boolean = false,
) {
    /** What the computer answers. */
    data class Page(val rows: List<WorkRow>, val total: Int, val rev: Int, val session: String, val working: Boolean, val older: String) {
        companion object {
            fun from(o: JsonObject): Page {
                val rows = o.objects("rows").mapNotNull(WorkRow::from)
                return Page(rows, o.int("total") ?: rows.size, o.int("rev") ?: 0, o.string("session").orEmpty(), o.bool("working") ?: false, o.string("older").orEmpty())
            }
        }
    }

    val hasEarlier: Boolean get() = (rows.firstOrNull()?.id ?: 0) > 0

    /**
     * With what is new since the last page. Null when that doesn't go on from what is held: it began a fresh session, or did
     * more meanwhile than one page has.
     */
    fun follow(page: Page): WorkLog? {
        if (page.session != session) return null
        val next = rows.toMutableList()
        for (row in page.rows) {
            val at = next.indexOfFirst { it.id == row.id }
            if (at >= 0) next[at] = row
            else if (row.id == (next.lastOrNull()?.id ?: -1) + 1) next += row
            else if (row.id > (next.firstOrNull()?.id ?: 0)) return null
        }
        next.removeAll { it.id >= page.total }  // a call under way may have had a row to itself
        // Stopped in the middle of one.
        val ended = if (page.working) next else next.map { row -> if (row.calls.all(ToolRow::done)) row else row.copy(calls = row.calls.map { it.copy(done = true) }) }
        return copy(rows = ended, rev = page.rev, older = page.older)
    }

    fun before(page: Page): WorkLog {
        val first = rows.firstOrNull()?.id ?: return this
        return if (page.session == session) copy(rows = page.rows.filter { it.id < first } + rows) else this
    }

    /** The rows as they read: a row without words goes on from the one before it. */
    val parts: List<WorkRow>
        get() = buildList {
            for (row in rows) {
                if (row.who == WorkRow.Who.Worker && row.text.isEmpty() && lastOrNull()?.who == WorkRow.Who.Worker) this[lastIndex] = last().let { it.copy(calls = it.calls + row.calls) }
                else add(row)
            }
        }

    companion object {
        fun begin(page: Page) = WorkLog(page.rows, page.rev, page.session, page.older, true)
    }
}

/** Linking one of the user's computers, or letting it go. */
sealed interface Linking {
    data class Working(val words: String) : Linking        // at it, with the words beside the spinner
    data class Done(val joined: List<String>) : Linking    // what came along, a line for each computer
    data class Failed(val why: String, val again: Boolean) : Linking  // `again`: it was a link, which can be tried again
}

/**
 * Everything the Conductor views draw from, apart from the chats' own state: the computer says how things stand as often as
 * once a second, and each of those would redraw the whole chat screen. A card in the chat and the same thing in Activity
 * share what their buttons are doing.
 */
data class ConductorBoard(
    val state: ConductorState? = null,
    val doing: Map<String, String> = emptyMap(),    // what a tapped button is doing ("Merging…"), by the item's id
    val refused: Map<String, String> = emptyMap(),  // why the last tap didn't work, until the next one or until the thing moves on
    val settled: Map<String, Mark> = emptyMap(),    // settled from here a moment ago, before the computer's own list says so
    val linking: Linking? = null,
) {
    /** `at`: the item's last change when it was tapped; a later one means it has come back. */
    data class Mark(val words: String, val at: Double)

    /** With the computer's list. */
    fun take(new: ConductorState): ConductorBoard = copy(
        state = new,
        settled = settled.filter { (id, mark) -> new.item(id)?.let { it.needsYou && it.at <= mark.at } ?: true },
        refused = refused.filterKeys { id ->
            val now = new.item(id) ?: return@filterKeys false
            val was = state?.item(id) ?: return@filterKeys false
            // A merge that was refused comes back from being merged to where it stood: that is why, not a thing gone by.
            now.state == was.state || (was.isMerging && now.state == ConductorItem.Stand.Merge)
        },
    )

    /** Whether `card` has an ending to fetch once `new` is the list: it needed the user and is now in no section, or its job has stopped. */
    fun ends(card: ConductorItem, new: ConductorState): Boolean = !card.isSettled && (
        state?.needs.orEmpty().any { it.id == card.id } && new.item(card.id) == null ||
            card.started > 0 && state?.working.orEmpty().any { it.id == card.id } && new.working.none { it.id == card.id }
        )

    /** The app goes to another computer this same Conductor works on: what it shows stays, until that one says hello. */
    fun move(machine: String?): ConductorBoard {
        val home = state?.home ?: return this
        val here = home.machine == machine
        return copy(state = state.copy(home = home.copy(here = here, online = here || home.online)))
    }

    /** The computers as linking or unlinking one left them, ahead of the list that says so. `machine`: the one in use. */
    fun take(computers: List<ConductorState.Computer>, machine: String?): ConductorBoard {
        val now = state ?: return this
        // None: the one in use was let go, and has its own Conductor again.
        val lives = computers.firstOrNull { it.home } ?: now.computers.firstOrNull { it.machine == machine }
        val home = if (lives == null) now.home else now.home?.copy(
            machine = lives.machine, name = lives.name, here = lives.machine == machine, online = lives.machine == machine || lives.online,
        )
        return copy(state = now.copy(computers = computers, home = home))
    }

    private fun isAway(machine: String) = state?.computers?.firstOrNull { it.machine == machine }?.let { !it.online } ?: false

    /** The job's computer can't be reached now. */
    fun isAway(job: JobRef): Boolean = state?.item(job.item)?.away ?: isAway(job.machine)

    /** What a worker waits for the user's answer to: a question of its own, or one of Conductor's about it. */
    fun question(job: JobRef): ConductorItem? =
        state?.needs?.firstOrNull { it.state == ConductorItem.Stand.Question && it.chat == job.chat && it.agent == job.agent && it.id !in settled }

    /** Nobody there to take a word: a question of Conductor's own is still answered here. */
    fun isDeaf(job: JobRef): Boolean = isAway(job) && question(job)?.let { it.kind == ConductorItem.Kind.Job } ?: true

    fun begin(id: String, words: String) = copy(doing = doing + (id to words), refused = refused - id)

    fun finish(id: String, words: String?): ConductorBoard {
        val item = state?.item(id)
        // The computer's list can be there first, and then it has the last word.
        if (words == null || item?.let { it.needsYou || it.isMerging } == false) return copy(doing = doing - id)
        return copy(doing = doing - id, settled = settled + (id to Mark(words, item?.at ?: 0.0)))
    }

    fun refuse(id: String, why: String) = copy(doing = doing - id, refused = refused + (id to why))

    /** Not yet, or back again: shown at once, as the computer will have it in its next list. */
    fun putOff(id: String, on: Boolean): ConductorBoard {
        val now = state ?: return this
        val item = now.needs.firstOrNull { it.id == id && it.later != on } ?: return copy(refused = refused - id)
        val rest = now.needs - item
        val needs = item.copy(later = on).let { if (on) rest + it else listOf(it) + rest }
        return copy(refused = refused - id, state = now.copy(needs = needs, needsCount = needs.count { !it.later }))
    }

    /**
     * What to draw for a card under a reply: the thing as it stands now, or as the reply had it once it has left the lists.
     * A card read while its work was being merged is still open: it goes on to how that ends.
     */
    fun current(card: ConductorItem): ConductorItem {
        if (card.isSettled) return card
        val live = state?.item(card.id)
        // Where the job was started: how it goes, and then how it went. What can be done about that is on the card of the
        // reply that reports on it.
        if (card.started > 0) return live?.copy(started = card.started, settled = if (live.isAtWork) "" else live.wentLikeThis) ?: card
        val item = live ?: card.copy(away = isAway(card.machine))  // the card has it as it was when the reply was written
        settled[card.id]?.let { return item.copy(settled = it.words) }
        // Elsewhere: its words come with the chat's history in a moment.
        if (live == null && state != null && card.needsYou) return item.copy(settled = "Settled")
        // Merge was tapped here: the card stays where it is, with its button at work, and then with why it couldn't be merged,
        // which the computer's list says up to a second later.
        if (item.isMerging && (card.id in doing || card.id in refused)) return item.copy(state = ConductorItem.Stand.Merge, line = if (card.isMerging) "" else card.line, settled = "")
        return item
    }

    /** What still waits for the user, as Activity lists it, then what was put off: what was just settled here has left it. */
    val waiting: List<ConductorItem> get() = state?.needs.orEmpty().filter { it.id !in settled }.sortedBy(ConductorItem::later)
}

object ConductorWords {
    fun needs(n: Int): String = if (n == 1) "1 needs you" else "$n need you"

    /** Said where nothing can be asked of it, as the computer says it to a message that can't be passed on. */
    fun away(name: String): String = "$name can't be reached right now, and Conductor is there."

    /** The quiet line under its name in the drawer. */
    fun glance(state: ConductorState?, now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): String {
        state ?: return ""
        state.unreachable?.let { return "$it can't be reached" }
        state.pausedUntil?.let { return if (it > 0) "Paused until ${at(it, now, zone)}" else "Paused" }
        if (state.workingCount > 0) return "${state.workingCount} working"
        if (state.needsCount > 0) state.needs.firstOrNull()?.let { return it.headline }
        return if (state.isEmpty) "Ask it for anything" else "All caught up"
    }

    /** "now", "6m", "1h 5m", "2d": how long something has been going. */
    fun clock(seconds: Double): String {
        val minutes = (maxOf(0.0, seconds) / 60).toInt()
        val hours = minutes / 60
        return when {
            minutes < 1 -> "now"
            minutes < 60 -> "${minutes}m"
            hours >= 24 -> "${hours / 24}d"
            minutes % 60 == 0 -> "${hours}h"
            else -> "${hours}h ${minutes % 60}m"
        }
    }

    private fun Double.on(zone: ZoneId) = Instant.ofEpochMilli((this * 1000).toLong()).atZone(zone)
    private fun words(pattern: String) = DateTimeFormatter.ofPattern(pattern, Locale.ENGLISH)

    fun time(ts: Double, zone: ZoneId = ZoneId.systemDefault()): String = ts.on(zone).format(words("h:mm a"))

    private fun days(ts: Double, now: Instant, zone: ZoneId) = ChronoUnit.DAYS.between(now.atZone(zone).toLocalDate(), ts.on(zone).toLocalDate())

    /** When something runs: the time today, "tomorrow", the day this week, then the date. */
    fun at(ts: Double, now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): String = when (days(ts, now, zone)) {
        in Long.MIN_VALUE..0 -> time(ts, zone)
        1L -> "tomorrow"
        in 2..6 -> ts.on(zone).format(words("EEEE"))
        else -> ts.on(zone).format(words("MMM d"))
    }

    /** "at 3:40 PM", "tomorrow", "on Friday": the same inside a sentence. */
    fun goesOn(ts: Double, now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): String = when (days(ts, now, zone)) {
        in Long.MIN_VALUE..0 -> "at "
        1L -> ""
        else -> "on "
    } + at(ts, now, zone)

    /** When a job said something: the time, and before today the day too. */
    fun said(ts: Double, now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): String = when (days(ts, now, zone)) {
        0L -> time(ts, zone)
        in -6..0 -> ts.on(zone).format(words("EEE h:mm a"))
        else -> ts.on(zone).format(words("MMM d, h:mm a"))
    }

    fun isToday(ts: Double, zone: ZoneId = ZoneId.systemDefault()): Boolean = ts.on(zone).toLocalDate() == LocalDate.now(zone)

    /** The computer's words as a sentence: they come lower-case and without a full stop as often as not. */
    fun sentence(text: String): String {
        val words = step(text.trim())
        return if (words.isEmpty() || words.last() in ".!?…") words else "$words."
    }

    /** A step as the computer has it ("editing form.py"), as a line of its own. */
    fun step(text: String): String = text.replaceFirstChar(Char::uppercase)

    /** "Laptop", "Laptop and Mac mini", "Laptop, Mac mini and Desk". */
    fun and(names: List<String>): String = if (names.size < 2) names.joinToString("") else names.dropLast(1).joinToString(", ") + " and " + names.last()

    /** What came along with a computer that was linked: "12 projects and 3 decisions from Mac mini". */
    fun added(o: JsonObject?, fallback: String): String {
        val name = o?.string("name")?.ifEmpty { null } ?: fallback
        val parts = listOf("places" to "project", "decisions" to "decision", "jobs" to "job", "questions" to "question")
            .mapNotNull { (key, word) -> o?.int(key)?.takeIf { it > 0 }?.let { count(it, word) } }
        return if (parts.isEmpty()) "$name has joined" else "${and(parts)} from $name"
    }
}

// What Conductor's jobs say while they are at work, in its chat: lines that came one after the other are one message, so that
// a long job doesn't push the conversation out of it.

private const val MOST_UPDATES = 60  // the computer's own cap (vision/posted.py ROW_KEEPS)

private val List<JobUpdate>.keys: Set<String> get() = mapTo(HashSet(), JobUpdate::key)

/** A note of what jobs said, or this one with more of it: what isn't here yet, in the order it was said. */
fun Message.hear(more: List<JobUpdate>): Message {
    val had = updates.keys
    val all = (updates + more.filter { it.key !in had }).sortedBy(JobUpdate::at).takeLast(MOST_UPDATES)
    return copy(updates = all, text = all.takeLast(5).joinToString("\n", transform = JobUpdate::line))  // as the computer's own words for it
}

fun news(updates: List<JobUpdate>): Message = Message(Role.Note, "").hear(updates)

fun Message.shares(others: List<JobUpdate>): Boolean = updates.keys.let { here -> others.any { it.key in here } }

/** What has just been said joins the chat's last message when that is more of the same. Messages that wait for their turn stay under it. */
fun List<Message>.withNews(more: List<JobUpdate>): List<Message> {
    if (more.isEmpty()) return this
    val end = indexOfLast { !it.queued } + 1
    val last = getOrNull(end - 1)
    return if (last != null && last.updates.isNotEmpty()) mapIndexed { i, m -> if (i == end - 1) m.hear(more) else m }
    else take(end) + news(more) + drop(end)
}

/** Two in a row, as what stood between them moved or the computer's own joined what was here, become one. */
fun List<Message>.newsJoined(): List<Message> = buildList {
    for (m in this@newsJoined) if (m.updates.isNotEmpty() && lastOrNull()?.updates?.isNotEmpty() == true) this[lastIndex] = last().hear(m.updates) else add(m)
}

/**
 * With what the computer has (`rows`) and a transcript that otherwise stays as it is hasn't: in the message that has its
 * neighbours, or one of its own under the row it follows there.
 */
fun List<Message>.withNewsOf(rows: List<Message>): List<Message> {
    val have = flatMap(Message::updates).keys.toMutableSet()
    val list = toMutableList()
    var after: Long? = null
    for (row in rows) {
        if (row.role != Role.Note) after = row.id
        val missing = row.updates.filter { it.key !in have }
        if (missing.isEmpty()) continue
        val own = list.indexOfLast { it.shares(row.updates) }
        if (own >= 0) list[own] = list[own].hear(missing)
        else {
            var at = list.indexOfFirst { it.id == after } + 1
            if (at == 0) continue  // from before what is on screen
            while (at < list.size && list[at].role == Role.Note) at++
            list.add(at, news(missing))
        }
        have += missing.keys
    }
    return list.newsJoined()
}

/**
 * Each thing has one open card, under the newest reply about it: an older copy still open goes, and one that says how it
 * ended stays as the line it is. So does a job's where it was started: a newer card means that go is over.
 */
fun List<Message>.oneCardEach(): List<Message> {
    if (all { it.cards.isEmpty() }) return this
    val seen = mutableMapOf<String, ConductorItem>()
    return asReversed().map { m ->
        if (m.cards.isEmpty()) return@map m
        val kept = m.cards.mapNotNull { card ->
            val newer = seen[card.id]
            if (newer == null || card.isSettled) card else if (card.started > 0) card.copy(settled = newer.wentLikeThis) else null
        }
        for (card in m.cards) seen.putIfAbsent(card.id, card)
        if (kept == m.cards) m else m.copy(cards = kept)
    }.asReversed()
}
