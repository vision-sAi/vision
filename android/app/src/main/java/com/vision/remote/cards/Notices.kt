package com.vision.remote.cards

import android.Manifest
import android.annotation.SuppressLint
import android.app.AlarmManager
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.AlarmManagerCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.edit
import androidx.core.net.toUri
import com.vision.remote.core.Destination
import com.vision.remote.core.Notice
import com.vision.remote.core.Overview
import com.vision.remote.core.Telling
import com.vision.remote.net.Pairings
import com.vision.remote.ui.Icons
import com.vision.remote.widget.opening
import com.vision.remote.widget.pressing

/**
 * What the phone tells you while the app is shut. The iPhone is sent these by Apple; here nothing can reach a phone whose
 * app is shut, so they come of the widgets' asking (Refresh), up to a quarter of an hour behind. Only a reminder is on time.
 */
object Notices {
    private const val ID = 3  // told apart by tag: what each is about
    private const val TOLD = "told"
    private const val TROUBLE = "trouble"

    /** Set while the app is on screen, which shows all of this itself. */
    var inFront = false

    private fun prefs(context: Context) = context.getSharedPreferences("notices", Context.MODE_PRIVATE)
    fun wants(context: Context, kind: Telling) = prefs(context).getBoolean(kind.name, kind.usually)
    fun want(context: Context, kind: Telling, on: Boolean) = prefs(context).edit { putBoolean(kind.name, on) }

    /** There is something to tell of, and the phone lets it be told. */
    fun on(context: Context) = mayShow(context) && Telling.entries.any { wants(context, it) } && Pairings(context).current != null

    /** Show what is new, and take away what has been seen to. `quiet`: it is known already. */
    fun tell(context: Context, now: Overview, quiet: Boolean) {
        if (now.problem != null) return
        val prefs = prefs(context)
        val told = prefs.getStringSet(TOLD, null)
        for (notice in Notice.fresh(now, told)) if (!quiet && !inFront && wants(context, notice.kind)) show(context, notice)
        prefs.edit { putStringSet(TOLD, Notice.remember(now, told)) }
        if (!now.complete) return
        val open = now.needs.mapTo(HashSet()) { it.item.id }
        for (up in up(context)) if (up.notification.channelId == Kind.Needs.name && up.tag != TROUBLE && up.tag !in open) drop(context, up.tag)
    }

    @SuppressLint("MissingPermission")  // mayShow asks
    private fun show(context: Context, notice: Notice) {
        if (!mayShow(context)) return
        val kind = when (notice.kind) { Telling.Needs -> Kind.Needs; Telling.Replies -> Kind.Replies; else -> Kind.Done }
        val built = notice(context, kind, notice.row.to, notice.title, notice.text, notice.of)
            .setCategory(if (kind == Kind.Needs) NotificationCompat.CATEGORY_MESSAGE else NotificationCompat.CATEGORY_STATUS)
        if (notice.row.item.at > 0) built.setWhen((notice.row.item.at * 1000).toLong()).setShowWhen(true)
        if (kind == Kind.Needs) for (press in notice.row.item.buttons.take(3)) {
            val intent = PendingIntent.getBroadcast(context, 0, pressing(context, press, notice.row.by, notice.of), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            built.addAction(NotificationCompat.Action.Builder(null, press.label, intent).setAuthenticationRequired(true).build())
        }
        NotificationManagerCompat.from(context).notify(notice.of, ID, built.build())
    }

    /** What is up among the notifications that this put there. */
    private fun up(context: Context) = context.getSystemService(NotificationManager::class.java).activeNotifications.filter { it.id == ID && it.tag != null }
    fun drop(context: Context, of: String) = NotificationManagerCompat.from(context).cancel(of, ID)

    /** The app has come to the front, where it all shows. A reminder stays until it is swiped away. */
    fun seen(context: Context) { for (one in up(context)) if (one.notification.channelId != Kind.Reminders.name) drop(context, one.tag) }

    @SuppressLint("MissingPermission")  // mayShow asks
    internal fun remind(context: Context, id: String, title: String) {
        if (!mayShow(context) || !wants(context, Telling.Reminders)) return
        NotificationManagerCompat.from(context).notify(id, ID, notice(context, Kind.Reminders, Destination.Scheduled, "Reminder", title, id).setCategory(NotificationCompat.CATEGORY_REMINDER).build())
    }

    /** A button that couldn't be carried out. */
    @SuppressLint("MissingPermission")  // mayShow asks
    fun complain(context: Context, problem: String) {
        if (mayShow(context)) NotificationManagerCompat.from(context).notify(TROUBLE, ID, notice(context, Kind.Needs, Destination.Chats, "Couldn't pass that on", problem, TROUBLE).build())
    }
}

/** The reminders coming up, each an alarm of the phone's own: on time with no computer to be reached. */
object Reminders {
    private const val SET = "set"
    internal const val TITLE = "title"

    private fun prefs(context: Context) = context.getSharedPreferences("reminders", Context.MODE_PRIVATE)

    private fun alarm(context: Context, id: String, title: String) = PendingIntent.getBroadcast(
        context, 0, Intent(context, Due::class.java).setData("vision-reminder:$id".toUri()).putExtra(TITLE, title), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    /** As the computers have them now. One of a computer that can't be reached stays as it was last heard. */
    fun set(context: Context, now: Overview) {
        val prefs = prefs(context)
        val alarms = context.getSystemService(AlarmManager::class.java)
        val moment = System.currentTimeMillis()
        val coming = if (!Notices.wants(context, Telling.Reminders)) emptyMap() else
            now.coming.filter { it.next.reminder && it.next.id.isNotEmpty() && it.next.at * 1000 > moment }.associateBy { "${it.by}/${it.next.id}" }
        val before = prefs.all.mapValues { it.value as? Long ?: 0L }
        // One that is just due goes off by itself, though the computer has already passed on to the next.
        val gone = before.filter { (id, at) -> id !in coming && at > moment && (now.complete || !Notices.wants(context, Telling.Reminders)) }.keys
        for (id in gone) alarms.cancel(alarm(context, id, ""))
        for ((id, one) in coming) {
            val at = (one.next.at * 1000).toLong()
            val ring = alarm(context, id, one.next.title)
            if (AlarmManagerCompat.canScheduleExactAlarms(alarms)) AlarmManagerCompat.setExactAndAllowWhileIdle(alarms, AlarmManager.RTC_WAKEUP, at, ring)
            else AlarmManagerCompat.setAndAllowWhileIdle(alarms, AlarmManager.RTC_WAKEUP, at, ring)
        }
        prefs.edit {
            for ((id, at) in before) if (id in gone || at <= moment) remove(id)
            for ((id, one) in coming) putLong(id, (one.next.at * 1000).toLong())
        }
    }

    class Due : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            Notices.remind(context, intent.data?.schemeSpecificPart ?: return, intent.getStringExtra(TITLE).orEmpty())
        }
    }
}
