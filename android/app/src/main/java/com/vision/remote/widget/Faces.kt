package com.vision.remote.widget

import android.os.SystemClock
import android.widget.RemoteViews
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
import androidx.glance.appwidget.AndroidRemoteViews
import androidx.glance.appwidget.LinearProgressIndicator
import androidx.glance.appwidget.action.actionSendBroadcast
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
import androidx.glance.text.FontFamily
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextAlign
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import com.vision.remote.R
import com.vision.remote.core.Destination
import com.vision.remote.core.Going
import com.vision.remote.core.GoingOn
import com.vision.remote.core.Overview
import com.vision.remote.core.Press
import com.vision.remote.core.Problem
import com.vision.remote.core.Seen
import com.vision.remote.core.ThreadSummary
import com.vision.remote.core.UsageCard
import com.vision.remote.core.WidgetData
import com.vision.remote.core.dayAndTime
import com.vision.remote.core.resetsIn
import com.vision.remote.core.shortTime
import com.vision.remote.ui.Icons
import com.vision.remote.ui.Mood
import com.vision.remote.ui.VISION
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlin.math.roundToInt

// What the widgets show; the iPhone's are in Shared/Glance.swift. Glance draws these on the Home Screen with the system's
// own views, so there is no Inter and nothing that moves.

private val ink = ColorProvider(day = Color(0xFF1D1A2B), night = Color(0xFFEEEAF8))
private val quiet = ColorProvider(day = Color(0xFF6F6987), night = Color(0xFF9A93B0))
private val track = ColorProvider(day = Color(0x386F6987), night = Color(0x389A93B0))
private val accent = ColorProvider(day = Color(0xFF7C5CFF), night = Color(0xFF8B6CFF))
private val week = Color(0xFF5B8CFF)
private val good = ColorProvider(day = Color(0xFF1FA86A), night = Color(0xFF5BE3A0))
private val warn = ColorProvider(day = Color(0xFFC88400), night = Color(0xFFFFC46B))
private val bad = ColorProvider(day = Color(0xFFE0475B), night = Color(0xFFFF7A8A))
private val white = ColorProvider(day = Color.White, night = Color.White)

@Composable
private fun wide() = LocalSize.current.width >= WIDE.width

@Composable
private fun tall() = LocalSize.current.height >= TALL.height

private fun Glimpse.now(): ZonedDateTime = Instant.ofEpochMilli(asked).atZone(ZoneId.systemDefault())

@Composable
private fun GlanceModifier.opens(to: Destination) = clickable(actionStartActivity(opening(LocalContext.current, to)))

/** The widget's own card. A tap that no row takes goes `to`. */
@Composable
private fun Card(to: Destination, content: @Composable ColumnScope.() -> Unit) = Column(
    GlanceModifier.fillMaxSize().appWidgetBackground().background(ImageProvider(R.drawable.widget_background)).opens(to).padding(14.dp), content = content,
)

@Composable
private fun Words(
    text: String, size: TextUnit, colour: ColorProvider = ink, modifier: GlanceModifier = GlanceModifier, bold: Boolean = false, lines: Int = 1,
    align: TextAlign = TextAlign.Start, code: Boolean = false,
) = Text(
    text, modifier,
    TextStyle(color = colour, fontSize = size, fontWeight = if (bold) FontWeight.Bold else FontWeight.Normal, textAlign = align, fontFamily = if (code) FontFamily.Monospace else null),
    maxLines = lines,
)

@Composable
private fun Glyph(icon: ImageVector, colour: ColorProvider = quiet, size: Dp = 14.dp) {
    val context = LocalContext.current
    Image(ImageProvider(remember(icon) { iconPicture(context, icon, size.value.toInt()) }), null, GlanceModifier.size(size), colorFilter = ColorFilter.tint(colour))
}

@Composable
private fun Dot(colour: ColorProvider) = Glyph(Icons.Dot, colour, 8.dp)

/** Vision itself. */
@Composable
private fun Face(mood: Mood, dp: Int, modifier: GlanceModifier = GlanceModifier) {
    val context = LocalContext.current
    Image(ImageProvider(remember(mood) { buddyPicture(context, VISION, mood, dp) }), null, modifier.size(dp.dp))
}

@Composable
private fun ColumnScope.Gap() = Spacer(GlanceModifier.defaultWeight())

@Composable
private fun RowScope.Gap() = Spacer(GlanceModifier.defaultWeight())

