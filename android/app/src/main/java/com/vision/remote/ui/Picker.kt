package com.vision.remote.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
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
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.heightIn
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.setProgress
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.Account
import com.vision.remote.core.ChatsState
import com.vision.remote.core.ModelCatalogue
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import com.vision.remote.net.explain
import java.io.IOException
import kotlin.math.roundToInt
import kotlinx.coroutines.launch

/**
 * The model and effort for the chat on screen, or for the one the next message opens: one button in the composer that
 * opens the model sheet. A row there makes the switch; the effort's slider makes it once a finger lifts.
 */
@Stable
class Picker(private val client: VisionClient) {
    enum class Kind { Model, Effort }

    var open by mutableStateOf<Kind?>(null)
    var catalogue by mutableStateOf<ModelCatalogue?>(null)
        private set
    var failed by mutableStateOf<String?>(null)
        private set
    var tab by mutableStateOf<ModelCatalogue.Tab?>(null)
        private set
    var model by mutableStateOf<String?>(null)
    var effort by mutableStateOf<String?>(null)

    val providers get() = catalogue?.tabs.orEmpty().filter { it.models.isNotEmpty() }
    val efforts get() = catalogue?.efforts.orEmpty().filter { it.id.isNotEmpty() }

    suspend fun load() = try {
        val list = client.models()
        catalogue = list
        failed = null
        tab = list.tabs.firstOrNull { tab -> tab.models.any { it.id == list.current } } ?: list.tabs.firstOrNull()
        model = list.current
        effort = list.effort
    } catch (e: IOException) {
        failed = explain(e)
    }

    /** A model of `provider`, picked in the sheet. */
    fun pick(provider: ModelCatalogue.Tab, id: String) {
        if (id == model && provider.name == tab?.name) return
        tab = provider
        model = id
        commitModel()
    }

    fun commitModel() {
        val picked = model ?: return
        // Its own level comes with it: the computer fits the old one to the new model.
        if (picked != catalogue?.current) client.talk.switchModel(picked, null)
    }

    fun commitEffort() {
        val current = catalogue?.current ?: return
        val picked = effort ?: return
        if (picked != catalogue?.effort) client.talk.switchModel(current, picked)
    }

    companion object {
        fun title(effort: String) = when (effort.lowercase()) {
            "" -> "Off"
            "xhigh" -> "xHigh"
            else -> effort.replaceFirstChar(Char::uppercase)
        }
    }
}

@Composable
fun rememberPicker(client: VisionClient, state: ChatsState, status: VisionClient.Status): Picker {
    val picker = remember(client) { Picker(client) }
    val chat = state.active
    val online = status.link == Link.Online || state.onPhone  // the phone's own models are always to hand
    val defaults by client.defaultChanges.collectAsStateWithLifecycle()
    LaunchedEffect(picker, defaults, chat?.id, chat?.modelId, chat?.effort, chat?.account?.id, state.nextModel, state.nextEffort, state.phoneModels, online, status.link, status.current?.id) {
        if (online) picker.load()
    }
    LaunchedEffect(chat?.id, chat?.busy, online) { if (chat?.busy == true || !online) picker.open = null }
    return picker
}

