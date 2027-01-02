package com.vision.remote.ui

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.pm.PackageManager
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts.OpenMultipleDocuments
import androidx.activity.result.contract.ActivityResultContracts.PickMultipleVisualMedia
import androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia
import androidx.activity.result.contract.ActivityResultContracts.RequestMultiplePermissions
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.activity.result.contract.ActivityResultContracts.TakePicture
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.content.MediaType
import androidx.compose.foundation.content.ReceiveContentListener
import androidx.compose.foundation.content.consume
import androidx.compose.foundation.content.contentReceiver
import androidx.compose.foundation.content.hasMediaType
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.isImeVisible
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
import androidx.compose.foundation.text.input.setTextAndPlaceCursorAtEnd
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalTextStyle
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
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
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
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.keepScreenOn
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.toSize
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import com.vision.remote.cards.mayShow
import com.vision.remote.core.ChatGoal
import com.vision.remote.core.ChatsState
import com.vision.remote.core.Message
import com.vision.remote.net.Attachment
import com.vision.remote.net.Composer
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import com.vision.remote.net.explain
import com.vision.remote.voice.Call
import com.vision.remote.voice.Call.Phase
import com.vision.remote.voice.Voice
import java.io.File
import java.io.IOException
import kotlin.math.roundToInt
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val ROUND = RoundedCornerShape(26.dp)

