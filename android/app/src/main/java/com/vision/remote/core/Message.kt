package com.vision.remote.core

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import java.util.Locale
import java.util.concurrent.atomic.AtomicLong

enum class Role {
    User, Assistant, Note,
    Shell,  // a command run in shell mode (`!`): `text` is the command
}

/** One entry of the transcript on screen. */
data class Message(
    val role: Role,
    val text: String,
    val id: Long = nextId(),
    val status: String = "",                    // "using Bash…" while a reply streams
    val streaming: Boolean = false,
    val isError: Boolean = false,
    val imagePaths: List<String> = emptyList(), // photos and videos sent with a user turn, by their path on the computer
    val files: List<String> = emptyList(),      // …and other files, shown as chips
    val attached: List<String> = emptyList(),   // both, in the order they were sent: the computer matches a queued message on it
    val answered: List<AnsweredForm> = emptyList(),
    val agents: List<AgentRow> = emptyList(),
    val tools: List<ToolRow> = emptyList(),
    val startedAt: Long? = null,                // when this reply's turn began (epoch ms): its timer counts from here
    val pausedAt: Long? = null,                 // a question has been waiting on the user since: the timer holds still
    val held: Boolean = false,                  // the reply is finished, and only agents keep its turn open: drawn as done
    val durationMs: Long? = null,
    val queued: Boolean = false,                // sent while a reply was running: waits on the computer until that ends
    val queueSeen: Boolean = false,             // …and the computer has listed it (until then it's on its way)
    val shellOutput: String = "",
    val shellCode: Int? = null,
    val shellRunning: Boolean = false,
    val cards: List<ConductorItem> = emptyList(),  // what a reply of Conductor's started, reported on or asked, drawn under it
    val updates: List<JobUpdate> = emptyList(),    // a note of its chat: what its jobs said one after the other, oldest first (`hear`)
) {
    /**
     * Same turn as another, ignoring the attachment lines and the whitespace around it. What jobs said is the same row for as
     * long as they share a line, as more joins it.
     */
    fun sameTurn(other: Message): Boolean = if (updates.isNotEmpty() && other.updates.isNotEmpty()) shares(other.updates) else
        role == other.role && text.trim() == other.text.trim() && imagePaths == other.imagePaths && files == other.files

    /** What the computer knows this message's attachments by. */
    val attachments: List<String> get() = attached.ifEmpty { imagePaths + files }

    companion object {
        private val ids = AtomicLong()
        fun nextId(): Long = ids.incrementAndGet()

        /** A turn as the computer reports it: the attachment lines it adds to a user message are split back out. */
        fun fromServer(role: Role, text: String): Message {
            val split = splitAttachments(text)
            return Message(role, split.text, imagePaths = split.media, files = split.files, attached = split.order)
        }

        private val MEDIA = setOf("jpg", "jpeg", "png", "heic", "webp", "gif", "mp4", "mov", "m4v")
        private val VIDEO = setOf("mp4", "mov", "m4v")

        fun isMedia(path: String): Boolean = extension(path) in MEDIA
        fun isVideo(path: String): Boolean = extension(path) in VIDEO
        private fun extension(path: String) = baseName(path).substringAfterLast('.', "").lowercase(Locale.ROOT)

        /** The last part of a path on the computer, which may be a Windows one. */
        fun baseName(path: String): String = path.substringAfterLast('/').substringAfterLast('\\')

        /** A file's own name: the computer saves it as "<date>-<time>-<hex>-<name>". */
        fun fileName(path: String): String {
            val name = baseName(path)
            val parts = name.split("-", limit = 4)
            return if (parts.size == 4) parts[3] else name
        }

        class Split(val text: String, val media: List<String>, val files: List<String>, val order: List<String>)

        private val NUDGES = setOf(
            "Look at the attached image(s).", "Watch the attached video(s) through their frames.", "Read the attached file(s).",
        )
        private val VIDEO_LINES = listOf("[Video length ", "[Frame ", "[Video audio, transcribed: ")

        /**
         * `vision serve` gives the brain "[Attached image: path]", "[Attached video: path]" and "[Attached file: path]"
         * lines (a video's followed by its frames and transcript, and a nudge when there was no text); history and the
         * running turn's text come back in that form.
         */
        fun splitAttachments(text: String): Split {
            val media = mutableListOf<String>()
            val files = mutableListOf<String>()
            val order = mutableListOf<String>()
            val kept = mutableListOf<String>()
            for (line in text.split("\n")) {
                val t = line.trim()
                fun path(kind: String): String? {
                    val lead = "[Attached $kind: "
                    return if (t.startsWith(lead) && t.endsWith("]")) t.substring(lead.length, t.length - 1) else null
                }
                val file = path("file")
                val shown = path("image") ?: path("video")
                when {
                    file != null -> { files += file; order += file }
                    shown != null -> { media += shown; order += shown }
                    media.isNotEmpty() && t.endsWith("]") && VIDEO_LINES.any(t::startsWith) -> Unit  // for the brain only
                    order.isNotEmpty() && t in NUDGES -> Unit
                    else -> kept += line
                }
            }
            if (order.isEmpty()) return Split(text, emptyList(), emptyList(), emptyList())
            return Split(kept.joinToString("\n").trim(), media, files, order)
        }
    }
}

