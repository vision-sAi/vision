package com.vision.remote.cards

import android.annotation.SuppressLint
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.edit
import com.vision.remote.core.Destination
import com.vision.remote.core.ThreadSummary
import com.vision.remote.ui.Icons
import com.vision.remote.widget.Refresh

/**
 * The projects' threads while any is working or waiting on you. The computer tells the open app of every change; with
 * the app shut the card asks along with the widgets, so it can be a quarter of an hour behind, and its time says since when.
 */
object ThreadsCard {
    private const val ID = 2
    private const val LINGER = 15 * 60_000L  // "All done" stays this long
    private const val SWIPED = "swiped"
    private const val SHOWN = "shown"

    private fun prefs(context: Context) = context.getSharedPreferences("cards", Context.MODE_PRIVATE)

    /** It is up, and still worth asking about. */
    fun follows(context: Context) = prefs(context).getBoolean(SHOWN, false) &&
        context.getSystemService(NotificationManager::class.java).activeNotifications.any { it.id == ID }

    /** What the widgets heard, for a card that is already up: only the open app puts one up. */
    fun follow(context: Context, threads: ThreadSummary) {
        if (follows(context)) show(context, threads)
    }

    /** Null: there is no computer to show them of, or it has none. */
    @SuppressLint("MissingPermission")  // mayShow asks
    fun show(context: Context, threads: ThreadSummary?) {
        val prefs = prefs(context)
        val cards = NotificationManagerCompat.from(context)
        if (threads?.active != true) {
            val wasUp = follows(context)
            prefs.edit { clear() }
            if (threads == null) cards.cancel(ID)
            else if (wasUp) cards.notify(ID, draw(context, threads).setTimeoutAfter(LINGER).setAutoCancel(true).build())
            return
        }
        if (!mayShow(context) || prefs.getBoolean(SWIPED, false)) return
        val swipe = PendingIntent.getBroadcast(context, 0, Intent(context, Swiped::class.java), PendingIntent.FLAG_IMMUTABLE)
        val fresh = !follows(context)
        cards.notify(ID, draw(context, threads).setDeleteIntent(swipe).build())
        prefs.edit { putBoolean(SHOWN, true) }
        if (fresh) Refresh.start(context, now = false)
    }

    private fun draw(context: Context, threads: ThreadSummary): NotificationCompat.Builder {
        val lines = NotificationCompat.InboxStyle()
        val rows = threads.rows.map { "${it.says}: ${it.title}" }
        rows.forEach(lines::addLine)
        return card(context, Kind.Threads, Icons.Sparkles, Destination.Projects)
            .setContentTitle(threads.headline).setContentText(rows.firstOrNull()).setStyle(lines)
            .setCategory(NotificationCompat.CATEGORY_PROGRESS).setWhen(System.currentTimeMillis()).setShowWhen(true)
    }

    /** Swiped away, it stays away until everything running now is done. */
    class Swiped : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) = prefs(context).edit { putBoolean(SWIPED, true) }
    }
}