@OptIn(ExperimentalLayoutApi::class, ExperimentalFoundationApi::class)
@Composable
fun ComposerBar(composer: Composer, client: VisionClient, voice: Voice, state: ChatsState, status: VisionClient.Status, picker: Picker, menu: AttachMenu, typing: FocusRequester) {
    val colours = MaterialTheme.colorScheme
    val busy = state.active?.busy == true
    val phone = state.onPhone  // with a model on the phone itself: words alone, and no computer needed
    val online = status.link == Link.Online || phone
    val canTalk = if (phone) client.phone.listening.possible else state.canTranscribe
    val voiceOn = state.voiceOn || phone
    val here = phone || client.phone.listening.dictation  // the phone writes dictation down, so the computer's voice can be off
    val chat = state.active
    val panes = LocalPanes.current
    val shell = composer.shell
    val plan = online && chat?.mode == "plan"
    val call = voice.call
    val dictation = voice.dictation
    val live = if (call.on) call.mic.words else dictation.mic.words  // what you are saying, as far as it is made out
    // Teal while a `/goal` is typed or under way; a command isn't one, and neither is anything said to a project's chat.
    val goal = !shell && (chat?.goal != null || (state.canGoal && !phone && chat?.project.isNullOrEmpty() && ChatGoal.typed(composer.text.text.toString())))
    val accent = if (shell) panes.shell else if (goal) panes.goal else if (plan) panes.green else colours.primary
    val edge by animateColorAsState(accent.copy(alpha = if (shell || plan || goal) 0.9f else 0.4f), label = "edge")
    val bang by rememberUpdatedState(online && !phone && !call.on && state.canShell && chat != null && chat.source != "terminal")
    val voiceOff = { client.toast("The voice is off on the computer. Turn it on in Settings.") }
    val startCall = rememberMicrophone(client, card = true, voice::startCall)
    val startDictating = rememberMicrophone(client, card = false, voice::startDictating)
    BackHandler(shell) { composer.shell = false }
    val touch = LocalHapticFeedback.current
    // A picture pasted, dropped in or picked on the keyboard goes with the message; words go in the field.
    val takes by rememberUpdatedState(online && !phone && !shell)
    val pasted = remember(composer) {
        ReceiveContentListener { content ->
            if (!takes || !content.hasMediaType(MediaType.Image)) return@ReceiveContentListener content
            val pictures = mutableListOf<Uri>()
            content.consume { item -> item.uri?.let(pictures::add) != null }.also { composer.attach(pictures) }
        }
    }
    val plus = @Composable {
        val shown by animateFloatAsState(if (menu.open) 0f else 1f, label = "plus")
        Box(
            Modifier.onGloballyPositioned { menu.plus = it.positionInRoot() + Offset(it.size.width / 2f, it.size.height / 2f) }
                .press(online && !phone) {
                    touch.performHapticFeedback(HapticFeedbackType.ContextClick)
                    menu.open = true
                }.size(40.dp).graphicsLayer { alpha = shown },
            Alignment.Center,
        ) { Icon(Icons.Add, "Attach", Modifier.size(29.dp), tint = if (online && !phone) colours.onSurface else colours.onSurfaceVariant.copy(alpha = if (phone) 0.35f else 1f)) }
    }
    if (call.on) return VoiceDock(call, state.voiceLoading.takeUnless { phone }, plus) { ModelButton(picker, state, enabled = online && !busy, Modifier) }
    var focused by remember { mutableStateOf(false) }
    // The keyboard put away (back, or a swipe) leaves the field focused; let it go, so the bar folds up again.
    val keyboard = WindowInsets.isImeVisible
    val focus = LocalFocusManager.current
    var keyboardSeen by remember { mutableStateOf(false) }
    LaunchedEffect(keyboard) {
        if (keyboard) keyboardSeen = true else if (keyboardSeen && focused) { keyboardSeen = false; focus.clearFocus() }
    }
    // Nobody typing in it: one row, "+", where the next message goes and the buttons, as in the Claude app. A tap opens it
    // up, with the model under the field.
    val compact = !focused && composer.text.text.isEmpty() && composer.attachments.isEmpty() && !shell && !dictation.on && !dictation.finishing && live.isEmpty()
    val roomy by animateFloatAsState(if (compact) 0f else 1f, spring(1f, 700f), label = "composer")
    Column(
        Modifier.fillMaxWidth()
            .dropShadow(ROUND, Shadow(18.dp, colours.primary, alpha = 0.24f))
            .dropShadow(ROUND, Shadow(20.dp, Color.Black, offset = DpOffset(0.dp, 8.dp), alpha = 0.10f))
            .clip(ROUND).background(colours.surfaceContainerHigh).border(if (shell || plan || goal) 1.5.dp else 1.dp, edge, ROUND)
            .clickable(null, null) { typing.requestFocus() }.padding(start = 12.dp, end = 12.dp, top = if (compact) 8.dp else 12.dp, bottom = if (compact) 8.dp else 9.dp),
    ) {
        if (composer.attachments.isNotEmpty()) Row(
            Modifier.horizontalScroll(rememberScrollState()).padding(start = 8.dp, end = 8.dp, top = 8.dp, bottom = 10.dp),
            Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
        ) { composer.attachments.forEach { Waiting(it) { composer.remove(it) } } }
        if (live.isNotEmpty() && composer.text.text.isNotEmpty()) Text(
            live, Modifier.padding(horizontal = 8.dp, vertical = 4.dp), color = colours.onSurfaceVariant, maxLines = 4, overflow = TextOverflow.StartEllipsis,
            style = MaterialTheme.typography.bodyLarge,
        )
        // The field stays where it is either way, so it keeps the focus: collapsed, the row lies alongside it.
        Box {
            BasicTextField(
                composer.text, Modifier.fillMaxWidth().contentReceiver(pasted).focusRequester(typing).onFocusChanged { focused = it.isFocused; composer.focused = it.isFocused }.onPreviewKeyEvent {
                    // Backspace with nothing left to delete takes the "!" back.
                    val leaves = shell && composer.text.text.isEmpty() && it.key == Key.Backspace && it.type == KeyEventType.KeyDown
                    if (leaves) composer.shell = false
                    leaves
                }.padding(start = if (compact) 48.dp else 0.dp, end = if (compact) 92.dp else 0.dp)
                    .heightIn(min = if (compact) 42.dp else 0.dp)
                    .padding(start = 8.dp, end = 8.dp, top = if (compact) 0.dp else 6.dp, bottom = if (compact) 0.dp else 52.dp),
                inputTransformation = {
                    if (bang && !composer.shell && originalText.isEmpty() && asCharSequence().toString() == "!") {
                        composer.shell = true
                        replace(0, length, "")
                    }
                },
                textStyle = if (shell) mono.copy(color = colours.onSurface) else MaterialTheme.typography.bodyLarge.copy(color = colours.onSurface),
                cursorBrush = SolidColor(accent), lineLimits = TextFieldLineLimits.MultiLine(maxHeightInLines = 7),
                keyboardOptions = KeyboardOptions(capitalization = if (shell) KeyboardCapitalization.None else KeyboardCapitalization.Sentences, autoCorrectEnabled = !shell),
                decorator = { field ->
                    Row(Modifier.then(if (compact) Modifier.heightIn(min = 42.dp) else Modifier), verticalAlignment = Alignment.CenterVertically) {
                        if (shell) Text("!", Modifier.press(label = "Back to messages") { composer.shell = false }.padding(end = 10.dp), style = mono, color = panes.shell)
                        Box(Modifier.weight(1f)) {
                            if (composer.text.text.isEmpty()) {
                                val hint = when {
                                    live.isNotEmpty() -> live
                                    dictation.on -> "Listening…"
                                    state.answering != null -> "Your answer"
                                    shell -> "Run a command on the computer"
                                    state.onConductor && !plan -> "Ask for anything"
                                    // The model button is folded away: the field says where the message goes instead.
                                    compact && state.project == null && !plan -> picker.placeholder(state) ?: "Message Vision"
                                    else -> "${if (plan) "Plan with" else "Message"} ${state.project?.name ?: "Vision"}"
                                }
                                Text(
                                    hint,
                                    color = if (live.isEmpty()) panes.faint else colours.onSurface, style = if (shell) mono else LocalTextStyle.current, maxLines = if (live.isEmpty()) if (compact) 1 else 2 else 7, overflow = if (live.isEmpty()) TextOverflow.Ellipsis else TextOverflow.StartEllipsis,
                                )
                            }
                            field()
                        }
                    }
                },
            )
            Row(Modifier.align(Alignment.BottomStart).fillMaxWidth().height(42.dp), verticalAlignment = Alignment.CenterVertically) {
                plus()
                Spacer(Modifier.width(4.dp))
                Box(Modifier.weight(1f).graphicsLayer { alpha = roomy }) {
                    if (!compact) ModelButton(picker, state, enabled = online && !busy, Modifier)
                }
                if (!compact && online && chat != null && chat.contextWindow > 0 && !dictation.on) Box {
                    var more by remember { mutableStateOf(false) }
                    val says = "${tokens(chat.contextTokens)} of ${tokens(chat.contextWindow)} tokens in context"
                    ContextGauge(chat.contextTokens, chat.contextWindow) { more = true }
                    Choices(more, { more = false }) {
                        Text(says, Modifier.padding(horizontal = 16.dp, vertical = 8.dp), color = colours.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                        if (state.canCompact && !busy && chat.source != "terminal") Choice("Compact", Icons.Compact) {
                            more = false
                            client.talk.compact()
                        }
                    }
                }
                if (online && (canTalk || here) && !shell && !dictation.finishing) {
                    if (dictation.on) Hearing(dictation.mic.level) { Disc(Icons.Check, "Done talking", colours.primary, colours.onPrimary, onClick = dictation::finish) }
                    else Box(
                        Modifier.alpha(if (voiceOn || here) 1f else 0.35f).press {
                            if (here && !client.phone.listening.possible) client.toast("This phone can't write down what you say by itself. Settings has Transcription.")
                            else if (voiceOn || here) startDictating() else voiceOff()
                        }.size(38.dp).clip(CircleShape)
                            .background(colours.onSurface.copy(alpha = 0.07f)),
                        Alignment.Center,
                    ) { Icon(Icons.Mic, "Dictate", Modifier.size(20.dp), tint = colours.onSurface) }
                }
                Spacer(Modifier.width(8.dp))
                // Mid-reply the button stops it, until there is something to send after it.
                when {
                    dictation.on -> Unit  // its tick comes first
                    composer.uploading || dictation.finishing -> Box(Modifier.size(38.dp), Alignment.Center) { CircularProgressIndicator(Modifier.size(22.dp), strokeWidth = 2.5.dp) }
                    state.replying && !composer.canSend -> Disc(Icons.Stop, "Stop", colours.onSurface, colours.surface, 24) { client.talk.cancel() }
                    composer.canSend -> Disc(Icons.Up, if (shell) "Run command" else "Send", accent, Color.White) {
                        touch.performHapticFeedback(HapticFeedbackType.ContextClick)
                        composer.send()
                    }
                    chat?.shellRunning == true -> Disc(Icons.Stop, "Stop command", panes.shell, Color.White, 24) { client.talk.stopShell() }
                    online && canTalk && composer.attachments.isEmpty() && !shell -> Box(Modifier.alpha(if (voiceOn) 1f else 0.35f)) {
                        Disc(Icons.Waveform, if (voiceOn) "Talk with Vision" else "Talk with Vision, off on the computer", colours.primary, colours.onPrimary) {
                            touch.performHapticFeedback(HapticFeedbackType.ContextClick)
                            if (voiceOn) startCall() else voiceOff()
                        }
                    }
                    else -> Disc(Icons.Up, "Send", LocalPanes.current.fill, colours.onSurfaceVariant, enabled = false) {}
                }
            }
        }
    }
}

/**
 * A call's dock, in the composer's place, as in the Claude app: what it is doing or the words it is hearing, a big
 * microphone breathing with your voice (a tap mutes), and under it "+", the model, the speaker and hang up.
 */
@Composable
private fun VoiceDock(call: Call, loading: String?, plus: @Composable () -> Unit, model: @Composable () -> Unit) {
    val colours = MaterialTheme.colorScheme
    val panes = LocalPanes.current
    val muted = call.mic.muted
    val heard = call.mic.words
    // The computer may still be getting its ears or its voice ready when the call starts.
    val hint = loading.takeIf { !muted && call.phase in listOf(Phase.Listening, Phase.Transcribing, Phase.Waiting) } ?: call.hint
    Column(Modifier.fillMaxWidth().keepScreenOn().padding(bottom = 4.dp), Arrangement.spacedBy(14.dp), Alignment.CenterHorizontally) {
        Text(
            heard.ifEmpty { hint }, Modifier.padding(horizontal = 24.dp).heightIn(min = 18.dp), if (heard.isEmpty()) colours.onSurfaceVariant else colours.onSurface,
            textAlign = TextAlign.Center, maxLines = 3, overflow = TextOverflow.StartEllipsis, style = MaterialTheme.typography.bodySmall,
        )
        val reach by animateFloatAsState(if (call.mic.hearing && !muted) call.mic.level.toFloat() else 0f, spring(stiffness = 900f), label = "voice")
        val ring = colours.primary.copy(alpha = 0.22f)
        Box(
            Modifier.drawBehind { drawCircle(ring, size.minDimension / 2 + 14.dp.toPx() * reach) }.press(label = if (muted) "Unmute" else "Mute") { call.mute(!muted) }
                .size(76.dp).clip(CircleShape).background(if (muted) panes.red.copy(alpha = 0.16f) else colours.primary),
            Alignment.Center,
        ) { Icon(if (muted) Icons.MicOff else Icons.Mic, null, Modifier.size(32.dp), tint = if (muted) panes.red else colours.onPrimary) }
        Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp), Alignment.CenterVertically) {
            Box(Modifier.size(48.dp).clip(CircleShape).background(colours.surfaceContainerHigh), Alignment.Center) { plus() }
            Box(Modifier.weight(1f).height(48.dp).clip(CircleShape).background(colours.surfaceContainerHigh).padding(horizontal = 8.dp), Alignment.CenterStart) { model() }
            Disc48(Icons.Speaker, if (call.loud) "Use the earpiece" else "Use the speaker", if (call.loud) colours.onSurface else colours.surfaceContainerHigh, if (call.loud) colours.surface else colours.onSurface) { call.loud(!call.loud) }
            Disc48(Icons.Close, "End the call", panes.red, Color.White, onClick = call::end)
        }
    }
}

