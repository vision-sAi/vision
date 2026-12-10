package com.vision.remote.ui

import androidx.compose.animation.core.withInfiniteAnimationFrameMillis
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
import com.vision.remote.net.VisionClient.Link
import kotlinx.coroutines.delay

/** How Vision's scout feels, which says how the connection is doing. `period` is one round of its movement, in seconds. */
enum class Mood(val period: Float, val still: Float) {
    Idle(3.2f, 0.8f), Thinking(1.6f, 0.2f), Asleep(4f, 1f), Worried(0.5f, 0.1f);

    companion object {
        fun of(link: Link) = when (link) {
            Link.Online -> Idle
            Link.Connecting -> Thinking
            Link.Offline -> Asleep
            Link.Rejected -> Worried
        }
    }
}

/** Vision's scout, `width` across its body: the iPhone's drawing (Shared/Buddy.swift), on the same 100 × 100 canvas. */
@Composable
fun Scout(mood: Mood, width: Dp, modifier: Modifier = Modifier) {
    var time by remember(mood) { mutableFloatStateOf(mood.still) }
    var blinking by remember(mood) { mutableStateOf(false) }
    if (mood == Mood.Asleep || mood == Mood.Worried) LaunchedEffect(mood) {
        val began = withInfiniteAnimationFrameMillis { it }
        while (true) withInfiniteAnimationFrameMillis { time = (it - began) / 1000f }
    } else LaunchedEffect(mood) {
        // Awake it only blinks: nothing is drawn in between.
        while (true) {
            delay(3500)
            blinking = true
            delay(120)
            blinking = false
        }
    }
    val canvas = width / 0.7f
    Box(modifier.size(width, canvas * 0.66f).clearAndSetSemantics {}, Alignment.Center) {
        Canvas(Modifier.requiredSize(canvas)) {
            scale(size.width / 100f, Offset.Zero) { scout(mood, time, blinking) }
        }
    }
}

private fun path(d: String): Path = PathParser().parsePathString(d).toPath()

private object Shapes {
    val body = path("M30 38H70C78.28 38 85 44.72 85 53V63C85 71.28 78.28 78 70 78H30C21.72 78 15 71.28 15 63V53C15 44.72 21.72 38 30 38Z")
    val rim = path("M21.5 46Q24.5 41 31 41H69Q75.5 41 78.5 46")
    val underside = path("M24 74.5Q50 79 76 74.5")
    val feet = path("M25 74h11v5q0 3.5-3.5 3.5h-4q-3.5 0-3.5-3.5ZM64 74h11v5q0 3.5-3.5 3.5h-4q-3.5 0-3.5-3.5Z")
    val stem = path("M50 39V30")
    val leaves = path("M50 31Q43 21 36 25Q41 32 50 31ZM50 30Q57 18 66 21Q61 30 50 30Z")
    val leavesDown = path("M50 31Q42 27 37 33Q44 36 50 31ZM50 31Q58 27 63 33Q56 36 50 31Z")
    val zed = path("M77 26h6l-6 7h6")
    // Each eye about its own centre, +x toward the nose.
    val open = path("M-3.5 -1.5C-3.5 -6.17 3.5 -6.17 3.5 -1.5V1.5C3.5 6.17 -3.5 6.17 -3.5 1.5Z")
    val closed = path("M-4 0.5Q0 3.5 4 0.5")
    val focused = path("M-3.5 -0.5H3.5V1.5C3.5 6.17 -3.5 6.17 -3.5 1.5Z")
    val small = path("M-2 0C-2 -2.67 2 -2.67 2 0C2 2.67 -2 2.67 -2 0Z")
}

private const val HUE = 248f
private fun line(width: Float) = Stroke(width, cap = StrokeCap.Round, join = StrokeJoin.Round)

private fun DrawScope.scout(mood: Mood, time: Float, blinking: Boolean) {
    val asleep = mood == Mood.Asleep
    val top = if (asleep) Color.hsl(HUE, 0.24f, 0.52f) else Color.hsl(HUE, 0.58f, 0.70f)
    val bottom = if (asleep) Color.hsl(HUE, 0.26f, 0.40f) else Color.hsl(HUE, 0.54f, 0.55f)
    val low = if (asleep) Color.hsl(HUE, 0.24f, 0.36f) else Color.hsl(HUE, 0.48f, 0.44f)
    val ink = Color.hsl(HUE, 0.35f, 0.12f)
    withTransform({ translate(50f, 83f); scale(1f, 4f / 31f, Offset.Zero) }) {
        drawCircle(Brush.radialGradient(listOf(Color(0x4D000000), Color.Transparent), Offset.Zero, 31f), 31f, Offset.Zero)
    }
    // There and back once a round, eased at both ends.
    val round = time / mood.period % 1f
    val half = if (round < 0.5f) round * 2 else 2 - round * 2
    val eased = half * half * (3 - 2 * half)
    val x = if (mood == Mood.Worried) -1.6f + 3.2f * eased else 0f
    val y = if (asleep) eased else 0f
    translate(x, y) {
        drawPath(Shapes.stem, Color(0xFF3B8C4F), style = line(2.2f))
        val leaves = if (asleep || mood == Mood.Worried) Shapes.leavesDown else Shapes.leaves
        val box = leaves.getBounds()
        val greens = if (asleep) listOf(Color(0xFF4F9961), Color(0xFF2E6E40)) else listOf(Color(0xFF7DE394), Color(0xFF40AD59))
        drawPath(leaves, Brush.verticalGradient(greens, box.top, box.bottom))
        drawPath(Shapes.feet, low)
        drawPath(Shapes.body, Brush.verticalGradient(listOf(top, bottom), 38f, 78f))
        drawPath(Shapes.rim, Color.White.copy(alpha = if (asleep) 0.14f else 0.32f), style = line(1.6f))
        drawPath(Shapes.underside, low.copy(alpha = 0.55f), style = line(1.6f))
        for (side in listOf(-1f, 1f)) withTransform({
            translate(50 + side * 12.5f, 57f + if (mood == Mood.Thinking) 2f else 0f)
            scale(-side * 1.35f, 1.35f, Offset.Zero)
        }) {
            if (asleep || blinking) drawPath(Shapes.closed, ink, style = line(1.8f))
            else {
                drawPath(when (mood) { Mood.Thinking -> Shapes.focused; Mood.Worried -> Shapes.small; else -> Shapes.open }, ink)
                if (mood == Mood.Idle) drawCircle(Color.White.copy(alpha = 0.85f), 1.15f, Offset(1.2f, -2.2f))
                if (mood == Mood.Thinking) drawCircle(Color.White.copy(alpha = 0.85f), 1.15f, Offset(1.4f, 0.6f))
            }
        }
    }
    if (asleep) for (begin in listOf(0f, 1.5f)) {
        val u = ((time - begin) / 3f % 1f + 1f) % 1f
        val alpha = if (u < 0.2f) u / 0.2f else if (u < 0.7f) 1f else (1 - u) / 0.3f
        translate(9 * u, -10 * u) { drawPath(Shapes.zed, Color.hsl(HUE, 0.40f, 0.78f), alpha, line(1.8f)) }
    }
}
