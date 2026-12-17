package com.vision.remote.core

import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.LocalTime
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.format.TextStyle
import java.util.Locale

// Projects, each of them a scout, and the threads that do a project's work in the background (vision/projects.py).

/** A scout's buddy: its name, its colour (a hue in degrees) and what it has on its head. */
data class Look(val name: String = "", val hue: Int = 205, val trait: String = "antenna") {
    companion object {
        val HUES = listOf(205, 32, 268, 140, 340, 175, 52, 300)
        val TRAITS = listOf("antenna", "sprout", "ears", "curl")

        fun from(o: JsonObject?) = Look(o?.string("name").orEmpty(), o?.int("hue") ?: 205, o?.string("trait") ?: "antenna")
    }
}

/** When a scout runs on its own. */
data class Schedule(
    val repeat: String,  // daily | weekdays | weekly | every
    val time: String = "08:00", val weekday: Int = 0, val everyMinutes: Int = 120, val enabled: Boolean = true, val nextRun: Double? = null,
    val from: String = "", val until: String = "",  // every: when it starts each day and when it stops; "" for any time
) {
    val clock: LocalTime get() = runCatching { LocalTime.parse(time) }.getOrDefault(LocalTime.of(8, 0))

    /** What POST /projects/{id}/checkins is sent. */
    fun body(): JsonObject = mapOf(
        "repeat" to repeat, "time" to time.takeIf { repeat != "every" }, "weekday" to weekday.takeIf { repeat == "weekly" },
        "every_minutes" to everyMinutes.takeIf { repeat == "every" }, "from" to from.takeIf { repeat == "every" }, "until" to until.takeIf { repeat == "every" },
    ).toJson() as JsonObject

    companion object {
        fun from(o: JsonObject?): Schedule? = o?.string("repeat")?.takeIf { it != "off" }?.let { repeat ->
            Schedule(
                repeat, o.string("time") ?: "08:00", o.int("weekday") ?: 0, o.int("every_minutes") ?: 120, o.bool("enabled") ?: true, o.double("next_run"),
                o.string("from").orEmpty(), o.string("until").orEmpty(),
            )
        }
    }
}

/** How a project runs, as the computer keeps it; what it hasn't said is at its usual value. */
data class ProjectSettings(private val values: JsonObject) {
    operator fun get(key: String): String = values.string(key) ?: USUAL[key].orEmpty()
    val threadsAtOnce: Int get() = values.int("max_threads") ?: 3

    private companion object {
        val USUAL = mapOf("isolation" to "worktree", "updates" to "milestones", "notify" to "needs_you", "length" to "normal")
    }
}

data class Project(
    val id: String, val title: String, val goal: String, val instructions: String,
    val folder: String,
    val chat: String,          // its chat's id: "" until first opened, and out of date once that chat is closed
    val paused: Boolean,
    val counts: Map<String, Int>,  // its threads by state, as the computer last summed them up
    val tokens: Int,
    val settings: ProjectSettings, val look: Look, val mood: String,
    val waits: Boolean,        // stops with its work ready for review, rather than merging it itself
    val onCall: Boolean,       // works only when asked to
    val schedule: Schedule?, val lastRun: Double?, val running: Boolean,
) {
    /** What it is listed by. */
    val task: String get() = title.ifEmpty { goal.lineSequence().first() }.ifEmpty { "Untitled scout" }

    /** What it is called when spoken to or of: one from before scouts had names goes by its task. */
    val name: String get() = look.name.ifEmpty { task }

    companion object {
        fun from(o: JsonObject): Project? = o.string("id")?.ifEmpty { null }?.let { id ->
            val settings = o.obj("settings") ?: JsonObject(emptyMap())
            val leash = o.string("leash") ?: settings.string("leash") ?: "checkins"
            val checkin = o.obj("checkin")
            val threads = o.obj("threads")
            Project(
                id, o.string("title").orEmpty(), o.string("goal").orEmpty(), o.string("instructions").orEmpty(), o.string("folder").orEmpty(),
                o.string("chat").orEmpty(), o.string("status") == "paused", threads?.keys?.associateWith { threads.int(it) ?: 0 }.orEmpty(),
                o.int("tokens_out") ?: 0, ProjectSettings(settings), Look.from(o.obj("scout")), o.string("mood") ?: "asleep",
                leash != "autonomous", leash == "on_call",
                Schedule.from(checkin?.obj("schedule")), checkin?.obj("last")?.double("started"), checkin?.double("running") != null,
            )
        }
    }
}

