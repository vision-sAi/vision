package com.vision.remote.core

import java.time.DateTimeException
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * Times to and from a model on the phone, as the clock on the wall says them: "2026-12-10 15:00", or a date alone for a
 * whole day. A small model writes that reliably, and works it out from the time it is told.
 */
object PhoneTime {
    data class Moment(val date: LocalDate, val time: LocalTime?) {
        val start: LocalDateTime get() = date.atTime(time ?: LocalTime.MIDNIGHT)
        override fun toString() = show(start, time != null)
    }

    private fun words(pattern: String) = DateTimeFormatter.ofPattern(pattern, Locale.ENGLISH)

    /** "Thursday 10 December 2026, 14:32": what the model is told it is now. */
    fun now(at: LocalDateTime): String = at.format(words("EEEE d MMMM yyyy, HH:mm"))
    /** "Friday 2026-12-11, then Saturday 2026-12-12…", from tomorrow: a small model can't count to Saturday. */
    fun week(today: LocalDate): String = (1L..7).joinToString(", then ") { today.plusDays(it).format(words("EEEE yyyy-MM-dd")) }
    fun show(at: LocalDateTime, timed: Boolean = true): String = at.format(words(if (timed) "EEE d MMM yyyy HH:mm" else "EEE d MMM yyyy"))

    fun parse(text: String): Moment? = try {
        Regex("""(\d{4}-\d\d-\d\d)(?:[T ](\d\d:\d\d))?.*""").matchEntire(text.trim())?.destructured?.let { (date, time) ->
            Moment(LocalDate.parse(date), if (time.isEmpty()) null else LocalTime.parse(time))
        }
    } catch (_: DateTimeException) {
        null
    }

    /** When an alarm is for: "07:30" is the next one to come, with today's date on it as well. Null for a day gone by, or no time at all. */
    fun alarm(text: String, now: LocalDateTime): LocalDateTime? {
        parse(text)?.let { m ->
            val at = m.time?.let(m.date::atTime)?.takeIf { m.date >= now.toLocalDate() } ?: return null
            return if (at > now) at else at.plusDays(1)
        }
        val time = try {
            Regex("""(\d{1,2}):(\d\d)""").matchEntire(text.trim())?.destructured?.let { (h, m) -> LocalTime.of(h.toInt(), m.toInt()) }
        } catch (_: DateTimeException) {
            null
        } ?: return null
        val today = now.toLocalDate().atTime(time)
        return if (today > now) today else today.plusDays(1)
    }

    /** "1 hour 20 minutes". */
    fun length(seconds: Long): String {
        fun part(n: Long, unit: String) = if (n == 0L) null else "$n $unit${if (n == 1L) "" else "s"}"
        return listOfNotNull(part(seconds / 3600, "hour"), part(seconds % 3600 / 60, "minute"), part(seconds % 60, "second")).joinToString(" ")
    }
}
