package com.vision.remote.ui

import android.os.Build
import android.view.RoundedCorner
import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animate
import androidx.compose.animation.core.spring
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.systemBars
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Outline
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.min
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.pow

/** Where the chat is on its way off the drawer: 0 home, 1 out. */
@Stable
class DrawerSlide(private val scope: CoroutineScope) {
    var at by mutableFloatStateOf(0f)
        private set
    var isOpen by mutableStateOf(false)
        private set
    private var moving: Job? = null

    fun pull(by: Float) {
        moving?.cancel()
        at = (at + by).coerceIn(0f, 1f)
    }

    /** `velocity`: drawers a second, the finger's as it let go. */
    fun settle(open: Boolean, velocity: Float = 0f) {
        isOpen = open
        moving?.cancel()
        moving = scope.launch {
            // SwiftUI's unbouncing spring of 0.35 s.
            animate(at, if (open) 1f else 0f, velocity, spring(Spring.DampingRatioNoBouncy, (2 * PI / 0.35).pow(2).toFloat(), 0.001f)) { value, _ ->
                at = value.coerceIn(0f, 1f)
            }
        }
    }
}

/**
 * The drawer waits, still, under the chat, which slides right to show it and floats there as a card a little smaller
 * than the screen. A pull anywhere on the chat opens it; a pull back, or a tap on the card, closes it. SideDrawer.swift
 * is its twin. Everything that moves is read while drawing, so a slide lays nothing out again.
 */
@Composable
fun SideDrawer(slide: DrawerSlide, pulls: Boolean, drawer: @Composable () -> Unit, content: @Composable () -> Unit) {
    val focus = LocalFocusManager.current
    val touch = LocalHapticFeedback.current
    val panes = LocalPanes.current
    val ink = MaterialTheme.colorScheme.onSurface
    val page = MaterialTheme.colorScheme.background
    val density = LocalDensity.current
    val top = WindowInsets.systemBars.getTop(density).toFloat()
    val bottom = WindowInsets.systemBars.getBottom(density).toFloat()
    val view = LocalView.current
    val radius = remember(view, density) {
        val glass = if (Build.VERSION.SDK_INT >= 31) view.rootWindowInsets?.getRoundedCorner(RoundedCorner.POSITION_TOP_LEFT)?.radius else null
        glass?.takeIf { it > 0 }?.toFloat() ?: with(density) { 36.dp.toPx() }
    }
    BackHandler(slide.isOpen) { slide.settle(false) }
    BoxWithConstraints(Modifier.fillMaxSize().drawBehind {
        drawRect(panes.backdrop)
        val reach = maxOf(size.width, size.height)
        val lit = Offset(-0.1f * size.width, -0.05f * size.height)
        val low = Offset(1.1f * size.width, 1.05f * size.height)
        drawRect(Brush.radialGradient(listOf(panes.glowTop, panes.glowTop.copy(alpha = 0f)), lit, reach * 0.75f))
        drawRect(Brush.radialGradient(listOf(panes.glowBottom, panes.glowBottom.copy(alpha = 0f)), low, reach * 0.7f))
    }) {
        val width = min(maxWidth * 0.78f, 320.dp)
        val widthPx = with(density) { width.toPx() }
        Box(
            Modifier.fillMaxSize().draggable(
                rememberDraggableState { slide.pull(it / widthPx) }, Orientation.Horizontal, enabled = pulls || slide.isOpen,
                onDragStarted = { focus.clearFocus() },
                onDragStopped = { velocity ->
                    val speed = velocity / widthPx
                    val open = if (abs(speed) > 0.8f) speed > 0 else slide.at > 0.5f
                    if (open != slide.isOpen) touch.performHapticFeedback(HapticFeedbackType.GestureThresholdActivate)
                    slide.settle(open, speed)
                },
            )
        ) {
            Box(
                Modifier.width(width).fillMaxHeight().graphicsLayer { alpha = slide.at }
                    .then(if (slide.isOpen) Modifier else Modifier.clearAndSetSemantics {})
            ) { drawer() }
            Box(Modifier.fillMaxSize().graphicsLayer {
                val out = slide.at
                transformOrigin = TransformOrigin(0f, (top + (size.height - top - bottom) / 2) / size.height)
                translationX = out * widthPx
                scaleX = 1 - 0.08f * out
                scaleY = scaleX
                shape = Card(top * out, bottom * out, radius * minOf(1f, out * 20))
                clip = out > 0
                shadowElevation = 28.dp.toPx() * out
            }) {
                content()
                if (slide.isOpen) Box(Modifier.fillMaxSize().clickable(null, null, onClickLabel = "Back to the chat") { slide.settle(false) })
                Box(Modifier.fillMaxSize().drawBehind {
                    val out = slide.at
                    if (out == 0f) return@drawBehind
                    drawRect(page.copy(alpha = 0.18f * out))
                    drawRoundRect(
                        ink.copy(alpha = 0.18f * minOf(1f, out * 20)), Offset(0f, top * out),
                        Size(size.width, size.height - (top + bottom) * out), CornerRadius(radius), style = Stroke(1.5.dp.toPx()),
                    )
                })
            }
        }
    }
}

/** The screen less the room its bars take. */
private data class Card(val top: Float, val bottom: Float, val radius: Float) : Shape {
    override fun createOutline(size: Size, layoutDirection: LayoutDirection, density: Density): Outline =
        Outline.Rounded(RoundRect(0f, top, size.width, size.height - bottom, CornerRadius(radius)))
}

@Composable
fun rememberDrawerSlide(): DrawerSlide {
    val scope = rememberCoroutineScope()
    return remember { DrawerSlide(scope) }
}