/** How long a reply took, the way the terminal's footer says it: "12.3s". */
fun took(ms: Long): String = String.format(Locale.ROOT, "%.1fs", maxOf(0, ms) / 1000.0)

// The computer counts a reply's characters as Python does, by code point; a Kotlin string counts UTF-16 units, where
// an emoji is two. These go between the two.
fun String.codePointLength(): Int = codePointCount(0, length)
fun String.indexOfCodePoint(count: Int): Int = offsetByCodePoints(0, count.coerceIn(0, codePointLength()))
fun String.dropCodePoints(count: Int): String = substring(indexOfCodePoint(count))
fun String.takeCodePoints(count: Int): String = substring(0, indexOfCodePoint(count))

/** A question form as it was settled, pinned to how far the reply had got (`at`, in characters). */
data class AnsweredForm(val at: Int, val declined: Boolean, val rows: List<Row>) {
    /** `answer` is the options that were on offer when the form was declined. */
    data class Row(val question: String, val answer: String)

    companion object {
        /** From an `answered` frame: {questions: […], answers: {question: answer} or null}. */
        fun from(ev: JsonObject, at: Int): AnsweredForm? {
            val questions = ev.objects("questions")
            val answers = ev.obj("answers")
            val rows = if (answers.isNullOrEmpty()) {
                questions.map { q ->
                    Row(q.string("question").orEmpty(), q.objects("options").mapNotNull { it.string("label") }.joinToString(" / "))
                }
            } else {
                val order = questions.mapNotNull { it.string("question") }  // the form's order, not the answers'
                (order.filter { it in answers } + answers.keys.filter { it !in order }.sorted())
                    .map { Row(it, answers.string(it).orEmpty()) }
            }
            return if (rows.isEmpty()) null else AnsweredForm(at, answers.isNullOrEmpty(), rows)
        }
    }
}

/** One tool call of an agent's. */
data class AgentStep(val tool: String, val detail: String) {
    val line: String get() = listOf(tool, detail).filter(String::isNotEmpty).joinToString(" ")

    companion object {
        fun from(o: JsonObject) = AgentStep(o.string("tool").orEmpty(), o.string("detail").orEmpty())
    }
}

