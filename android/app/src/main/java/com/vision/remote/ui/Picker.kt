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
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.CircularProgressIndicator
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
import com.vision.remote.core.ChatsState
import com.vision.remote.core.ModelCatalogue
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import com.vision.remote.net.explain
import java.io.IOException
import kotlin.math.roundToInt
import kotlinx.coroutines.launch

/**
 * The model and effort for the chat on screen, or for the one the next message opens: two words in the composer, each
 * of which grows into a slider over it. What a finger is on shows at once; lifting it makes the switch.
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
    private val remembered = mutableMapOf<String, String>()  // each provider's model last used here

    /** The composer's card and the words tapped, on the screen: the slider grows out of one and lies over the other. */
    var card by mutableStateOf(Rect.Zero)
    val words = mutableMapOf<Kind, Offset>()

    val providers get() = catalogue?.tabs.orEmpty().filter { it.models.isNotEmpty() }
    val efforts get() = catalogue?.efforts.orEmpty().filter { it.id.isNotEmpty() }

    suspend fun load() = try {
        val list = client.models()
        catalogue = list
        failed = null
        tab = list.tabs.firstOrNull { tab -> tab.models.any { it.id == list.current } } ?: list.tabs.firstOrNull()
        model = list.current
        effort = list.effort
        tab?.let { remembered[it.name] = list.current }
    } catch (e: IOException) {
        failed = explain(e)
    }

    fun choose(provider: ModelCatalogue.Tab) {
        tab = provider
        model = provider.models.firstOrNull { it.id == remembered[provider.name] }?.id ?: provider.models.first().id
        commitModel()
    }

    fun commitModel() {
        val picked = model ?: return
        tab?.let { remembered[it.name] = picked }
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
    LaunchedEffect(picker, defaults, chat?.id, chat?.modelId, chat?.effort, state.nextModel, state.nextEffort, state.phoneModels, online, status.link, status.current?.id) {
        if (online) picker.load()
    }
    LaunchedEffect(chat?.id, chat?.busy, online) { if (chat?.busy == true || !online) picker.open = null }
    return picker
}

/** The two words in the composer. */
@Composable
fun Pills(picker: Picker, state: ChatsState, enabled: Boolean, modifier: Modifier) = Row(
    modifier, Arrangement.spacedBy(14.dp), Alignment.CenterVertically,
) {
    val chat = state.active
    val model = picker.model?.let { picker.catalogue?.label(it) } ?: chat?.model.orEmpty()
    val effort = picker.effort ?: chat?.effort.orEmpty()
    if (model.isNotEmpty()) Pill(picker, Picker.Kind.Model, model, "Choose the model", enabled, Modifier.weight(1f, fill = false))
    if (effort.isNotEmpty()) Pill(picker, Picker.Kind.Effort, Picker.title(effort), "Choose the effort", enabled, Modifier)
}