@Composable
private fun Head(title: String, asOf: String?) = Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
    Words(title, 12.sp, modifier = GlanceModifier.defaultWeight(), bold = true)
    AsOf(asOf)
}

/** "as of 2:40 PM", with what couldn't be asked for again. */
@Composable
private fun AsOf(at: String?) { if (at != null) Words("as of $at", 11.sp, quiet, GlanceModifier.padding(start = 6.dp)) }

@Composable
private fun Glimpse.asOf(): String? = data?.takeIf { problem != null }?.let { shortTime(it.at, now()) }

/** Nothing to show, and what to do about it. */
@Composable
private fun ColumnScope.Trouble(title: String, problem: Problem?) {
    Face(if (problem == null || problem == Problem.Offline) Mood.Asleep else Mood.Curious, 34)
    Gap()
    Words(title, 14.sp, bold = true)
    Words((problem ?: Problem.Offline).text, 12.sp, quiet, lines = 3)
}

@Composable
private fun ColumnScope.Nothing(title: String, more: String) {
    Face(Mood.Curious, 34)
    Gap()
    Words(title, 14.sp, bold = true, lines = 2)
    if (more.isNotEmpty()) Words(more, 12.sp, quiet, lines = 2)
}

/** Pressed, it is done on the computer without the app. */
@Composable
private fun GlanceModifier.presses(press: Press, by: String, item: String) = clickable(actionSendBroadcast(pressing(LocalContext.current, press, by, item)))

@Composable
private fun Button(press: Press, by: String, item: String, first: Boolean, modifier: GlanceModifier = GlanceModifier) = Box(
    modifier.height(32.dp).background(ImageProvider(if (first) R.drawable.widget_button_first else R.drawable.widget_button)).presses(press, by, item).padding(horizontal = 11.dp), Alignment.Center,
) { Words(press.label, 13.sp, if (first) white else ink, bold = true) }

/** Side by side, as wide as there is room. */
@Composable
private fun Buttons(buttons: List<Press>, by: String, item: String) = Row(GlanceModifier.fillMaxWidth()) {
    buttons.take(2).forEachIndexed { i, press ->
        if (i > 0) Spacer(GlanceModifier.width(8.dp))
        Button(press, by, item, i == 0, GlanceModifier.defaultWeight())
    }
}

// -- what needs you, what is at work, what is done

private fun colour(item: GoingOn) = when (item.state) {
    "waiting_on_you" -> warn
    "ready_for_review", "done" -> good
    "failed" -> bad
    else -> accent
}

@Composable
fun VisionFace(glimpse: Glimpse) {
    val now = glimpse.overview
    val first = now.needs.firstOrNull() ?: now.working.firstOrNull() ?: now.done.firstOrNull()
    val mood = if (now.needsCount > 0) Mood.NeedsYou else if (now.workingCount > 0) Mood.Focused else Mood.Curious
    Card(first?.to ?: Destination.Chats) {
        if (now.problem != null) return@Card Trouble("Vision", now.problem)
        if (!wide()) Small(now, mood, glimpse) else if (LocalSize.current.height >= LARGE.height) Large(now, mood, glimpse) else Medium(now, mood, glimpse)
    }
}

@Composable
private fun ColumnScope.Small(now: Overview, mood: Mood, glimpse: Glimpse) {
    Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Face(mood, 34)
        Gap()
        val n = if (now.needsCount > 0) now.needsCount else now.workingCount
        if (n > 0) Words("$n", 24.sp, if (now.needsCount > 0) warn else accent, bold = true)
    }
    Gap()
    val need = now.needs.firstOrNull()
    if (need != null) {
        Words(need.item.name, 14.sp, bold = true)
        // Two short ones fit, under a command that can be read whole.
        val buttons = if (!tall() || (need.item.command?.length ?: 0) > 36) emptyList() else need.item.buttons.filter { it.label.length <= 7 }
        Words(need.item.command ?: need.item.text, 12.sp, quiet, lines = if (!tall()) 1 else if (buttons.size == 2) 2 else 4, code = need.item.run)
        if (buttons.size == 2) {
            Spacer(GlanceModifier.height(8.dp))
            Buttons(buttons, need.by, need.item.id)
        }
    } else if (now.workingCount > 0) {
        Words("Working", 14.sp, bold = true)
        for (row in now.working.take(if (tall()) 3 else 1)) Row(GlanceModifier.fillMaxWidth().padding(top = 2.dp), verticalAlignment = Alignment.CenterVertically) {
            Words(row.item.name, 12.sp, modifier = GlanceModifier.defaultWeight())
            Clock(row.item, glimpse)
        }
    } else {
        Words("All quiet", 14.sp, bold = true)
        val next = now.coming.firstOrNull()?.next
        val done = now.done.firstOrNull()?.item
        Words(if (next != null) "Next: ${next.title}, ${dayAndTime(next.at, glimpse.now())}" else if (done != null) "${done.name}: ${done.text}" else "Nothing running", 12.sp, quiet, lines = if (tall()) 3 else 1)
    }
}