/** A subagent's row, rebuilt from the computer's `agent` frames. */
data class AgentRow(
    val id: String,
    val at: Int,               // how much of the reply had streamed when it started: where its block sits
    val kind: String = "agent",
    val label: String = "",
    val model: String = "", val effort: String = "",
    val tools: Int = 0, val tokens: Int = 0,
    val steps: List<AgentStep> = emptyList(),
    val prompt: String = "",   // what it was asked, whole
    val summary: String = "",
    val details: List<String> = emptyList(),  // …and what came of it beside the summary
    val done: Boolean = false,
    val failed: Boolean = false,
    val status: String = "",   // "3 tools · 17.3s" once done
    val canStop: Boolean = false,  // by itself, while the reply and the others go on
) {
    /** Its newest tool call, "Read vision/brain.py". */
    val step: String get() = steps.lastOrNull()?.line.orEmpty()

    /** "Opus 5.5 high · 12 tools · 84k tokens", as far as it is known. */
    val about: String
        get() = listOf(
            listOf(model, effort).filter(String::isNotEmpty).joinToString(" "),
            if (status.isNotEmpty()) status else if (tools > 0) count(tools, "tool") else "",
            if (tokens > 0) "${tokens(tokens)} tokens" else "",
        ).filter(String::isNotEmpty).joinToString(" · ")

    fun apply(ev: JsonObject): AgentRow {
        val finished = ev.bool("done") == true
        val newest = ev.obj("step")?.let(AgentStep::from)
        return copy(
            kind = ev.string("kind")?.ifEmpty { null } ?: kind,
            label = ev.string("label")?.ifEmpty { null } ?: label,
            model = ev.string("model")?.ifEmpty { null } ?: model,
            effort = ev.string("effort")?.ifEmpty { null } ?: effort,
            tools = maxOf(tools, ev.int("tools") ?: 0),
            tokens = maxOf(tokens, ev.int("tokens") ?: 0),
            // A row is sent whole on joining late; while it runs, a step at a time, the last one sometimes twice.
            steps = if (ev.array("steps") != null) ev.objects("steps").map(AgentStep::from) else if (newest == null || newest == steps.lastOrNull()) steps else steps + newest,
            prompt = ev.string("prompt") ?: prompt,
            summary = ev.string("summary") ?: summary,
            details = if (ev.array("details") != null) ev.strings("details") else details,
            canStop = ev.bool("can_stop") ?: canStop,
            done = done || finished,
            failed = if (finished) ev.bool("failed") == true || ev.bool("cut_off") == true else failed,
            status = if (finished) ev.string("status") ?: status else status,
        )
    }

    companion object {
        /** More agents than this are one row until it is opened. */
        const val FOLD = 3

        /** "5 agents · 2 running · 1 failed", "5 agents · all done". */
        fun summary(rows: List<AgentRow>): String {
            val running = rows.count { !it.done }
            val failed = rows.count(AgentRow::failed)
            return listOfNotNull(
                count(rows.size, "agent"), if (running > 0) "$running running" else if (failed == 0) "all done" else null, if (failed > 0) "$failed failed" else null,
            ).joinToString(" · ")
        }
    }
}

/** One field a tool was called with, as the computer sends it: ["command", "git status"]. */
data class ToolInput(val key: String, val value: String) {
    /** The key spelt for the page: `file_path` → `File path`. */
    val label: String
        get() = key.replace('_', ' ').replace(Regex("([a-z])([A-Z])"), "$1 $2").lowercase(Locale.ROOT).replaceFirstChar(Char::uppercase)
}

/** One hunk of an edit: where it starts in the old and new file (0 when unknown), its lines each led by " ", "-" or "+". */
data class DiffHunk(val old: Int, val new: Int, val lines: List<String>)

