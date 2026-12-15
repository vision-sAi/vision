package com.vision.remote.ui

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.withInfiniteAnimationFrameMillis
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Look
import com.vision.remote.net.VisionClient.Link
import kotlinx.coroutines.delay

/** At `t` (0 to 1 through a round) the body is at `x`, `y`; it eases from one step to the next, and back to the first. */
private class Step(val t: Float, val x: Float, val y: Float)

/** What a buddy is up to. `period`: one round of its movement, in seconds; `still`: the moment in it to hold when it isn't moving. */
enum class Mood(
    val period: Float, val still: Float, internal val eyes: Eyes, private val hop: List<Step> = emptyList(),
    val dim: Boolean = false, val sad: Boolean = false, internal val extra: Extra? = null,
) {
    Asleep(4f, 1f, Eyes.Closed, listOf(Step(0f, 0f, 0f), Step(0.5f, 0f, 1f)), dim = true, extra = Extra.Zz),
    Waking(3f, 1.2f, Eyes.Squeeze, listOf(Step(0f, 0f, 0f), Step(0.4f, 0f, -4f), Step(0.7f, 0f, 0f))),
    Curious(3.2f, 0.8f, Eyes.Open, extra = Extra.Question),
    Focused(1.6f, 0.2f, Eyes.Focused),
    FoundIt(1.4f, 0.3f, Eyes.Star, listOf(Step(0f, 0f, 0f), Step(0.2f, 0f, -8f), Step(0.45f, 0f, -4f), Step(0.6f, 0f, 0f)), extra = Extra.Sparks),
    NeedsYou(
        1.6f, 0.5f, Eyes.Big, listOf(Step(0f, 0f, 0f), Step(0.15f, 0f, -4f), Step(0.3f, 0f, 0f), Step(0.45f, 0f, -4f), Step(0.6f, 0f, 0f)),
        extra = Extra.Bang,
    ),
    StillWaiting(4f, 2f, Eyes.Sad, sad = true, extra = Extra.Dots),
    Proud(1f, 0.3f, Eyes.Happy, listOf(Step(0f, 0f, 0f), Step(0.5f, 0f, -4f))),
    Worried(0.5f, 0.1f, Eyes.Small, listOf(Step(0f, -1.6f, 0f), Step(0.5f, 1.6f, 0f)), sad = true),
    OutCold(4f, 1f, Eyes.Cross, dim = true, extra = Extra.Zz),

    /** Being stroked on an empty chat: a contented bob, cheeks pink, hearts rising. Only ever the phone's own. */
    Petted(1.6f, 0.4f, Eyes.Happy, listOf(Step(0f, 0f, 0f), Step(0.5f, 0f, -0.3f)), extra = Extra.Hearts);

    /** Whether it is always on the move; the others only blink now and then. */
    val moves: Boolean get() = hop.isNotEmpty() || extra == Extra.Zz || extra == Extra.Dots || extra == Extra.Hearts

    /** Worth moving for in a list of them: something happened, or someone is waited for. */
    val stirring: Boolean get() = this in setOf(NeedsYou, StillWaiting, Worried, FoundIt, Waking)

    internal fun at(time: Float): Offset {
        val first = hop.firstOrNull() ?: return Offset.Zero
        val p = time / period % 1f
        val i = hop.indexOfLast { it.t <= p }
        val a = hop[i]
        val b = hop.getOrNull(i + 1) ?: Step(1f, first.x, first.y)
        val u = (p - a.t) / (b.t - a.t)
        val e = u * u * (3 - 2 * u)
        return Offset(a.x + (b.x - a.x) * e, a.y + (b.y - a.y) * e)
    }

    companion object {
        /** A project's mood, by the computer's name for it. */
        fun of(name: String): Mood = entries.firstOrNull { it.name.equals(name.replace("_", ""), ignoreCase = true) } ?: Asleep

        /** How Vision's own scout says the connection is doing. */
        fun of(link: Link) = when (link) {
            Link.Online -> Curious
            Link.Connecting -> Focused
            Link.Offline -> Asleep
            Link.Rejected -> Worried
        }
    }
}

