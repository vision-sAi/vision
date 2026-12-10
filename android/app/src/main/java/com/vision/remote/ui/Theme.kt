package com.vision.remote.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.sp

/** What Panes (the desktop and iPhone apps' look) has and Material has no name for. Theme.swift holds the same values. */
@Immutable
data class Panes(
    val bubble: Brush,       // the user's own words, white on it
    val backdrop: Color,     // behind the drawer, with the two glows over it
    val glowTop: Color,
    val glowBottom: Color,
    val waiting: Color,      // a chat that needs you
    val ready: Color,
    val added: Color,        // a diff's lines
    val removed: Color,
)

val LocalPanes = staticCompositionLocalOf { lightPanes }

private val lightPanes = Panes(
    bubble = Brush.linearGradient(listOf(Color(0xFF7C5CFF), Color(0xFF5B8CFF)), Offset.Zero, Offset.Infinite),
    backdrop = Color(0xFFEEECF6), glowTop = Color(0xFFD9CFFF), glowBottom = Color(0xFFCFE0FF),
    waiting = Color(0xFFC88400), ready = Color(0xFF1FA86A), added = Color(0x331FA86A), removed = Color(0x33E5484D),
)
private val darkPanes = Panes(
    bubble = Brush.linearGradient(listOf(Color(0xFF3B3070), Color(0xFF2A3A6C)), Offset.Zero, Offset.Infinite),
    backdrop = Color(0xFF0E0C15), glowTop = Color(0xFF3B2A75), glowBottom = Color(0xFF1B3A73),
    waiting = Color(0xFFFFC46B), ready = Color(0xFF5BE3A0), added = Color(0x335BE3A0), removed = Color(0x33FF6B70),
)

private val light = lightColorScheme(
    primary = Color(0xFF7C5CFF), onPrimary = Color.White,
    primaryContainer = Color(0xFFE9E3FF), onPrimaryContainer = Color(0xFF2B1A75),
    secondaryContainer = Color(0xFFE9E3FF), onSecondaryContainer = Color(0xFF2B1A75),
    background = Color.White, onBackground = Color(0xFF1B1826),
    surface = Color.White, onSurface = Color(0xFF1B1826), onSurfaceVariant = Color(0xFF6A6579),
    surfaceContainerLowest = Color.White, surfaceContainerLow = Color(0xFFFAF9FE), surfaceContainer = Color(0xFFF5F3FB),
    surfaceContainerHigh = Color(0xFFF0EDF8), surfaceContainerHighest = Color(0xFFEAE6F4), surfaceVariant = Color(0xFFF0EDF8),
    outline = Color(0xFFA49EB5), outlineVariant = Color(0xFFE2DEEC), error = Color(0xFFD0343A),
)
private val dark = darkColorScheme(
    primary = Color(0xFF8B6CFF), onPrimary = Color.White,
    primaryContainer = Color(0xFF3B3070), onPrimaryContainer = Color(0xFFE5DEFF),
    secondaryContainer = Color(0xFF3B3070), onSecondaryContainer = Color(0xFFE5DEFF),
    background = Color(0xFF17151F), onBackground = Color(0xFFECEAF3),
    surface = Color(0xFF17151F), onSurface = Color(0xFFECEAF3), onSurfaceVariant = Color(0xFFA39EB3),
    surfaceContainerLowest = Color(0xFF12101A), surfaceContainerLow = Color(0xFF1E1B28), surfaceContainer = Color(0xFF221F2D),
    surfaceContainerHigh = Color(0xFF252232), surfaceContainerHighest = Color(0xFF2E2A3D), surfaceVariant = Color(0xFF252232),
    outline = Color(0xFF6F6982), outlineVariant = Color(0xFF353046), error = Color(0xFFFF7A80),
)

/** Material's sizes without its letter spacing, which reads loose in a page of prose. */
private val type = Typography().run {
    copy(
        bodyLarge = bodyLarge.copy(letterSpacing = 0.sp), bodyMedium = bodyMedium.copy(letterSpacing = 0.sp),
        bodySmall = bodySmall.copy(letterSpacing = 0.sp), titleMedium = titleMedium.copy(letterSpacing = 0.sp),
        labelMedium = labelMedium.copy(letterSpacing = 0.sp),
    )
}

@Composable
fun VisionTheme(content: @Composable () -> Unit) {
    val night = isSystemInDarkTheme()
    CompositionLocalProvider(LocalPanes provides if (night) darkPanes else lightPanes) {
        MaterialTheme(colorScheme = if (night) dark else light, typography = type, content = content)
    }
}
