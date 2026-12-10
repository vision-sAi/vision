package com.vision.remote.phone

import android.Manifest
import android.annotation.SuppressLint
import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.content.pm.PackageManager
import android.location.Geocoder
import android.location.Location
import android.location.LocationManager
import android.os.CancellationSignal
import android.provider.CalendarContract.Calendars
import android.provider.CalendarContract.Events
import android.provider.CalendarContract.Instances
import android.provider.CalendarContract.Reminders
import androidx.core.content.ContextCompat
import androidx.core.location.LocationManagerCompat
import com.vision.remote.core.PhoneTime
import java.io.IOException
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.util.Locale
import kotlin.coroutines.resume
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/** Permissions asked for in the middle of a reply: the screen shows the phone's question, and the reply waits for the answer. */
class Asking(private val context: Context) {
    class Ask(val permissions: List<String>) {
        val answer = CompletableDeferred<Unit>()
        var asked = false
    }

    val wanted = MutableStateFlow<Ask?>(null)

    private fun has(permission: String) = ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED

    suspend fun allowed(vararg permissions: String): Boolean {
        val missing = permissions.filterNot(::has)
        if (missing.isEmpty()) return true
        val ask = Ask(missing)
        wanted.value = ask
        // With the app behind another there is nobody to ask.
        withTimeoutOrNull(60_000) { ask.answer.await() }
        wanted.compareAndSet(ask, null)
        return permissions.all(::has)
    }
}

/** The user's calendar, and where the phone is. An [IOException] says why not. */
class Life(private val context: Context, private val asking: Asking) {
    private val zone get() = ZoneId.systemDefault()

    private suspend fun calendar() {
        if (!asking.allowed(Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR)) {
            throw IOException("Vision can't use the calendar. Allow it in the phone's settings.")
        }
    }

    /** The calendar to add to, and its name: the account's main one where there is one. */
    private fun ownCalendar(): Pair<Long, String> {
        val columns = arrayOf(Calendars._ID, Calendars.CALENDAR_DISPLAY_NAME, Calendars.IS_PRIMARY)
        return context.contentResolver.query(
            Calendars.CONTENT_URI, columns, "${Calendars.CALENDAR_ACCESS_LEVEL} >= ${Calendars.CAL_ACCESS_CONTRIBUTOR} AND ${Calendars.VISIBLE} = 1", null,
            "${Calendars.IS_PRIMARY} DESC, ${Calendars._ID}",
        )?.use { if (it.moveToFirst()) it.getLong(0) to it.getString(1).orEmpty() else null } ?: throw IOException("There is no calendar on this phone to add it to.")
    }

    private fun add(title: String, at: PhoneTime.Moment, minutes: Int, alert: Boolean): String {
        val (calendar, name) = ownCalendar()
        val values = ContentValues().apply {
            put(Events.CALENDAR_ID, calendar)
            put(Events.TITLE, title)
            // A whole day is kept as midnight to midnight in UTC, wherever the phone is.
            put(Events.EVENT_TIMEZONE, if (at.time == null) "UTC" else zone.id)
            put(Events.ALL_DAY, if (at.time == null) 1 else 0)
            val start = at.start.atZone(if (at.time == null) ZoneOffset.UTC else zone)
            put(Events.DTSTART, start.toInstant().toEpochMilli())
            put(Events.DTEND, (if (at.time == null) start.plusDays(1) else start.plusMinutes(minutes.toLong())).toInstant().toEpochMilli())
            if (alert) put(Events.HAS_ALARM, 1)
        }
        val event = context.contentResolver.insert(Events.CONTENT_URI, values) ?: throw IOException("The calendar didn't take it.")
        if (alert) context.contentResolver.insert(
            Reminders.CONTENT_URI,
            ContentValues().apply {
                put(Reminders.EVENT_ID, ContentUris.parseId(event))
                put(Reminders.MINUTES, 0)
                put(Reminders.METHOD, Reminders.METHOD_ALERT)
            },
        )
        return name
    }

    suspend fun addEvent(title: String, start: String, minutes: Int): String {
        if (title.isEmpty()) throw IOException("An event needs a name.")
        val at = PhoneTime.parse(start) ?: throw IOException("Couldn't read the start \"$start\": write it as 2026-12-10 15:00.")
        calendar()
        val long = if (minutes > 0) minutes else 60
        val name = withContext(Dispatchers.IO) { add(title, at, long, alert = false) }
        return "Added \"$title\" to $name: $at${if (at.time == null) ", all day" else " for $long minutes"}."
    }

