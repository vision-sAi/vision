package com.vision.remote.ui

import android.content.ClipData
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalClipboard
import androidx.compose.ui.platform.toClipEntry
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.vision.remote.core.AgentRow
import com.vision.remote.core.AnsweredForm
import com.vision.remote.core.Message
import com.vision.remote.core.ReplyPart
import com.vision.remote.core.Role
import com.vision.remote.core.ToolRow
import com.vision.remote.core.replyParts
import com.vision.remote.core.took
import com.vision.remote.net.VisionClient
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@Composable
fun MessageRow(message: Message, client: VisionClient) {
    when (message.role) {
        Role.User -> UserTurn(message, client)
        Role.Assistant -> Reply(message, client)
        Role.Note -> Text(
            message.text, Modifier.fillMaxWidth().padding(horizontal = 24.dp), textAlign = TextAlign.Center,
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Role.Shell -> ShellRow(message)
    }
}

@Composable
private fun UserTurn(message: Message, client: VisionClient) {
    val copy = rememberCopy()
    Column(
        Modifier.fillMaxWidth().padding(start = 48.dp), horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        if (message.imagePaths.isNotEmpty()) {
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                for (path in message.imagePaths) {
                    Picture(path, "", sent = true, client, Modifier.size(if (message.imagePaths.size == 1) 200.dp else 120.dp), ContentScale.Crop)
                }
            }
        }
        for (file in message.files) FileChip(Message.fileName(file))
        if (message.text.isNotBlank()) {
            Text(
                message.text.trim(),
                Modifier.alpha(if (message.queued) 0.6f else 1f)
                    .clip(RoundedCornerShape(20.dp)).background(LocalPanes.current.bubble)
                    .combinedClickable(onClickLabel = null, onLongClickLabel = "Copy", onLongClick = { copy(message.text) }) {}
                    .padding(horizontal = 16.dp, vertical = 10.dp),
                color = Color.White, style = MaterialTheme.typography.bodyLarge,
            )
        }
        if (message.queued) Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Waiting its turn", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            TextButton({ client.talk.unqueue(message) }) { Text("Edit") }
            TextButton({ client.talk.sendNow(message) }) { Text("Send now") }
        }
    }
}

@Composable
fun FileChip(name: String, modifier: Modifier = Modifier) {
    Row(
        modifier.clip(RoundedCornerShape(12.dp)).background(MaterialTheme.colorScheme.surfaceContainerHigh)
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Icon(Icons.File, null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.primary)
        Text(name, Modifier.widthIn(max = 200.dp), maxLines = 1, overflow = TextOverflow.MiddleEllipsis, style = MaterialTheme.typography.bodyMedium)
    }
}