/** The model and its effort in the composer, as one button ("Opus 5.5 High"): it opens the model sheet. */
@Composable
fun ModelButton(picker: Picker, state: ChatsState, enabled: Boolean, modifier: Modifier) {
    val chat = state.active
    val model = picker.model?.let { picker.catalogue?.label(it) } ?: chat?.model.orEmpty()
    val effort = picker.effort ?: chat?.effort.orEmpty()
    if (model.isEmpty()) return
    val touch = LocalHapticFeedback.current
    Row(
        modifier.press(enabled, "Choose the model") {
            touch.performHapticFeedback(HapticFeedbackType.ContextClick)
            picker.open = Picker.Kind.Model
        }.height(32.dp).clip(CircleShape).background(MaterialTheme.colorScheme.onSurface.copy(alpha = 0.07f)).padding(horizontal = 12.dp),
        Arrangement.spacedBy(5.dp), Alignment.CenterVertically,
    ) {
        Text(model, Modifier.weight(1f, fill = false), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
        if (effort.isNotEmpty()) Text(Picker.title(effort), color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, style = MaterialTheme.typography.labelLarge)
    }
}

/** What the collapsed composer says in its field: where the next message goes ("Opus 5.5 · High"). */
fun Picker.placeholder(state: ChatsState): String? {
    val model = model?.let { catalogue?.label(it) } ?: state.active?.model?.ifEmpty { null } ?: return null
    val level = effort ?: state.active?.effort.orEmpty()
    return if (level.isEmpty()) model else "$model · ${Picker.title(level)}"
}

/**
 * The model sheet, as in the Claude app: a tab for each provider, the shown one's models as rows with a tick on the one
 * in use, and the effort slider under them. Picking a provider's tab only shows its models; a row makes the switch.
 */
@Composable
fun ModelSheet(picker: Picker, state: ChatsState, client: VisionClient, onManage: () -> Unit) {
    if (picker.open == null) return
    Sheet("Model", { picker.open = null }) {
        val scope = rememberCoroutineScope()
        val catalogue = picker.catalogue
        var viewing by remember { mutableStateOf(picker.tab?.name) }
        val providers = picker.providers
        val shown = providers.firstOrNull { it.name == viewing } ?: picker.tab ?: providers.firstOrNull()
        if (catalogue == null) {
            Box(Modifier.fillMaxWidth().height(120.dp), Alignment.Center) {
                if (picker.failed == null) CircularProgressIndicator()
                else Text("Retry loading models", Modifier.press { scope.launch { picker.load() } }.padding(16.dp), color = MaterialTheme.colorScheme.primary)
            }
            return@Sheet
        }
        if (providers.size > 1) Tabs(providers.map { it.name }, shown?.name) { viewing = it }
        Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 8.dp)) {
            shown?.let { tab ->
                state.account(tab)?.let { now ->
                    AccountRow(now, tab, state.canPickAccount(tab), state.active == null, { client.talk.pickAccount(tab.provider!!, it) }) {
                        picker.open = null
                        onManage()
                    }
                    Spacer(Modifier.height(10.dp))
                }
            }
            Group {
                shown?.models.orEmpty().forEachIndexed { i, entry ->
                    if (i > 0) Between(inset = false)
                    val on = entry.id == picker.model && shown?.name == picker.tab?.name
                    ModelRow(entry, on) { picker.pick(shown!!, entry.id) }
                }
            }
        }
        // The phone's own models never take an effort, and some of the computer's don't either.
        val levels = picker.efforts.takeUnless { state.phoneModels.any { it.id == picker.model } }.orEmpty()
        Column(Modifier.padding(horizontal = 20.dp).padding(top = 6.dp, bottom = 22.dp).navigationBarsPadding(), Arrangement.spacedBy(10.dp), Alignment.CenterHorizontally) {
            if (levels.isEmpty()) Text("This model has no effort levels", Modifier.padding(vertical = 14.dp), MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
            else ChoiceSlider(
                "Effort", levels.map { Picker.title(it.label) }, levels.indexOfFirst { it.id == picker.effort }, { picker.effort = levels[it].id }, picker::commitEffort,
                SliderLook.sheet(),
            )
        }
    }
    LaunchedEffect(state.active?.id, state.active?.busy) { if (state.active?.busy == true) picker.open = null }
}

