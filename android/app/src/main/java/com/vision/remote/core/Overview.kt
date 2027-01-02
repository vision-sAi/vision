package com.vision.remote.core

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

// What needs you, what is at work and what is done, over every paired computer: the Vision and Next up widgets, and the
// notifications. The iPhone's is GlanceBoard in Shared/Glance.swift.

/** A button that carries something out on the computer: a POST to `path` with `body`, as the computer wrote it. */
data class Press(val label: String, val path: String, val body: JsonObject = JsonObject(emptyMap())) {
    companion object {
        fun from(o: JsonObject): Press? = o.string("path")?.ifEmpty { null }?.let { Press(o.string("label").orEmpty(), it, o.obj("body") ?: JsonObject(emptyMap())) }
    }
}

/** One thing going on: a chat, or a job of Conductor's (vision/liveactivity.py widget_rows). */
data class GoingOn(
    val id: String, val title: String,
    val place: String,  // the project it is in, "" when it is in none
    val state: String,  // "waiting_on_you", "ready_for_review", "failed", "working" or "done"
    val text: String, val chat: String, val since: Double, val at: Double,
    val machine: String? = null,  // the computer its chat is on, when that isn't the one that said so
    val run: Boolean = false,  // `text` is a command it wants to run
    val buttons: List<Press> = emptyList(),
) {
    val name: String get() = place.ifEmpty { title }
    val full: String get() = if (place.isEmpty() || place == title) title else "$place: $title"
    val command: String? get() = if (run) text.removePrefix("Run ") else null
    val says: String
        get() = when (state) {
            "ready_for_review" -> "To review"
            "failed" -> "Stopped"
            "working" -> "Working"
            "done" -> "Done"
            else -> "Needs you"
        }

    /** An ordinary chat's last reply, rather than a job that is over. */
    val isReply: Boolean get() = id.startsWith("chat:")

    companion object {
        fun from(o: JsonObject): GoingOn? = o.string("id")?.let { id ->
            GoingOn(
                id, o.string("title").orEmpty(), o.string("place").orEmpty(), o.string("state").orEmpty(), o.string("text").orEmpty(), o.string("chat").orEmpty(),
                o.double("since") ?: 0.0, o.double("at") ?: 0.0, o.string("machine")?.ifEmpty { null }, o.bool("run") ?: false, o.objects("buttons").mapNotNull(Press::from),
            )
        }
    }
}

/** What one computer lists; the counts are of everything, the lists of the first few. */
data class Going(val needs: List<GoingOn>, val working: List<GoingOn>, val done: List<GoingOn>, val needsCount: Int, val workingCount: Int) {
    companion object {
        fun from(o: JsonObject): Going {
            fun rows(key: String) = o.objects(key).mapNotNull(GoingOn::from)
            return Going(rows("needs"), rows("working"), rows("done"), o.int("needs_count") ?: 0, o.int("working_count") ?: 0)
        }
    }
}

/** What a widget says instead of its numbers, or why they are old. */
enum class Problem(val text: String) {
    NotPaired("Open Vision and pair it with your computer."),
    Outdated("Update Vision on your computer: run vision upgrade."),
    Offline("Can't reach your computer."),
}

/** One paired computer (`id`: its pairing's) and its answer to GET /widgets: the last one it gave, when `problem` says it gave none now. */
data class Seen(val id: String, val name: String, val data: WidgetData?, val problem: Problem?)

/** All of them together, the one in use first. */
class Overview(machines: List<Seen>) {
    /** One of the lists' rows, and the pairing that said so, which its buttons ask. */
    data class Row(val item: GoingOn, val by: String) {
        /** Where a tap on it goes. */
        val to: Destination get() = if (item.chat.isEmpty()) Destination.Chats else Destination.Chat(item.chat, item.machine ?: by)
    }

    /** `movable`: that computer takes "done" and "later", which an older Vision doesn't. */
    data class Coming(val next: WidgetData.Next, val by: String, val movable: Boolean) {
        val done get() = Press("Done", "scheduled/${next.id}/done")
        val later get() = Press("+1 hour", "scheduled/${next.id}/later", JsonObject(mapOf("minutes" to JsonPrimitive("60"))))
    }

    // Another computer that can't be reached is left out: what it last said isn't how things stand.
    private val heard = machines.filterIndexed { i, m -> i == 0 || m.problem == null }.mapNotNull { m -> m.data?.let { m.id to it } }

