package com.vision.remote.ui

import androidx.compose.ui.semantics.heading
import com.vision.remote.core.byDate
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.text.format.Formatter
import android.webkit.MimeTypeMap
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.rememberTransformableState
import androidx.compose.foundation.gestures.transformable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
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
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.content.FileProvider
import com.vision.remote.core.LibraryItem
import com.vision.remote.core.relative
import com.vision.remote.net.VisionClient
import java.io.File
import java.time.ZonedDateTime

private enum class Shelf(val title: String, val empty: String) {
    Vision("From Vision", "Pictures Vision shows you land here."),
    You("From you", "Photos and videos you send land here."),
    Files("Files", "Files you send Vision land here."),
    Threads("From threads", "What its threads make for you to look at lands here.");

    fun holds(item: LibraryItem) = when (this) {
        Vision -> item.source == "vision" && item.kind != "file"
        You -> item.source == "you" && item.kind != "file"
        Files -> item.kind == "file" && item.source != "thread"
        Threads -> item.source == "thread"
    }
}

/** Every picture Vision has shown and everything sent from a phone, kept on the computer. Hold one to pick several.
 *  `project`: only what one project has, and what its threads made. */
@Composable
fun LibraryPage(client: VisionClient, project: String? = null) {
    val load = rememberLoad(client, project) { client.library(project) }
    val doer = rememberDoer(client)
    val context = LocalContext.current
    var shelf by remember { mutableStateOf(if (project == null) Shelf.Vision else Shelf.Threads) }
    var picked by remember { mutableStateOf(emptySet<String>()) }
    var viewing by remember { mutableStateOf<LibraryItem?>(null) }
    var deleting by remember { mutableStateOf(emptySet<String>()) }
    var fetching by remember { mutableStateOf("") }
    fun fetch(item: LibraryItem, share: Boolean) = doer.run {
        fetching = item.path
        try { hand(context, client.fetched(context, item, project), share, client) } finally { fetching = "" }
    }
    fun toggle(item: LibraryItem) { picked = if (item.path in picked) picked - item.path else picked + item.path }
    BackHandler(picked.isNotEmpty()) { picked = emptySet() }
    Loaded(load) { all ->
        val shown = all.filter(shelf::holds)
        Box(Modifier.fillMaxSize()) {
            LazyVerticalGrid(
                GridCells.Adaptive(108.dp), Modifier.fillMaxSize(),
                contentPadding = PaddingValues(start = 12.dp, end = 12.dp, bottom = 84.dp + WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()),
                verticalArrangement = Arrangement.spacedBy(4.dp), horizontalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                item("shelves", { GridItemSpan(maxLineSpan) }) {
                    Row(Modifier.horizontalScroll(rememberScrollState()).padding(4.dp, 4.dp, 4.dp, 4.dp), Arrangement.spacedBy(8.dp)) {
                        val shelves = if (project == null) Shelf.entries - Shelf.Threads else listOf(Shelf.Threads) + (Shelf.entries - Shelf.Threads)
                        for (s in shelves) Chip(s.title, shelf == s) {
                            shelf = s
                            picked = emptySet()
                        }
                    }
                }
                if (shown.isEmpty()) item("none", { GridItemSpan(maxLineSpan) }) { Nothing("Nothing here yet", shelf.empty) }
                val (files, pictures) = shown.partition { it.kind == "file" }
                items(files, { it.path }, { GridItemSpan(maxLineSpan) }) { item ->
                    FileRow(item, item.path in picked, fetching == item.path, { toggle(item) }, { fetch(item, share = true) }) {
                        if (picked.isNotEmpty()) toggle(item) else fetch(item, share = false)
                    }
                }
                for ((title, group) in byDate(pictures, ZonedDateTime.now())) {
                    item("day $title", { GridItemSpan(maxLineSpan) }) {
                        Text(
                            title, Modifier.padding(start = 4.dp, top = 14.dp, bottom = 4.dp).semantics { heading() }, MaterialTheme.colorScheme.onSurfaceVariant,
                            style = MaterialTheme.typography.labelLarge,
                        )
                    }
                    items(group, { it.path }) { item ->
                        Thumb(client, item, item.path in picked, fetching == item.path, { toggle(item) }) {
                            if (picked.isNotEmpty()) toggle(item) else if (item.kind == "video") fetch(item, share = false) else viewing = item
                        }
                    }
                }
            }
            if (picked.isNotEmpty()) Picked(picked.size, doer.busy, { picked = emptySet() }) { deleting = picked }
        }
        viewing?.let { start ->
            Viewer(client, shown.filter { it.kind == "image" }, start, { viewing = null }, { fetch(it, share = true) }) { deleting = setOf(it.path) }
        }
        if (deleting.isNotEmpty()) {
            val doomed = deleting
            val one = doomed.size == 1
            // A thread's files belong to the project's folder.
            val made = all.filter { it.path in doomed }.all { it.source == "thread" }
            Confirm(
                if (made) "Take ${if (one) "this" else "${doomed.size} items"} off the list?" else if (one) "Delete this?" else "Delete ${doomed.size} items?",
                if (made) "The files stay in the project's folder." else if (one) "It's deleted from the computer too." else "They're deleted from the computer too.",
                if (made) "Remove" else "Delete", onClose = { deleting = emptySet() },
            ) {
                doer.run {
                    val gone = client.deleteFromLibrary(doomed.toList(), project)
                    load.value = all.filterNot { it.path in gone }
                    picked = picked - gone
                    if (shown.none { it.kind == "image" && it.path !in gone }) viewing = null
                    if (gone.size < doomed.size) client.toast(if (one) "It wasn't in the Library any more." else "${doomed.size - gone.size} weren't in the Library any more.")
                }
            }
        }
    }
}