/** One tab per provider in a track, the lit one sliding between them. */
@Composable
private fun Tabs(names: List<String>, lit: String?, onPick: (String) -> Unit) {
    val touch = LocalHapticFeedback.current
    Row(
        Modifier.padding(horizontal = 16.dp).fillMaxWidth().height(44.dp).clip(CircleShape).background(LocalPanes.current.group).padding(4.dp),
        Arrangement.spacedBy(2.dp),
    ) {
        for (name in names) {
            val on = name == lit
            val fill by animateFloatAsState(if (on) 1f else 0f, tween(220), label = "tab")
            Box(
                Modifier.weight(1f).fillMaxSize().clip(CircleShape).background(MaterialTheme.colorScheme.onSurface.copy(alpha = 0.1f * fill))
                    .press(sink = 0.97f) {
                        if (!on) touch.performHapticFeedback(HapticFeedbackType.SegmentTick)
                        onPick(name)
                    }.semantics { selected = on },
                Alignment.Center,
            ) {
                Text(
                    name, color = if (on) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
                    style = MaterialTheme.typography.labelLarge.copy(fontWeight = if (on) FontWeight.SemiBold else FontWeight.Medium),
                )
            }
        }
    }
}

/** The login or key a provider runs on, always named. Where it can be changed a tap lists the others: the pick is for this chat, or the new one, alone. */
@Composable
private fun AccountRow(now: Account, tab: ModelCatalogue.Tab, opens: Boolean, fresh: Boolean, onPick: (String) -> Unit, onManage: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    val touch = LocalHapticFeedback.current
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Group {
        Box {
            Row(
                Modifier.fillMaxWidth().then(if (opens) Modifier.press(label = "Change the account", sink = 0.99f) { menu = true } else Modifier)
                    .heightIn(min = 48.dp).padding(horizontal = 18.dp),
                Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
            ) {
                Icon(if (now.isKey) Icons.Key else Icons.Person, null, Modifier.size(18.dp), tint = quiet)
                Text(now.name, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.MiddleEllipsis, style = MaterialTheme.typography.labelLarge)
                if (now.plan.isNotEmpty()) Text(now.plan, color = quiet, maxLines = 1, style = MaterialTheme.typography.bodySmall)
                if (opens) Icon(Icons.UpDown, null, Modifier.size(15.dp), tint = quiet)
            }
            Choices(menu, { menu = false }) {
                Text(
                    if (fresh) "Account for the new chat" else "Account for this chat", Modifier.padding(horizontal = 12.dp, vertical = 6.dp), color = quiet,
                    style = MaterialTheme.typography.labelSmall,
                )
                for (other in tab.accounts.orEmpty()) if (!other.isNobody) DropdownMenuItem(
                    {
                        Column {
                            Text(other.name, maxLines = 1, overflow = TextOverflow.MiddleEllipsis)
                            val under = listOf(other.plan, if (other.default) "default" else "").filter(String::isNotEmpty).joinToString(" · ")
                            if (under.isNotEmpty()) Text(under, color = quiet, style = MaterialTheme.typography.bodySmall)
                        }
                    },
                    {
                        menu = false
                        if (other.id != now.id) {
                            touch.performHapticFeedback(HapticFeedbackType.SegmentTick)
                            onPick(other.id)
                        }
                    },
                    Modifier.semantics { selected = other.id == now.id },
                    leadingIcon = { Icon(if (other.isKey) Icons.Key else Icons.Person, null, Modifier.size(19.dp), tint = quiet) },
                    trailingIcon = { if (other.id == now.id) Icon(Icons.Check, null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.primary) },
                )
                Choice("Manage…", Icons.People) {
                    menu = false
                    onManage()
                }
            }
        }
    }
}

@Composable
private fun ModelRow(entry: ModelCatalogue.Entry, on: Boolean, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.99f, onClick = onClick).semantics { selected = on }.heightIn(min = 56.dp).padding(horizontal = 18.dp, vertical = 10.dp),
    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f), Arrangement.spacedBy(2.dp)) {
        Text(entry.label, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
        if (entry.description.isNotEmpty()) Text(
            entry.description, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall,
        )
    }
    val tick by animateFloatAsState(if (on) 1f else 0f, spring(0.6f, 600f), label = "tick")
    Icon(Icons.Check, null, Modifier.size(20.dp).graphicsLayer { alpha = tick; scaleX = 0.4f + 0.6f * tick; scaleY = scaleX }, tint = MaterialTheme.colorScheme.primary)
}

