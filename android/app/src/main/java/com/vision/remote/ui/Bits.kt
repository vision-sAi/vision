package com.vision.remote.ui

import androidx.compose.ui.semantics.disabled
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.clearAndSetSemantics
import android.content.ClipData
import android.content.Intent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalClipboard
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.toClipEntry
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.channels.ReceiveChannel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.launch

/** A tap that answers by sinking a little under the finger, in place of Material's ripple. */
@Composable
fun Modifier.press(enabled: Boolean = true, label: String? = null, sink: Float = 0.94f, onClick: () -> Unit): Modifier {
    val touches = remember { MutableInteractionSource() }
    val held by touches.collectIsPressedAsState()
    val depth by animateFloatAsState(if (held) 1f else 0f, tween(if (held) 60 else 180), label = "press")
    return graphicsLayer {
        val scale = 1 - (1 - sink) * depth
        scaleX = scale
        scaleY = scale
        alpha = 1 - 0.3f * depth
    }.clickable(touches, null, enabled, label, Role.Button, onClick)
}

/** A round button floating over the chat. */
@Composable
fun GlassButton(icon: ImageVector, label: String, enabled: Boolean = true, size: Dp = 46.dp, glyph: Dp = 22.dp, badge: Color? = null, onClick: () -> Unit) =
    Glass(label, enabled, size, onClick) {
        Icon(icon, null, Modifier.size(glyph), tint = MaterialTheme.colorScheme.primary.copy(alpha = if (enabled) 1f else 0.4f))
        if (badge != null) Box(Modifier.align(Alignment.TopEnd).padding(top = 9.dp, end = 8.dp).size(8.dp).clip(CircleShape).background(badge))
    }

/** …with anything on it. */
@Composable
fun Glass(label: String, enabled: Boolean = true, size: Dp = 46.dp, onClick: () -> Unit, face: @Composable BoxScope.() -> Unit) {
    val panes = LocalPanes.current
    Box(
        Modifier.press(enabled, label, sink = 0.92f, onClick = onClick)
            .dropShadow(CircleShape, Shadow(10.dp, Color.Black, offset = DpOffset(0.dp, 3.dp), alpha = 0.12f))
            .size(size).clip(CircleShape).background(panes.glass).border(0.75.dp, panes.glassEdge, CircleShape)
            .clearAndSetSemantics { contentDescription = label; role = Role.Button; if (!enabled) disabled() },
        Alignment.Center, content = face,
    )
}

/** The button a page is about, across its width. */
@Composable
fun BigButton(label: String, icon: ImageVector? = null, enabled: Boolean = true, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(enabled, sink = 0.98f, onClick = onClick).height(52.dp).clip(CircleShape)
        .background(if (enabled) MaterialTheme.colorScheme.primary else LocalPanes.current.fill),
    Arrangement.spacedBy(10.dp, Alignment.CenterHorizontally), Alignment.CenterVertically,
) {
    val ink = if (enabled) Color.White else MaterialTheme.colorScheme.onSurfaceVariant
    if (icon != null) Icon(icon, null, Modifier.size(20.dp), tint = ink)
    Text(label, color = ink, style = MaterialTheme.typography.titleSmall)
}

/** The menu a held row or bubble opens. */
@Composable
fun Choices(open: Boolean, onClose: () -> Unit, rows: @Composable ColumnScope.() -> Unit) = DropdownMenu(
    open, onClose, shape = RoundedCornerShape(20.dp), containerColor = LocalPanes.current.group, tonalElevation = 0.dp, shadowElevation = 12.dp,
    content = rows,
)

/** One of them. `room`: others have an icon, so without one its name still lines up with theirs. */
@Composable
fun Choice(label: String, icon: ImageVector?, danger: Boolean = false, room: Boolean = false, onClick: () -> Unit) {
    val ink = if (danger) LocalPanes.current.red else MaterialTheme.colorScheme.onSurface
    DropdownMenuItem(
        { Text(label, color = ink) }, onClick, leadingIcon = if (icon == null && !room) null else { { if (icon != null) Icon(icon, null, Modifier.size(19.dp), tint = ink) else Spacer(Modifier.size(19.dp)) } },
    )
}

