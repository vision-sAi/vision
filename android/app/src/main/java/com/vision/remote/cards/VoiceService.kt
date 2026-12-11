package com.vision.remote.cards

import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.Person
import androidx.core.app.ServiceCompat
import androidx.core.graphics.drawable.IconCompat
import com.vision.remote.ui.Icons
import com.vision.remote.ui.Mood
import com.vision.remote.ui.VISION
import com.vision.remote.widget.buddyPicture

/** What the voice is doing: a call, or (`since` null) a reply being read aloud. */
data class VoiceCard(val says: String, val muted: Boolean = false, val since: Long? = null)

/**
 * Keeps the app running behind others while a call or a reading goes on, which Android allows only with a card that says
 * so. The call itself lives in voice/Call.kt; this only shows it and passes on the card's buttons.
 */
class VoiceService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val button = intent?.action?.let { name -> Button.entries.firstOrNull { it.name == name } }
        if (button != null) onButton(button)
        val card = showing
        if (card == null) stopSelf()
        else if (button == null) try {
            val type = if (card.since != null) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK
            // Android 9 and 10 know no microphone type, and need none.
            ServiceCompat.startForeground(this, ID, draw(card), if (card.since != null && Build.VERSION.SDK_INT < 30) 0 else type)
            holding = true
        } catch (_: RuntimeException) {
            // The app had already gone behind another, or lost the microphone's permission: the call ends with the app then.
            stopSelf()
        }
        return START_NOT_STICKY  // a call doesn't outlive its process
    }

    override fun onDestroy() {
        holding = false
    }

    private fun press(button: Button) = PendingIntent.getService(
        this, button.ordinal, Intent(this, VoiceService::class.java).setAction(button.name), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    private fun draw(card: VoiceCard) = card(this, Kind.Voice, Icons.Waveform).run {
        setOngoing(true).setVisibility(NotificationCompat.VISIBILITY_PUBLIC)  // it tells nothing of what is said
        if (card.since == null) {
            setContentTitle(card.says).setCategory(NotificationCompat.CATEGORY_TRANSPORT).setShowWhen(false)
            addAction(NotificationCompat.Action.Builder(glyph(this@VoiceService, Icons.Stop), "Stop", press(Button.Stop)).build())
        } else {
            val face = IconCompat.createWithBitmap(buddyPicture(this@VoiceService, VISION, Mood.Curious, 48))
            setStyle(NotificationCompat.CallStyle.forOngoingCall(Person.Builder().setName("Vision").setIcon(face).build(), press(Button.HangUp)))
            setContentText(card.says).setCategory(NotificationCompat.CATEGORY_CALL).setWhen(card.since).setUsesChronometer(true)
            val icon = glyph(this@VoiceService, if (card.muted) Icons.MicOff else Icons.Mic)
            addAction(NotificationCompat.Action.Builder(icon, if (card.muted) "Unmute" else "Mute", press(Button.Mute)).build())
            setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
        }
        build()
    }

    enum class Button { Mute, HangUp, Stop }

    companion object {
        private const val ID = 1
        private var showing: VoiceCard? = null

        /** The phone has agreed to keep the app going. */
        var holding = false
            private set
        var onButton: (Button) -> Unit = {}

        /** Called with the app in front, or while it is already held; null takes the card away. */
        fun show(context: Context, card: VoiceCard?) {
            showing = card
            val service = Intent(context, VoiceService::class.java)
            if (card == null) {
                holding = false
                context.stopService(service)
            } else try {
                context.startService(service)
            } catch (_: IllegalStateException) {
                // Behind another app and not held: nothing to keep going.
            }
        }
    }
}