/** Fetched into the phone's cache, where what is a day old is cleared out. */
private suspend fun VisionClient.fetched(context: Context, item: LibraryItem, project: String?): File {
    val kept = File(context.cacheDir, "library")
    kept.listFiles()?.filter { System.currentTimeMillis() - it.lastModified() > 86_400_000 }?.forEach(File::deleteRecursively)
    val name = item.name.replace(Regex("""[/\\:*?"<>|]"""), "_").takeIf { it.trim('.').isNotBlank() } ?: "file"
    val to = File(File(kept, Integer.toHexString(item.path.hashCode())).apply { mkdirs() }, name)
    download(item.path, to, project)
    return to
}

/** Give a file to another app: the one that opens its kind, or one picked to send it with. */
private fun hand(context: Context, file: File, share: Boolean, client: VisionClient) {
    val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", file)
    val type = MimeTypeMap.getSingleton().getMimeTypeFromExtension(file.extension.lowercase()) ?: "application/octet-stream"
    val intent = if (share) Intent.createChooser(
        Intent(Intent.ACTION_SEND).setType(type).putExtra(Intent.EXTRA_STREAM, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), null,
    ) else Intent(Intent.ACTION_VIEW).setDataAndType(uri, type).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    try { context.startActivity(intent) } catch (_: ActivityNotFoundException) { client.toast("No app on this phone opens that. Share it instead.") }
}