/** What a thread's last run came back with. */
data class ThreadResult(
    val summary: String, val changes: List<String>, val checks: List<String>, val findings: List<String>, val decisions: List<String>,
    val artifacts: List<String>, val question: String,
) {
    companion object {
        fun from(o: JsonObject) = ThreadResult(
            o.string("summary").orEmpty(), o.strings("changes"), o.strings("checks"), o.strings("findings"), o.strings("decisions"),
            o.strings("artifacts"), o.string("question").orEmpty(),
        )
    }
}

data class ThreadRun(val at: Double, val kind: String, val status: String, val summary: String, val seconds: Double?) {
    /** "Continued · 9 hours ago · 2m 29s", and how it ended when that wasn't simply finishing. */
    fun about(now: ZonedDateTime): String {
        val how = when (kind) { "start" -> "Started"; "continue" -> "Continued"; "answer" -> "Answered"; "resume" -> "Resumed"; else -> kind }
        val end = when (status) {
            "completed" -> ""
            "needs_input", "waiting_for_user" -> "asked you"
            "timed_out" -> "timed out"
            "stopped_at_limit" -> "hit its limit"
            else -> status.replace('_', ' ')
        }
        val took = seconds?.toInt()?.takeIf { it > 0 }?.let {
            if (it < 60) "${it}s" else if (it < 3600) "${it / 60}m ${it % 60}s" else "${it / 3600}h ${it % 3600 / 60}m"
        }
        return listOf(how, if (at > 0) relative(at, now) else "", end, took.orEmpty()).filter(String::isNotEmpty).joinToString(" · ")
    }
}

/** A background worker of a project's. Its `thread` frames leave `runs` out; asking for it brings them. */
data class ProjectThread(
    val id: String, val project: String, val title: String, val objective: String, val state: String,
    val queued: Boolean, val paused: Boolean, val edits: Boolean,
    val run: String, val hasTalk: Boolean,
    val model: String, val effort: String, val folder: String, val branch: String,
    val created: Double, val updated: Double,
    val activity: String, val tools: Int, val tokens: Int,
    val result: ThreadResult?, val question: String, val error: String, val note: String, val told: String,
    val runs: List<ThreadRun>?,
) {
    val name: String get() = title.ifEmpty { objective }
    val open: Boolean get() = state != "resolved"
    val working: Boolean get() = state == "working"
    val waiting: Boolean get() = state == "waiting_on_you"
    val atWork: Boolean get() = (working && !queued && !paused) || state == "landing"

    /** Finished work on a branch of its own, which can be merged into the project's folder. */
    val canLand: Boolean get() = (state == "ready_for_review" || state == "idle") && branch.isNotEmpty()

    val stage: String
        get() = when (state) {
            "working" -> if (paused) "Paused" else if (queued) "Queued" else "Working"
            "waiting_on_you" -> "Needs you"
            "ready_for_review" -> "Ready for review"
            "landing" -> "Landing"
            "idle" -> "Stopped"
            "resolved" -> "Closed"
            else -> state.replace('_', ' ').replaceFirstChar(Char::uppercase)
        }

    val asks: String get() = question.ifEmpty { result?.question.orEmpty() }

    /** Where it is, in one line. */
    val line: String
        get() = when {
            working && paused -> "Paused with the project"
            state == "landing" -> "Merging into the project's folder"
            working && queued -> "Waiting for a free place"
            working -> activity.trim().replaceFirstChar(Char::uppercase).ifEmpty { "Working" }
            waiting -> asks.ifEmpty { "Needs you" }
            else -> listOf(result?.summary.orEmpty(), note, error).firstOrNull(String::isNotEmpty) ?: stage
        }

    /** Its runs before the one whose result is on show, newest first. */
    val earlier: List<ThreadRun>
        get() {
            val all = runs.orEmpty()
            val last = all.lastOrNull() ?: return emptyList()
            // The log keeps a summary on one line, and cut short.
            val full = result?.summary.orEmpty().trim().replace(Regex("\\s+"), " ")
            val shown = full.isNotEmpty() && (full == last.summary || (last.summary.endsWith("…") && full.startsWith(last.summary.dropLast(1))))
            return (if (shown) all.dropLast(1) else all).asReversed()
        }

    companion object {
        /** The states in the order a list shows them: what needs you first. */
        val STAGES = listOf("Needs you", "Working", "Paused", "Queued", "Ready for review", "Landing", "Stopped", "Closed")

        fun from(o: JsonObject, project: String = ""): ProjectThread? = o.string("id")?.let { id ->
            ProjectThread(
                id, o.string("project") ?: project, o.string("title").orEmpty(), o.string("objective").orEmpty(), o.string("state") ?: "idle",
                o.bool("queued") ?: false, o.bool("paused") ?: false, o.bool("edits") ?: true,
                o.string("run_id").orEmpty(), !o.string("session_id").isNullOrEmpty(),
                o.string("model").orEmpty(), o.string("effort").orEmpty(), o.string("folder") ?: o.string("workdir").orEmpty(), o.string("branch").orEmpty(),
                o.double("created") ?: 0.0, o.double("updated") ?: 0.0,
                o.string("activity").orEmpty(), o.int("tools") ?: 0, o.int("tokens_out") ?: 0,
                o.obj("last_result")?.let(ThreadResult::from), o.string("question").orEmpty(), o.string("error").orEmpty(), o.string("note").orEmpty(),
                o.string("told").orEmpty(),
                o.array("runs")?.filterIsInstance<JsonObject>()?.map {
                    ThreadRun(it.double("at") ?: 0.0, it.string("kind").orEmpty(), it.string("status").orEmpty(), it.string("summary").orEmpty(), it.double("duration_s"))
                },
            )
        }
    }
}

