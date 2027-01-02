package com.vision.remote.ui

import android.Manifest
import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.core.app.NotificationManagerCompat
import androidx.lifecycle.compose.LifecycleResumeEffect
import com.vision.remote.cards.Notices
import com.vision.remote.core.Telling
import com.vision.remote.widget.Refresh

private fun allowed(context: Context) = NotificationManagerCompat.from(context).areNotificationsEnabled()

/** Whether the phone is told of anything, for the row that leads here. */
@Composable
fun noticesState(): String {
    val context = LocalContext.current
    var on by remember { mutableStateOf(allowed(context)) }
    LifecycleResumeEffect(Unit) {
        on = allowed(context)
        onPauseOrDispose {}
    }
    return if (on && Telling.entries.any { Notices.wants(context, it) }) "On" else "Off"
}

/** What you are told while the app is shut. How loud each is, and what a locked phone shows of it, are the phone's own settings. */
@Composable
fun NoticesPage() = PageBody {
    val context = LocalContext.current
    var allowed by remember { mutableStateOf(allowed(context)) }
    var changes by remember { mutableIntStateOf(0) }
    LifecycleResumeEffect(Unit) {  // back from the phone's settings
        allowed = allowed(context)
        onPauseOrDispose {}
    }
    fun settings() = context.startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName))
    val ask = rememberLauncherForActivityResult(RequestPermission()) {
        allowed = allowed(context)
        if (it) Refresh.start(context, quiet = true) else settings()  // turned down before, the phone doesn't ask again
    }
    if (!allowed) {
        Group { ActionRow("Turn on notifications", Icons.Bell) { if (Build.VERSION.SDK_INT >= 33) ask.launch(Manifest.permission.POST_NOTIFICATIONS) else settings() } }
        Note("Vision may not notify you yet.")
    }
    Group {
        for (kind in Telling.entries) {
            if (kind.ordinal > 0) Between(inset = false)
            val on = remember(changes) { Notices.wants(context, kind) }
            SwitchRow(kind.label, kind.about, on, allowed) {
                Notices.want(context, kind, it)
                changes++
                Refresh.start(context, quiet = true)
            }
        }
    }
    Note("The phone asks your computers how things stand: every couple of minutes while something is at work, about every 15 otherwise, and less often in battery saving. So these can come a little late. Reminders come on time.")
    Group { PageRow(Icons.Settings, Tint.Gray.colour, "Sounds and lock screen", way = Icons.Right) { settings() } }
}
