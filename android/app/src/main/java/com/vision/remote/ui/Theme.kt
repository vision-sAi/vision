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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.sp
import com.vision.remote.R

/**
 * What Panes (the desktop and iPhone apps' look) has and Material has no name for. Theme.swift holds the same values;
 * the greys are the iPhone's own, which Swift asks the system for.
 */
@Immutable
data class Panes(
    val bubble: List<Color>,  // the user's own words, white on it
    val pill: List<Color>,    // the New chat button
    val backdrop: Color,      // behind the chat and its drawer, with the two glows over it
    val glowTop: Color,
    val glowBottom: Color,
    val glass: Color,         // the round buttons over the chat
    val glassEdge: Color,
    val fill: Color,          // a chip, a code block, a row to pick
    val faint: Color,         // words quieter than onSurfaceVariant: clocks, hints
    val sheet: Color,         // a page or card over the chat
    val group: Color,         // a group of rows on a sheet
    val line: Color,
    val waiting: Color,       // a chat that needs you
    val working: Color,
    val green: Color,
    val red: Color,
    val shell: Color = Color(0xFFFD5DB1),
    val goal: Color = Color(0xFF14B8A6),  // a `/goal`, typed or under way
)

val LocalPanes = staticCompositionLocalOf { lightPanes }

/** The iPhone's own colours, for the tile that starts a row. */
enum class Tint(private val light: Long, private val dark: Long) {
    Blue(0xFF0088FF, 0xFF0091FF), Indigo(0xFF6155F5, 0xFF6D7CFF), Pink(0xFFFF2D55, 0xFFFF375F), Purple(0xFFCB30E0, 0xFFDB34F2),
    Teal(0xFF00C3D0, 0xFF00D2E0), Orange(0xFFFF8D28, 0xFFFF9230), Gray(0xFF8E8E93, 0xFF8E8E93);

    val colour: Color @Composable get() = Color(if (isSystemInDarkTheme()) dark else light)
}

val lightPanes = Panes(
    bubble = listOf(Color(0xFF7C5CFF), Color(0xFF5B8CFF)), pill = listOf(Color(0xFF7C5CFF), Color(0xFF5B8CFF)),
    backdrop = Color(0xFFEEECF6), glowTop = Color(0xFFD9CFFF), glowBottom = Color(0xFFCFE0FF),
    glass = Color(0xF2F8F7FC), glassEdge = Color(0x1F000000), fill = Color(0x1F787880), faint = Color(0x573C3C43),
    sheet = Color(0xFFF2F2F7), group = Color.White, line = Color(0x2E3C3C43),
    waiting = Color(0xFFCB30E0), working = Color(0xFFFF8D28), green = Color(0xFF34C759), red = Color(0xFFFF383C),
)
val darkPanes = Panes(
    bubble = listOf(Color(0xFF3B3070), Color(0xFF2A3A6C)), pill = listOf(Color(0xFF8B6CFF), Color(0xFF6E9BFF)),
    backdrop = Color(0xFF0E0C15), glowTop = Color(0xFF3B2A75), glowBottom = Color(0xFF1B3A73),
    glass = Color(0xF232303D), glassEdge = Color(0x24FFFFFF), fill = Color(0x52787880), faint = Color(0x57EBEBF5),
    sheet = Color(0xFF1C1C1E), group = Color(0xFF2C2C2E), line = Color(0x3DEBEBF5),
    waiting = Color(0xFFDB34F2), working = Color(0xFFFF9230), green = Color(0xFF30D158), red = Color(0xFFFF4245),
)

private val light = lightColorScheme(
    primary = Color(0xFF7C5CFF), onPrimary = Color.White,
    primaryContainer = Color(0xFFE9E3FF), onPrimaryContainer = Color(0xFF2B1A75),
    secondaryContainer = Color(0xFFE9E3FF), onSecondaryContainer = Color(0xFF2B1A75),
    background = Color.White, onBackground = Color.Black,
    surface = Color.White, onSurface = Color.Black, onSurfaceVariant = Color(0xFF85858B),
    surfaceContainerLowest = Color.White, surfaceContainerLow = Color(0xFFF2F2F7), surfaceContainer = Color(0xFFFAF9FE),
    surfaceContainerHigh = Color(0xFFFAF9FE), surfaceContainerHighest = Color(0xFFE9E9EB), surfaceVariant = Color(0xFFFAF9FE),
    outline = Color(0xFFB9B9BE), outlineVariant = Color(0xFFD9D9DE), error = Color(0xFFFF383C),
)
private val dark = darkColorScheme(
    primary = Color(0xFF8B6CFF), onPrimary = Color.White,
    primaryContainer = Color(0xFF3B3070), onPrimaryContainer = Color(0xFFE5DEFF),
    secondaryContainer = Color(0xFF3B3070), onSecondaryContainer = Color(0xFFE5DEFF),
    background = Color(0xFF17151F), onBackground = Color.White,
    surface = Color(0xFF17151F), onSurface = Color.White, onSurfaceVariant = Color(0xFF98979F),
    surfaceContainerLowest = Color(0xFF12101A), surfaceContainerLow = Color(0xFF1C1C1E), surfaceContainer = Color(0xFF252232),
    surfaceContainerHigh = Color(0xFF252232), surfaceContainerHighest = Color(0xFF38363F), surfaceVariant = Color(0xFF252232),
    outline = Color(0xFF66656D), outlineVariant = Color(0xFF3A3843), error = Color(0xFFFF4245),
)

/** Inter: the closest to the iPhone's own face that may be given out with an app (licenses/Inter-OFL.txt). */
@OptIn(ExperimentalTextApi::class)
private val inter = FontFamily(
    listOf(400, 500, 600, 700).map { Font(R.font.inter, FontWeight(it), variationSettings = FontVariation.Settings(FontVariation.weight(it))) }
)

private fun style(size: Int, line: Int, weight: Int = 400, spacing: TextUnit = 0.sp) =
    TextStyle(fontFamily = inter, fontSize = size.sp, lineHeight = line.sp, fontWeight = FontWeight(weight), letterSpacing = spacing)

/** The iPhone's text styles under Material's names: body 17, subheadline 15, footnote 13, caption 12. */
private val type = Typography(
    displaySmall = style(34, 41, 700, (-0.6).sp),    // large title
    headlineMedium = style(26, 32, 700, (-0.5).sp),  // the drawer's name
    titleLarge = style(22, 28, 600, (-0.4).sp),      // title 2
    titleMedium = style(20, 25, 600, (-0.4).sp),     // title 3
    titleSmall = style(17, 22, 600, (-0.3).sp),      // headline
    bodyLarge = style(17, 25, 400, (-0.3).sp),
    bodyMedium = style(15, 20, 400, (-0.15).sp),
    bodySmall = style(13, 18),
    labelLarge = style(15, 20, 500, (-0.15).sp),
    labelMedium = style(13, 18, 600),
    labelSmall = style(12, 16),
)

@Composable
fun VisionTheme(content: @Composable () -> Unit) {
    val night = isSystemInDarkTheme()
    CompositionLocalProvider(LocalPanes provides if (night) darkPanes else lightPanes) {
        MaterialTheme(colorScheme = if (night) dark else light, typography = type, content = content)
    }
}