@Composable
private fun Pill(picker: Picker, kind: Picker.Kind, words: String, label: String, enabled: Boolean, modifier: Modifier) {
    val touch = LocalHapticFeedback.current
    Row(
        modifier.onGloballyPositioned { picker.words[kind] = it.positionInRoot() + Offset(it.size.width / 2f, it.size.height / 2f) }
            .press(enabled, label) {
                touch.performHapticFeedback(HapticFeedbackType.ContextClick)
                picker.open = kind
            }.height(40.dp),
        Arrangement.spacedBy(4.dp), Alignment.CenterVertically,
    ) {
        Text(words, Modifier.weight(1f, fill = false), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
        Icon(Icons.ChevronUp, null, Modifier.size(13.dp))
    }
}

private val TRACK = 68.dp

@Composable
fun BoxScope.PickerOverlay(picker: Picker) {
    val shown by animateFloatAsState(if (picker.open == null) 0f else 1f, spring(1f, 380f, 0.001f), label = "slider")
    var kind by remember { mutableStateOf(Picker.Kind.Model) }
    picker.open?.let { kind = it }
    BackHandler(picker.open != null) { picker.open = null }
    if (shown == 0f) return
    val scope = rememberCoroutineScope()
    var origin by remember { mutableStateOf(Offset.Zero) }
    var size by remember { mutableStateOf(Size(1f, 1f)) }
    Box(
        Modifier.matchParentSize().onGloballyPositioned {
            origin = it.positionInRoot()
            size = Size(it.size.width.toFloat(), it.size.height.toFloat())
        }.graphicsLayer { alpha = shown }.background(Color.Black.copy(alpha = 0.6f))
            .clickable(null, null, onClickLabel = "Close the slider") { picker.open = null },
    )
    var height by remember { mutableIntStateOf(0) }
    Column(
        Modifier.align(Alignment.TopCenter).widthIn(max = 560.dp).fillMaxWidth().offset {
            // The track's middle on the composer's.
            val middle = if (picker.card.isEmpty) size.height - 90.dp.toPx() else picker.card.center.y - origin.y
            IntOffset(0, (middle + TRACK.toPx() / 2 - height).roundToInt())
        }.onGloballyPositioned { height = it.size.height }.graphicsLayer {
            val from = (picker.words[kind] ?: picker.card.center) - origin
            val top = picker.card.center.y - origin.y + TRACK.toPx() / 2 - this.size.height
            transformOrigin = TransformOrigin(from.x / this.size.width, (from.y - top) / this.size.height)
            scaleX = 0.28f + 0.72f * shown
            scaleY = scaleX
            alpha = shown
        }.padding(horizontal = 28.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        val catalogue = picker.catalogue
        if (catalogue == null) {
            if (picker.failed == null) Box(Modifier.height(TRACK), Alignment.Center) { CircularProgressIndicator(color = Color.White) }
            else Column(Modifier.height(TRACK).press { scope.launch { picker.load() } }, Arrangement.Center, Alignment.CenterHorizontally) {
                Text("Retry loading models", color = Color.White, style = MaterialTheme.typography.titleSmall)
            }
            return@Column
        }
        if (kind == Picker.Kind.Model) {
            Providers(picker)
            // The computer lists the strongest first; the slider runs up to it.
            val models = picker.tab?.models.orEmpty().reversed()
            ChoiceSlider("Model", models.map { it.label }, models.indexOfFirst { it.id == picker.model }, { picker.model = models[it].id }, picker::commitModel)
        } else {
            val levels = picker.efforts
            ChoiceSlider("Effort", levels.map { Picker.title(it.label) }, levels.indexOfFirst { it.id == picker.effort }, { picker.effort = levels[it].id }, picker::commitEffort)
        }
    }
}

@Composable
private fun Providers(picker: Picker) = Box {
    var menu by remember { mutableStateOf(false) }
    val ink = Color.White.copy(alpha = 0.75f)
    Row(
        Modifier.press(label = "Choose the provider") { menu = true }.height(34.dp).padding(horizontal = 12.dp), Arrangement.spacedBy(4.dp), Alignment.CenterVertically,
    ) {
        Text(picker.tab?.name ?: "Provider", color = ink, style = MaterialTheme.typography.labelLarge)
        Icon(Icons.Down, null, Modifier.size(13.dp), tint = ink)
    }
    Choices(menu, { menu = false }) {
        for (provider in picker.providers) Choice(provider.name, if (provider.name == picker.tab?.name) Icons.Check else null) {
            menu = false
            picker.choose(provider)
        }
    }
}

/** The choice in big type over a track: white up to a dark thumb, a dot for every stop. */
@Composable
private fun ChoiceSlider(name: String, options: List<String>, picked: Int, onPick: (Int) -> Unit, onDone: () -> Unit) {
    val touch = LocalHapticFeedback.current
    val index = picked.coerceIn(0, maxOf(0, options.lastIndex))
    val last = options.lastIndex
    val at by animateFloatAsState(if (last > 0) index.toFloat() / last else 1f, tween(150), label = "thumb")
    var held by remember { mutableStateOf(false) }
    val swell by animateFloatAsState(if (held) 1.06f else 1f, label = "held")
    val now by rememberUpdatedState(Triple(index, last, onPick))
    val done by rememberUpdatedState(onDone)
    Text(
        options.getOrNull(index) ?: "Nothing to choose from", color = Color.White, style = MaterialTheme.typography.titleLarge, maxLines = 1,
        overflow = TextOverflow.Ellipsis,
    )
    Box(
        Modifier.fillMaxWidth().height(TRACK).clip(CircleShape).background(Color(0x80504E5C)).border(0.75.dp, Color.White.copy(alpha = 0.2f), CircleShape)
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
            drawRoundRect(Color.White, Offset(inset, inset), Size(thumb + travel * at, thumb), CornerRadius(thumb / 2))
            for (stop in 0..last) {
                val x = inset + thumb / 2 + if (last > 0) travel * stop / last else travel
                drawCircle(if (stop <= index) Color.Black.copy(alpha = 0.2f) else Color.White.copy(alpha = 0.3f), 4.dp.toPx(), Offset(x, size.height / 2))
            }
            val middle = Offset(inset + thumb / 2 + travel * at, size.height / 2)
            drawCircle(Color(0xFF090909), thumb / 2 * swell, middle)
            drawCircle(Color.White, thumb / 2 * swell - 1.5.dp.toPx(), middle, style = Stroke(3.dp.toPx()))
        }
    }
}