    suspend fun remind(title: String, due: String): String {
        if (title.isEmpty()) throw IOException("A reminder needs something to remind you of.")
        val at = PhoneTime.parse(due)?.takeIf { it.time != null } ?: throw IOException("A reminder needs a date and a time, written 2026-12-10 15:00.")
        if (at.start < LocalDateTime.now()) throw IOException("$at is already past.")
        calendar()
        val name = withContext(Dispatchers.IO) { add(title, at, 15, alert = true) }
        return "Added \"$title\" to $name, with an alert at $at."
    }

    suspend fun events(first: LocalDate, days: Int): String {
        calendar()
        val from = first.atStartOfDay(zone).toInstant().toEpochMilli()
        val to = first.plusDays(days.toLong()).atStartOfDay(zone).toInstant().toEpochMilli()
        val uri = Instances.CONTENT_URI.buildUpon().also { ContentUris.appendId(it, from) }.also { ContentUris.appendId(it, to - 1) }.build()
        val lines = withContext(Dispatchers.IO) {
            context.contentResolver.query(
                uri, arrayOf(Instances.TITLE, Instances.BEGIN, Instances.END, Instances.ALL_DAY, Instances.EVENT_LOCATION), "${Instances.VISIBLE} = 1", null, Instances.BEGIN,
            )?.use { row ->
                buildList {
                    while (row.moveToNext()) {
                        val whole = row.getInt(3) == 1
                        fun time(column: Int) = LocalDateTime.ofInstant(Instant.ofEpochMilli(row.getLong(column)), if (whole) ZoneOffset.UTC else zone)
                        if (whole && time(2).toLocalDate() <= first) continue  // yesterday's, seen from west of Greenwich
                        val start = time(1)
                        val where = row.getString(4).orEmpty()
                        add("- ${PhoneTime.show(start, !whole)}${if (whole) ", all day" else "–${PhoneTime.show(time(2)).takeLast(5)}"}: ${row.getString(0) ?: "Untitled"}${if (where.isEmpty()) "" else " at $where"}")
                    }
                }
            }.orEmpty()
        }
        fun day(at: LocalDate) = PhoneTime.show(at.atStartOfDay(), timed = false)
        val span = "on ${day(first)}" + if (days == 1) "" else " to ${day(first.plusDays(days - 1L))}"
        if (lines.isEmpty()) return "There is nothing $span."
        return "${lines.size} events $span:\n${lines.take(20).joinToString("\n")}${if (lines.size > 20) "\n…and more." else ""}"
    }

    /** Where the phone is, near enough for the weather. */
    @SuppressLint("MissingPermission")
    suspend fun here(): Location {
        if (!asking.allowed(Manifest.permission.ACCESS_COARSE_LOCATION)) throw IOException("Location is off for Vision. Name a place instead.")
        val manager = context.getSystemService(LocationManager::class.java)
        val unknown = IOException("Couldn't find where the phone is. Name a place instead.")
        if (!LocationManagerCompat.isLocationEnabled(manager)) throw IOException("Location is switched off on the phone. Name a place instead.")
        val source = listOf("fused", LocationManager.NETWORK_PROVIDER, LocationManager.GPS_PROVIDER).firstOrNull { it in manager.allProviders && manager.isProviderEnabled(it) } ?: throw unknown
        val now = withTimeoutOrNull(15_000) {
            suspendCancellableCoroutine { waiting ->
                val signal = CancellationSignal()
                waiting.invokeOnCancellation { signal.cancel() }
                try {
                    LocationManagerCompat.getCurrentLocation(manager, source, signal, ContextCompat.getMainExecutor(context)) { if (waiting.isActive) waiting.resume(it) }
                } catch (_: SecurityException) {  // that one wants the exact place
                    waiting.resume(null)
                }
            }
        }
        return now ?: manager.allProviders.mapNotNull { runCatching { manager.getLastKnownLocation(it) }.getOrNull() }.maxByOrNull(Location::getTime) ?: throw unknown
    }

    /** "Austin, Texas, United States", where the phone can look that up. */
    @Suppress("DEPRECATION")  // its successor needs Android 13
    suspend fun town(at: Location): String? = withContext(Dispatchers.IO) {
        if (!Geocoder.isPresent()) return@withContext null
        val found = try { Geocoder(context, Locale.ENGLISH).getFromLocation(at.latitude, at.longitude, 1)?.firstOrNull() } catch (_: IOException) { null }
        found?.let { listOfNotNull(it.locality ?: it.subAdminArea, it.adminArea, it.countryName).joinToString(", ") }?.ifEmpty { null }
    }

    suspend fun whereabouts(): String {
        val at = here()
        val place = town(at) ?: "%.2f, %.2f (the phone can't say which town that is)".format(Locale.ROOT, at.latitude, at.longitude)
        return "$place. It's ${PhoneTime.now(LocalDateTime.now())}."
    }
}