/**
 * A scout's buddy: the iPhone's drawing (Shared/Buddy.swift), on the same 100 × 100 canvas. `moving` false holds one pose.
 * `props` are the marks around it, too small to read on a little one.
 */
@Composable
fun Buddy(look: Look, mood: Mood, size: Dp, modifier: Modifier = Modifier, moving: Boolean = true, props: Boolean = size >= 48.dp) {
    var time by remember(mood) { mutableFloatStateOf(mood.still) }
    var blinking by remember(mood) { mutableStateOf(false) }
    if (moving && mood.moves) LaunchedEffect(mood) {
        val began = withInfiniteAnimationFrameMillis { it }
        while (true) withInfiniteAnimationFrameMillis { time = (it - began) / 1000f }
    } else if (moving) LaunchedEffect(mood) {
        // Awake it only blinks: nothing is drawn in between.
        while (true) {
            delay(3500)
            blinking = true
            delay(120)
            blinking = false
        }
    }
    Canvas(modifier.size(size).clearAndSetSemantics {}) {
        scale(this.size.width / 100f, Offset.Zero) { buddy(look, mood, time, blinking, props) }
    }
}

/** One pose, filling whatever it is drawn on: for a widget, which can't move. */
fun DrawScope.still(look: Look, mood: Mood) = scale(size.width / 100f, Offset.Zero) { buddy(look, mood, mood.still, blinking = false, props = true) }

/**
 * Vision's own scout, `width` across its body; the frame hugs it rather than the square canvas. `pettable`: stroking it up
 * and down squishes it and leans it into the finger, happy, with hearts and a light tick a stroke, settling back to its mood
 * a moment after the hand goes. A sideways swipe stays the drawer's.
 */
@Composable
fun Scout(mood: Mood, width: Dp, modifier: Modifier = Modifier, pettable: Boolean = false) {
    val canvas = width / 0.7f
    var petted by remember { mutableStateOf(false) }
    var squish by remember { mutableFloatStateOf(0f) }  // + pressed down, − stretched up after the hand
    var lean by remember { mutableFloatStateOf(0f) }
    var letGo by remember { mutableStateOf(0) }
    val springy = spring<Float>(0.45f, 500f)
    val squished by animateFloatAsState(squish, springy, label = "squish")
    val leaning by animateFloatAsState(lean, springy, label = "lean")
    val touch = LocalHapticFeedback.current
    LaunchedEffect(letGo) {
        if (letGo == 0) return@LaunchedEffect
        delay(1400)
        petted = false
    }
    val stroking = if (!pettable) Modifier else Modifier.semantics {
        customActions = listOf(CustomAccessibilityAction("Pet") {
            petted = true
            letGo += 1
            true
        })
    }.pointerInput(Unit) {
        var travel = 0f
        var direction = 0f
        detectVerticalDragGestures(
            onDragStart = { travel = 0f; direction = 0f },
            onDragEnd = { squish = 0f; lean = 0f; letGo += 1 },
            onDragCancel = { squish = 0f; lean = 0f; letGo += 1 },
        ) { change, dy ->
            change.consume()
            if (kotlin.math.abs(dy) < 0.5f) return@detectVerticalDragGestures
            travel += kotlin.math.abs(dy)
            val way = if (dy > 0) 1f else -1f
            if (!petted && travel > 24.dp.toPx()) {
                petted = true
                touch.performHapticFeedback(HapticFeedbackType.SegmentTick)
            } else if (petted && direction != 0f && way != direction) touch.performHapticFeedback(HapticFeedbackType.SegmentTick)
            direction = way
            squish = way * minOf(1f, kotlin.math.abs(dy) / 5.dp.toPx())
            // Nuzzles toward the side the finger is on.
            lean = ((change.position.x - size.width / 2f) / (size.width / 2f)).coerceIn(-1f, 1f) * 6f
        }
    }
    Box(modifier.size(width, canvas * 0.66f).then(stroking).clearAndSetSemantics { if (pettable) contentDescription = "Vision" }, Alignment.Center) {
        Buddy(
            VISION, if (petted) Mood.Petted else mood, canvas,
            Modifier.requiredSize(canvas).graphicsLayer {
                // The feet sit about 82% down the canvas: it squishes and leans from there.
                transformOrigin = TransformOrigin(0.5f, 0.82f)
                scaleX = 1 + squished * 0.05f
                scaleY = 1 - squished * 0.08f
                rotationZ = leaning
            },
            props = mood == Mood.Asleep || petted,
        )
    }
}