/** What landing a thread would bring into the project's folder; asked for with one file, that file's patch too. */
data class ThreadDiff(val commits: Int, val files: List<File>, val more: Int, val patch: List<DiffHunk>, val cut: Boolean) {
    /** Lines added and removed; -1 for a binary file. */
    data class File(val path: String, val added: Int, val removed: Int)

    val about: String
        get() = "${count(commits, "commit")} · +${files.sumOf { maxOf(it.added, 0) }} −${files.sumOf { maxOf(it.removed, 0) }}"

    companion object {
        fun from(o: JsonObject) = ThreadDiff(
            o.int("commits") ?: 0, o.objects("files").mapNotNull { f -> f.string("path")?.let { File(it, f.int("added") ?: 0, f.int("removed") ?: 0) } },
            o.int("more") ?: 0, hunks(o.string("patch").orEmpty()), o.bool("cut") ?: false,
        )

        private val HUNK = Regex("""@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@.*""")

        /** A unified diff's hunks, its headers left out. */
        fun hunks(patch: String): List<DiffHunk> {
            val out = mutableListOf<DiffHunk>()
            var lines: MutableList<String>? = null
            for (raw in patch.removeSuffix("\n").split("\n")) {
                val head = HUNK.matchEntire(raw)
                if (head != null) {
                    lines = mutableListOf()
                    out += DiffHunk(head.groupValues[1].toInt(), head.groupValues[2].toInt(), lines)
                } else if (raw.startsWith("diff --git")) lines = null
                else if (!raw.startsWith("\\")) lines?.add(raw.ifEmpty { " " })  // not "\ No newline at end of file"
            }
            return out
        }
    }
}

/** A piece of finished work to look at (GET /needs, which also lists other kinds on an older computer). */
data class Review(
    val id: String,  // the thread's
    val project: String, val task: String, val look: Look, val title: String, val text: String, val canApply: Boolean, val at: Double,
) {
    /** "Keep the tests green · Pip" */
    val whose: String get() = listOf(task, look.name).filter(String::isNotEmpty).joinToString(" · ")

    companion object {
        fun from(o: JsonObject): Review? {
            if (o.string("kind") != "review") return null
            return Review(
                o.string("id") ?: return null, o.string("project") ?: return null, o.string("task").orEmpty(), Look.from(o), o.string("title").orEmpty(),
                o.string("text").orEmpty(), o.bool("can_apply") ?: false, o.double("at") ?: 0.0,
            )
        }
    }
}

/** What one sentence would make (POST /scouts/draft). `words`: "Runs every morning at 8 AM and does this each time". */
data class ScoutDraft(val goal: String, val words: String, val look: Look) {
    companion object {
        fun from(o: JsonObject) = ScoutDraft(o.string("goal").orEmpty(), o.string("words").orEmpty(), Look.from(o.obj("scout")))
    }
}

