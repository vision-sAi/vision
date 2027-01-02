package com.vision.remote.ui

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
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
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.vision.remote.core.AnsweredForm
import com.vision.remote.core.Message
import com.vision.remote.core.ReplyPart
import com.vision.remote.core.Role
import com.vision.remote.core.replyParts
import com.vision.remote.core.took
import com.vision.remote.net.VisionClient
import kotlinx.coroutines.delay

/** What can be asked again in the chat on screen: your words reworded (`edit`, where that can be done), or the question behind a reply as it was. */
class Again(val edit: ((Message) -> Unit)?, val canRetry: (Message) -> Boolean, val retry: (Message) -> Unit)

val LocalAgain = staticCompositionLocalOf<Again?> { null }

@Composable
fun MessageRow(message: Message, client: VisionClient) {
    when (message.role) {
        Role.User -> UserTurn(message, client)
        Role.Assistant -> if (message.cards.isEmpty()) Reply(message, client) else Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Reply(message, client)
            ConductorCards(message.cards, client)  // as wide as the chat: the reply leaves room at the right
        }
        Role.Note -> if (message.updates.isNotEmpty()) JobNews(message.updates, client) else Text(
            message.text, Modifier.fillMaxWidth().padding(horizontal = 24.dp), textAlign = TextAlign.Center,
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Role.Shell -> ShellRow(message)
    }
}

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
    val again = LocalAgain.current
    var menu by remember { mutableStateOf(false) }
    var selecting by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().padding(start = 48.dp), Arrangement.spacedBy(6.dp), Alignment.End) {
        if (message.imagePaths.isNotEmpty()) Shots(client, message.imagePaths.map { Shot(it, sent = true) }, 6.dp) { shot, open ->
            Picture(shot, client, Modifier.size(if (message.imagePaths.size == 1) 200.dp else 120.dp), ContentScale.Crop, open)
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
                again?.edit?.let { edit ->
                    Choice("Edit", Icons.Edit) {
                        menu = false
                        edit(message)
                    }
                }
                Choice("Select text", Icons.Select) {
                    menu = false
                    selecting = true
                }
                Choice("Share", Icons.Share) {
                    menu = false
                    share(message.text)
                }
            }
        }
    }
    if (selecting) Sheet("Select text", { selecting = false }) {
        PageBody {
            SelectionContainer { Text(message.text.trim(), Modifier.fillMaxWidth().padding(8.dp), style = MaterialTheme.typography.bodyLarge) }
            Note("Hold a word to start, then drag the ends.")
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
    var viewing by remember { mutableStateOf<String?>(null) }
    Column(Modifier.fillMaxWidth().padding(end = 8.dp), Arrangement.spacedBy(12.dp)) {
        for (part in parts) when (part) {
            is ReplyPart.Prose ->
                if (message.isError && part === parts.last()) Text(part.text, color = LocalPanes.current.red)
                else Markdown(part.text)
            is ReplyPart.Picture -> Picture(Shot(part.path, sent = false, part.caption), client, Modifier.fillMaxWidth().heightIn(max = 420.dp), ContentScale.Fit) { viewing = part.path }
            is ReplyPart.Answered -> Answered(part.form)
            is ReplyPart.Agents -> Agents(part.rows, client)
            is ReplyPart.Plan -> PlanCard(part.text)
            is ReplyPart.Tools -> Tools(part.rows)
        }
        if (message.streaming && !message.held) Working(message) else Footer(message)
    }
    viewing?.let { start ->
        Look(client, parts.filterIsInstance<ReplyPart.Picture>().map { Shot(it.path, sent = false, it.caption) }, start) { viewing = null }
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
    // A reply whose agents are still at it is finished itself: its clock stands where it ended.
    val lasted = message.durationMs ?: if (message.held) message.startedAt?.let { (message.pausedAt ?: it) - it } else null
    if (lasted == null && message.text.isBlank()) return
    val share = rememberShare()
    val again = LocalAgain.current
    Row(verticalAlignment = Alignment.CenterVertically) {
        lasted?.let {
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
        if (again != null && remember(message.id) { again.canRetry(message) }) QuietButton(Icons.Retry, "Send it again") { again.retry(message) }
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

/** A plan a reply proposed, set apart from the words around it in plan mode's green. */
@Composable
private fun PlanCard(text: String) {
    val green = LocalPanes.current.green
    val shape = RoundedCornerShape(16.dp)
    Column(
        Modifier.fillMaxWidth().clip(shape).background(green.copy(alpha = 0.07f)).border(1.dp, green.copy(alpha = 0.35f), shape).padding(14.dp), Arrangement.spacedBy(8.dp),
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(7.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Plan, null, Modifier.size(16.dp), tint = green)
            Text("Plan", color = green, style = MaterialTheme.typography.labelLarge)
        }
        Markdown(text)
    }
}

/** Pictures side by side; a tap on one opens them all full screen, from there. */
@Composable
fun Shots(client: VisionClient, shots: List<Shot>, gap: Dp = 10.dp, each: @Composable (Shot, open: () -> Unit) -> Unit) {
    var viewing by remember { mutableStateOf<String?>(null) }
    Row(Modifier.horizontalScroll(rememberScrollState()), Arrangement.spacedBy(gap)) { for (shot in shots) each(shot) { viewing = shot.path } }
    viewing?.let { Look(client, shots, it) { viewing = null } }
}

/** Full screen from a chat, where one can also be given to another app. */
@Composable
private fun Look(client: VisionClient, shots: List<Shot>, start: String, onClose: () -> Unit) {
    val context = LocalContext.current
    val doer = rememberDoer(client)
    Viewer(client, shots, start, onClose, { shot ->
        doer.run { hand(context, kept(context, shot.path, Message.baseName(shot.path)) { client.save(shot.path, shot.sent, it) }, share = true, client) }
    })
}

/** A picture that lives on the computer: its place held while it comes. A video is its first frame, with a play button. */
@Composable
fun Picture(shot: Shot, client: VisionClient, modifier: Modifier, scale: ContentScale, onOpen: () -> Unit) {
    var failed by remember(shot.path) { mutableStateOf(false) }
    val picture by produceState(client.cachedPicture(shot.path), shot.path) {
        if (value == null) value = client.picture(shot.path, shot.sent).also { failed = it == null }
    }
    val shape = RoundedCornerShape(16.dp)
    val bitmap = picture
    val play = @Composable { Icon(Icons.Play, null, Modifier.size(40.dp).clip(CircleShape).background(Color(0x99000000)).padding(8.dp), tint = Color.White) }
    if (bitmap == null) {
        val place = if (shot.sent) modifier else Modifier.fillMaxWidth().aspectRatio(1.6f)
        Box(place.clip(shape).background(LocalPanes.current.fill).clickable(shot.video, "Open", onClick = onOpen), Alignment.Center) {
            if (shot.video && failed) play()  // no still of it, and it plays all the same
            else if (failed) Text(shot.caption.ifEmpty { Message.fileName(shot.path) }, Modifier.padding(12.dp), style = MaterialTheme.typography.bodySmall)
            else CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
        }
        return
    }
    val image = remember(bitmap) { bitmap.asImageBitmap() }
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Box(contentAlignment = Alignment.Center) {
            Image(image, shot.caption.ifEmpty { if (shot.video) "Video" else "Picture" }, modifier.clip(shape).clickable(onClickLabel = "Open", onClick = onOpen), contentScale = scale)
            if (shot.video) play()
        }
        if (shot.caption.isNotEmpty()) Text(shot.caption, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