@Composable
private fun ColumnScope.Medium(now: Overview, mood: Mood, glimpse: Glimpse) {
    val need = now.needs.firstOrNull()
    Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Face(mood, 28, GlanceModifier.opens(Destination.Conductor))
        Spacer(GlanceModifier.width(8.dp))
        Words(need?.item?.name ?: if (now.workingCount > 0) "${now.workingCount} working" else "All quiet", 15.sp, modifier = GlanceModifier.defaultWeight(), bold = true)
        if (need != null) Words(need.item.says + if (now.needsCount > 1) " · ${now.needsCount - 1} more" else "", 12.sp, colour(need.item), GlanceModifier.padding(start = 6.dp), bold = true)
        else AsOf(now.asOf?.let { shortTime(it, glimpse.now()) })
    }
    if (need != null) {
        Gap()
        Asks(need, if (!tall()) (if (need.item.buttons.isEmpty()) 3 else 1) else if (need.item.buttons.isEmpty()) 6 else 4)
        Gap()
        if (need.item.buttons.isNotEmpty()) Buttons(need.item.buttons, need.by, need.item.id)
        return
    }
    val rows = (now.working + now.done).take(if (tall()) 3 else 2)
    Spacer(GlanceModifier.height(if (tall()) 8.dp else 3.dp))
    for (row in rows) Line(row, glimpse, two = tall())
    Gap()
    if (tall() || rows.size < 2) Next(now, glimpse)
}

@Composable
private fun ColumnScope.Large(now: Overview, mood: Mood, glimpse: Glimpse) {
    Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Face(mood, 32, GlanceModifier.opens(Destination.Conductor))
        Spacer(GlanceModifier.width(9.dp))
        Column(GlanceModifier.defaultWeight()) {
            Words("Vision", 16.sp, bold = true)
            now.asOf?.let { Words("as of ${shortTime(it, glimpse.now())}", 11.sp, quiet) }
        }
        Way(Icons.Waveform, "Talk to Vision", Destination.Talk, first = false)
        Spacer(GlanceModifier.width(8.dp))
        Way(Icons.Compose, "Message Vision", Destination.Compose, first = true)
    }
    val need = now.needs.firstOrNull()
    if (need != null) {
        Spacer(GlanceModifier.height(10.dp))
        Column(GlanceModifier.fillMaxWidth().background(ImageProvider(R.drawable.widget_card)).opens(need.to).padding(12.dp)) {
            Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Dot(colour(need.item))
                Spacer(GlanceModifier.width(8.dp))
                Words(need.item.name, 13.sp, modifier = GlanceModifier.defaultWeight(), bold = true)
                Words(need.item.says, 12.sp, colour(need.item), GlanceModifier.padding(start = 6.dp), bold = true)
            }
            Spacer(GlanceModifier.height(5.dp))
            Asks(need, 3)
            if (need.item.buttons.isNotEmpty()) {
                Spacer(GlanceModifier.height(10.dp))
                Buttons(need.item.buttons, need.by, need.item.id)
            }
        }
    }
    val room = ((LocalSize.current.height.value - if (need == null) 110 else 250) / 40).toInt().coerceIn(1, 6)
    val rows = (now.needs.drop(1) + now.working + now.done).take(room)
    Spacer(GlanceModifier.height(8.dp))
    if (rows.isEmpty() && need == null) {
        Gap()
        Words("All quiet", 18.sp, bold = true)
        Words("Nothing running", 13.sp, quiet)
    }
    Column(GlanceModifier.fillMaxWidth()) { for (row in rows) Line(row, glimpse, two = true) }
    Gap()
    Next(now, glimpse)
}

/** A round button that opens the app there. */
@Composable
private fun Way(icon: ImageVector, label: String, to: Destination, first: Boolean) = Box(
    GlanceModifier.size(36.dp).background(ImageProvider(if (first) R.drawable.widget_button_first else R.drawable.widget_button)).opens(to).semantics { contentDescription = label }, Alignment.Center,
) { Glyph(icon, if (first) white else ink, 18.dp) }

