package com.vision.remote.ui

import android.text.format.DateFormat
import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TimePicker
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.material3.rememberTimePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import com.vision.remote.net.VisionClient
import com.vision.remote.net.explain
import java.io.IOException
import java.time.LocalTime
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

/** A page that comes up over the chat. Its content gets a `close` that lets it slide away first. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Sheet(title: String, onClose: () -> Unit, done: String = "Done", onBack: (() -> Unit)? = null, content: @Composable ColumnScope.(close: () -> Unit) -> Unit) {
    val sheet = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val scope = rememberCoroutineScope()
    val panes = LocalPanes.current
    val close: () -> Unit = { scope.launch { sheet.hide() }.invokeOnCompletion { onClose() } }
    ModalBottomSheet(onClose, sheetState = sheet, containerColor = panes.sheet, shape = RoundedCornerShape(topStart = 36.dp, topEnd = 36.dp), dragHandle = null) {
        Box(Modifier.fillMaxWidth().padding(16.dp), Alignment.Center) {
            Text(title, Modifier.padding(horizontal = 84.dp).semantics { heading() }, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleSmall)
            if (onBack != null) Box(
                Modifier.align(Alignment.CenterStart).press(onClick = onBack).size(42.dp).clip(CircleShape).background(panes.fill), Alignment.Center,
            ) { Icon(Icons.Back, "Back", Modifier.padding(end = 2.dp).size(20.dp), tint = MaterialTheme.colorScheme.primary) }
            Box(
                Modifier.align(Alignment.CenterEnd).press(onClick = close).height(42.dp).clip(CircleShape).background(panes.fill).padding(horizontal = 17.dp),
                Alignment.Center,
            ) { Text(done, color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.bodyLarge) }
        }
        BackHandler(onBack != null) { onBack?.invoke() }
        Box {
            Column(Modifier.fillMaxHeight(0.94f).fillMaxWidth()) { content(close) }
            Toasts(over = true)
        }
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
fun Tile(icon: ImageVector, colour: Color) = Box(
    Modifier.size(29.dp).clip(RoundedCornerShape(7.dp)).background(Brush.verticalGradient(listOf(lerp(colour, Color.White, 0.2f), colour))),
    Alignment.Center,
) {
    Icon(icon, null, Modifier.size(18.dp), tint = Color.White)
}

/** Something asked of the computer for a page: on its way, here, or failed with why. Asked again, the last answer stays up meanwhile. */
@Stable
class Load<T : Any>(private val why: (IOException) -> String = ::explain, private val get: suspend () -> T) {
    var value by mutableStateOf<T?>(null)
    var failed by mutableStateOf<String?>(null)
        private set

    suspend fun run() = try {
        value = get()
        failed = null
    } catch (e: IOException) {
        failed = why(e)
    }
}

