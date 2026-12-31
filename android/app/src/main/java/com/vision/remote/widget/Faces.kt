package com.vision.remote.widget

import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.ColorFilter
import androidx.glance.GlanceModifier
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.LocalContext
import androidx.glance.LocalSize
import androidx.glance.action.clickable
import androidx.glance.appwidget.LinearProgressIndicator
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.appWidgetBackground
import androidx.glance.background
import androidx.glance.color.ColorProvider
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.ColumnScope
import androidx.glance.layout.Row
import androidx.glance.layout.RowScope
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.size
import androidx.glance.layout.width
import androidx.glance.semantics.contentDescription
import androidx.glance.semantics.semantics
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextAlign
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import com.vision.remote.R
import com.vision.remote.core.Destination
import com.vision.remote.core.Look
import com.vision.remote.core.ThreadSummary
import com.vision.remote.core.UsageCard
import com.vision.remote.core.WidgetData
import com.vision.remote.core.dayAndTime
import com.vision.remote.core.needYou
import com.vision.remote.core.shortTime
import com.vision.remote.core.toReview
import com.vision.remote.core.upFor
import com.vision.remote.ui.Icons
import com.vision.remote.ui.Mood
import com.vision.remote.ui.Panes
import com.vision.remote.ui.darkPanes
import com.vision.remote.ui.lightPanes
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlin.math.roundToInt

// What the widgets show; the iPhone's are in Shared/Glance.swift. Glance draws these on the Home Screen with the system's
// own views, so there is no Inter, no gradient and nothing that moves.

private fun both(colour: (Panes) -> Color) = ColorProvider(day = colour(lightPanes), night = colour(darkPanes))

private val ink = ColorProvider(day = Color.Black, night = Color.White)
private val quiet = ColorProvider(day = Color(0xFF6C6C72), night = Color(0xFF98979F))
private val track = ColorProvider(day = Color(0x1F787880), night = Color(0x52787880))
private val accent = ColorProvider(day = Color(0xFF7C5CFF), night = Color(0xFF8B6CFF))
private val orange = both { it.working }
private val green = both { it.green }
private val red = both { it.red }
private val blue = ColorProvider(day = Color(0xFF0088FF), night = Color(0xFF0091FF))
private val yellow = ColorProvider(day = Color(0xFFE5B000), night = Color(0xFFFFD600))

@Composable
private fun wide() = LocalSize.current.width >= WIDE.width

@Composable
private fun tall() = LocalSize.current.height >= TALL.height

private fun Glimpse.now(): ZonedDateTime = Instant.ofEpochMilli(asked).atZone(ZoneId.systemDefault())

@Composable
private fun GlanceModifier.opens(to: Destination) = clickable(actionStartActivity(opening(LocalContext.current, to)))

/** The widget's own card, with its name on top. A tap that no row takes goes `to`. */
@Composable
private fun Card(to: Destination, content: @Composable ColumnScope.() -> Unit) = Column(
    GlanceModifier.fillMaxSize().appWidgetBackground().background(ImageProvider(R.drawable.widget_background)).opens(to).padding(14.dp), content = content,
)

@Composable
private fun Words(text: String, size: TextUnit, colour: ColorProvider = ink, modifier: GlanceModifier = GlanceModifier, bold: Boolean = false, lines: Int = 1, align: TextAlign = TextAlign.Start) =
    Text(text, modifier, TextStyle(color = colour, fontSize = size, fontWeight = if (bold) FontWeight.Bold else FontWeight.Normal, textAlign = align), maxLines = lines)

@Composable
private fun Glyph(icon: ImageVector, colour: ColorProvider = quiet, size: Dp = 14.dp) {
    val context = LocalContext.current
    Image(ImageProvider(remember(icon) { iconPicture(context, icon, size.value.toInt()) }), null, GlanceModifier.size(size), colorFilter = ColorFilter.tint(colour))
}

@Composable
private fun Dot(colour: ColorProvider) = Glyph(Icons.Dot, colour, 8.dp)

@Composable
private fun ColumnScope.Gap() = Spacer(GlanceModifier.defaultWeight())