@Composable
private fun Disc48(icon: ImageVector, label: String, fill: Color, ink: Color, onClick: () -> Unit) = Box(
    Modifier.press(label = label, onClick = onClick).size(48.dp).clip(CircleShape).background(fill), Alignment.Center,
) { Icon(icon, null, Modifier.size(21.dp), tint = ink) }

@Composable
private fun Disc(icon: ImageVector, label: String, fill: Color, ink: Color, glyph: Int = 21, enabled: Boolean = true, onClick: () -> Unit) = Box(
    Modifier.press(enabled, onClick = onClick).size(38.dp).clip(CircleShape).background(fill), Alignment.Center,
) { Icon(icon, label, Modifier.size(glyph.dp), tint = ink) }

/** A ring around a button that grows with your voice. */
@Composable
private fun Hearing(level: Double, button: @Composable () -> Unit) {
    val ring = MaterialTheme.colorScheme.primary.copy(alpha = 0.28f)
    val reach by animateFloatAsState(level.toFloat(), spring(stiffness = 900f), label = "voice")
    Box(Modifier.drawBehind { drawCircle(ring, size.minDimension / 2 + 9.dp.toPx() * reach) }) { button() }
}

/** Mute, and hang up. The screen stays on as long as they are there. */
@Composable
fun CallControls(call: Call) = Row(Modifier.keepScreenOn(), Arrangement.spacedBy(10.dp), Alignment.CenterVertically) {
    val panes = LocalPanes.current
    val muted = call.mic.muted
    Hearing(if (call.mic.hearing) call.mic.level else 0.0) {
        Disc(if (muted) Icons.MicOff else Icons.Mic, if (muted) "Unmute" else "Mute", MaterialTheme.colorScheme.surfaceContainerHighest, if (muted) panes.red else MaterialTheme.colorScheme.onSurface, 19) { call.mute(!muted) }
    }
    Disc(Icons.HangUp, "End the call", panes.red, Color.White, 18, onClick = call::end)
}

