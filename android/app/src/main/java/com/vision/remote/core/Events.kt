package com.vision.remote.core

import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.format.TextStyle
import java.time.temporal.ChronoUnit
import java.util.Locale

// What wakes a scout besides its schedule (vision/events.py): its triggers, and the cards they bring to its chat.
// Every string in here may have been written by a stranger (an issue, a web page, whoever calls a webhook). It is only
// ever drawn as it is, in a plain Text: no markdown, no links, no pictures.

/** Something that woke a scout, as its chat shows it: the `event` of a note. */
data class ScoutEvent(
    val id: String, val trigger: String, val title: String, val at: Double, val count: Int,
    val quiet: Boolean,        // nothing to act on: one line of the chat, the note's own words
    val state: String,         // looking | needs | working | dismissed | back | done
    val headline: String, val found: List<String>, val needsUser: String, val suggest: String,
    val alarm: Boolean,        // something broke, whatever the look made of it
    val why: String,           // why nothing looked into it
    val back: Double, val again: Double,  // when it was over by itself, and when it came back after that
    val test: Boolean,
) {
    val waits: Boolean get() = state == "needs"

    /** Under its title: "Test · 14:02 · 3 events". */
    fun about(now: ZonedDateTime, locale: Locale = Locale.getDefault()): String = listOf(
        if (test) "Test" else "", if (at > 0) moment(at, now, locale) else "", if (count > 1) count(count, "event") else "",
    ).filter(String::isNotEmpty).joinToString(" · ")

    /** Where it stands, once there is more to say than the card does; `scout` is who works on it. */
    fun standing(scout: String, now: ZonedDateTime, locale: Locale = Locale.getDefault()): String = when (state) {
        "looking" -> "Looking into it"
        "working" -> "$scout is on it"
        "dismissed" -> "Dismissed"
        "back" -> if (back > 0) "Back to normal at ${moment(back, now, locale)}" else "Back to normal"
        else -> if (again > 0) "It happened again at ${moment(again, now, locale)}" else ""
    }

    companion object {
        fun from(o: JsonObject?): ScoutEvent? = o?.string("id")?.ifEmpty { null }?.let { id ->
            ScoutEvent(
                id, o.string("trigger").orEmpty(), o.string("title").orEmpty(), o.double("at") ?: 0.0, o.int("count") ?: 1,
                o.string("kind") == "line", o.string("state").orEmpty(), o.string("headline").orEmpty(), o.strings("found"),
                o.string("needs_user").orEmpty(), o.string("suggest").orEmpty(), o.bool("alarm") ?: false, o.string("why").orEmpty(),
                o.double("back") ?: 0.0, o.double("again") ?: 0.0, o.bool("test") ?: false,
            )
        }
    }
}

/** One raw event behind a card: what Vision says of it, and what came from outside. */
data class EventDetail(val at: Double, val text: String, val times: Int, val data: String) {
    /** "14:02 · 3 times" */
    fun about(now: ZonedDateTime, locale: Locale = Locale.getDefault()): String =
        listOf(if (at > 0) moment(at, now, locale) else "", if (times > 1) "$times times" else "").filter(String::isNotEmpty).joinToString(" · ")

    companion object {
        /** Those of GET …/events/{id}. */
        fun list(o: JsonObject): List<EventDetail> = o.objects("details").map {
            EventDetail(it.double("at") ?: 0.0, it.string("text").orEmpty(), it.int("times") ?: 1, it.string("data") ?: it["data"]?.toString().orEmpty())
        }
    }
}

/** One thing that wakes a scout. Added and edited on the computer; here it is seen and paused. */
data class Trigger(val id: String, val title: String, val enabled: Boolean, val state: String, val line: String, val lastCheck: Double) {
    /** It is down, red or can't be checked. */
    val bad: Boolean get() = state == "down" || state == "error"

    /** "Up · checked 2 min ago" */
    fun about(now: ZonedDateTime, locale: Locale = Locale.getDefault()): String = listOf(
        line.ifEmpty { state }.replaceFirstChar(Char::uppercase), if (lastCheck > 0 && (bad || state == "up")) "checked ${relative(lastCheck, now, locale)}" else "",
    ).filter(String::isNotEmpty).joinToString(" · ")

    companion object {
        fun from(o: JsonObject): Trigger? = o.string("id")?.ifEmpty { null }?.let { id ->
            Trigger(
                id, o.string("title")?.ifEmpty { null } ?: "Trigger", o.bool("enabled") ?: true, o.string("state").orEmpty(), o.string("line").orEmpty(),
                o.double("last_check") ?: 0.0,
            )
        }
    }
}

/** "14:32", with the day before it when that isn't today: "Tue 14:32", "Oct 31 14:32". */
private fun moment(seconds: Double, now: ZonedDateTime, locale: Locale): String {
    val at = Instant.ofEpochSecond(seconds.toLong()).atZone(now.zone)
    val time = at.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(locale))
    val days = ChronoUnit.DAYS.between(at.toLocalDate(), now.toLocalDate())
    return if (days == 0L) time else if (days in 1..6) "${at.dayOfWeek.getDisplayName(TextStyle.SHORT, locale)} $time" else "${shortDay(at.toLocalDate(), locale)} $time"
}