@Composable
private fun Head(title: String, icon: ImageVector, glimpse: Glimpse, extra: @Composable RowScope.() -> Unit = {}) =
    Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Glyph(icon)
        Spacer(GlanceModifier.width(5.dp))
        Words(title, 12.sp, quiet, GlanceModifier.defaultWeight(), bold = true)
        extra()
        AsOf(glimpse)
    }

/** "as of 2:40 PM", with numbers that couldn't be asked for again. */
@Composable
private fun AsOf(glimpse: Glimpse) {
    val data = glimpse.data
    if (data != null && glimpse.problem != null) Words("as of ${shortTime(data.at, glimpse.now())}", 11.sp, quiet, GlanceModifier.padding(start = 6.dp))
}

/** Nothing to show, and what to do about it. */
@Composable
private fun ColumnScope.Trouble(title: String, icon: ImageVector, glimpse: Glimpse, problem: Problem = glimpse.problem ?: Problem.Offline) {
    Head(title, icon, glimpse.copy(data = null))
    Gap()
    Words(problem.text, 13.sp, quiet, lines = 4)
}

@Composable
private fun ColumnScope.Nothing(title: String, more: String) {
    Gap()
    Words(title, 15.sp, bold = true, lines = 2)
    if (more.isNotEmpty()) Words(more, 12.sp, quiet, lines = 2)
}

// -- scouts

@Composable
fun ScoutsFace(glimpse: Glimpse) {
    val data = glimpse.data
    val first = data?.scouts?.firstOrNull()?.id ?: data?.threads?.rows?.firstOrNull()?.project?.ifEmpty { null }
    Card(if (wide() || first == null) Destination.Projects else Destination.Project(first)) {
        if (data == null) return@Card Trouble("Scouts", Icons.Sparkles, glimpse)
        if (data.scouts.isEmpty()) return@Card Threads(data.threads, glimpse)
        val needs = data.scouts.sumOf { it.needs }
        Head("Scouts", Icons.Sparkles, glimpse) { if (needs > 0 && glimpse.problem == null) Words(if (data.scouts.any { it.line == "needs a look" }) needYou(needs) else toReview(needs), 11.sp, green, bold = true) }
        Gap()
        if (wide()) Row(GlanceModifier.fillMaxWidth()) {
            for (scout in data.scouts.take(4)) Column(GlanceModifier.defaultWeight().opens(Destination.Project(scout.id)), horizontalAlignment = Alignment.CenterHorizontally) {
                Buddy(scout, if (tall()) 66 else 50)
                Words(scout.task, 12.sp, bold = true, align = TextAlign.Center)
                Words(scout.line, 11.sp, if (scout.needs > 0) green else quiet, align = TextAlign.Center)
            }
        } else data.scouts.first().let { scout ->
            Buddy(scout, if (tall()) 84 else 56)
            Words(scout.task, 15.sp, bold = true)
            Words(scout.line, 12.sp, if (scout.needs > 0) green else quiet, lines = if (tall()) 2 else 1)
        }
        Gap()
    }
}

@Composable
private fun Buddy(scout: WidgetData.Scout, dp: Int) {
    val context = LocalContext.current
    val picture = remember(scout.look, scout.mood) { buddyPicture(context, scout.look, Mood.of(scout.mood), dp) }
    Image(ImageProvider(picture), null, GlanceModifier.size(dp.dp))
}

/** A Vision whose projects have no scouts yet: the counts, and the first few threads by name. */
@Composable
private fun ColumnScope.Threads(threads: ThreadSummary, glimpse: Glimpse) {
    Head("Projects", Icons.Sparkles, glimpse)
    if (!threads.active && threads.ready == 0) {
        return if (threads.projects == 0) Nothing("No projects", "Start one in the app") else Nothing("All quiet", "Nothing running")
    }
    Gap()
    Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Column(if (wide()) GlanceModifier.width(104.dp) else GlanceModifier) {
            Count(threads.needsYou, if (threads.needsYou == 1) "needs you" else "need you", orange)
            Count(threads.working, "working", blue)
            Count(threads.ready, "ready", green)
        }
        if (wide()) Column(GlanceModifier.defaultWeight()) {
            for (row in threads.rows.take(3)) Row(
                GlanceModifier.fillMaxWidth().opens(if (row.project.isEmpty()) Destination.Projects else Destination.Project(row.project)).padding(vertical = 2.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Dot(if (row.state == "waiting_on_you") orange else if (row.state == "ready_for_review") green else blue)
                Spacer(GlanceModifier.width(6.dp))
                Column {
                    Words(row.title, 12.sp, bold = true)
                    Words(row.projectTitle, 11.sp, quiet)
                }
            }
        }
    }
}