/** One tool call of the reply itself, rebuilt from the computer's `tool` frames. */
data class ToolRow(
    val id: String,
    val at: Int,               // how much of the reply had streamed when it started: where its block sits
    val name: String = "",
    val detail: String = "",
    val done: Boolean = false,
    val isError: Boolean = false,
    val output: String = "",
    val diff: List<DiffHunk> = emptyList(),
    val input: List<ToolInput> = emptyList(),
) {
    fun apply(ev: JsonObject): ToolRow = copy(
        name = ev.string("name")?.ifEmpty { null } ?: name,
        detail = ev.string("detail")?.ifEmpty { null } ?: detail,
        done = ev.bool("done") ?: done,
        isError = ev.bool("is_error") ?: isError,
        output = ev.string("output") ?: output,
        diff = ev.array("diff")?.filterIsInstance<JsonObject>()
            ?.map { DiffHunk(it.int("old") ?: 0, it.int("new") ?: 0, it.strings("lines")) } ?: diff,
        input = ev.array("input")?.filterIsInstance<JsonArray>()?.map { it.strings() }?.filter { it.size == 2 }
            ?.map { ToolInput(it[0], it[1]) } ?: input,
    )

    val isEdit: Boolean get() = name in EDITS

    /** What it is working on, short: a file's name rather than its path, a command's first line. */
    val subject: String
        get() = when (name) {
            in EDITS, "Read" -> Message.baseName(detail)
            "ToolSearch", "ExitPlanMode", "AskUserQuestion" -> ""
            else -> detail.lineSequence().firstOrNull().orEmpty()
        }

    /** `Reading ChatView.swift` while it runs, `Read ChatView.swift` after. */
    val line: String
        get() {
            val (doing, did) = VERBS[name] ?: (name.ifEmpty { "Working" } to name.ifEmpty { "Tool" })
            return listOf(if (done) did else doing, subject).filter(String::isNotEmpty).joinToString(" ")
        }

    /** The same without what it works on, for a line that gives that its own: `Running`, then `Ran`. */
    val verb: String
        get() = (VERBS[name]?.let { if (done) it.second else it.first } ?: name.ifEmpty { if (done) "Tool" else "Working" }).removeSuffix(":")

    /** Only waiting on the user (a plan to approve, a question): nothing is running. */
    val waitsOnUser: Boolean get() = !done && (name == "ExitPlanMode" || name == "AskUserQuestion")

    companion object {
        /** Every edit by itself, with the calls between edits together: how the reply draws them. */
        fun groups(rows: List<ToolRow>): List<List<ToolRow>> = buildList<MutableList<ToolRow>> {
            for (row in rows) if (row.isEdit || isEmpty() || last().last().isEdit) add(mutableListOf(row)) else last() += row
        }

        private val EDITS = setOf("Edit", "MultiEdit", "Write", "NotebookEdit")
        private val VERBS = mapOf(
            "Read" to ("Reading" to "Read"), "Edit" to ("Editing" to "Edited"), "MultiEdit" to ("Editing" to "Edited"),
            "Write" to ("Writing" to "Wrote"), "NotebookEdit" to ("Editing" to "Edited"), "Bash" to ("Running:" to "Ran:"),
            "Grep" to ("Searching for" to "Searched for"), "Glob" to ("Looking for" to "Looked for"),
            "WebSearch" to ("Searching the web for" to "Searched the web for"), "WebFetch" to ("Reading" to "Read"),
            "Agent" to ("Handing off" to "Handed off"), "Task" to ("Handing off" to "Handed off"),
            "ToolSearch" to ("Loading tools" to "Loaded tools"), "ExitPlanMode" to ("Waiting for your go-ahead" to "Proposed a plan"),
            "AskUserQuestion" to ("Waiting for your answer" to "Asked you"),
        )
        private val COUNTED = mapOf(
            "Read" to ("read" to "file"), "Edit" to ("edited" to "file"), "MultiEdit" to ("edited" to "file"),
            "Write" to ("edited" to "file"), "NotebookEdit" to ("edited" to "file"), "Bash" to ("ran" to "command"),
            "Grep" to ("searched" to "pattern"), "Glob" to ("searched" to "pattern"), "WebSearch" to ("searched the web" to "time"),
            "WebFetch" to ("fetched" to "page"), "Agent" to ("ran" to "agent"), "Task" to ("ran" to "agent"),
        )

        /** A finished run of calls in one line, as the terminal folds them: `Read 3 files, ran 2 commands`. */
        fun summary(rows: List<ToolRow>): String {
            val counts = rows.groupingBy { COUNTED[it.name] ?: ("called ${it.name}" to "time") }.eachCount()
            val parts = counts.map { (words, n) -> "${words.first} $n ${words.second}${if (n == 1) "" else "s"}" }.toMutableList()
            val failed = rows.count(ToolRow::isError)
            if (failed > 0) parts += "$failed failed"
            return parts.joinToString(", ").replaceFirstChar(Char::uppercase)
        }
    }
}

