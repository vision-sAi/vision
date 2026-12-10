package com.vision.remote.ui

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts.OpenMultipleDocuments
import androidx.activity.result.contract.ActivityResultContracts.PickMultipleVisualMedia
import androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.toSize
import com.vision.remote.core.ChatsState
import com.vision.remote.core.Message
import com.vision.remote.net.Attachment
import com.vision.remote.net.Composer
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import kotlin.math.roundToInt

private val ROUND = RoundedCornerShape(26.dp)

@Composable
fun ComposerBar(composer: Composer, client: VisionClient, state: ChatsState, status: VisionClient.Status, picker: Picker, menu: AttachMenu) {
    val colours = MaterialTheme.colorScheme
    val busy = state.active?.busy == true
    val online = status.link == Link.Online
    val typing = remember { FocusRequester() }
    Column(
        Modifier.fillMaxWidth().onGloballyPositioned { picker.card = Rect(it.positionInRoot(), it.size.toSize()) }
            .dropShadow(ROUND, Shadow(18.dp, colours.primary, alpha = 0.24f))
            .dropShadow(ROUND, Shadow(20.dp, Color.Black, offset = DpOffset(0.dp, 8.dp), alpha = 0.10f))
            .clip(ROUND).background(colours.surfaceContainerHigh).border(1.dp, colours.primary.copy(alpha = 0.4f), ROUND)
            .clickable(null, null) { typing.requestFocus() }.padding(start = 12.dp, end = 12.dp, top = 12.dp, bottom = 9.dp),
    ) {
        if (composer.attachments.isNotEmpty()) Row(
            Modifier.horizontalScroll(rememberScrollState()).padding(start = 8.dp, end = 8.dp, top = 8.dp, bottom = 10.dp),
            Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
        ) { composer.attachments.forEach { Waiting(it) { composer.remove(it) } } }
        BasicTextField(
            composer.text, Modifier.fillMaxWidth().focusRequester(typing).padding(start = 8.dp, end = 8.dp, top = 6.dp, bottom = 10.dp),
            textStyle = MaterialTheme.typography.bodyLarge.copy(color = colours.onSurface),
            cursorBrush = SolidColor(colours.primary), lineLimits = TextFieldLineLimits.MultiLine(maxHeightInLines = 7),
            keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
            decorator = { field ->
                if (composer.text.text.isEmpty()) Text("Message Vision", color = LocalPanes.current.faint)
                field()
            },
        )
        Row(Modifier.fillMaxWidth().height(42.dp), verticalAlignment = Alignment.CenterVertically) {
            val touch = LocalHapticFeedback.current
            val shown by animateFloatAsState(if (menu.open) 0f else 1f, label = "plus")
            Box(
                Modifier.onGloballyPositioned { menu.plus = it.positionInRoot() + Offset(it.size.width / 2f, it.size.height / 2f) }
                    .press(online) {
                        touch.performHapticFeedback(HapticFeedbackType.ContextClick)
                        menu.open = true
                    }.size(40.dp).graphicsLayer { alpha = shown },
                Alignment.Center,
            ) { Icon(Icons.Add, "Attach", Modifier.size(29.dp), tint = if (online) colours.onSurface else colours.onSurfaceVariant) }
            Spacer(Modifier.width(4.dp))
            Pills(picker, state, enabled = online && !busy, Modifier.weight(1f))
            val chat = state.active
            if (online && chat != null && chat.contextWindow > 0) ContextGauge(chat.contextTokens, chat.contextWindow) {
                client.toast("${tokens(chat.contextTokens)} of ${tokens(chat.contextWindow)} tokens in context")
            }
            Spacer(Modifier.width(8.dp))
            // Mid-reply the button stops it, until there is something to send after it.
            when {
                composer.uploading -> Box(Modifier.size(38.dp), Alignment.Center) { CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.5.dp) }
                busy && !composer.canSend -> Disc(Icons.Stop, "Stop", colours.onSurface, colours.surface, 24) { client.talk.cancel() }
                composer.canSend -> Disc(Icons.Up, "Send", colours.primary, Color.White) {
                    touch.performHapticFeedback(HapticFeedbackType.ContextClick)
                    composer.send()
                }
                else -> Disc(Icons.Up, "Send", LocalPanes.current.fill, colours.onSurfaceVariant, enabled = false) {}
            }
        }
    }
}

@Composable
private fun Disc(icon: ImageVector, label: String, fill: Color, ink: Color, glyph: Int = 21, enabled: Boolean = true, onClick: () -> Unit) = Box(
    Modifier.press(enabled, onClick = onClick).size(38.dp).clip(CircleShape).background(fill), Alignment.Center,
) { Icon(icon, label, Modifier.size(glyph.dp), tint = ink) }

private fun tokens(n: Int): String = if (n >= 1_000_000) "${(n / 100_000) / 10.0}M" else if (n >= 1000) "${(n / 1000.0).roundToInt()}k" else "$n"

/** How full the chat's context is: orange from 70%, red from 90%. */
@Composable
private fun ContextGauge(used: Int, window: Int, onClick: () -> Unit) {
    val full = (used.toFloat() / window).coerceIn(0f, 1f)
    val percent = (full * 100).roundToInt()
    val panes = LocalPanes.current
    val tint = if (full >= 0.9f) panes.red else if (full >= 0.7f) panes.working else MaterialTheme.colorScheme.onSurfaceVariant
    Row(
        Modifier.press(label = "Say how many tokens", onClick = onClick).height(38.dp).clearAndSetSemantics { contentDescription = "Context $percent percent full" },
        Arrangement.spacedBy(5.dp), Alignment.CenterVertically,
    ) {
        Canvas(Modifier.size(17.dp).padding(1.25.dp)) {
            val line = Stroke(2.5.dp.toPx(), cap = StrokeCap.Round)
            drawCircle(panes.fill, style = line)
            drawArc(tint, -90f, 360 * full, false, style = line)
        }
        Text("$percent%", color = tint, style = MaterialTheme.typography.bodySmall)
    }
}