@Composable
private fun Count(n: Int, label: String, colour: ColorProvider) {
    if (n > 0) Row(verticalAlignment = Alignment.CenterVertically) {
        Words("$n", 20.sp, colour, bold = true)
        Spacer(GlanceModifier.width(5.dp))
        Words(label, 13.sp, quiet)
    }
}

// -- usage

private fun level(percent: Double) = if (percent < 60) green else if (percent < 85) yellow else red

@Composable
private fun Meter(label: String, percent: Double?, below: String = "") = Column(GlanceModifier.fillMaxWidth().padding(vertical = if (tall()) 4.dp else 1.dp)) {
    Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Words(label, 11.sp, quiet, GlanceModifier.defaultWeight())
        Words(percent?.let { "${it.roundToInt()}%" } ?: "?", 11.sp, bold = true)
    }
    LinearProgressIndicator(((percent ?: 0.0) / 100).toFloat().coerceIn(0f, 1f), GlanceModifier.fillMaxWidth().height(if (tall()) 6.dp else 4.dp), level(percent ?: 0.0), track)
    if (below.isNotEmpty()) Words(below, 10.sp, quiet)
}

@Composable
fun UsageFace(glimpse: Glimpse) = Card(Destination.Usage) {
    val data = glimpse.data ?: return@Card Trouble("Usage", Icons.Gauge, glimpse)
    Head("Usage", Icons.Gauge, glimpse)
    if (data.usage.isEmpty()) return@Card Nothing("No usage to show", "")
    Gap()
    Row(GlanceModifier.fillMaxWidth()) {
        data.usage.take(if (wide()) 3 else 1).forEachIndexed { i, provider ->
            if (i > 0) Spacer(GlanceModifier.width(14.dp))
            Column(GlanceModifier.defaultWeight()) {
                Words(provider.label, 13.sp, bold = true)
                for (window in provider.windows.take(2)) Meter(window.title, window.used, window.resetsAt?.let { "resets ${shortTime(it, glimpse.now())}" }.orEmpty())
            }
        }
    }
}

// -- next up

@Composable
fun NextUpFace(glimpse: Glimpse) = Card(Destination.Scheduled) {
    val data = glimpse.data ?: return@Card Trouble("Next up", Icons.Clock, glimpse)
    val first = data.upcoming.firstOrNull()
    Head("Next up", if (first?.reminder == true && !wide()) Icons.Bell else Icons.Clock, glimpse)
    if (first == null) return@Card Nothing("Nothing scheduled", "Ask Vision to remind you")
    Gap()
    if (wide()) for (next in data.upcoming.take(3)) Row(GlanceModifier.fillMaxWidth().padding(vertical = if (tall()) 8.dp else 3.dp), verticalAlignment = Alignment.CenterVertically) {
        Glyph(if (next.reminder) Icons.Bell else Icons.Clock)
        Spacer(GlanceModifier.width(8.dp))
        Words(next.title, 13.sp, modifier = GlanceModifier.defaultWeight(), bold = true)
        Words(dayAndTime(next.at, glimpse.now()), 11.sp, quiet, GlanceModifier.padding(start = 6.dp))
    } else {
        Words(first.title, 15.sp, bold = true, lines = 3)
        Words(dayAndTime(first.at, glimpse.now()), 12.sp, quiet)
    }
}

// -- recent chats

@Composable
fun ChatsFace(glimpse: Glimpse) {
    val chats = glimpse.data?.chats
    val first = chats?.firstOrNull()
    Card(if (wide() || first == null) Destination.Chats else Destination.Chat(first.id)) {
        if (chats == null) return@Card Trouble("Chats", Icons.Chats, glimpse, if (glimpse.data == null) glimpse.problem ?: Problem.Offline else Problem.Outdated)
        Head("Chats", Icons.Chats, glimpse)
        if (first == null) return@Card Nothing("No chats open", "")
        Gap()
        for (chat in chats.take(if (wide()) 3 else 1)) {
            Column(if (wide()) GlanceModifier.fillMaxWidth().opens(Destination.Chat(chat.id)).padding(vertical = if (tall()) 4.dp else 1.dp) else GlanceModifier.fillMaxWidth()) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (chat.busy) {
                        Dot(blue)
                        Spacer(GlanceModifier.width(5.dp))
                    }
                    Words(chat.title, 13.sp, bold = true)
                }
                val says = if (chat.busy) "Replying…" else chat.last
                if (says.isNotEmpty()) Words(says, 12.sp, quiet, lines = if (!wide()) (if (tall()) 6 else 3) else if (tall() && chats.size < 3) 2 else 1)
            }
        }
    }
}

