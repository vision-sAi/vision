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
import com.vision.remote.widget.iconPicture
import com.vision.remote.widget.opening

// The status cards: what the iPhone app shows as Live Activities. They sit silently among the notifications while
// something is going on, and are no messages: nothing here makes a sound or lights the screen.

/** The kinds of card, which the phone's settings list by name. */
enum class Kind(val label: String) { Voice("Calls and reading aloud"), Threads("Project threads") }

/** Android 13 and up asks before an app may show any. Without it a call still carries on, only without its card. */
fun mayShow(context: Context) = Build.VERSION.SDK_INT < 33 ||
    ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

/** A silent card of a kind; a tap opens the app, at `to` if given. */
internal fun card(context: Context, kind: Kind, icon: ImageVector, to: Destination? = null): NotificationCompat.Builder {
    context.getSystemService(NotificationManager::class.java)
        .createNotificationChannel(NotificationChannel(kind.name, kind.label, NotificationManager.IMPORTANCE_LOW).apply { setShowBadge(false) })
    val open = if (to == null) Intent(context, MainActivity::class.java).setAction(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER) else opening(context, to)
    return NotificationCompat.Builder(context, kind.name)
        .setSmallIcon(glyph(context, icon)).setColor(0xFF7C5CFF.toInt()).setSilent(true).setOnlyAlertOnce(true)
        .setContentIntent(PendingIntent.getActivity(context, kind.ordinal, open, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE))
}

internal fun glyph(context: Context, icon: ImageVector): IconCompat = IconCompat.createWithBitmap(iconPicture(context, icon, 24))
