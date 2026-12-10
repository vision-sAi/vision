package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.net.explain
import kotlinx.coroutines.launch
import java.io.IOException

/** A page that comes up over the chat. Its content gets a `close` that lets it slide away first. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Sheet(title: String, onClose: () -> Unit, done: String = "Done", content: @Composable ColumnScope.(close: () -> Unit) -> Unit) {
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val scope = rememberCoroutineScope()
    val panes = LocalPanes.current
    val close: () -> Unit = { scope.launch { sheet.hide() }.invokeOnCompletion { onClose() } }
    ModalBottomSheet(onClose, sheetState = sheet, containerColor = panes.sheet, shape = RoundedCornerShape(topStart = 36.dp, topEnd = 36.dp), dragHandle = null) {
        Box(Modifier.fillMaxWidth().padding(16.dp), Alignment.Center) {
            Text(title, Modifier.padding(horizontal = 84.dp).semantics { heading() }, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleSmall)
            Box(
                Modifier.align(Alignment.CenterEnd).press(onClick = close).height(42.dp).clip(CircleShape).background(panes.fill).padding(horizontal = 17.dp),
                Alignment.Center,
            ) { Text(done, color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.bodyLarge) }
        }
        Column(Modifier.fillMaxHeight(0.94f).fillMaxWidth()) { content(close) }
    }
}

/** Rows that belong together, on one rounded card. */
@Composable
fun Group(modifier: Modifier = Modifier, rows: @Composable ColumnScope.() -> Unit) =
    Column(modifier.fillMaxWidth().clip(RoundedCornerShape(26.dp)).background(LocalPanes.current.group), content = rows)

/** The line between two rows of a group; `inset` clears their icons. */
@Composable
fun Between(inset: Boolean = true) = HorizontalDivider(Modifier.padding(start = if (inset) 61.dp else 16.dp, end = 16.dp), 0.75.dp, LocalPanes.current.line)

@Composable
fun Tile(icon: ImageVector, colour: Color) = Box(Modifier.size(29.dp).clip(RoundedCornerShape(7.dp)).background(colour), Alignment.Center) {
    Icon(icon, null, Modifier.size(18.dp), tint = Color.White)
}

/** Something asked of the computer for a page: on its way, here, or failed with why. Asked again, the last answer stays up meanwhile. */
@Stable
class Load<T : Any>(private val get: suspend () -> T) {
    var value by mutableStateOf<T?>(null)
    var failed by mutableStateOf<String?>(null)
        private set

    suspend fun run() = try {
        value = get()
        failed = null
    } catch (e: IOException) {
        failed = explain(e)
    }
}

@Composable
fun <T : Any> rememberLoad(vararg keys: Any?, get: suspend () -> T): Load<T> {
    val load = remember(*keys) { Load(get) }
    LaunchedEffect(load) { load.run() }
    return load
}

/** `content` once there is something to show; until then a spinner, or why not and another go. */
@Composable
fun <T : Any> Loaded(load: Load<T>, modifier: Modifier = Modifier, content: @Composable (T) -> Unit) {
    val value = load.value
    if (value != null) return content(value)
    val scope = rememberCoroutineScope()
    Column(modifier.fillMaxSize().padding(32.dp), Arrangement.spacedBy(10.dp, Alignment.CenterVertically), Alignment.CenterHorizontally) {
        val failed = load.failed
        if (failed == null) return@Column CircularProgressIndicator(Modifier.size(26.dp), strokeWidth = 2.5.dp)
        Text(failed.replace("`", ""), textAlign = TextAlign.Center, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
        TextButton({ scope.launch { load.run() } }) { Text("Try again") }
    }
}

/** What a page says when it has nothing. */
@Composable
fun Nothing(title: String, detail: String = "") =
    Column(Modifier.fillMaxWidth().padding(32.dp, 56.dp), Arrangement.spacedBy(6.dp), Alignment.CenterHorizontally) {
        Text(title, style = MaterialTheme.typography.titleSmall, textAlign = TextAlign.Center)
        if (detail.isNotEmpty()) Text(detail, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium, textAlign = TextAlign.Center)
    }

/** One of a few to pick from, in a row of them. */
@Composable
fun Chip(words: String, picked: Boolean, onClick: () -> Unit) {
    val colours = MaterialTheme.colorScheme
    Row(
        Modifier.press(onClick = onClick).height(34.dp).clip(CircleShape).background(if (picked) colours.primary else LocalPanes.current.fill).padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) { Text(words, color = if (picked) colours.onPrimary else colours.onSurface, style = MaterialTheme.typography.labelMedium) }
}