    /** Nothing to show but this. */
    val problem: Problem? = when {
        machines.isEmpty() -> Problem.NotPaired
        heard.isEmpty() -> machines.first().problem ?: Problem.Offline
        heard.none { it.second.going != null } -> Problem.Outdated
        else -> null
    }

    /** When this was said, if the computer in use couldn't be asked now. */
    val asOf: Double? = machines.firstOrNull()?.takeIf { it.problem != null }?.data?.at

    /** Every computer has just answered, so what isn't here is over. */
    val complete: Boolean = machines.all { it.problem == null }

    // Computers that share a Conductor each tell of the same jobs.
    private fun rows(list: (Going) -> List<GoingOn>) = heard.flatMap { (id, data) -> data.going?.let(list).orEmpty().map { Row(it, id) } }.distinctBy { it.item.id }

    val needs: List<Row> = rows(Going::needs).sortedBy { it.item.at }
    val working: List<Row> = rows(Going::working).sortedBy { it.item.since }
    val done: List<Row> = rows(Going::done).sortedByDescending { it.item.at }
    val needsCount: Int = maxOf(needs.size, heard.maxOfOrNull { it.second.going?.needsCount ?: 0 } ?: 0)
    val workingCount: Int = maxOf(working.size, heard.maxOfOrNull { it.second.going?.workingCount ?: 0 } ?: 0)
    val coming: List<Coming> = heard.flatMap { (id, data) -> data.upcoming.map { Coming(it, id, data.going != null && it.id.isNotEmpty()) } }.sortedBy { it.next.at }

    /** Without the rows whose button was just pressed: the computer is being told. */
    fun without(pressed: Set<String>): Overview = if (pressed.isEmpty()) this else Overview(this, pressed)

    private constructor(from: Overview, pressed: Set<String>) : this(from.all.map { m ->
        val data = m.data ?: return@map m
        fun left(rows: List<GoingOn>) = rows.filter { it.id !in pressed }
        val going = data.going?.let { g -> g.copy(needs = left(g.needs), needsCount = g.needsCount - (g.needs.size - left(g.needs).size)) }
        m.copy(data = data.copy(going = going, upcoming = data.upcoming.filter { it.id !in pressed }))
    })

    private val all = machines
}

/** What the phone may be told of while the app is shut. */
enum class Telling(val label: String, val about: String, val usually: Boolean = true) {
    Needs("Needs you", "Questions, commands to allow, work to review. Answer from the notification."),
    Reminders("Reminders", "On time, even with the computer asleep"),
    Done("Finished work", "A job of Conductor's is over"),
    Replies("Replies", "Any chat's reply is in, on any computer", usually = false),
}

/** Something to tell. `key` is this asking or this reply; `of` is what it is about, whose older notice it takes the place of. */
data class Notice(val key: String, val of: String, val kind: Telling, val title: String, val text: String, val row: Overview.Row) {
    companion object {
        /** Everything that would be told if it were new. */
        fun all(now: Overview): List<Notice> = now.needs.map { row ->
            val item = row.item
            // Its own question or the next one: the chat and the time it started are the same for both.
            val asking = item.buttons.firstNotNullOfOrNull { it.body.string("asked") } ?: item.at.toLong().toString()
            val title = when {
                item.run -> "${item.name} asks to run"
                item.state == "ready_for_review" -> "${item.full} is ready to review"
                item.state == "failed" -> "${item.full} stopped"
                else -> "${item.name} has a question"
            }
            Notice("${item.id} $asking ${item.text.hashCode()}", item.id, Telling.Needs, title, item.command ?: item.text, row)
        } + now.done.map { row ->
            val item = row.item
            Notice("${item.id} done ${item.at.toLong()}", item.id, if (item.isReply) Telling.Replies else Telling.Done, item.full.ifEmpty { "Vision" }, item.text, row)
        }

        /** …the ones not `told` of before, oldest first. With nothing to go by (null: the first look), none is. */
        fun fresh(now: Overview, told: Set<String>?): List<Notice> = if (told == null) emptyList() else all(now).filter { it.key !in told }.sortedBy { it.row.item.at }

        /** What to remember as told. While some computer can't be reached, its part of `told` must outlast that. */
        fun remember(now: Overview, told: Set<String>?): Set<String> {
            val here = all(now).map(Notice::key)
            return if (now.complete || told == null) here.toSet() else (here + told).distinct().take(200).toSet()
        }
    }
}