/** The parts of a new scout's look picked by hand; the rest stays the computer's suggestion. */
data class ScoutPick(val name: String? = null, val hue: Int? = null, val trait: String? = null) {
    fun over(look: Look) = Look(name ?: look.name, hue ?: look.hue, trait ?: look.trait)

    /** With what `to` changes of the look on show. */
    fun picking(to: Look, shown: Look) = ScoutPick(
        if (to.name != shown.name) to.name else name, if (to.hue != shown.hue) to.hue else hue, if (to.trait != shown.trait) to.trait else trait,
    )

    /** What POST /scouts is sent as `scout`: what was picked alone, null when nothing was. */
    fun body(): Map<String, Any>? = listOfNotNull(
        name?.trim()?.ifEmpty { null }?.let { "name" to it }, hue?.let { "hue" to it }, trait?.let { "trait" to it },
    ).toMap().ifEmpty { null }
}

/** What a scout's Wait for review switch does, as it is set. */
fun waitHint(on: Boolean): String =
    if (on) "It stops when the work is ready, with a pull request open. You merge."
    else "It opens the pull request and merges it to the main branch once the checks pass."

/** …and the setting it is, as the computer keeps it. */
fun leash(waits: Boolean): String = if (waits) "checkins" else "autonomous"

/** "1 thread", "3 threads". */
fun count(n: Int, thing: String): String = "$n $thing" + if (n == 1) "" else "s"
fun needYou(n: Int): String = if (n == 1) "1 needs you" else "$n need you"
fun toReview(n: Int): String = "$n to review"

/** "84k", "1.2M": tokens as the terminal says them. */
fun tokens(n: Int): String = when {
    n < 1000 -> "$n"
    n < 10_000 -> String.format(Locale.ROOT, "%.1fk", n / 1000.0)
    n < 1_000_000 -> "${n / 1000}k"
    else -> String.format(Locale.ROOT, "%.1fM", n / 1_000_000.0)
}

/** Markdown as one plain line, for a row with no room to draw it. */
fun oneLine(text: String): String =
    text.replace(Regex("""\*\*|`|^\s*(#+|[-*]) +""", RegexOption.MULTILINE), "").trim().replace(Regex("""\s+"""), " ")

/** How much finished work there is to look at, given a project's threads by state. */
fun reviews(counts: Map<String, Int>): Int = counts["ready_for_review"] ?: 0

/** Found by these words: in its task, its name or its goal. */
fun Project.holds(words: CharSequence): Boolean = listOf(task, name, goal).any { it.contains(words, ignoreCase = true) }

/** Beside a scout's name: its work to review, else what it is doing, else when it is next. */
fun Project.line(counts: Map<String, Int>, now: ZonedDateTime, locale: Locale = Locale.getDefault()): String {
    val n = reviews(counts)
    return when {
        n > 0 -> toReview(n)
        paused -> "Paused"
        running -> "Working"
        mood == "worried" -> "Something failed"
        mood == "focused" -> "Working"
        mood == "curious" -> "Reading up"
        mood == "proud" -> "Landed something"
        !onCall && schedule?.enabled == true && schedule.nextRun != null -> soon(schedule.nextRun, now, locale)
        else -> "Resting"
    }
}

/** "In 40 min", "At 2:00 PM", "8:00 AM tomorrow", "Mon 9:00 AM". */
private fun soon(seconds: Double, now: ZonedDateTime, locale: Locale): String {
    val at = Instant.ofEpochSecond(seconds.toLong()).atZone(now.zone)
    val minutes = (seconds - now.toEpochSecond()).toLong() / 60
    val time = at.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(locale))
    return when {
        minutes < 60 -> "In ${maxOf(1, minutes)} min"
        at.toLocalDate() == now.toLocalDate() -> "At $time"
        at.toLocalDate() == now.toLocalDate().plusDays(1) -> "$time tomorrow"
        else -> "${at.dayOfWeek.getDisplayName(TextStyle.SHORT, locale)} $time"
    }
}

/** "Every day at 8:00 AM", "Every 2 hours from 9:00 AM to 11:00 PM", "Off". */
fun Schedule?.words(locale: Locale = Locale.getDefault()): String =
    if (this == null || !enabled) "Off"
    else ScheduledTask("", "", "", repeat, time, null, weekday, everyMinutes, true, null, "", from = from, until = until).summary(locale)