/** `then`, once the phone lets Vision use the microphone. `card`: it also asks to show one; turned down, it goes on without. */
@Composable
fun rememberMicrophone(client: VisionClient, card: Boolean, then: () -> Unit): () -> Unit {
    val context = LocalContext.current
    val go by rememberUpdatedState(then)
    fun heard() = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
    val allow = rememberLauncherForActivityResult(RequestMultiplePermissions()) {
        if (heard()) go() else client.toast("Vision can't use the microphone. Allow it in the phone's settings.")
    }
    return {
        val missing = listOfNotNull(
            if (heard()) null else Manifest.permission.RECORD_AUDIO,
            if (!card || mayShow(context)) null else Manifest.permission.POST_NOTIFICATIONS,
        )
        if (missing.isEmpty()) go() else allow.launch(missing.toTypedArray())
    }
}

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
fun BoxScope.AttachCard(menu: AttachMenu, composer: Composer, client: VisionClient, state: ChatsState) {
    val shoot = rememberCamera(composer, client)
    val photos = rememberLauncherForActivityResult(PickMultipleVisualMedia(10), composer::attach)
    val files = rememberLauncherForActivityResult(OpenMultipleDocuments(), composer::attach)
    val scope = rememberCoroutineScope()
    var picked by remember(state.project?.id) { mutableStateOf<Int?>(null) }  // a scout's threads at once, until the computer has it
    var saving by remember { mutableStateOf<Job?>(null) }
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
                .width(if (state.project == null) 240.dp else 272.dp).clip(shape).background(panes.group).border(0.75.dp, panes.glassEdge, shape).padding(horizontal = 14.dp, vertical = 10.dp),
        ) {
            AttachRow(Icons.Camera, "Camera") {
                menu.open = false
                shoot()
            }
            AttachRow(Icons.Photo, "Photos") {
                menu.open = false
                photos.launch(PickVisualMediaRequest(PickVisualMedia.ImageAndVideo))
            }
            AttachRow(Icons.Paperclip, "Files") {
                menu.open = false
                files.launch(arrayOf("*/*"))
            }
            // Vision reads and proposes, and waits for a yes before it changes anything. Not switched mid-reply.
            val chat = state.active
            if (chat != null) {
                val plan = chat.mode == "plan"
                AttachRow(Icons.Plan, "Plan mode", enabled = !chat.busy, on = plan) {
                    menu.open = false
                    client.talk.setMode(if (plan) "auto" else "plan")
                }
            }
            // In a scout's chat, how many threads it may run at once. It saves once the tapping stops.
            state.project?.let { project ->
                ThreadsRow(picked ?: project.settings.threadsAtOnce) { count ->
                    picked = count
                    saving?.cancel()
                    saving = scope.launch {
                        delay(500)
                        try { client.saveProject(project.id, "settings" to mapOf("max_threads" to count)) } catch (e: IOException) { client.toast("Couldn't change threads: ${explain(e)}") }
                        picked = null
                    }
                }
            }
        }
    }
}