@Composable
fun <T : Any> rememberLoad(vararg keys: Any?, get: suspend () -> T): Load<T> {
    val load = remember(*keys) { Load(get = get) }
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
fun Chip(words: String, picked: Boolean, enabled: Boolean = true, onClick: () -> Unit) {
    val colours = MaterialTheme.colorScheme
    Row(
        Modifier.alpha(if (enabled) 1f else 0.5f).press(enabled, onClick = onClick).height(34.dp).clip(CircleShape).background(if (picked) colours.primary else LocalPanes.current.fill).padding(horizontal = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) { Text(words, color = if (picked) colours.onPrimary else colours.onSurface, style = MaterialTheme.typography.labelMedium) }
}

/** A page of groups that scrolls. */
@Composable
fun PageBody(gap: Dp = 12.dp, content: @Composable ColumnScope.() -> Unit) = Column(
    Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().navigationBarsPadding().padding(horizontal = 16.dp).padding(bottom = 24.dp),
    Arrangement.spacedBy(gap), content = content,
)

/** Words under a group, about it. */
@Composable
fun Note(words: String) = Text(
    words, Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
)

/** A row that leads somewhere: its tile, its name, what it is set to, and which way it goes. */
@Composable
fun PageRow(
    icon: ImageVector, colour: Color, label: String, value: String = "", enabled: Boolean = true, way: ImageVector? = Icons.Right, onClick: () -> Unit,
) = Row(
    Modifier.fillMaxWidth().press(enabled, sink = 0.98f, onClick = onClick).heightIn(min = 51.dp).padding(horizontal = 16.dp),
    Arrangement.spacedBy(16.dp), Alignment.CenterVertically,
) {
    Tile(icon, colour)
    Text(label, maxLines = 1, style = MaterialTheme.typography.bodyLarge)
    Text(
        value, Modifier.weight(1f), textAlign = TextAlign.End, maxLines = 1, overflow = TextOverflow.StartEllipsis,
        color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium,
    )
    if (way != null) Icon(way, null, Modifier.size(if (way == Icons.Right) 16.dp else 14.dp), tint = LocalPanes.current.faint)
}

/** A row with a tile, its name over a word about it, and whatever ends it. `onClick` null: there is nothing behind it. */
@Composable
fun TileRow(
    icon: ImageVector, colour: Color, label: String, about: AnnotatedString? = null, enabled: Boolean = true, onClick: (() -> Unit)? = null,
    end: @Composable RowScope.() -> Unit = {},
) = Row(
    Modifier.fillMaxWidth().then(if (onClick == null) Modifier else Modifier.press(enabled, sink = 0.98f, onClick = onClick))
        .heightIn(min = 51.dp).padding(horizontal = 16.dp),
    Arrangement.spacedBy(16.dp), Alignment.CenterVertically,
) {
    Tile(icon, colour)
    Column(Modifier.weight(1f).padding(vertical = if (about == null) 0.dp else 11.dp)) {
        Text(label, maxLines = 1, overflow = TextOverflow.MiddleEllipsis, style = MaterialTheme.typography.bodyLarge)
        if (about != null) Text(about, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically, content = end)
}

/** The end of a row that leads somewhere. */
@Composable
fun Onward() = Icon(Icons.Right, null, Modifier.size(20.dp), tint = LocalPanes.current.faint)

/** A row with a tile whose values drop down from it, each kind of them under its name. */
@Composable
fun MenuRow(
    icon: ImageVector, colour: Color, label: String, values: List<Pair<String, List<Pair<String, String>>>>, now: String, enabled: Boolean = true,
    onPick: (String) -> Unit,
) {
    var open by remember { mutableStateOf(false) }
    val accent = MaterialTheme.colorScheme.primary
    val chosen = values.firstNotNullOfOrNull { (_, of) -> of.firstOrNull { it.first == now } }?.second ?: now
    Box(Modifier.fillMaxWidth().alpha(if (enabled) 1f else 0.5f)) {
        TileRow(icon, colour, label, enabled = enabled, onClick = { open = true }) {
            Row(Modifier.widthIn(max = 180.dp), Arrangement.spacedBy(5.dp), Alignment.CenterVertically) {
                Text(chosen, Modifier.weight(1f, fill = false), accent, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
                Icon(Icons.UpDown, null, Modifier.size(17.dp), tint = accent)
            }
        }
        Box(Modifier.align(Alignment.BottomEnd)) {
            Choices(open, { open = false }) {
                for ((kind, of) in values) {
                    if (kind.isNotEmpty()) Text(
                        kind, Modifier.padding(16.dp, 10.dp, 16.dp, 4.dp).semantics { heading() }, MaterialTheme.colorScheme.onSurfaceVariant,
                        style = MaterialTheme.typography.labelMedium,
                    )
                    for ((id, name) in of) Choice(name, if (id == now) Icons.Check else null, room = true) {
                        open = false
                        if (id != now) onPick(id)
                    }
                }
            }
        }
    }
}

/** The iPhone's switch. The row it ends does the switching. */
@Composable
fun Toggle(on: Boolean, enabled: Boolean = true) {
    val along by animateFloatAsState(if (on) 1f else 0f, label = "switch")
    Box(
        Modifier.alpha(if (enabled) 1f else 0.5f).size(62.dp, 28.dp).clip(CircleShape).background(lerp(LocalPanes.current.fill, MaterialTheme.colorScheme.primary, along)),
        Alignment.CenterStart,
    ) { Box(Modifier.offset { IntOffset((2.dp + 21.dp * along).roundToPx(), 0) }.size(37.dp, 24.dp).clip(CircleShape).background(Color.White)) }
}

/** How a thing is doing, as a small light; a null colour turns, while that isn't known yet. */
@Composable
fun Light(colour: Color?, words: String) = Box(Modifier.size(14.dp).semantics { contentDescription = words }, Alignment.Center) {
    if (colour == null) CircularProgressIndicator(Modifier.size(13.dp), strokeWidth = 2.dp)
    else Box(Modifier.size(9.dp).clip(CircleShape).background(colour))
}

/** Words with what is between backticks as code. */
fun coded(words: String) = buildAnnotatedString {
    words.split('`').forEachIndexed { i, part -> if (i % 2 == 0) append(part) else withStyle(SpanStyle(fontFamily = FontFamily.Monospace)) { append(part) } }
}

/** A row that does something, in words alone. */
@Composable
fun ActionRow(label: String, icon: ImageVector, danger: Boolean = false, enabled: Boolean = true, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(enabled, sink = 0.98f, onClick = onClick).heightIn(min = 51.dp).padding(horizontal = 16.dp),
    Arrangement.spacedBy(14.dp), Alignment.CenterVertically,
) {
    val ink = if (danger) LocalPanes.current.red else MaterialTheme.colorScheme.primary
    Icon(icon, null, Modifier.size(20.dp), tint = ink)
    Text(label, color = ink, style = MaterialTheme.typography.bodyLarge)
}

/** A place to type, as a row of a group. `plain`: a command or a rule, kept exactly as typed. */
@Composable
fun WordsField(
    words: TextFieldState, hint: String, modifier: Modifier = Modifier, lines: IntRange = 1..1, style: TextStyle = MaterialTheme.typography.bodyLarge,
    plain: Boolean = false, keyboard: KeyboardType = KeyboardType.Unspecified,
) = BasicTextField(
    words, modifier.fillMaxWidth().padding(16.dp, 13.dp), textStyle = style.copy(color = MaterialTheme.colorScheme.onSurface),
    cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
    keyboardOptions = KeyboardOptions(
        capitalization = if (plain) KeyboardCapitalization.None else KeyboardCapitalization.Sentences, autoCorrectEnabled = !plain,
        keyboardType = keyboard,
    ),
    lineLimits = if (lines.last == 1) TextFieldLineLimits.SingleLine else TextFieldLineLimits.MultiLine(lines.first, lines.last),
    decorator = { field ->
        Box {
            if (words.text.isEmpty()) Text(hint, color = LocalPanes.current.faint, style = style)
            field()
        }
    },
)

/** Asks before something that can't be taken back. */
@Composable
fun Confirm(title: String, detail: String, action: String, danger: Boolean = true, onClose: () -> Unit, onConfirm: () -> Unit) = AlertDialog(
    onClose, containerColor = LocalPanes.current.group, shape = RoundedCornerShape(28.dp),
    confirmButton = {
        TextButton({
            onClose()
            onConfirm()
        }) { Text(action, color = if (danger) LocalPanes.current.red else MaterialTheme.colorScheme.primary) }
    },
    dismissButton = { TextButton(onClose) { Text("Cancel") } },
    title = { Text(title, style = MaterialTheme.typography.titleMedium) },
    text = { Text(detail, style = MaterialTheme.typography.bodyMedium) },
)

/** Asks the computer for one thing at a time, and says why when it fails. */
@Stable
class Doer(private val scope: CoroutineScope, private val client: VisionClient) {
    var busy by mutableStateOf(false)
        private set

    /** `failing`: what couldn't be done, said before why. */
    fun run(failing: String = "", what: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch {
            try { what() } catch (e: IOException) { client.toast((if (failing.isEmpty()) "" else "$failing: ") + explain(e).replace("`", "")) } finally { busy = false }
        }
    }
}

@Composable
fun rememberDoer(client: VisionClient): Doer {
    val scope = rememberCoroutineScope()
    return remember(client) { Doer(scope, client) }
}

/**
 * A page and the ones behind it: the next slides in from the right, the last one back from the left. The ones behind keep
 * where they were scrolled to and what was typed in them; `key` tells the pages apart.
 */
@Composable
fun <T> ColumnScope.Slides(page: T, depth: (T) -> Int, key: (T) -> String, content: @Composable (T) -> Unit) {
    val kept = rememberSaveableStateHolder()
    var last by remember { mutableStateOf(page) }
    LaunchedEffect(page) {
        if (depth(page) <= depth(last) && key(page) != key(last)) kept.removeState(key(last))  // done with: it opens afresh
        last = page
    }
    AnimatedContent(
        page, Modifier.weight(1f),
        transitionSpec = {
            val way = if (depth(targetState) >= depth(initialState)) 1 else -1
            (slideInHorizontally { way * it / 4 } + fadeIn()) togetherWith (slideOutHorizontally { -way * it / 4 } + fadeOut())
        },
        contentKey = key, label = "page",
    ) { at -> kept.SaveableStateProvider(key(at)) { content(at) } }
}

/** A row with no tile: what it is, a word about it, and its value, which a tap changes. */
@Composable
fun PickRow(label: String, value: String, note: String = "", enabled: Boolean = true, way: ImageVector? = null, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(enabled, sink = 0.98f, onClick = onClick).heightIn(min = 51.dp).padding(16.dp, 10.dp),
    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f)) {
        Text(label, style = MaterialTheme.typography.bodyLarge)
        if (note.isNotEmpty()) Text(note, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
    }
    if (value.isNotEmpty()) Text(
        value, Modifier.widthIn(max = 190.dp), color = MaterialTheme.colorScheme.primary, maxLines = 1, overflow = TextOverflow.Ellipsis,
        style = MaterialTheme.typography.bodyMedium,
    )
    if (way != null) Icon(way, null, Modifier.size(if (way == Icons.Right) 16.dp else 14.dp), tint = LocalPanes.current.faint)
}

/** …whose few values drop down from it. */
@Composable
fun DropRow(label: String, values: List<Pair<String, String>>, now: String, note: String = "", enabled: Boolean = true, onPick: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box(Modifier.fillMaxWidth()) {
        PickRow(label, values.firstOrNull { it.first == now }?.second ?: now, note, enabled, Icons.Down) { open = true }
        Box(Modifier.align(Alignment.BottomEnd)) {
            Choices(open, { open = false }) {
                for ((id, name) in values) Choice(name, if (id == now) Icons.Check else null, room = true) {
                    open = false
                    if (id != now) onPick(id)
                }
            }
        }
    }
}

/** A small number, 1 or more, between a − and a +. */
@Composable
fun StepRow(label: String, now: Int, enabled: Boolean = true, onStep: (Int) -> Unit) = Row(
    Modifier.fillMaxWidth().heightIn(min = 51.dp).padding(16.dp, 8.dp), Arrangement.spacedBy(6.dp), Alignment.CenterVertically,
) {
    Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
    @Composable
    fun Step(glyph: ImageVector, what: String, to: Int) = Box(
        Modifier.press(enabled && to >= 1) { onStep(to) }.size(40.dp, 34.dp).clip(RoundedCornerShape(10.dp)).background(LocalPanes.current.fill),
        Alignment.Center,
    ) { Icon(glyph, what, Modifier.size(16.dp), tint = if (to >= 1) MaterialTheme.colorScheme.onSurface else LocalPanes.current.faint) }
    Step(Icons.Less, "Fewer", now - 1)
    Text("$now", Modifier.widthIn(min = 24.dp), textAlign = TextAlign.Center, style = MaterialTheme.typography.bodyLarge)
    Step(Icons.Add, "More", now + 1)
}

@Composable
fun SwitchRow(label: String, note: String, on: Boolean, enabled: Boolean = true, onSwitch: (Boolean) -> Unit) = Row(
    Modifier.fillMaxWidth().toggleable(on, enabled = enabled, role = Role.Switch, onValueChange = onSwitch).heightIn(min = 51.dp).padding(16.dp, 8.dp),
    Arrangement.spacedBy(14.dp), Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f)) {
        Text(label, style = MaterialTheme.typography.bodyLarge)
        if (note.isNotEmpty()) Text(note, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
    }
    Toggle(on, enabled)
}

/** Asks for some words: a fact, or a command put right. `note` says what becomes of them, `blank` that there may be none. */
@Composable
fun WordsDialog(
    title: String, note: String, start: String, hint: String, action: String, plain: Boolean = false, lines: IntRange = 2..8, blank: Boolean = false,
    onClose: () -> Unit, onSave: (String) -> Unit,
) {
    val words = rememberTextFieldState(start)
    val typing = remember { FocusRequester() }
    LaunchedEffect(Unit) { typing.requestFocus() }
    AlertDialog(
        onClose, containerColor = LocalPanes.current.group, shape = RoundedCornerShape(28.dp),
        confirmButton = {
            TextButton({
                onClose()
                onSave(words.text.trim().toString())
            }, enabled = (blank || words.text.isNotBlank()) && (plain || words.text.toString() != start)) { Text(action) }
        },
        dismissButton = { TextButton(onClose) { Text("Cancel") } },
        title = { Text(title, style = MaterialTheme.typography.titleMedium) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (note.isNotEmpty()) Text(note, style = MaterialTheme.typography.bodyMedium)
                WordsField(
                    words, hint, Modifier.clip(RoundedCornerShape(16.dp)).background(LocalPanes.current.fill).focusRequester(typing), lines,
                    if (plain) mono else MaterialTheme.typography.bodyLarge, plain,
                )
            }
        },
    )
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TimeDialog(now: LocalTime, onClose: () -> Unit, onSet: (LocalTime) -> Unit) {
    val state = rememberTimePickerState(now.hour, now.minute, DateFormat.is24HourFormat(LocalContext.current))
    AlertDialog(
        onClose, containerColor = LocalPanes.current.group, shape = RoundedCornerShape(28.dp),
        confirmButton = {
            TextButton({
                onClose()
                onSet(LocalTime.of(state.hour, state.minute))
            }) { Text("Set") }
        },
        dismissButton = { TextButton(onClose) { Text("Cancel") } },
        text = { TimePicker(state) },
    )
}