@Composable
private fun Reply(message: Message, client: VisionClient) {
    val parts = remember(message) { message.replyParts() }
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        for (part in parts) when (part) {
            is ReplyPart.Prose ->
                if (message.isError && part === parts.last()) Text(part.text, color = MaterialTheme.colorScheme.error)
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
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        if (message.pausedAt == null) CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 2.dp)
        val seconds = message.startedAt?.let { ((message.pausedAt ?: now) - it).coerceAtLeast(0) / 1000 }
        val doing = if (message.pausedAt != null) "waiting for your answer" else message.status
        Text(
            listOfNotNull(doing.ifEmpty { null }, seconds?.let { if (it < 60) "${it}s" else "${it / 60}m ${it % 60}s" }).joinToString(" · "),
            style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun Footer(message: Message) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        message.durationMs?.let {
            Text(took(it), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (message.text.isNotBlank()) CopyButton(message.text, "Copy reply")
    }
}

@Composable
private fun Answered(form: AnsweredForm) = Card {
    for (row in form.rows) Column(Modifier.padding(vertical = 4.dp)) {
        Text(row.question.substringBefore("\n\n"), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(if (form.declined) "Skipped" else row.answer, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
    }
}

@Composable
private fun Agents(rows: List<AgentRow>) = Card {
    for (row in rows) Row(Modifier.padding(vertical = 5.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Mark(done = row.done, failed = row.failed, Modifier.padding(top = 3.dp))
        Column {
            Text(row.label.ifEmpty { row.kind }, style = MaterialTheme.typography.bodyMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
            val under = if (row.done) row.status else row.step
            if (under.isNotEmpty()) Text(
                under, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

/** A run of the reply's own calls: one line until it is tapped, then each call, which opens on what came back. */
@Composable
private fun Tools(rows: List<ToolRow>) {
    var open by rememberSaveable { mutableStateOf(false) }
    var shown by remember { mutableStateOf<String?>(null) }
    val running = rows.lastOrNull { !it.done }
    Column(Modifier.fillMaxWidth().animateContentSize()) {
        Row(
            Modifier.clip(RoundedCornerShape(10.dp)).clickable(onClickLabel = if (open) "Fold" else "Show each") { open = !open }
                .padding(vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text(
                running?.line ?: rows.singleOrNull()?.line ?: ToolRow.summary(rows), Modifier.weight(1f, fill = false),
                style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Icon(Icons.Right, null, Modifier.size(16.dp).rotate(if (open) 90f else 0f), tint = MaterialTheme.colorScheme.outline)
        }
        if (open) for (row in rows) Row(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).clickable { shown = row.id }.padding(vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Mark(row.done, row.isError)
            Text(row.line, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
    rows.firstOrNull { it.id == shown }?.let { ToolSheet(it) { shown = null } }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ToolSheet(row: ToolRow, onClose: () -> Unit) = ModalBottomSheet(onClose) {
    Column(
        Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp).padding(bottom = 20.dp).navigationBarsPadding(),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Text(row.name, style = MaterialTheme.typography.titleLarge)
        val fields = row.input.filterNot { row.diff.isNotEmpty() && it.key in setOf("old_string", "new_string", "content") }
        if (fields.isEmpty() && row.detail.isNotEmpty()) CodeBlock(row.detail)
        for (field in fields) Labelled(field.label) { CodeBlock(field.value) }
        if (row.diff.isNotEmpty()) Labelled("Changes") { Diff(row) }
        if (row.output.isNotBlank()) Labelled(if (row.isError) "Failed with" else "Output") { CodeBlock(row.output.trimEnd()) }
        else if (!row.done) Text("Still running…", color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun Labelled(label: String, content: @Composable () -> Unit) = Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
    Text(label, style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
    content()
}

@Composable
private fun Diff(row: ToolRow) = BoxWithConstraints(
    Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(MaterialTheme.colorScheme.surfaceContainerHigh)
) {
    // Every line as wide as the widest, or the card: the colours run right across.
    val card = maxWidth
    Column(
        Modifier.horizontalScroll(rememberScrollState()).width(IntrinsicSize.Max).widthIn(min = card).padding(vertical = 10.dp)
    ) {
        row.diff.forEachIndexed { i, hunk ->
            if (i > 0) Text("⋯", Modifier.padding(horizontal = 14.dp), style = mono)
            for (line in hunk.lines) Text(
                line.ifEmpty { " " }.replace("\t", "    "), softWrap = false, style = mono,
                modifier = Modifier.fillMaxWidth().background(
                    when (line.firstOrNull()) {
                        '+' -> LocalPanes.current.added
                        '-' -> LocalPanes.current.removed
                        else -> Color.Transparent
                    }
                ).padding(horizontal = 14.dp),
            )
        }
    }
}

@Composable
private fun ShellRow(message: Message) = Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
    Text("! ${message.text}", fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodyMedium)
    val end = when {
        message.shellRunning -> "running…"
        message.shellCode == null -> "stopped"
        message.shellCode != 0 -> "exit ${message.shellCode}"
        else -> ""
    }
    if (message.shellOutput.isNotBlank()) CodeBlock(message.shellOutput.trimEnd(), end)
    else if (end.isNotEmpty()) Text(end, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

/** Running, done or failed, at the head of a row. */
@Composable
private fun Mark(done: Boolean, failed: Boolean, modifier: Modifier = Modifier) = Box(modifier.size(16.dp), Alignment.Center) {
    when {
        !done -> CircularProgressIndicator(Modifier.size(12.dp), strokeWidth = 2.dp)
        failed -> Icon(Icons.Close, "Failed", tint = MaterialTheme.colorScheme.error)
        else -> Icon(Icons.Check, "Done", tint = LocalPanes.current.ready)
    }
}

@Composable
private fun Card(content: @Composable ColumnScope.() -> Unit) = Column(
    Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceContainerLow)
        .padding(horizontal = 14.dp, vertical = 8.dp),
    content = content,
)

/** A picture that lives on the computer: its place held while it comes, full screen on a tap. */
@Composable
private fun Picture(path: String, caption: String, sent: Boolean, client: VisionClient, modifier: Modifier, scale: ContentScale) {
    var full by remember { mutableStateOf(false) }
    var failed by remember(path) { mutableStateOf(false) }
    val picture by produceState(client.cachedPicture(path), path) {
        if (value == null) value = client.picture(path, sent).also { failed = it == null }
    }
    val shape = RoundedCornerShape(16.dp)
    val bitmap = picture
    if (bitmap == null) {
        val place = if (sent) modifier else Modifier.fillMaxWidth().aspectRatio(1.6f)
        Box(place.clip(shape).background(MaterialTheme.colorScheme.surfaceContainerHigh), Alignment.Center) {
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

@Composable
private fun rememberCopy(): (String) -> Unit {
    val clipboard = LocalClipboard.current
    val scope = rememberCoroutineScope()
    return { text -> scope.launch { clipboard.setClipEntry(ClipData.newPlainText("Vision", text).toClipEntry()) } }
}

@Composable
fun CopyButton(text: String, label: String) {
    val copy = rememberCopy()
    var copied by remember { mutableStateOf(false) }
    LaunchedEffect(copied) {
        if (copied) {
            delay(1500)
            copied = false
        }
    }
    IconButton({ copy(text); copied = true }) {
        Icon(
            if (copied) Icons.Check else Icons.Copy, if (copied) "Copied" else label, Modifier.size(16.dp),
            tint = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}