@Composable
private fun AttachRow(icon: ImageVector, label: String, enabled: Boolean = true, on: Boolean = false, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().alpha(if (enabled) 1f else 0.4f).press(enabled, sink = 0.98f, onClick = onClick).semantics { if (on) stateDescription = "On" }.padding(horizontal = 6.dp, vertical = 9.dp),
    Arrangement.spacedBy(16.dp), Alignment.CenterVertically,
) {
    val green = LocalPanes.current.green
    Box(Modifier.size(42.dp).clip(CircleShape).background(if (on) green.copy(alpha = 0.18f) else LocalPanes.current.fill), Alignment.Center) {
        Icon(icon, null, Modifier.size(21.dp), tint = if (on) green else MaterialTheme.colorScheme.onSurface)
    }
    Text(label, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Normal))
    if (on) Icon(Icons.Check, null, Modifier.size(18.dp), tint = green)
}

@Composable
private fun ThreadsRow(now: Int, onStep: (Int) -> Unit) = Row(
    Modifier.fillMaxWidth().padding(horizontal = 6.dp, vertical = 9.dp), Arrangement.spacedBy(16.dp), Alignment.CenterVertically,
) {
    Box(Modifier.size(42.dp).clip(CircleShape).background(LocalPanes.current.fill), Alignment.Center) { Icon(Icons.Layers, null, Modifier.size(21.dp)) }
    Text("Threads", Modifier.weight(1f), maxLines = 1, style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.Normal))
    Row(Modifier.clip(CircleShape).background(LocalPanes.current.fill), verticalAlignment = Alignment.CenterVertically) {
        @Composable
        fun Step(glyph: ImageVector, what: String, to: Int) = Box(Modifier.press(to >= 1) { onStep(to) }.size(34.dp, 36.dp), Alignment.Center) {
            Icon(glyph, what, Modifier.size(15.dp), tint = if (to >= 1) MaterialTheme.colorScheme.onSurface else LocalPanes.current.faint)
        }
        Step(Icons.Less, "Fewer threads", now - 1)
        Text("$now", style = MaterialTheme.typography.bodyLarge)
        Step(Icons.Add, "More threads", now + 1)
    }
}

