package com.vision.remote.widget

import android.content.Context
import android.graphics.Bitmap
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Canvas
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.graphics.drawscope.CanvasDrawScope
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Fill
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.graphics.vector.VectorPath
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.LayoutDirection
import com.vision.remote.core.Look
import com.vision.remote.ui.Mood
import com.vision.remote.ui.still

// Widgets and notifications are drawn by the phone's own apps, which take pictures rather than Compose's drawings.

private fun picture(context: Context, dp: Int, draw: DrawScope.() -> Unit): Bitmap {
    val density = context.resources.displayMetrics.density
    val side = (dp * density).toInt()
    val image = ImageBitmap(side, side)
    CanvasDrawScope().draw(Density(density), LayoutDirection.Ltr, Canvas(image), Size(side.toFloat(), side.toFloat()), draw)
    return image.asAndroidBitmap()
}

/** Rings one within the other, each (how full, its colour), the first outside. */
fun ringsPicture(context: Context, rings: List<Pair<Float, Color>>, dp: Int): Bitmap = picture(context, dp) {
    val line = size.width * 0.088f
    rings.forEachIndexed { i, (full, colour) ->
        val edge = line / 2 + i * line * 1.32f
        val side = Size(size.width - 2 * edge, size.height - 2 * edge)
        drawCircle(Color(0x389A93B0), side.width / 2, style = Stroke(line))
        if (full > 0) drawArc(colour, -90f, 360 * full, false, Offset(edge, edge), side, style = Stroke(line, cap = StrokeCap.Round))
    }
}

/** A buddy holding one pose. */
fun buddyPicture(context: Context, look: Look, mood: Mood, dp: Int): Bitmap = picture(context, dp) { still(look, mood) }

/** One of the app's icons in white, for whoever shows it to tint. */
fun iconPicture(context: Context, icon: ImageVector, dp: Int): Bitmap = picture(context, dp) {
    scale(size.width / icon.viewportWidth, Offset.Zero) {
        for (node in icon.root) if (node is VectorPath) {
            val line = Stroke(node.strokeLineWidth, cap = node.strokeLineCap, join = node.strokeLineJoin)
            drawPath(PathParser().addPathNodes(node.pathData).toPath(), Color.White, style = if (node.fill == null) line else Fill)
        }
    }
}
