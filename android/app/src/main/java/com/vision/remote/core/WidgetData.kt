package com.vision.remote.core

import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.format.TextStyle
import java.util.Locale

// What shows outside the app: the Home Screen widgets and the card that follows a project's threads.

/** Where the chats at work stand (or, for the Projects widget, the projects' threads): the counts, and the first few by name. */
data class ThreadSummary(val rows: List<Row>, val working: Int, val needsYou: Int, val ready: Int, val projects: Int = 0) {
    data class Row(val title: String, val state: String, val project: String = "", val projectTitle: String = "") {
        val says: String
            get() = when (state) {
                "waiting_on_you" -> "Needs you"
                "ready_for_review" -> "To review"
                "landing" -> "Landing"
                "done" -> "Done"
                "failed" -> "Stopped"
                else -> "Working"
            }
    }

    /** Something is working or waiting on you. */
    val active: Boolean get() = working > 0 || needsYou > 0

    /** "2 working · 1 needs you", "All done · 1 to review". */
    val headline: String
        get() = listOfNotNull(
            if (working > 0) "$working working" else null,
            if (needsYou > 0) needYou(needsYou) else null,
            if (active) null else "All done",
            if (ready > 0) toReview(ready) else null,
        ).joinToString(" · ")

    companion object {
        fun from(o: JsonObject) = ThreadSummary(
            o.objects("rows").mapNotNull { r ->
                r.string("title")?.let { Row(it, r.string("state").orEmpty(), r.string("project").orEmpty(), r.string("project_title").orEmpty()) }
            },
            o.int("working") ?: 0, o.int("needsYou") ?: 0, o.int("ready") ?: 0, o.int("projects") ?: 0,
        )
    }
}

/** The computer's answer to GET /widgets. */
data class WidgetData(
    val at: Double, val threads: ThreadSummary, val usage: List<Usage>, val upcoming: List<Next>,
    val chats: List<Chat>?, val computer: Computer?,  // null from a Vision older than those widgets
    val scouts: List<Scout>,
    val card: ThreadSummary? = null,  // the chats at work, for ThreadsCard; null while there are none, and from an older Vision
) {
    data class Usage(val label: String, val windows: List<UsageCard.Window>)
    data class Next(val title: String, val reminder: Boolean, val at: Double)
    data class Chat(val id: String, val title: String, val busy: Boolean, val last: String)
    data class Computer(val name: String, val cpu: Int?, val memory: Int?, val disk: Int?, val uptime: Double?, val voiceOn: Boolean, val update: Boolean)
    data class Scout(
        val id: String, val task: String,  // its name, from a Vision that doesn't say the task
        val look: Look, val mood: String, val needs: Int, val line: String,
    )

    companion object {
        fun from(o: JsonObject) = WidgetData(
            o.double("at") ?: 0.0, ThreadSummary.from(o.obj("threads") ?: JsonObject(emptyMap())),
            o.objects("usage").map { u ->
                Usage(u.string("label").orEmpty(), u.objects("windows").map { UsageCard.Window(it.string("label").orEmpty(), it.double("used_percent"), it.double("resets_at"), "") })
            },
            o.objects("upcoming").ifEmpty { listOfNotNull(o.obj("next")) }.mapNotNull { n ->
                n.double("at")?.let { Next(n.string("title").orEmpty(), n.string("kind") == "remind", it) }
            },
            if (o.array("chats") == null) null else o.objects("chats").mapNotNull { c ->
                c.string("chat")?.let { Chat(it, c.string("title").orEmpty(), c.bool("busy") ?: false, c.string("last").orEmpty()) }
            },
            o.obj("computer")?.let { c ->
                Computer(c.string("name").orEmpty(), c.int("cpu"), c.int("memory"), c.int("disk"), c.double("uptime"), c.bool("voice_on") ?: false, !c.string("update").isNullOrEmpty())
            },
            o.objects("scouts").mapNotNull { s ->
                s.string("id")?.let { Scout(it, s.string("title")?.ifEmpty { null } ?: s.string("name").orEmpty(), Look.from(s), s.string("mood").orEmpty(), s.int("needs") ?: 0, s.string("line").orEmpty()) }
            },
            o.obj("card")?.let(ThreadSummary::from),
        )
    }
}

private fun moment(seconds: Double, now: ZonedDateTime) = Instant.ofEpochSecond(seconds.toLong()).atZone(now.zone)
private fun ZonedDateTime.clock(locale: Locale) = format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(locale))
private fun ZonedDateTime.weekday(locale: Locale) = dayOfWeek.getDisplayName(TextStyle.SHORT, locale)

/** "5:19 PM" today, "Mon 5:19 PM" on another day. */
fun shortTime(seconds: Double, now: ZonedDateTime, locale: Locale = Locale.getDefault()): String = moment(seconds, now).let {
    if (it.toLocalDate() == now.toLocalDate()) it.clock(locale) else "${it.weekday(locale)} ${it.clock(locale)}"
}

/** "Today 6:00 PM", "Tomorrow 9:00 AM", "Mon 9:00 AM". */
fun dayAndTime(seconds: Double, now: ZonedDateTime, locale: Locale = Locale.getDefault()): String = moment(seconds, now).let {
    val day = when (it.toLocalDate()) {
        now.toLocalDate() -> "Today"
        now.toLocalDate().plusDays(1) -> "Tomorrow"
        else -> it.weekday(locale)
    }
    "$day ${it.clock(locale)}"
}

/** How long the computer has been up: "3 d", "5 h", "12 min". */
fun upFor(seconds: Double): String = when {
    seconds >= 86_400 -> "${(seconds / 86_400).toInt()} d"
    seconds >= 3600 -> "${(seconds / 3600).toInt()} h"
    else -> "${maxOf(1, (seconds / 60).toInt())} min"
}
