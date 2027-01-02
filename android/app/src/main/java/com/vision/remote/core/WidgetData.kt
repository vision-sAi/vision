package com.vision.remote.core

import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.format.TextStyle
import java.util.Locale

// What shows outside the app: the Home Screen widgets and the card that follows a project's threads.

/** Where the chats at work stand (or, from an older Vision, the projects' threads): the counts, and the first few by name. */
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
    val computer: Computer?, val going: Going?,  // null from a Vision older than those widgets
    val card: ThreadSummary? = null,  // the chats at work, for ThreadsCard; null while there are none, and from an older Vision
) {
    data class Usage(val label: String, val windows: List<UsageCard.Window>)
    data class Next(val id: String, val title: String, val reminder: Boolean, val at: Double)
    data class Computer(val name: String, val cpu: Int?, val memory: Int?, val disk: Int?, val uptime: Double?, val update: Boolean, val working: Int = 0) {
        val status: String get() = if (working > 0) "$working working" else if (update) "Update available" else uptime?.let { "Up ${upFor(it)}" } ?: "Ready"
    }

    companion object {
        fun from(o: JsonObject) = WidgetData(
            o.double("at") ?: 0.0, ThreadSummary.from(o.obj("threads") ?: JsonObject(emptyMap())),
            o.objects("usage").map { u ->
                Usage(u.string("label").orEmpty(), u.objects("windows").map { UsageCard.Window(it.string("label").orEmpty(), it.double("used_percent"), it.double("resets_at"), "") })
            },
            o.objects("upcoming").ifEmpty { listOfNotNull(o.obj("next")) }.mapNotNull { n ->
                n.double("at")?.let { Next(n.string("id").orEmpty(), n.string("title").orEmpty(), n.string("kind") !in listOf("task", "checkin"), it) }
            },
            o.obj("computer")?.let { c ->
                Computer(c.string("name").orEmpty(), c.int("cpu"), c.int("memory"), c.int("disk"), c.double("uptime"), !c.string("update").isNullOrEmpty(), c.int("working") ?: 0)
            },
            o.obj("board")?.let(Going::from),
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

/** When a limit is free again: "resets in 3h 12m", and by its day from a day away: "resets Thu". */
fun resetsIn(seconds: Double, now: ZonedDateTime, locale: Locale = Locale.getDefault()): String {
    val left = seconds - now.toEpochSecond()
    if (left <= 0) return "resets now"
    if (left >= 86_400) return "resets ${moment(seconds, now).weekday(locale)}"
    val minutes = maxOf(1, kotlin.math.ceil(left / 60).toInt())
    return "resets in " + if (minutes >= 60) "${minutes / 60}h ${minutes % 60}m" else "${minutes}m"
}

/** How long the computer has been up: "3 d", "5 h", "12 min". */
fun upFor(seconds: Double): String = when {
    seconds >= 86_400 -> "${(seconds / 86_400).toInt()} d"
    seconds >= 3600 -> "${(seconds / 3600).toInt()} h"
    else -> "${maxOf(1, (seconds / 60).toInt())} min"
}
