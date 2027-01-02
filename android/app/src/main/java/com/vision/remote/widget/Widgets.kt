package com.vision.remote.widget

import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import androidx.core.net.toUri
import androidx.glance.GlanceId
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetManager
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.SizeMode
import androidx.glance.appwidget.provideContent
import com.vision.remote.MainActivity
import com.vision.remote.core.Destination
import com.vision.remote.ui.Icons

// Each widget is a class of its own, since that is how Android tells them apart. What they show is in Faces.kt.

val SMALL = DpSize(110.dp, 110.dp)
val WIDE = DpSize(250.dp, 110.dp)

/** Two rows are this tall on many phones, where the same few lines would leave half of it empty. */
val TALL = DpSize(110.dp, 185.dp)
private val SIZES = setOf(SMALL, WIDE, TALL, DpSize(WIDE.width, TALL.height))

/** From here on a list fits beneath what needs you. */
val LARGE = DpSize(WIDE.width, 300.dp)
private val LARGER = listOf(300, 340, 380, 440).map { DpSize(WIDE.width, it.dp) }

sealed class VisionWidget(sizes: Set<DpSize> = SIZES, private val face: @Composable (Glimpse) -> Unit) : GlanceAppWidget() {
    override val sizeMode = SizeMode.Responsive(sizes)
    override val previewSizeMode = SizeMode.Responsive(SIZES)

    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val glimpse = WidgetStore.glimpse(context)
        provideContent {
            val now by glimpse.collectAsState()
            face(now)
        }
    }

    /** In the phone's list of widgets: made-up numbers, so it looks like something. */
    override suspend fun providePreview(context: Context, widgetCategory: Int) = provideContent { face(sample()) }
}

class GoingOnWidget : VisionWidget(SIZES + LARGER, { VisionFace(it) })
class UsageWidget : VisionWidget(face = { UsageFace(it) })
class NextUpWidget : VisionWidget(face = { NextUpFace(it) })
class ComputerWidget : VisionWidget(face = { ComputerFace(it) })
class MessageWidget : VisionWidget(face = { ButtonFace(Icons.Compose, "Message Vision", Destination.Compose) })
class TalkWidget : VisionWidget(face = { ButtonFace(Icons.Waveform, "Talk to Vision", Destination.Talk) })

/** The ones with something to keep up to date. */
val WIDGETS = listOf(GoingOnWidget(), UsageWidget(), NextUpWidget(), ComputerWidget())

sealed class VisionReceiver(override val glanceAppWidget: GlanceAppWidget) : GlanceAppWidgetReceiver() {
    override fun onEnabled(context: Context) {
        super.onEnabled(context)
        Refresh.start(context)
    }
}

/** (Named for what it showed once, so one already on a Home Screen becomes this.) */
class ScoutsReceiver : VisionReceiver(GoingOnWidget())
class UsageReceiver : VisionReceiver(UsageWidget())
class NextUpReceiver : VisionReceiver(NextUpWidget())
class ComputerReceiver : VisionReceiver(ComputerWidget())
class MessageReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget = MessageWidget()
}
class TalkReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget = TalkWidget()
}

val RECEIVERS = listOf(ScoutsReceiver::class.java, UsageReceiver::class.java, NextUpReceiver::class.java, ComputerReceiver::class.java)

/** Opens the app there. Named outright rather than by its link alone, which any app could answer. */
fun opening(context: Context, to: Destination): Intent =
    Intent(Intent.ACTION_VIEW, to.link.toUri(), context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

/** Gives the phone the pictures for its list of widgets, once for each version of the app. Before Android 15 it shows the app's icon. */
suspend fun offerPreviews(context: Context, version: Int) {
    if (Build.VERSION.SDK_INT < 35) return
    val prefs = context.getSharedPreferences("previews", Context.MODE_PRIVATE)
    if (prefs.getInt("version", 0) == version) return
    val manager = GlanceAppWidgetManager(context)
    val all = listOf(ScoutsReceiver::class, UsageReceiver::class, NextUpReceiver::class, ComputerReceiver::class, MessageReceiver::class, TalkReceiver::class)
    // It takes only so many an hour: turned down, they are offered again the next time the app opens.
    if (all.all { manager.setWidgetPreviews(it) == GlanceAppWidgetManager.SET_WIDGET_PREVIEWS_RESULT_SUCCESS }) prefs.edit { putInt("version", version) }
}