/** The "+" menu: shut, or grown out of its button over the composer. */
@Stable
class AttachMenu {
    var open by mutableStateOf(false)
    var plus by mutableStateOf(Offset.Zero)  // the button's middle, on the screen
}

@Composable
fun BoxScope.AttachCard(menu: AttachMenu, composer: Composer) {
    val photos = rememberLauncherForActivityResult(PickMultipleVisualMedia(10), composer::attach)
    val files = rememberLauncherForActivityResult(OpenMultipleDocuments(), composer::attach)
    val grown by animateFloatAsState(if (menu.open) 1f else 0f, if (menu.open) spring(0.78f, 420f) else spring(1f, 700f), label = "attach")
    BackHandler(menu.open) { menu.open = false }
    if (menu.open) Box(Modifier.fillMaxSize().clickable(null, null, onClickLabel = "Close") { menu.open = false })
    if (grown <= 0.01f) return
    val panes = LocalPanes.current
    val shape = RoundedCornerShape(30.dp)
    var origin by remember { mutableStateOf(Offset.Zero) }
    Box(Modifier.matchParentSize().onGloballyPositioned { origin = it.positionInRoot() }) {
        var height by remember { mutableIntStateOf(0) }
        var width by remember { mutableIntStateOf(0) }
        // Its corner sits where the composer's does, around the button it came from.
        val left = with(LocalDensity.current) { 34.dp.toPx() }
        Column(
            Modifier.offset { IntOffset((menu.plus.x - origin.x - left).roundToInt(), (menu.plus.y - origin.y + left * 0.88f - height).roundToInt()) }
                .onGloballyPositioned { height = it.size.height; width = it.size.width }
                .graphicsLayer {
                    transformOrigin = TransformOrigin(if (width > 0) left / width else 0f, if (height > 0) 1 - left * 0.88f / height else 1f)
                    scaleX = 0.15f + 0.85f * grown
                    scaleY = scaleX
                    alpha = (grown * 1.6f).coerceIn(0f, 1f)
                }
                .dropShadow(shape, Shadow(26.dp, Color.Black, offset = DpOffset(0.dp, 8.dp), alpha = 0.24f))
                .width(240.dp).clip(shape).background(panes.group).border(0.75.dp, panes.glassEdge, shape).padding(horizontal = 14.dp, vertical = 10.dp),
        ) {
            AttachRow(Icons.Photo, "Photos") {
                menu.open = false
                photos.launch(PickVisualMediaRequest(PickVisualMedia.ImageAndVideo))
            }
            AttachRow(Icons.Paperclip, "Files") {
                menu.open = false
                files.launch(arrayOf("*/*"))
            }
        }
    }
}

@Composable
private fun AttachRow(icon: ImageVector, label: String, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onClick).padding(horizontal = 6.dp, vertical = 9.dp),
    Arrangement.spacedBy(16.dp), Alignment.CenterVertically,
) {
    Box(Modifier.size(42.dp).clip(CircleShape).background(LocalPanes.current.fill), Alignment.Center) { Icon(icon, null, Modifier.size(21.dp)) }
    Text(label, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Normal))
}

/** One attachment in the composer: going up, or up and ready. */
@Composable
private fun Waiting(attachment: Attachment, onRemove: () -> Unit) = Box {
    val picture = attachment.picture
    if (attachment.isMedia) Box(Modifier.size(72.dp).clip(RoundedCornerShape(12.dp)).background(LocalPanes.current.fill), Alignment.Center) {
        if (picture != null) Image(remember(picture) { picture.asImageBitmap() }, attachment.name, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        else Icon(Icons.Photo, attachment.name)
    } else FileChip(attachment.name, Modifier.height(72.dp))
    if (attachment.path == null) CircularProgressIndicator(Modifier.align(Alignment.Center).size(24.dp), strokeWidth = 2.5.dp)
    Icon(
        Icons.Close, "Remove ${attachment.name}",
        Modifier.align(Alignment.TopEnd).offset(7.dp, (-7).dp).press(onClick = onRemove).size(22.dp).clip(CircleShape).background(Color(0xCC3A3A3C)).padding(5.5.dp),
        tint = Color.White,
    )
}

/** A file as a small card: its kind, then its name. */
@Composable
fun FileChip(name: String, modifier: Modifier = Modifier) = Row(
    modifier.clip(RoundedCornerShape(14.dp)).background(LocalPanes.current.fill).padding(horizontal = 10.dp, vertical = 8.dp),
    Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    val icon = if (Message.baseName(name).substringAfterLast('.', "").lowercase() in CODE) Icons.CodeFile else Icons.File
    Box(Modifier.size(38.dp).clip(RoundedCornerShape(10.dp)).background(LocalPanes.current.fill), Alignment.Center) { Icon(icon, null, Modifier.size(19.dp)) }
    Text(name, Modifier.widthIn(max = 150.dp), maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
}

private val CODE = setOf("swift", "py", "js", "ts", "json", "html", "css", "sh", "c", "cpp", "h", "rs", "go", "java", "kt", "rb", "yml", "yaml", "toml", "xml")
