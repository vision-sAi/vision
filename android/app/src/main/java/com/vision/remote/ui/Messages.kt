package com.vision.remote.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.vision.remote.core.AgentRow
import com.vision.remote.core.AnsweredForm
import com.vision.remote.core.Message
import com.vision.remote.core.ReplyPart
import com.vision.remote.core.ReportCard
import com.vision.remote.core.Role
import com.vision.remote.core.needYou
import com.vision.remote.core.relative
import com.vision.remote.core.replyParts
import com.vision.remote.core.reportLines
import com.vision.remote.core.took
import com.vision.remote.net.VisionClient
import java.time.ZonedDateTime
import kotlinx.coroutines.delay

@Composable
fun MessageRow(message: Message, client: VisionClient) {
    val threads = remember(message) { if (message.role == Role.Note) reportLines(message.text) else null }
    when (message.role) {
        Role.User -> UserTurn(message, client)
        Role.Assistant -> Reply(message, client)
        Role.Note -> if (message.report != null) Report(message.report, message.text) else if (threads != null) Stopped(threads) else Text(
            message.text, Modifier.fillMaxWidth().padding(horizontal = 24.dp), textAlign = TextAlign.Center,
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Role.Shell -> ShellRow(message)
    }
}

/** A scout's status report. */
@Composable
private fun Report(card: ReportCard, words: String) = Column(
    Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(LocalPanes.current.fill).padding(16.dp, 13.dp), Arrangement.spacedBy(8.dp),
) {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Clock, null, Modifier.size(16.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(card.label, Modifier.weight(1f, fill = false), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
        card.started?.let { Text(relative(it, ZonedDateTime.now()), color = LocalPanes.current.faint, maxLines = 1, style = MaterialTheme.typography.bodySmall) }
    }
    if (card.needs > 0) Text(needYou(card.needs), color = LocalPanes.current.waiting, style = MaterialTheme.typography.labelMedium)
    if (words.isNotBlank()) Markdown(words) else if (card.ended == null) ScanText(
        "Reporting…", true, MaterialTheme.typography.bodyMedium, MaterialTheme.colorScheme.onSurfaceVariant,
    )
}

/** Threads that stopped, and what each came back with. */
@Composable
private fun Stopped(lines: List<String>) = Column(
    Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(LocalPanes.current.fill).padding(16.dp, 12.dp), Arrangement.spacedBy(6.dp),
) { for (line in lines) Text(line, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall) }

/** The user's own words in their bubble. `onHold` opens the menu that goes with it. */
@Composable
private fun Bubble(text: String, faded: Boolean = false, onTap: () -> Unit = {}, onHold: () -> Unit) = Text(
    text.trim(),
    Modifier.clip(RoundedCornerShape(20.dp)).background(MaterialTheme.colorScheme.background)
        .background(Brush.linearGradient(LocalPanes.current.bubble), alpha = if (faded) 0.6f else 1f)
        .combinedClickable(null, null, onLongClickLabel = "More", onLongClick = onHold, onClick = onTap)
        .padding(horizontal = 16.dp, vertical = 10.dp),
    color = Color.White.copy(alpha = if (faded) 0.75f else 1f), style = MaterialTheme.typography.bodyLarge, maxLines = if (faded) 2 else Int.MAX_VALUE, overflow = TextOverflow.Ellipsis,
)

@Composable
private fun UserTurn(message: Message, client: VisionClient) {
    val copy = rememberCopy()
    val share = rememberShare()
    val touch = LocalHapticFeedback.current
    var menu by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().padding(start = 48.dp), Arrangement.spacedBy(6.dp), Alignment.End) {
        if (message.imagePaths.isNotEmpty()) Row(Modifier.horizontalScroll(rememberScrollState()), Arrangement.spacedBy(6.dp)) {
            for (path in message.imagePaths) {
                Picture(path, "", sent = true, client, Modifier.size(if (message.imagePaths.size == 1) 200.dp else 120.dp), ContentScale.Crop)
            }
        }
        for (file in message.files) FileChip(Message.fileName(file))
        if (message.text.isNotBlank()) Box {
            Bubble(message.text) {
                touch.performHapticFeedback(HapticFeedbackType.LongPress)
                menu = true
            }
            Choices(menu, { menu = false }) {
                Choice("Copy", Icons.Copy) {
                    menu = false
                    copy(message.text)
                }
                Choice("Share", Icons.Share) {
                    menu = false
                    share(message.text)
                }
            }
        }
    }
}

/** What was sent while a reply runs, waiting over the composer for its turn. */
@Composable
fun Queued(messages: List<Message>, client: VisionClient) {
    if (messages.isEmpty()) return
    Column(
        Modifier.fillMaxWidth().padding(start = 48.dp, end = 6.dp).heightIn(max = 170.dp).verticalScroll(rememberScrollState(), reverseScrolling = true),
        Arrangement.spacedBy(6.dp), Alignment.End,
    ) {
        for (message in messages) Box {
            var menu by remember(message.id) { mutableStateOf(false) }
            val words = message.text.ifBlank { message.attachments.joinToString { Message.fileName(it) } }
            Bubble(words, faded = true, onTap = { menu = true }) { menu = true }
            Choices(menu, { menu = false }) {
                Choice("Send now", Icons.Up) {
                    menu = false
                    client.talk.sendNow(message)
                }
                Choice("Edit", Icons.Edit) {
                    menu = false
                    client.talk.unqueue(message)
                }
                Choice("Remove", Icons.Close, danger = true) {
                    menu = false
                    client.talk.unqueue(message, edit = false)
                }
            }
        }
        Text(
            if (messages.size == 1) "Queued" else "${messages.size} queued", Modifier.padding(end = 6.dp),
            style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun Reply(message: Message, client: VisionClient) {
    val parts = remember(message) { message.replyParts() }
    Column(Modifier.fillMaxWidth().padding(end = 8.dp), Arrangement.spacedBy(12.dp)) {
        for (part in parts) when (part) {
            is ReplyPart.Prose ->
                if (message.isError && part === parts.last()) Text(part.text, color = LocalPanes.current.red)
                else Markdown(part.text)
            is ReplyPart.Picture -> Picture(
                part.path, part.caption, sent = false, client, Modifier.fillMaxWidth().heightIn(max = 420.dp), ContentScale.Fit,
            )
            is ReplyPart.Answered -> Answered(part.form)
            is ReplyPart.Agents -> Agents(part.rows)
            is ReplyPart.Tools -> Tools(part.rows)
        }
        if (message.streaming) Working(message) else Footer(message)
    }
}

/** Under a reply still being written: what it is doing, and for how long. */
@Composable
private fun Working(message: Message) {
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(message.pausedAt) {
        while (message.pausedAt == null) {
            now = System.currentTimeMillis()
            delay(1000)
        }
    }
    Row(Modifier.padding(vertical = 4.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
        // A call under way says so on its own line: here it is only the clock.
        val calling = message.tools.any { !it.done && !it.waitsOnUser } || message.agents.any { !it.done }
        val doing = when {
            message.pausedAt != null -> "Waiting for your answer"
            calling -> null
            else -> message.status.ifEmpty { "Thinking…" }.replaceFirstChar(Char::uppercase)
        }
        if (doing != null) ScanText(doing, message.pausedAt == null, MaterialTheme.typography.bodyMedium, MaterialTheme.colorScheme.onSurfaceVariant)
        val seconds = message.startedAt?.let { ((message.pausedAt ?: now) - it).coerceAtLeast(0) / 1000 } ?: return@Row
        Text(
            if (seconds < 60) "${seconds}s" else "${seconds / 60}m ${seconds % 60}s",
            style = MaterialTheme.typography.bodySmall, color = LocalPanes.current.faint,
        )
    }
}

@Composable
private fun Footer(message: Message) {
    if (message.durationMs == null && message.text.isBlank()) return
    val share = rememberShare()
    Row(verticalAlignment = Alignment.CenterVertically) {
        message.durationMs?.let {
            Text(took(it), Modifier.padding(end = 10.dp), style = MaterialTheme.typography.bodySmall, color = LocalPanes.current.faint)
        }
        if (message.text.isNotBlank()) {
            CopyButton(message.text, "Copy reply")
            QuietButton(Icons.Share, "Share reply") { share(message.text) }
            LocalAloud.current?.let { aloud ->
                val on = aloud.playing == message.text
                QuietButton(if (on) Icons.Stop else Icons.Speaker, if (on) "Stop reading aloud" else "Read aloud", if (on) 26.dp else 16.dp) { aloud.read(message.text) }
            }
        }
    }
}

@Composable
private fun Answered(form: AnsweredForm) = Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val many = if (form.rows.size == 1) "question" else "questions"
    Text(if (form.declined) "You skipped Vision's $many:" else "You answered Vision's $many:", style = MaterialTheme.typography.labelLarge)
    for (row in form.rows) Text(
        buildAnnotatedString {
            withStyle(SpanStyle(color = quiet)) { append("${row.question.substringBefore("\n\n")} → ") }
            if (form.declined) withStyle(SpanStyle(color = quiet)) { append("skipped") } else append(row.answer)
        },
        style = MaterialTheme.typography.bodyMedium,
    )
}

@Composable
private fun Agents(rows: List<AgentRow>) = Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    for (row in rows) Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Icon(
            if (row.failed) Icons.Failed else if (row.done) Icons.Done else Icons.Sparkles, if (row.failed) "Failed" else if (row.done) "Done" else "Working",
            Modifier.padding(top = 1.dp).size(18.dp), tint = if (row.failed) LocalPanes.current.red else if (row.done) LocalPanes.current.green else quiet,
        )
        Column {
            ScanText(row.label.ifEmpty { row.kind }, !row.done, MaterialTheme.typography.bodyMedium, MaterialTheme.colorScheme.onSurface)
            val under = if (row.done) row.status else row.step
            if (under.isNotEmpty()) Text(under, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis, color = quiet)
        }
    }
}

@Composable
private fun ShellRow(message: Message) = Column(
    Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(LocalPanes.current.fill).padding(horizontal = 14.dp, vertical = 11.dp),
    Arrangement.spacedBy(6.dp),
) {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("!", style = mono, color = LocalPanes.current.shell)
        Text(message.text, style = mono)
    }
    if (message.shellOutput.isNotBlank()) Text(
        message.shellOutput.trimEnd(), Modifier.horizontalScroll(rememberScrollState()), softWrap = false, style = mono,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
    )
    val end = when {
        message.shellRunning -> "running…"
        message.shellCode == null -> "stopped"
        message.shellCode != 0 -> "exit ${message.shellCode}"
        else -> return@Column
    }
    Text(end, style = MaterialTheme.typography.labelSmall, color = if (message.shellRunning) MaterialTheme.colorScheme.onSurfaceVariant else LocalPanes.current.red)
}

/** A picture that lives on the computer: its place held while it comes, full screen on a tap. */
@Composable
fun Picture(path: String, caption: String, sent: Boolean, client: VisionClient, modifier: Modifier, scale: ContentScale) {
    var full by remember { mutableStateOf(false) }
    var failed by remember(path) { mutableStateOf(false) }
    val picture by produceState(client.cachedPicture(path), path) {
        if (value == null) value = client.picture(path, sent).also { failed = it == null }
    }
    val shape = RoundedCornerShape(16.dp)
    val bitmap = picture
    if (bitmap == null) {
        val place = if (sent) modifier else Modifier.fillMaxWidth().aspectRatio(1.6f)
        Box(place.clip(shape).background(LocalPanes.current.fill), Alignment.Center) {
            if (failed) Text(caption.ifEmpty { Message.fileName(path) }, Modifier.padding(12.dp), style = MaterialTheme.typography.bodySmall)
            else CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
        }
        return
    }
    val image = remember(bitmap) { bitmap.asImageBitmap() }
    val name = caption.ifEmpty { if (Message.isVideo(path)) "Video" else "Picture" }
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Box(contentAlignment = Alignment.Center) {
            Image(image, name, modifier.clip(shape).clickable { full = true }, contentScale = scale)
            if (Message.isVideo(path)) Icon(
                Icons.Play, null, Modifier.size(40.dp).clip(CircleShape).background(Color(0x99000000)).padding(8.dp), tint = Color.White,
            )
        }
        if (caption.isNotEmpty()) Text(caption, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    if (full) Dialog({ full = false }, DialogProperties(usePlatformDefaultWidth = false)) {
        Box(Modifier.fillMaxSize().background(Color.Black).clickable(onClickLabel = "Close") { full = false }, Alignment.Center) {
            Image(image, name, Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
        }
    }
}
