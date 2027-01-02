package com.vision.remote.cards

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.core.graphics.drawable.IconCompat
import androidx.compose.ui.graphics.vector.ImageVector
import com.vision.remote.MainActivity
import com.vision.remote.core.Destination
import com.vision.remote.ui.Icons
import com.vision.remote.widget.iconPicture
import com.vision.remote.widget.opening

// The status cards: what the iPhone app shows as Live Activities. They sit silently among the notifications while
// something is going on. What does make a sound, as it is meant to reach you, is a notice (Notices.kt).

/** The kinds of card and of notice, which the phone's settings list by name; how loud each is, is set there. */
enum class Kind(val label: String, val importance: Int = NotificationManager.IMPORTANCE_LOW) {
    Voice("Calls and reading aloud"), Threads("Chats at work"),
    Needs("Needs you", NotificationManager.IMPORTANCE_HIGH), Reminders("Reminders", NotificationManager.IMPORTANCE_HIGH),
    Done("Finished work", NotificationManager.IMPORTANCE_DEFAULT), Replies("Replies", NotificationManager.IMPORTANCE_DEFAULT);

    internal fun channel(context: Context) = context.getSystemService(NotificationManager::class.java)
        .createNotificationChannel(NotificationChannel(name, label, importance).apply { setShowBadge(importance > NotificationManager.IMPORTANCE_LOW) })
}

/** Android 13 and up asks before an app may show any. Without it a call still carries on, only without its card. */
fun mayShow(context: Context) = Build.VERSION.SDK_INT < 33 ||
    ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

/** A silent card of a kind; a tap opens the app, at `to` if given. */
internal fun card(context: Context, kind: Kind, icon: ImageVector, to: Destination? = null): NotificationCompat.Builder {
    kind.channel(context)
    val open = if (to == null) Intent(context, MainActivity::class.java).setAction(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER) else opening(context, to)
    return NotificationCompat.Builder(context, kind.name)
        .setSmallIcon(glyph(context, icon)).setColor(0xFF7C5CFF.toInt()).setSilent(true).setOnlyAlertOnce(true)
        .setContentIntent(PendingIntent.getActivity(context, kind.ordinal, open, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
}

/** Something to be told, which a tap opens and takes away. `of`: what it is about. On a locked phone it shows its words only if you let it. */
internal fun notice(context: Context, kind: Kind, to: Destination, title: String, text: String, of: String): NotificationCompat.Builder {
    kind.channel(context)
    val bare = NotificationCompat.Builder(context, kind.name).setSmallIcon(glyph(context, Icons.Sparkles)).setColor(0xFF7C5CFF.toInt()).setContentTitle("Vision").setContentText(kind.label).build()
    return NotificationCompat.Builder(context, kind.name)
        .setSmallIcon(glyph(context, Icons.Sparkles)).setColor(0xFF7C5CFF.toInt()).setContentTitle(title).setContentText(text)
        .setStyle(NotificationCompat.BigTextStyle().bigText(text)).setVisibility(NotificationCompat.VISIBILITY_PRIVATE).setPublicVersion(bare)
        .setPriority(if (kind.importance == NotificationManager.IMPORTANCE_HIGH) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
        .setAutoCancel(true)
        .setContentIntent(PendingIntent.getActivity(context, of.hashCode(), opening(context, to), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
}

internal fun glyph(context: Context, icon: ImageVector): IconCompat = IconCompat.createWithBitmap(iconPicture(context, icon, 24))