/** A piece of an assistant reply, in the order it is drawn. */
sealed interface ReplyPart {
    data class Prose(val text: String) : ReplyPart
    data class Picture(val path: String, val caption: String) : ReplyPart
    data class Answered(val form: AnsweredForm) : ReplyPart
    data class Agents(val rows: List<AgentRow>) : ReplyPart
    data class Tools(val rows: List<ToolRow>) : ReplyPart
    data class Plan(val text: String) : ReplyPart
}

/** `![caption](/abs/path.png)` (or `~/…`, `C:\…`, `file:///…`): a picture on the computer the reply wants shown. */
private val PICTURE = Regex(
    """!\[([^\]\n]*)\]\(\s*<?(?:file:///(?=[A-Za-z]:)|file://)?((?:/|~/|[A-Za-z]:[/\\])[^)>\n]+?\.(?:png|jpe?g|gif|webp|heic))>?\s*\)""",
    RegexOption.IGNORE_CASE,
)

/** The reply split into prose, pictures, settled forms, agents and tool calls, each where it happened. */
fun Message.replyParts(): List<ReplyPart> {
    var source = text
    if (streaming) {
        // A picture still being written is held back rather than shown as raw markdown.
        val open = source.lastIndexOf("![")
        if (open >= 0 && source.indexOf(')', open) < 0) source = source.substring(0, open)
    }
    // Calls (or agents) with no prose between them share a block.
    val inserts = answered.map { it.at to ReplyPart.Answered(it) } +
        agents.groupBy(AgentRow::at).map { (at, rows) -> at to ReplyPart.Agents(rows) } +
        tools.groupBy(ToolRow::at).map { (at, rows) -> at to ReplyPart.Tools(rows) }
    val parts = mutableListOf<ReplyPart>()
    var start = 0
    for ((at, part) in inserts.sortedBy { it.first }) {
        val end = source.indexOfCodePoint(at)
        if (end > start) parts += proseParts(source.substring(start, end))
        parts += part
        start = maxOf(start, end)
    }
    return liftPlans(parts + proseParts(source.substring(start)))
}

/**
 * A plan the reply proposed comes as prose straight after its call (ExitPlanMode): that prose is the plan's card, and the
 * call's own row goes, as the card says it. While it is still being written, what there is of it is the card.
 */
private fun liftPlans(parts: List<ReplyPart>): List<ReplyPart> {
    val out = mutableListOf<ReplyPart>()
    var at = 0
    while (at < parts.size) {
        val part = parts[at++]
        val call = (part as? ReplyPart.Tools)?.rows?.lastOrNull { it.name == "ExitPlanMode" }
        val plan = call?.input?.firstOrNull { it.key == "plan" }?.value?.trim().orEmpty()
        val text = (parts.getOrNull(at) as? ReplyPart.Prose)?.text?.trim().orEmpty()
        if (part !is ReplyPart.Tools || plan.isEmpty() || text.isEmpty() || !(text.startsWith(plan) || plan.startsWith(text))) {
            out += part
            continue
        }
        val others = part.rows.filter { it !== call }
        if (others.isNotEmpty()) out += ReplyPart.Tools(others)
        out += ReplyPart.Plan(text.take(plan.length))
        text.drop(plan.length).trim().let { if (it.isNotEmpty()) out += ReplyPart.Prose(it) }
        at++
    }
    return out
}

private fun proseParts(source: String): List<ReplyPart> {
    val parts = mutableListOf<ReplyPart>()
    fun prose(text: String) {
        val chunk = text.trim('\n')
        if (chunk.isNotBlank()) parts += ReplyPart.Prose(chunk)
    }
    var cursor = 0
    for (match in PICTURE.findAll(source)) {
        prose(source.substring(cursor, match.range.first))
        parts += ReplyPart.Picture(match.groupValues[2], match.groupValues[1].trim())
        cursor = match.range.last + 1
    }
    prose(source.substring(cursor))
    return parts
}