/** A slider's colours: white on the dark veil it used to sit on, or the sheet's own. */
data class SliderLook(val words: Color, val track: Color, val edge: Color, val fill: Color, val thumb: Color, val ring: Color, val dotOn: Color, val dotOff: Color) {
    companion object {
        @Composable
        fun sheet(): SliderLook {
            val ink = MaterialTheme.colorScheme.onSurface
            val accent = MaterialTheme.colorScheme.primary
            return SliderLook(ink, ink.copy(alpha = 0.08f), ink.copy(alpha = 0.06f), accent, MaterialTheme.colorScheme.surface, accent, Color.White.copy(alpha = 0.35f), ink.copy(alpha = 0.2f))
        }
    }
}

private val TRACK = 56.dp

/** The choice in big type over a track: filled up to the thumb, a dot for every stop. */
@Composable
private fun ChoiceSlider(name: String, options: List<String>, picked: Int, onPick: (Int) -> Unit, onDone: () -> Unit, look: SliderLook) {
    val touch = LocalHapticFeedback.current
    val index = picked.coerceIn(0, maxOf(0, options.lastIndex))
    val last = options.lastIndex
    val at by animateFloatAsState(if (last > 0) index.toFloat() / last else 1f, tween(150), label = "thumb")
    var held by remember { mutableStateOf(false) }
    val swell by animateFloatAsState(if (held) 1.06f else 1f, label = "held")
    val now by rememberUpdatedState(Triple(index, last, onPick))
    val done by rememberUpdatedState(onDone)
    Text(
        options.getOrNull(index) ?: "Nothing to choose from", color = look.words, style = MaterialTheme.typography.titleMedium, maxLines = 1,
        overflow = TextOverflow.Ellipsis,
    )
    Box(
        Modifier.fillMaxWidth().height(TRACK).clip(CircleShape).background(look.track).border(0.75.dp, look.edge, CircleShape)
            .clearAndSetSemantics {
                contentDescription = name
                stateDescription = options.getOrNull(index).orEmpty()
                if (last > 0) {
                    progressBarRangeInfo = ProgressBarRangeInfo(index.toFloat(), 0f..last.toFloat(), maxOf(0, last - 1))
                    setProgress { to ->
                        onPick(to.roundToInt().coerceIn(0, last))
                        onDone()
                        true
                    }
                }
            }
            .pointerInput(Unit) {
                awaitEachGesture {
                    fun go(x: Float) {
                        val (current, end, pick) = now
                        if (end <= 0) return
                        val edge = 34.dp.toPx()  // the thumb's middle at either end
                        val next = ((x - edge) / (size.width - 2 * edge) * end).roundToInt().coerceIn(0, end)
                        if (next != current) {
                            touch.performHapticFeedback(HapticFeedbackType.SegmentTick)
                            pick(next)
                        }
                    }
                    val down = awaitFirstDown()
                    down.consume()
                    held = true
                    go(down.position.x)
                    while (true) {
                        val change = awaitPointerEvent().changes.firstOrNull { it.id == down.id } ?: break
                        change.consume()
                        if (!change.pressed) break
                        go(change.position.x)
                    }
                    held = false
                    done()
                }
            },
        Alignment.CenterStart,
    ) {
        Canvas(Modifier.fillMaxSize()) {
            val inset = 11.dp.toPx()
            val thumb = size.height - 2 * inset
            val travel = size.width - 2 * inset - thumb
            drawRoundRect(look.fill, Offset(inset, inset), Size(thumb + travel * at, thumb), CornerRadius(thumb / 2))
            for (stop in 0..last) {
                val x = inset + thumb / 2 + if (last > 0) travel * stop / last else travel
                drawCircle(if (stop <= index) look.dotOn else look.dotOff, 4.dp.toPx(), Offset(x, size.height / 2))
            }
            val middle = Offset(inset + thumb / 2 + travel * at, size.height / 2)
            drawCircle(look.thumb, thumb / 2 * swell, middle)
            drawCircle(look.ring, thumb / 2 * swell - 1.5.dp.toPx(), middle, style = Stroke(3.dp.toPx()))
        }
    }
}
