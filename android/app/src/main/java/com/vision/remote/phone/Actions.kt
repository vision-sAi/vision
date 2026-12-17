package com.vision.remote.phone

import android.app.SearchManager
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.provider.AlarmClock
import android.provider.MediaStore
import android.view.KeyEvent
import androidx.core.net.toUri
import com.vision.remote.core.PhoneTime
import java.io.IOException
import java.time.LocalDateTime
import kotlin.math.roundToInt
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

/** What the phone can be asked to do: play music, count down, wake you, open something. An [IOException] says why it didn't. */
class Actions(private val context: Context, private val musicApp: () -> String?) {
    private fun start(intent: Intent, otherwise: String) = try {
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (e: ActivityNotFoundException) {
        throw IOException(otherwise, e)
    } catch (e: SecurityException) {
        throw IOException(otherwise, e)
    }

    /** The music app plays the best match itself, or shows what it found. `app`: one asked for by name ("spotify"), else the usual one. */
    fun play(query: String, app: String = ""): String {
        val named = NAMED[app]
        val there = players(context).map { it.first }
        if (named != null && named.first !in there) throw IOException("${named.second} isn't on this phone, or can't be asked to play something.")
        val intent = Intent(MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH).putExtra(SearchManager.QUERY, query)
            .putExtra(MediaStore.EXTRA_MEDIA_FOCUS, "vnd.android.cursor.item/*")
        start(intent.setPackage(named?.first ?: musicApp()?.takeIf { it in there }), "There is no music app on this phone that can be asked to play something.")
        return "Asked ${named?.second ?: "the music app"} to play $query."
    }

    fun music(action: String): String {
        val (key, done) = when (action) {
            "pause" -> KeyEvent.KEYCODE_MEDIA_PAUSE to "Paused."
            "resume", "play" -> KeyEvent.KEYCODE_MEDIA_PLAY to "Playing again."
            "next" -> KeyEvent.KEYCODE_MEDIA_NEXT to "Skipped to the next one."
            "previous" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS to "Back to the one before."
            else -> throw IOException("Can't do \"$action\" to the music.")
        }
        val audio = context.getSystemService(AudioManager::class.java)
        if (action == "pause" && !audio.isMusicActive) return "Nothing is playing."
        audio.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, key))
        audio.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, key))
        return done
    }

    fun timer(minutes: Double, label: String): String {
        val seconds = (minutes * 60).roundToInt()
        if (seconds !in 1..86_400) throw IOException("A timer can be a day long at most.")
        start(Intent(AlarmClock.ACTION_SET_TIMER).putExtra(AlarmClock.EXTRA_LENGTH, seconds).named(label), NO_CLOCK)
        return "Timer set for ${PhoneTime.length(seconds.toLong())}; it goes off at ${PhoneTime.show(LocalDateTime.now().plusSeconds(seconds.toLong())).takeLast(5)}."
    }

    fun alarm(time: String, label: String): String {
        val now = LocalDateTime.now()
        val at = PhoneTime.alarm(time, now) ?: throw IOException("No alarm was set: \"$time\" isn't a time to come, as hours and minutes.")
        // The clock app knows hours and minutes, not dates.
        if (at >= now.plusDays(1)) throw IOException("No alarm was set: it can be a day ahead at most. Offer a reminder instead.")
        start(Intent(AlarmClock.ACTION_SET_ALARM).putExtra(AlarmClock.EXTRA_HOUR, at.hour).putExtra(AlarmClock.EXTRA_MINUTES, at.minute).named(label), NO_CLOCK)
        return "Alarm set for ${PhoneTime.show(at)}."
    }

    private fun Intent.named(label: String): Intent {
        if (label.isNotEmpty()) putExtra(AlarmClock.EXTRA_MESSAGE, label)
        return putExtra(AlarmClock.EXTRA_SKIP_UI, true)
    }

    fun open(what: String): String {
        val name = what.removeSuffix(" app").trim()
        if (name.isEmpty()) throw IOException("Say what to open.")
        val packages = context.packageManager
        val apps = packages.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0).map { it.loadLabel(packages).toString() to it.activityInfo.packageName }
        // "Maps" is Google Maps only when nothing is called just that.
        val app = apps.firstOrNull { it.first.equals(name, true) } ?: apps.filter { it.first.contains(name, true) }.minByOrNull { it.first.length }
        if (app != null) {
            start(packages.getLaunchIntentForPackage(app.second) ?: throw IOException("${app.first} can't be opened."), "${app.first} can't be opened.")
            return "Opened ${app.first}."
        }
        val address = (if ("://" in name) name else "https://$name").toHttpUrlOrNull()?.takeIf { '.' in it.host } ?: throw IOException("There is no app called $name on this phone.")
        start(Intent(Intent.ACTION_VIEW, address.toString().toUri()), "There is no browser on this phone.")
        return "Opened ${address.host}."
    }

    companion object {
        /** The music apps the computer knows by name. */
        private val NAMED = mapOf(
            "spotify" to ("com.spotify.music" to "Spotify"), "youtube" to ("com.google.android.apps.youtube.music" to "YouTube Music"),
            "apple" to ("com.apple.android.music" to "Apple Music"),
        )
        private const val NO_CLOCK = "This phone's clock app can't be asked to do that."

        /** The apps that can be asked to play something: package and name. */
        fun players(context: Context): List<Pair<String, String>> = context.packageManager
            .queryIntentActivities(Intent(MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH), 0)
            .map { it.activityInfo.packageName to it.activityInfo.applicationInfo.loadLabel(context.packageManager).toString() }.distinct()
    }
}