/** Lines from the app, one at a time: a capsule that drops in from the top and goes by itself. */
@Composable
fun BoxScope.Toasts(modifier: Modifier = Modifier, over: Boolean = false) {
    val toasts = LocalToasts.current
    if (over) DisposableEffect(toasts) {
        toasts.covers += 1
        onDispose { toasts.covers -= 1 }
    }
    AnimatedVisibility(
        toasts.shown && over == toasts.covers > 0, modifier.align(Alignment.TopCenter), enter = slideInVertically { -it } + fadeIn(), exit = slideOutVertically { -it } + fadeOut(),
    ) { Capsule(toasts.line, Modifier.padding(horizontal = 24.dp, vertical = 8.dp)) }
}

/** The line showing now. A sheet is a window over the app's, so while one is up it shows the line in the app's place. */
@Stable
class ToastLines {
    var line by mutableStateOf("")
        private set
    var shown by mutableStateOf(false)
        private set
    var covers by mutableIntStateOf(0)

    suspend fun play(lines: ReceiveChannel<String>) = lines.receiveAsFlow().collectLatest {
        line = it
        shown = true
        delay(maxOf(3000L, it.length * 60L))
        shown = false
    }
}

val LocalToasts = staticCompositionLocalOf { ToastLines() }

@Composable
fun Capsule(words: String, modifier: Modifier = Modifier) {
    val panes = LocalPanes.current
    val shape = RoundedCornerShape(20.dp)
    Text(
        words, modifier.dropShadow(shape, Shadow(14.dp, Color.Black, offset = DpOffset(0.dp, 4.dp), alpha = 0.16f)).clip(shape)
            .background(panes.glass.copy(alpha = 0.97f)).border(0.75.dp, panes.glassEdge, shape).padding(horizontal = 16.dp, vertical = 9.dp),
        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurface,
    )
}

/** One line with a soft band of light crossing it for as long as its work runs. */
@Composable
fun ScanText(text: String, scanning: Boolean, style: TextStyle, color: Color, modifier: Modifier = Modifier) {
    if (!scanning) return Text(text, modifier, color, style = style, maxLines = 1, overflow = TextOverflow.MiddleEllipsis)
    val sweep = rememberInfiniteTransition(label = "scan").animateFloat(0f, 1f, infiniteRepeatable(tween(1600, easing = LinearEasing)), "sweep")
    Text(
        text,
        modifier.graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }.drawWithContent {
            drawContent()
            val band = 0.22f * size.width
            val middle = -band + sweep.value * (size.width + 2 * band)
            drawRect(
                Brush.horizontalGradient(listOf(Color(0x80000000), Color.Black, Color(0x80000000)), middle - band, middle + band),
                blendMode = BlendMode.DstIn,
            )
        },
        color, style = style, maxLines = 1, overflow = TextOverflow.MiddleEllipsis,
    )
}

@Composable
fun rememberCopy(): (String) -> Unit {
    val clipboard = LocalClipboard.current
    val scope = rememberCoroutineScope()
    return { text -> scope.launch { clipboard.setClipEntry(ClipData.newPlainText("Vision", text).toClipEntry()) } }
}

@Composable
fun rememberShare(): (String) -> Unit {
    val context = LocalContext.current
    return { text ->
        context.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text), null))
    }
}

/** A small quiet button under a reply or on a code block. */
@Composable
fun QuietButton(icon: ImageVector, label: String, glyph: Dp = 16.dp, onClick: () -> Unit) = Box(
    Modifier.press(onClick = onClick).size(36.dp, 32.dp), Alignment.Center,
) { Icon(icon, label, Modifier.size(glyph), tint = LocalPanes.current.faint) }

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
    QuietButton(if (copied) Icons.Check else Icons.Copy, if (copied) "Copied" else label) {
        copy(text)
        copied = true
    }
}