val VISION = Look(hue = 248, trait = "sprout")

private fun path(d: String): Path = PathParser().parsePathString(d).toPath()

private fun sparkle(r: Float): Path {
    val k = r * 0.18f
    return path("M0 ${-r}Q$k ${-k} $r 0Q$k $k 0 ${r}Q${-k} $k ${-r} 0Q${-k} ${-k} 0 ${-r}Z")
}

/** Each eye about its own centre, +x toward the nose; `line` ones are strokes. */
internal enum class Eyes(d: String, val line: Boolean = false, val shine: List<Offset> = emptyList()) {
    Open("M-3.5 -1.5C-3.5 -6.17 3.5 -6.17 3.5 -1.5V1.5C3.5 6.17 -3.5 6.17 -3.5 1.5Z", shine = listOf(Offset(1.2f, -2.2f))),
    Big("M-4 -3C-4 -8.33 4 -8.33 4 -3V3C4 8.33 -4 8.33 -4 3Z", shine = listOf(Offset(1.4f, -3.6f), Offset(-1.6f, 2.6f))),
    Closed("M-4 0.5Q0 3.5 4 0.5", true),
    Focused("M-3.5 -0.5H3.5V1.5C3.5 6.17 -3.5 6.17 -3.5 1.5Z", shine = listOf(Offset(1.4f, 0.6f))),
    Sad("M-3.5 -1L3.5 -3.6V1C3.5 5.67 -3.5 5.67 -3.5 1Z", shine = listOf(Offset(1.2f, -1.6f))),
    Small("M-2 0C-2 -2.67 2 -2.67 2 0C2 2.67 -2 2.67 -2 0Z"),
    Squeeze("M-3 -3.5L2.5 0L-3 3.5", true),
    Happy("M-4 2Q0 -4 4 2", true),
    Star("M0 -5Q0.9 -0.9 5 0Q0.9 0.9 0 5Q-0.9 0.9 -5 0Q-0.9 -0.9 0 -5Z"),
    Cross("M-3 -3L3 3M3 -3L-3 3", true);

    val path = path(d)
}

/** The marks around a buddy. */
internal enum class Extra { Zz, Question, Bang, Dots, Sparks, Hearts }

private object Shapes {
    val body = path("M30 38H70C78.28 38 85 44.72 85 53V63C85 71.28 78.28 78 70 78H30C21.72 78 15 71.28 15 63V53C15 44.72 21.72 38 30 38Z")
    val rim = path("M21.5 46Q24.5 41 31 41H69Q75.5 41 78.5 46")
    val underside = path("M24 74.5Q50 79 76 74.5")
    val feet = path("M25 74h11v5q0 3.5-3.5 3.5h-4q-3.5 0-3.5-3.5ZM64 74h11v5q0 3.5-3.5 3.5h-4q-3.5 0-3.5-3.5Z")
    val stem = path("M50 39V30")
    val leaves = path("M50 31Q43 21 36 25Q41 32 50 31ZM50 30Q57 18 66 21Q61 30 50 30Z")
    val leavesDown = path("M50 31Q42 27 37 33Q44 36 50 31ZM50 31Q58 27 63 33Q56 36 50 31Z")
    val ears = path("M19 44Q17 30 22 26Q29 32 33 40ZM81 44Q83 30 78 26Q71 32 67 40Z")
    val earsDown = path("M19 44Q19 35 26 33Q31 37 33 40ZM81 44Q81 35 74 33Q69 37 67 40Z")
    val earsInner = path("M22 40Q21 33 23 30Q27 34 29 39ZM78 40Q79 33 77 30Q73 34 71 39Z")
    val curl = path("M49 39C45 31 52 25 57 28C61 31 57 36 53 33")
    val antenna = path("M67.5 39V27")
    val zed = path("M77 26h6l-6 7h6")
    val question = path("M82 19.5C82 15 89 15 89 19.5C89 21.5 87.5 22.3 86.5 22.8C85.5 23.3 85.5 24 85.5 25")
    val bang = path("M87 17v8")
    val spark = sparkle(4f)
    val heart = path("M0 3C-3.4 0.4 -4.4 -1.2 -4.4 -2.6C-4.4 -4.6 -1.8 -5.4 0 -3.2C1.8 -5.4 4.4 -4.6 4.4 -2.6C4.4 -1.2 3.4 0.4 0 3Z")
}