/** What it asks: a command in a box of its own, else the words. */
@Composable
private fun Asks(row: Overview.Row, lines: Int) {
    val command = row.item.command ?: return Words(row.item.text, 13.sp, modifier = GlanceModifier.fillMaxWidth(), lines = lines)
    if (lines > 2 && command.length <= 42) Words("Can I run this?", 12.sp, modifier = GlanceModifier.padding(bottom = 4.dp))
    Box(GlanceModifier.fillMaxWidth().background(ImageProvider(R.drawable.widget_button)).padding(10.dp, if (lines > 1) 6.dp else 2.dp)) { Words(command, 12.sp, lines = if (command.length > 42) lines else 1, code = true) }
}

@Composable
private fun Clock(item: GoingOn, glimpse: Glimpse) {
    if (item.state == "done") Glyph(Icons.Done, good, 13.dp)
    else if (item.state != "working") Words(item.says, 12.sp, colour(item))
    else if (item.since > 0) {
        val clock = RemoteViews(LocalContext.current.packageName, R.layout.widget_clock)
        // It counts from a moment told in the time since the phone was started.
        clock.setChronometer(R.id.clock, SystemClock.elapsedRealtime() - (System.currentTimeMillis() - (item.since * 1000).toLong()), null, true)
        Box(GlanceModifier.size(56.dp, 17.dp), Alignment.CenterEnd) { AndroidRemoteViews(clock) }  // left to itself it takes all there is
    }
}

/** Something going on or done: its name over what it says, or both on one line. */
@Composable
private fun Line(row: Overview.Row, glimpse: Glimpse, two: Boolean) = Row(GlanceModifier.fillMaxWidth().opens(row.to).padding(vertical = if (two) 4.dp else 2.dp), verticalAlignment = Alignment.CenterVertically) {
    Dot(colour(row.item))
    Spacer(GlanceModifier.width(9.dp))
    if (two) Column(GlanceModifier.defaultWeight()) {
        Words(row.item.full, 13.sp, bold = true)
        Words(row.item.text, 12.sp, quiet)
    } else Words("${row.item.name}  ${row.item.text}", 13.sp, modifier = GlanceModifier.defaultWeight())
    Spacer(GlanceModifier.width(6.dp))
    Clock(row.item, glimpse)
}

@Composable
private fun Next(now: Overview, glimpse: Glimpse) {
    val next = now.coming.firstOrNull()?.next ?: return
    Row(GlanceModifier.fillMaxWidth().opens(Destination.Scheduled), verticalAlignment = Alignment.CenterVertically) {
        Glyph(if (next.reminder) Icons.Bell else Icons.Clock, size = 13.dp)
        Spacer(GlanceModifier.width(6.dp))
        Words(next.title, 12.sp, quiet, GlanceModifier.defaultWeight())
        Words(dayAndTime(next.at, glimpse.now()), 12.sp, quiet, GlanceModifier.padding(start = 6.dp))
    }
}

// -- usage

private fun meter(percent: Double, calm: Color) = if (percent >= 90) Color(0xFFE8596B) else if (percent >= 75) Color(0xFFE5A032) else calm

/** Two rings in one, the session outside and the week inside, with how much of the session is used in the middle. */
@Composable
private fun Rings(windows: List<UsageCard.Window>, dp: Int) {
    val context = LocalContext.current
    val picture = remember(windows, dp) {
        ringsPicture(context, windows.take(2).mapIndexed { i, window -> (window.used ?: 0.0).let { (it / 100).toFloat().coerceIn(0f, 1f) to meter(it, if (i == 0) Color(0xFF7C5CFF) else week) } }, dp)
    }
    Box(GlanceModifier.size(dp.dp), Alignment.Center) {
        Image(ImageProvider(picture), null, GlanceModifier.size(dp.dp))
        Words(windows.firstOrNull()?.used?.let { "${it.roundToInt()}%" } ?: "?", if (dp >= 76) 16.sp else 11.sp, bold = true)
    }
}