@Composable
private fun Thumb(client: VisionClient, item: LibraryItem, picked: Boolean, fetching: Boolean, onHold: () -> Unit, onTap: () -> Unit) {
    val picture by produceState<Bitmap?>(null, item.path) { value = client.thumbnail(item.path) }
    val says = item.caption.ifEmpty { if (item.kind == "video") "Video" else "Picture" }
    Box(
        Modifier.aspectRatio(1f).clip(RoundedCornerShape(10.dp)).background(LocalPanes.current.fill)
            .combinedClickable(onLongClickLabel = "Pick", onLongClick = onHold, onClickLabel = "Open", onClick = onTap).semantics { selected = picked },
        Alignment.Center,
    ) {
        picture?.let { bitmap -> Image(remember(bitmap) { bitmap.asImageBitmap() }, says, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
        if (item.kind == "video") Icon(
            Icons.Play, null, Modifier.size(34.dp).clip(CircleShape).background(Color(0x99000000)).padding(7.dp), tint = Color.White,
        )
        if (fetching) CircularProgressIndicator(Modifier.size(34.dp), color = Color.White, strokeWidth = 2.5.dp)
        if (picked) Mark(Modifier.align(Alignment.BottomEnd).padding(6.dp))
    }
}

@Composable
private fun Mark(modifier: Modifier) =
    Icon(Icons.Check, "Picked", modifier.size(24.dp).clip(CircleShape).background(MaterialTheme.colorScheme.primary).padding(5.dp), tint = Color.White)

@Composable
private fun FileRow(item: LibraryItem, picked: Boolean, fetching: Boolean, onHold: () -> Unit, onShare: () -> Unit, onTap: () -> Unit) = Row(
    Modifier.fillMaxWidth().combinedClickable(onLongClickLabel = "Pick", onLongClick = onHold, onClickLabel = "Open", onClick = onTap)
        .semantics { selected = picked }.padding(16.dp, 9.dp),
    Arrangement.spacedBy(14.dp), Alignment.CenterVertically,
) {
    Box(Modifier.size(40.dp).clip(RoundedCornerShape(10.dp)).background(LocalPanes.current.fill), Alignment.Center) {
        if (picked) Mark(Modifier) else Icon(Icons.File, null, Modifier.size(20.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    Column(Modifier.weight(1f)) {
        Text(item.name, maxLines = 1, overflow = TextOverflow.MiddleEllipsis, style = MaterialTheme.typography.bodyLarge)
        Text(
            "${Formatter.formatShortFileSize(LocalContext.current, item.size)} · ${relative(item.time, ZonedDateTime.now())}",
            color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
        )
    }
    if (fetching) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp) else QuietButton(Icons.Share, "Share ${item.name}", onClick = onShare)
}

@Composable
private fun BoxScope.Picked(count: Int, busy: Boolean, onCancel: () -> Unit, onDelete: () -> Unit) = Row(
    Modifier.align(Alignment.BottomCenter).fillMaxWidth().navigationBarsPadding().padding(16.dp, 10.dp), Arrangement.SpaceBetween, Alignment.CenterVertically,
) {
    GlassButton(Icons.Close, "Pick none", glyph = 18.dp, onClick = onCancel)
    Capsule("$count picked")
    GlassButton(Icons.Trash, "Delete", enabled = !busy, onClick = onDelete)
}

/** Pictures full screen: swipe through them, pinch or double-tap to look closer, tap to clear the buttons away. */
@Composable
private fun Viewer(
    client: VisionClient, items: List<LibraryItem>, start: LibraryItem, onClose: () -> Unit, onShare: (LibraryItem) -> Unit, onDelete: (LibraryItem) -> Unit,
) {
    if (items.isEmpty()) return
    val pager = rememberPagerState(items.indexOfFirst { it.path == start.path }.coerceAtLeast(0)) { items.size }
    var bare by remember { mutableStateOf(false) }
    var near by remember { mutableStateOf(false) }  // looked at up close: a drag moves the picture, not the page
    val item = items[pager.currentPage.coerceIn(items.indices)]
    Dialog(onClose, DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            HorizontalPager(pager, Modifier.fillMaxSize(), userScrollEnabled = !near, key = { items.getOrNull(it)?.path ?: it }) { i ->
                items.getOrNull(i)?.let { Photo(client, it, i == pager.currentPage, { on -> near = on }) { bare = !bare } }
            }
            if (!bare) {
                Row(Modifier.fillMaxWidth().systemBarsPadding().padding(16.dp, 8.dp), Arrangement.spacedBy(10.dp), Alignment.CenterVertically) {
                    ViewerButton(Icons.Close, "Close", onClose)
                    Text(
                        relative(item.time, ZonedDateTime.now()), Modifier.weight(1f), Color.White, textAlign = TextAlign.Center,
                        style = MaterialTheme.typography.labelLarge,
                    )
                    ViewerButton(Icons.Share, "Share") { onShare(item) }
                    ViewerButton(Icons.Trash, "Delete") { onDelete(item) }
                }
                if (item.caption.isNotEmpty()) Text(
                    item.caption,
                    Modifier.align(Alignment.BottomCenter).navigationBarsPadding().padding(16.dp).clip(RoundedCornerShape(18.dp))
                        .background(Color(0x99000000)).padding(14.dp, 10.dp),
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

/** Its thumbnail at once, then the picture itself. */
@Composable
private fun Photo(client: VisionClient, item: LibraryItem, here: Boolean, onNear: (Boolean) -> Unit, onTap: () -> Unit) {
    val picture by produceState<Bitmap?>(null, item.path) {
        value = client.thumbnail(item.path, 1024)
        client.picture(item.path, sent = item.source == "you")?.let { value = it }
    }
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
            remember(bitmap) { bitmap.asImageBitmap() }, item.caption.ifEmpty { "Picture" },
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