private val Blush = Color(0xFFFF85AD)

private val Amber = Color(0xFFF5A624)
private fun line(width: Float) = Stroke(width, cap = StrokeCap.Round, join = StrokeJoin.Round)

/** Which of `n` equal parts of a `period` this is. */
private fun part(time: Float, period: Float, n: Int, begin: Float = 0f): Int =
    minOf(n - 1, (((time - begin) / period % 1f + 1f) % 1f * n).toInt())

private fun DrawScope.buddy(look: Look, mood: Mood, time: Float, blinking: Boolean, props: Boolean) {
    val hue = ((look.hue % 360 + 360) % 360).toFloat()
    val dim = mood.dim
    val top = if (dim) Color.hsl(hue, 0.24f, 0.52f) else Color.hsl(hue, 0.58f, 0.70f)
    val bottom = if (dim) Color.hsl(hue, 0.26f, 0.40f) else Color.hsl(hue, 0.54f, 0.55f)
    val low = if (dim) Color.hsl(hue, 0.24f, 0.36f) else Color.hsl(hue, 0.48f, 0.44f)
    val ink = Color.hsl(hue, 0.35f, 0.12f)
    withTransform({ translate(50f, 83f); scale(1f, 4f / 31f, Offset.Zero) }) {
        drawCircle(Brush.radialGradient(listOf(Color(0x4D000000), Color.Transparent), Offset.Zero, 31f), 31f, Offset.Zero)
    }
    val at = mood.at(time)
    translate(at.x, at.y) {
        trait(look.trait, mood, time, hue, top, low)
        drawPath(Shapes.feet, low)
        drawPath(Shapes.body, Brush.verticalGradient(listOf(top, bottom), 38f, 78f))
        drawPath(Shapes.rim, Color.White.copy(alpha = if (dim) 0.14f else 0.32f), style = line(1.6f))
        drawPath(Shapes.underside, low.copy(alpha = 0.55f), style = line(1.6f))
        if (mood == Mood.Petted) for (side in listOf(-1f, 1f)) {
            drawOval(Blush.copy(alpha = 0.5f), Offset(50 + side * 21 - 4.2f, 63 - 2.3f), androidx.compose.ui.geometry.Size(8.4f, 4.6f))
        }
        val eyes = if (blinking) Eyes.Closed else mood.eyes
        for (side in listOf(-1f, 1f)) withTransform({
            translate(50 + side * 12.5f, 57f + if (mood == Mood.Focused) 2f else 0f)
            scale(-side * 1.35f, 1.35f, Offset.Zero)
        }) {
            if (eyes.line) drawPath(eyes.path, ink, style = line(1.8f)) else drawPath(eyes.path, ink)
            eyes.shine.forEachIndexed { i, spot ->
                drawCircle(Color.White.copy(alpha = if (i == 0) 0.85f else 0.45f), if (i == 0) 1.15f else 0.7f, spot)
            }
        }
    }
    if (props) mood.extra?.let { extra(it, time, hue) }
}