@Composable
fun UsageFace(glimpse: Glimpse) = Card(Destination.Usage) {
    val data = glimpse.data ?: return@Card Trouble("Usage", glimpse.problem)
    if (data.usage.isEmpty()) return@Card Nothing("No usage to show", "")
    val shown = data.usage.take(if (wide()) 3 else 1)
    if (wide() && tall()) Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Words("Usage", 12.sp, modifier = GlanceModifier.defaultWeight(), bold = true)
        shown.first().windows.take(2).forEachIndexed { i, window ->
            Spacer(GlanceModifier.width(10.dp))
            Dot(if (i == 0) accent else ColorProvider(day = week, night = week))
            Spacer(GlanceModifier.width(4.dp))
            Words(window.title, 11.sp, quiet)
        }
    }
    Gap()
    Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        for (provider in shown) Column(GlanceModifier.defaultWeight(), horizontalAlignment = Alignment.CenterHorizontally) {
            Rings(provider.windows, if (!tall()) 50 else if (wide()) 76 else 92)
            Words(provider.label, 12.sp, modifier = GlanceModifier.padding(top = 3.dp), bold = true, align = TextAlign.Center)
            val since = glimpse.asOf()
            val resets = if (since != null) "as of $since" else provider.windows.firstOrNull()?.resetsAt?.let { resetsIn(it, glimpse.now()) }
            if (resets != null) Words(resets, 11.sp, quiet, align = TextAlign.Center)
        }
    }
    Gap()
}

// -- next up

@Composable
fun NextUpFace(glimpse: Glimpse) = Card(Destination.Scheduled) {
    val now = glimpse.overview
    val first = now.coming.firstOrNull() ?: return@Card if (now.problem != null && now.problem != Problem.Outdated) Trouble("Next up", now.problem) else Nothing("Nothing scheduled", "Ask Vision to remind you")
    Head("Next up", now.asOf?.let { shortTime(it, glimpse.now()) })
    if (wide()) {
        Spacer(GlanceModifier.height(if (tall()) 8.dp else 2.dp))
        for (coming in now.coming.take(if (tall()) 3 else 2)) Row(GlanceModifier.fillMaxWidth().padding(vertical = if (tall()) 4.dp else 1.dp), verticalAlignment = Alignment.CenterVertically) {
            val ticks = coming.movable && coming.next.reminder
            if (ticks) Box(GlanceModifier.size(32.dp).presses(coming.done, coming.by, coming.next.id).semantics { contentDescription = "Done: ${coming.next.title}" }, Alignment.CenterStart) { Glyph(Icons.Circle, size = 21.dp) }
            else Box(GlanceModifier.size(32.dp), Alignment.CenterStart) { Glyph(if (coming.next.reminder) Icons.Bell else Icons.Clock, size = 17.dp) }
            Column(GlanceModifier.defaultWeight()) {
                Words(coming.next.title, 13.sp, bold = true)
                Words(dayAndTime(coming.next.at, glimpse.now()), 12.sp, quiet)
            }
            if (ticks) {
                Spacer(GlanceModifier.width(8.dp))
                Button(coming.later, coming.by, coming.next.id, first = false)
            }
        }
        Gap()
        return@Card
    }
    Gap()
    Words(first.next.title, 14.sp, bold = true, lines = if (tall()) 3 else 2)
    Words(dayAndTime(first.next.at, glimpse.now()), 12.sp, quiet)
    if (tall() && first.movable && first.next.reminder) {
        Spacer(GlanceModifier.height(8.dp))
        Row(GlanceModifier.fillMaxWidth()) {
            Button(first.done, first.by, first.next.id, first = true, GlanceModifier.defaultWeight())
            Spacer(GlanceModifier.width(6.dp))
            Button(first.later.copy(label = "+1 h"), first.by, first.next.id, first = false, GlanceModifier.defaultWeight())
        }
    }
}

// -- the computers

@Composable
fun ComputerFace(glimpse: Glimpse) = Card(Destination.Chats) {
    val known = glimpse.machines.filter { it.data?.computer != null }
    val one = known.firstOrNull() ?: return@Card Trouble("Computers", glimpse.problem ?: Problem.Outdated)
    if (!wide() || known.size == 1) return@Card Computer(one, glimpse)
    Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Words("Computers", 12.sp, modifier = GlanceModifier.defaultWeight(), bold = true)
        if (known.any { it.data?.computer?.cpu != null }) Words("CPU", 11.sp, quiet)
    }
    Spacer(GlanceModifier.height(if (tall()) 8.dp else 3.dp))
    for (machine in known.take(if (tall()) 4 else 2)) Row(GlanceModifier.fillMaxWidth().padding(vertical = if (tall()) 6.dp else 3.dp), verticalAlignment = Alignment.CenterVertically) {
        val here = machine.problem == null
        Dot(if (here) good else quiet)
        Spacer(GlanceModifier.width(9.dp))
        Words(machine.name, 13.sp, bold = true)
        Spacer(GlanceModifier.width(8.dp))
        Words(status(machine, glimpse), 12.sp, quiet, GlanceModifier.defaultWeight())
        machine.data?.computer?.cpu?.takeIf { here }?.let {
            Bar(it, GlanceModifier.width(50.dp))
            Words("$it%", 12.sp, modifier = GlanceModifier.width(36.dp), align = TextAlign.End)
        }
    }
}