/** The phone's own camera app; what it takes is attached like a picked photo. */
@Composable
private fun rememberCamera(composer: Composer, client: VisionClient): () -> Unit {
    val context = LocalContext.current
    var shot by rememberSaveable { mutableStateOf<Uri?>(null) }  // the app may be gone by the time the camera is done
    val camera = rememberLauncherForActivityResult(TakePicture()) { taken -> if (taken) shot?.let { composer.attach(listOf(it)) } }
    val open = {
        val kept = File(context.cacheDir, "camera").apply { mkdirs() }
        // Long since on the computer, or dropped.
        kept.listFiles()?.filter { System.currentTimeMillis() - it.lastModified() > 3_600_000 }?.forEach(File::delete)
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", File(kept, "photo-${System.currentTimeMillis()}.jpg"))
        shot = uri
        try { camera.launch(uri) } catch (_: ActivityNotFoundException) { client.toast("This phone has no camera app.") }
    }
    // Listed in the manifest for the pairing scanner, the permission is needed here too.
    val allow = rememberLauncherForActivityResult(RequestPermission()) { allowed ->
        if (allowed) open() else client.toast("Vision can't use the camera. Allow it in the phone's settings.")
    }
    return {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) open()
        else allow.launch(Manifest.permission.CAMERA)
    }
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