private fun DrawScope.trait(trait: String, mood: Mood, time: Float, hue: Float, top: Color, low: Color) {
    val droop = mood.sad || mood.dim
    when (trait) {
        "sprout" -> {
            drawPath(Shapes.stem, Color(0xFF3B8C4F), style = line(2.2f))
            val leaves = if (droop) Shapes.leavesDown else Shapes.leaves
            val box = leaves.getBounds()
            val greens = if (mood.dim) listOf(Color(0xFF4F9961), Color(0xFF2E6E40)) else listOf(Color(0xFF7DE394), Color(0xFF40AD59))
            drawPath(leaves, Brush.verticalGradient(greens, box.top, box.bottom))
        }
        "ears" -> {
            drawPath(if (droop) Shapes.earsDown else Shapes.ears, top)
            if (!droop) drawPath(Shapes.earsInner, Color.hsl(hue, 0.70f, 0.82f))
        }
        "curl" -> drawPath(Shapes.curl, top, style = line(3.2f))
        else -> {
            drawPath(Shapes.antenna, low, style = line(2.2f))
            val bulb = when {
                mood == Mood.NeedsYou -> Amber
                mood == Mood.Proud || mood == Mood.FoundIt -> Color(0xFF40CF6E)
                droop -> low
                else -> Color.hsl(hue, 0.70f, 0.88f)
            }
            drawCircle(
                Brush.radialGradient(0f to Color.White.copy(alpha = 0.9f), 0.35f to bulb, 1f to bulb, center = Offset(66.4f, 23.1f), radius = 5.8f),
                3.6f, Offset(67.5f, 24.5f), alpha = if (mood == Mood.NeedsYou && part(time, 0.8f, 2) == 0) 0.35f else 1f,
            )
        }
    }
}

private fun DrawScope.extra(extra: Extra, time: Float, hue: Float) {
    when (extra) {
        Extra.Zz -> for (begin in listOf(0f, 1.5f)) {
            val u = ((time - begin) / 3f % 1f + 1f) % 1f
            val alpha = if (u < 0.2f) u / 0.2f else if (u < 0.7f) 1f else (1 - u) / 0.3f
            translate(9 * u, -10 * u) { drawPath(Shapes.zed, Color.hsl(hue, 0.40f, 0.78f), alpha, line(1.8f)) }
        }
        Extra.Question -> {
            val colour = Color.hsl(hue, 0.60f, 0.85f)
            drawPath(Shapes.question, colour, style = line(2.2f))
            drawCircle(colour, 1.3f, Offset(85.5f, 30f))
        }
        Extra.Bang -> {
            val alpha = if (part(time, 0.8f, 4) == 3) 0.35f else 1f
            drawPath(Shapes.bang, Amber, alpha, line(3f))
            drawCircle(Amber, 1.7f, Offset(87f, 30.5f), alpha)
        }
        Extra.Dots -> for (i in 0..2) {
            drawCircle(Color.hsl(hue, 0.20f, 0.72f), 1.7f, Offset(79f + i * 6, 28f), if (part(time, 2.4f, 4) == i) 1f else 0.3f)
        }
        Extra.Hearts -> for ((x, begin) in listOf(80f to 0f, 22f to 0.7f, 68f to 1.25f)) {
            val u = ((time - begin) / 1.8f % 1f + 1f) % 1f
            val alpha = if (u < 0.15f) u / 0.15f else if (u < 0.6f) 1f else (1 - u) / 0.4f
            withTransform({
                translate(x + kotlin.math.sin(u * Math.PI.toFloat() * 2) * 2, 38 - 20 * u)
                scale(0.7f + 0.4f * u, 0.7f + 0.4f * u, Offset.Zero)
            }) { drawPath(Shapes.heart, Blush, alpha) }
        }
        Extra.Sparks -> for ((x, y, begin) in listOf(Triple(84f, 22f, 0f), Triple(13f, 30f, 0.35f), Triple(89f, 44f, 0.7f))) {
            if (part(time, 1.05f, 3, begin) == 1) translate(x, y) { drawPath(Shapes.spark, Color(0xFFFFD66B)) }
        }
    }
}
