package com.vision.remote.ui

import android.graphics.Bitmap
import androidx.compose.animation.core.Animatable
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.gestures.rememberTransformableState
import androidx.compose.foundation.gestures.transformable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.vision.remote.core.Message
import com.vision.remote.core.relative
import com.vision.remote.net.VisionClient
import java.time.ZonedDateTime
import kotlin.math.abs
import kotlinx.coroutines.launch

/** A picture or video to look at full screen. `sent`: it went up from a phone; `project`: whose Library it is in. */
data class Shot(val path: String, val sent: Boolean, val caption: String = "", val time: Double = 0.0, val video: Boolean = Message.isVideo(path), val project: String? = null)

/** Pictures and videos full screen: swipe through them, pinch or double-tap to look closer, tap to clear the buttons away, drag down to close. */
@Composable
fun Viewer(
    client: VisionClient, shots: List<Shot>, start: String, onClose: () -> Unit, onShare: (Shot) -> Unit, onCopyPath: ((Shot) -> Unit)? = null, onDelete: ((Shot) -> Unit)? = null,
) {
    if (shots.isEmpty()) return
    val pager = rememberPagerState(shots.indexOfFirst { it.path == start }.coerceAtLeast(0)) { shots.size }
    val scope = rememberCoroutineScope()
    var bare by remember { mutableStateOf(false) }
    var near by remember { mutableStateOf(false) }  // looked at up close: a drag moves the picture, not the page
    val pulled = remember { Animatable(0f) }
    val page = pager.currentPage.coerceIn(shots.indices)
    val shot = shots[page]
    val close by rememberUpdatedState(onClose)
    Dialog(onClose, DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        Box(
            Modifier.fillMaxSize().drawBehind { drawRect(Color.Black, alpha = (1 - abs(pulled.value) / size.height).coerceIn(0.3f, 1f)) }.pointerInput(near) {
                if (near) return@pointerInput
                fun settle() = scope.launch { pulled.animateTo(0f) }
                detectVerticalDragGestures(
                    onDragEnd = { if (abs(pulled.value) > 110.dp.toPx()) close() else settle() }, onDragCancel = { settle() },
                ) { change, by ->
                    change.consume()
                    scope.launch { pulled.snapTo(pulled.value + by) }
                }
            },
        ) {
            HorizontalPager(
                pager, Modifier.fillMaxSize().graphicsLayer { translationY = pulled.value }, userScrollEnabled = !near, key = { "$it ${shots.getOrNull(it)?.path}" },
            ) { i ->
                shots.getOrNull(i)?.let {
                    if (it.video) Film(client, it, i == page, bare) { bare = !bare } else Photo(client, it, i == page, { on -> near = on }) { bare = !bare }
                }
            }
            if (!bare && pulled.value == 0f) {
                Row(Modifier.fillMaxWidth().systemBarsPadding().padding(16.dp, 8.dp), Arrangement.spacedBy(10.dp), Alignment.CenterVertically) {
                    ViewerButton(Icons.Close, "Close", onClose)
                    Text(
                        if (shot.time > 0) relative(shot.time, ZonedDateTime.now()) else if (shots.size > 1) "${page + 1} of ${shots.size}" else "", Modifier.weight(1f),
                        Color.White, textAlign = TextAlign.Center, style = MaterialTheme.typography.labelLarge,
                    )
                    if (onCopyPath != null) ViewerButton(Icons.Copy, "Copy path") { onCopyPath(shot) }
                    ViewerButton(Icons.Share, "Share") { onShare(shot) }
                    if (onDelete != null) ViewerButton(Icons.Trash, "Delete") { onDelete(shot) }
                }
                if (shot.caption.isNotEmpty()) Text(
                    shot.caption,
                    Modifier.align(Alignment.BottomCenter).navigationBarsPadding().padding(bottom = if (shot.video) 64.dp else 0.dp).padding(16.dp)
                        .clip(RoundedCornerShape(18.dp)).background(Color(0x99000000)).padding(14.dp, 10.dp),
                    Color.White, textAlign = TextAlign.Center, maxLines = 3, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium,
                )
            }
            Toasts(Modifier.statusBarsPadding().padding(top = 52.dp), over = true)
        }
    }
}

@Composable
private fun ViewerButton(icon: ImageVector, label: String, onClick: () -> Unit) = Box(
    Modifier.press(onClick = onClick).size(42.dp).clip(CircleShape).background(Color(0x99303036)), Alignment.Center,
) { Icon(icon, label, Modifier.size(19.dp), tint = Color.White) }

/** What is to hand of a shot at once, then the picture itself; a video's is its first frame. */
@Composable
fun rememberShot(client: VisionClient, shot: Shot): Bitmap? {
    val picture by produceState(client.cachedPicture(shot.path), shot.path) {
        if (value != null) return@produceState
        value = client.thumbnail(shot.path, 1024)
        if (!shot.video || shot.sent) client.picture(shot.path, shot.sent)?.let { value = it }
    }
    return picture
}

@Composable
private fun Photo(client: VisionClient, shot: Shot, here: Boolean, onNear: (Boolean) -> Unit, onTap: () -> Unit) {
    val picture = rememberShot(client, shot)
    var room by remember { mutableStateOf(IntSize.Zero) }
    var scale by remember(here) { mutableFloatStateOf(1f) }
    var shift by remember(here) { mutableStateOf(Offset.Zero) }
    fun look(to: Float, by: Offset = Offset.Zero) {
        scale = to
        // Dragged no further than its own edge.
        val reach = Offset(room.width * (to - 1) / 2, room.height * (to - 1) / 2)
        shift = Offset((shift.x + by.x).coerceIn(-reach.x, reach.x), (shift.y + by.y).coerceIn(-reach.y, reach.y))
        if (here) onNear(to > 1f)
    }
    val fingers = rememberTransformableState { zoom, pan, _ -> look((scale * zoom).coerceIn(1f, 6f), pan) }
    Box(
        Modifier.fillMaxSize().onSizeChanged { room = it }
            .pointerInput(here) { detectTapGestures(onDoubleTap = { look(if (scale > 1f) 1f else 2.5f) }) { onTap() } }
            .transformable(fingers, canPan = { scale > 1f }),
        Alignment.Center,
    ) {
        val bitmap = picture ?: return@Box CircularProgressIndicator(Modifier.size(30.dp), color = Color.White, strokeWidth = 2.5.dp)
        Image(
            remember(bitmap) { bitmap.asImageBitmap() }, shot.caption.ifEmpty { "Picture" },
            Modifier.fillMaxSize().graphicsLayer {
                scaleX = scale
                scaleY = scale
                translationX = shift.x
                translationY = shift.y
            },
            contentScale = ContentScale.Fit,
        )
    }
}