// -- the computer

@Composable
fun ComputerFace(glimpse: Glimpse) = Card(Destination.Chats) {
    val data = glimpse.data ?: return@Card Trouble("Computer", Icons.Computer, glimpse)
    val computer = data.computer ?: return@Card Trouble("Computer", Icons.Computer, glimpse, Problem.Outdated)
    val here = glimpse.problem == null
    Row(GlanceModifier.fillMaxWidth().semantics { contentDescription = "${computer.name}, ${if (here) "reachable" else "can't be reached"}" }, verticalAlignment = Alignment.CenterVertically) {
        Dot(if (here) green else red)
        Spacer(GlanceModifier.width(5.dp))
        Words(computer.name, 12.sp, modifier = GlanceModifier.defaultWeight(), bold = true)
        if (here && computer.uptime != null) Words("up ${upFor(computer.uptime)}", 11.sp, quiet)
    }
    Gap()
    for ((label, percent) in listOf("CPU" to computer.cpu, "Memory" to computer.memory, "Disk" to computer.disk)) {
        if (percent != null) Meter(label, percent.toDouble())
    }
    Gap()
    Row(verticalAlignment = Alignment.CenterVertically) {
        val (icon, says) = when {
            !here -> null to "as of ${shortTime(data.at, glimpse.now())}"
            computer.update -> Icons.Download to "Update available"
            else -> (if (computer.voiceOn) Icons.Waveform else Icons.MicOff) to if (computer.voiceOn) "Voice on" else "Voice off"
        }
        val colour = if (here && computer.update) orange else quiet
        if (icon != null) {
            Glyph(icon, colour, 12.dp)
            Spacer(GlanceModifier.width(5.dp))
        }
        Words(says, 11.sp, colour)
    }
}

// -- a button

@Composable
fun MessageFace() = Box(GlanceModifier.fillMaxSize().opens(Destination.Compose).semantics { contentDescription = "Message Vision" }, Alignment.Center) {
    Box(GlanceModifier.size(56.dp), Alignment.Center) {
        Glyph(Icons.Dot, accent, 56.dp)
        Glyph(Icons.Compose, ColorProvider(day = Color.White, night = Color.White), 24.dp)
    }
}

fun sample(): Glimpse {
    val now = System.currentTimeMillis()
    fun hours(n: Int) = now / 1000.0 + n * 3600
    val scouts = listOf(
        WidgetData.Scout("", "Shop release notes", Look("Atlas", 205, "antenna"), "needs_you", 2, "2 to review"),
        WidgetData.Scout("", "Find the flaky test", Look("Juniper", 32, "sprout"), "focused", 0, "working"),
        WidgetData.Scout("", "Morning reading", Look("Wren", 268, "ears"), "asleep", 0, "resting"),
        WidgetData.Scout("", "Homelab watch", Look("Moss", 140, "curl"), "proud", 0, "resting"),
    )
    val usage = WidgetData.Usage("Claude", listOf(UsageCard.Window("Current session", 24.0, hours(3), ""), UsageCard.Window("Current week", 41.0, hours(96), "")))
    return Glimpse(
        WidgetData(
            now / 1000.0, ThreadSummary(emptyList(), 2, 1, 0), listOf(usage),
            listOf(WidgetData.Next("Call the dentist", true, hours(2)), WidgetData.Next("Check the nightly build", false, hours(14))),
            listOf(WidgetData.Chat("", "Loop bug", false, "The return was inside the loop. Moved it out."), WidgetData.Chat("", "Trip plan", true, "")),
            WidgetData.Computer("computer", 12, 48, 63, 3 * 86_400.0, voiceOn = true, update = false), scouts,
        ),
        null, now,
    )
}