private fun status(machine: Seen, glimpse: Glimpse) =
    if (machine.problem != null) "Out of reach since ${shortTime(machine.data?.at ?: 0.0, glimpse.now())}" else machine.data?.computer?.status.orEmpty()

@Composable
private fun ColumnScope.Computer(machine: Seen, glimpse: Glimpse) {
    val computer = machine.data?.computer ?: return
    val here = machine.problem == null
    Row(GlanceModifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Dot(if (here) good else quiet)
        Spacer(GlanceModifier.width(6.dp))
        Words(machine.name, 13.sp, modifier = GlanceModifier.defaultWeight(), bold = true)
    }
    Words(status(machine, glimpse), 11.sp, if (here && computer.update && computer.working == 0) warn else quiet)
    Gap()
    for ((label, percent) in listOf("CPU" to computer.cpu, "Memory" to computer.memory, "Disk" to computer.disk)) if (percent != null) Column(GlanceModifier.fillMaxWidth().padding(top = if (tall()) 7.dp else 1.dp)) {
        Row(GlanceModifier.fillMaxWidth()) {
            Words(label, 11.sp, quiet, GlanceModifier.defaultWeight())
            Words("$percent%", 11.sp)
        }
        Bar(percent, GlanceModifier.fillMaxWidth())
    }
}

@Composable
private fun Bar(percent: Int, modifier: GlanceModifier) =
    LinearProgressIndicator((percent / 100f).coerceIn(0f, 1f), modifier.height(5.dp), meter(percent.toDouble(), Color(0xFF7C5CFF)).let { ColorProvider(day = it, night = it) }, track)

// -- buttons

@Composable
fun ButtonFace(icon: ImageVector, label: String, to: Destination) = Box(GlanceModifier.fillMaxSize().opens(to).semantics { contentDescription = label }, Alignment.Center) {
    Box(GlanceModifier.size(56.dp), Alignment.Center) {
        Glyph(Icons.Dot, accent, 56.dp)
        Glyph(icon, white, 24.dp)
    }
}

/** In the phone's list of widgets: made-up chats and numbers, so it looks like something. */
fun sample(): Glimpse {
    val now = System.currentTimeMillis()
    val seconds = now / 1000.0
    fun hours(n: Double) = seconds + n * 3600
    fun item(id: String, place: String, title: String, state: String, text: String, ago: Int, vararg buttons: String) =
        GoingOn(id, title, place, state, text, "", seconds - ago, seconds - ago, buttons = buttons.map { Press(it, "") })
    fun usage(label: String, session: Double, week: Double, left: Double) =
        WidgetData.Usage(label, listOf(UsageCard.Window("Current session", session, hours(left), ""), UsageCard.Window("Current week", week, hours(96.0), "")))
    val going = Going(
        listOf(item("1", "Website", "Dark mode", "waiting_on_you", "Should it follow the phone, or have its own switch?", 90, "Follow", "Switch")),
        listOf(item("2", "Recipes", "Import from a photo", "working", "Running the tests", 372), item("3", "Garden", "Watering plan", "working", "Reading the code", 160)),
        listOf(item("4", "Budget", "Monthly chart", "done", "The chart shows each month now.", 1500)), 1, 2,
    )
    fun machine(name: String, cpu: Int, working: Int, going: Going?, vararg upcoming: WidgetData.Next) = Seen(
        name, name,
        WidgetData(
            seconds, ThreadSummary(emptyList(), 0, 0, 0), listOf(usage("Claude", 24.0, 41.0, 3.2), usage("Codex", 82.0, 37.0, 0.8), usage("Grok", 9.0, 15.0, 1.5)), upcoming.toList(),
            WidgetData.Computer(name, cpu, 48, 63, 3 * 86_400.0, update = false, working), going,
        ),
        null,
    )
    return Glimpse(
        listOf(
            machine("desktop", 12, 2, going, WidgetData.Next("1", "Call the dentist", true, hours(2.0)), WidgetData.Next("2", "Take the bins out", true, hours(7.0))),
            machine("laptop", 34, 0, null),
        ), now,
    )
}
