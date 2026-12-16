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

/** When a scout reports on its own. */
data class Reports(
    val repeat: String,  // daily | weekdays | weekly | every
    val time: String = "08:00", val weekday: Int = 0, val everyMinutes: Int = 120, val enabled: Boolean = true, val nextRun: Double? = null,
) {
    val clock: LocalTime get() = runCatching { LocalTime.parse(time) }.getOrDefault(LocalTime.of(8, 0))

    /** What POST /projects/{id}/checkins is sent. */
    fun body(): JsonObject = mapOf(
        "repeat" to repeat, "time" to time.takeIf { repeat != "every" }, "weekday" to weekday.takeIf { repeat == "weekly" },
        "every_minutes" to everyMinutes.takeIf { repeat == "every" },
    ).toJson() as JsonObject

    companion object {
        fun from(o: JsonObject?): Reports? = o?.string("repeat")?.takeIf { it != "off" }?.let { repeat ->
            Reports(
                repeat, o.string("time") ?: "08:00", o.int("weekday") ?: 0, o.int("every_minutes") ?: 120, o.bool("enabled") ?: true, o.double("next_run"),
            )
        }
    }
}

/** One thing a scout may do, and whether it does it, asks first or never does. `set`: by the user, not by its leash. */
/** What each action is called in the line under a scout's one switch (one the app doesn't know: its own label). */
private val RULE_SHORT = mapOf(
    "land" to "landing branches", "publish" to "pushing and opening pull requests",
    "send" to "sending email, messages or comments", "destructive" to "deleting outside its folder or installing software",
)

/** What a scout may do alone, in words, from the rules the server enforces. */
fun aloneWords(rules: List<ScoutRule>): String = listOf("does" to "On its own", "asks" to "Asks first", "never" to "Never").mapNotNull { (choice, lead) ->
    val said = rules.filter { it.rule == choice }.map { RULE_SHORT[it.action] ?: it.label.lowercase() }
    if (said.isEmpty()) null else "$lead: ${said.joinToString("; ")}."
}.joinToString(" ")

data class ScoutRule(val action: String, val label: String, val rule: String, val set: Boolean) {
    companion object {
        fun from(o: JsonObject) = o.string("action")?.let { ScoutRule(it, o.string("label") ?: it, o.string("rule").orEmpty(), o.bool("set") ?: false) }
    }
}

/** A scout asking leave to run something. */
data class Approval(val id: String, val title: String, val tool: String, val command: String, val action: String) {
    companion object {
        /** Null for one already decided. */
        fun from(o: JsonObject) = o.string("id")?.takeIf { (o.string("state") ?: "pending") == "pending" }?.let {
            Approval(it, o.string("title").orEmpty(), o.string("tool").orEmpty(), o.string("command").orEmpty(), o.string("action").orEmpty())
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
    val asks: Boolean,         // asks before big changes, rather than going ahead on its own
    val onCall: Boolean,       // works only when asked to
    val rules: List<ScoutRule>, val approvals: List<Approval>,
    val reports: Reports?, val lastReport: Double?, val reporting: Boolean,
) {
    val name: String get() = look.name.ifEmpty { title.ifEmpty { "Untitled scout" } }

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
                leash != "autonomous", leash == "on_call", o.objects("rules").mapNotNull(ScoutRule::from), o.objects("approvals").mapNotNull(Approval::from),
                Reports.from(checkin?.obj("schedule")), checkin?.obj("last")?.double("started"), checkin?.double("running") != null,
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

/** One thing a scout waits on you for (GET /needs): leave to run something, an answer, or finished work to take. */
data class Need(
    val kind: String,   // approval | question | review
    val id: String,     // the approval's, or the thread's
    val project: String, val look: Look, val title: String, val text: String, val tool: String, val canApply: Boolean, val at: Double,
) {
    companion object {
        fun from(o: JsonObject): Need? {
            val kind = o.string("kind")?.takeIf { it in setOf("approval", "question", "review") } ?: return null
            return Need(
                kind, o.string("id") ?: return null, o.string("project") ?: return null, Look.from(o), o.string("title").orEmpty(),
                o.string("text").orEmpty(), o.string("tool").orEmpty(), o.bool("can_apply") ?: false, o.double("at") ?: 0.0,
            )
        }
    }
}

/** What one sentence would make (POST /scouts/draft). */
data class ScoutDraft(val goal: String, val words: String, val look: Look) {
    /** "Pip · reports weekdays at 7:00" */
    val line: String get() = "${look.name} · ${words.replaceFirstChar(Char::lowercase)}"

    companion object {
        fun from(o: JsonObject) = ScoutDraft(o.string("goal").orEmpty(), o.string("words").orEmpty(), Look.from(o.obj("scout")))
    }
}

/** A status report among a chat's messages. */
data class ReportCard(val label: String, val started: Double?, val ended: Double?, val needs: Int)

/** "1 thread", "3 threads". */
fun count(n: Int, thing: String): String = "$n $thing" + if (n == 1) "" else "s"
fun needYou(n: Int): String = if (n == 1) "1 needs you" else "$n need you"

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

/** How many things a project waits on you for, given its threads by state. */
fun Project.needs(counts: Map<String, Int>): Int = (counts["waiting_on_you"] ?: 0) + (counts["ready_for_review"] ?: 0) + approvals.size

/** Under a scout's name: what needs you, else what it is doing, else when it is next. */
fun Project.line(counts: Map<String, Int>, now: ZonedDateTime, locale: Locale = Locale.getDefault()): String {
    val n = needs(counts)
    return when {
        n > 0 -> needYou(n)
        paused -> "Paused"
        reporting -> "Reporting…"
        mood == "worried" -> "Something failed"
        mood == "focused" -> "Working"
        mood == "curious" -> "Reading up"
        mood == "proud" -> "Landed something"
        !onCall && reports?.enabled == true && reports.nextRun != null -> "Next report ${soon(reports.nextRun, now, locale)}"
        else -> "Resting"
    }
}

/** "in 40 min", "at 2:00 PM", "8:00 AM tomorrow", "Mon 9:00 AM". */
private fun soon(seconds: Double, now: ZonedDateTime, locale: Locale): String {
    val at = Instant.ofEpochSecond(seconds.toLong()).atZone(now.zone)
    val minutes = (seconds - now.toEpochSecond()).toLong() / 60
    val time = at.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(locale))
    return when {
        minutes < 60 -> "in ${maxOf(1, minutes)} min"
        at.toLocalDate() == now.toLocalDate() -> "at $time"
        at.toLocalDate() == now.toLocalDate().plusDays(1) -> "$time tomorrow"
        else -> "${at.dayOfWeek.getDisplayName(TextStyle.SHORT, locale)} $time"
    }
}

/** "Every day at 8:00 AM", "Every 2 hours", "Only when asked". */
fun Reports?.words(locale: Locale = Locale.getDefault()): String =
    if (this == null || !enabled) "Only when asked"
    else ScheduledTask("", "", "", repeat, time, null, weekday, everyMinutes, true, null, "").summary(locale)

/** The threads a report's note names, one line each, or null when the note is something else. */
fun reportLines(note: String): List<String>? {
    val text = note.trim()
    if (text.startsWith("Thread “")) return listOf(text.removePrefix("Thread "))
    val head = Regex("""^\d+ threads stopped: """).find(text) ?: return null
    return text.substring(head.range.last + 1).split(" · ")
}
