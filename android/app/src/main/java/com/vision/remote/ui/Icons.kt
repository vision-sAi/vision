package com.vision.remote.ui

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.unit.dp

/** Lucide's icons (licenses/Lucide-ISC.txt), as the desktop app has them: only the ones drawn here, by their paths. */
object Icons {
    private const val DISC = "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0"
    private const val PAGE = "M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2zM14 2v5a1 1 0 0 0 1 1h5"

    val Chats = icon("M3 5h.01M3 12h.01M3 19h.01M8 5h13M8 12h13M8 19h13")
    val Add = icon("M5 12h14M12 5v14", 1.7f)
    val Layers = icon("M12 3L3 7.5l9 4.5 9-4.5zM3 12l9 4.5 9-4.5M3 16.5L12 21l9-4.5", 1.7f)
    /** Conductor's sign: four points and the routes between them. */
    val Conductor = icon(
        "M9.5 4.5a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0M2 12a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0M17 12a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0" +
            "M9.5 19.5a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0M10.2 6.3l-3.9 3.9M7 12h10M13.8 17.7l3.9-3.9"
    )
    val More = icon("M5 12h.01M12 12h.01M19 12h.01", 3f)
    val Eye = icon("M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0M9 12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0")
    val Branch = icon("M6 3v12M15 6a3 3 0 1 0 6 0a3 3 0 1 0 -6 0M3 18a3 3 0 1 0 6 0a3 3 0 1 0 -6 0M18 9a9 9 0 0 1-9 9")
    val Less = icon("M5 12h14", 1.7f)
    val Close = icon("M18 6L6 18M6 6l12 12", 2.4f)
    val Up = icon("M5 12l7-7 7 7M12 19V5", 2.6f)
    val ArrowDown = icon("M12 5v14M19 12l-7 7-7-7", 2.3f)
    val Down = icon("M6 9l6 6 6-6", 2.8f)
    val ChevronUp = icon("M18 15l-6-6-6 6", 2.8f)
    val UpDown = icon("M7 15l5 5 5-5M7 9l5-5 5 5", 2.4f)
    val Right = icon("M9 18l6-6-6-6", 2.6f)
    val Back = icon("M15 18l-6-6 6-6", 2.4f)
    val Check = icon("M20 6L9 17l-5-5", 2.8f)
    val Copy = icon(
        "M10 8h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H10a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2zM4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"
    )
    val Share = icon("M12 2v13M16 6l-4-4-4 4M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8")
    val File = icon("${PAGE}M10 9H8M16 13H8M16 17H8")
    val NewFile = icon("${PAGE}M9 15h6M12 18v-6")
    val CodeFile = icon("${PAGE}M10 12.5L8 15l2 2.5M14 12.5l2 2.5-2 2.5")
    val Photo = icon(
        "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM7 9a2 2 0 1 0 4 0a2 2 0 1 0 -4 0" +
            "M21 15l-3.086-3.086a2 2 0 0 0-2.828 0L6 21"
    )
    val Camera = icon(
        "M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3zM9 13a3 3 0 1 0 6 0a3 3 0 1 0 -6 0"
    )
    val Plan = icon("${DISC}M10 15V9M14 15V9")
    val Compact = icon("M4 14h6v6M20 10h-6V4M14 10l7-7M3 21l7-7")
    val Paperclip = icon(
        "M16 6l-8.414 8.586a2 2 0 0 0 2.829 2.829l8.414-8.586a4 4 0 1 0-5.657-5.657l-8.379 8.551a6 6 0 1 0 8.485 8.485l8.379-8.551"
    )
    val Edit = icon(
        "M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32" +
            "a2 2 0 0 0 .83-.497zM15 5l4 4"
    )
    val Select = icon("M17 22h-1a4 4 0 0 1-4-4V6a4 4 0 0 1 4-4h1M7 22h1a4 4 0 0 0 4-4v-1M7 2h1a4 4 0 0 1 4 4v1")
    val Compose = icon(
        "M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7M18.375 2.625a1 1 0 0 1 3 3l-9.013 9.014a2 2 0 0 1-.853.505" +
            "l-2.873.84a.5.5 0 0 1-.62-.62l.84-2.873a2 2 0 0 1 .506-.852z"
    )
    val Pin = icon(
        "M12 17v5M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79" +
            "l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"
    )
    val Folder = icon(
        "M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"
    )
    val Search = icon("M21 21l-4.34-4.34M3 11a8 8 0 1 0 16 0a8 8 0 1 0 -16 0")
    val Settings = icon(
        "M9.671 4.136a2.34 2.34 0 0 1 4.659 0 2.34 2.34 0 0 0 3.319 1.915 2.34 2.34 0 0 1 2.33 4.033 2.34 2.34 0 0 0 0 3.831" +
            " 2.34 2.34 0 0 1-2.33 4.033 2.34 2.34 0 0 0-3.319 1.915 2.34 2.34 0 0 1-4.659 0 2.34 2.34 0 0 0-3.32-1.915" +
            " 2.34 2.34 0 0 1-2.33-4.033 2.34 2.34 0 0 0 0-3.831A2.34 2.34 0 0 1 6.35 6.051a2.34 2.34 0 0 0 3.319-1.915" +
            "M9 12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0"
    )
    val Terminal = icon("M7 11l2-2-2-2M11 13h4M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z")
    val Phone = icon("M8.5 1.5h7a2.2 2.2 0 0 1 2.2 2.2v16.6a2.2 2.2 0 0 1-2.2 2.2h-7a2.2 2.2 0 0 1-2.2-2.2V3.7a2.2 2.2 0 0 1 2.2-2.2zM11.2 4.6h1.6M10.4 19.6h3.2", 1.8f)
    /** The same on the wider screen the iPhone's has. */
    val Computer = icon("M6.5 11.5l2.5-2.25-2.5-2.25M11.5 12h4M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z", 1.8f)
    val Clock = icon("${DISC}M12 6v6l4 2")
    val History = icon("M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5M12 7v5l4 2")
    val Ring = icon(DISC)
    val Target = icon("${DISC}M6 12a6 6 0 1 0 12 0a6 6 0 1 0 -12 0M10 12a2 2 0 1 0 4 0a2 2 0 1 0 -4 0")
    val Dot = solid(DISC)
    val Circle = icon(DISC)
    val Done = icon("${DISC}M16 9l-5.5 5.5L8 12")
    val Failed = icon("${DISC}M15 9l-6 6M9 9l6 6")
    val Alert = icon("${DISC}M12 8v4M12 16h.01")
    val Warning = icon("M21.73 18l-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3M12 9v4M12 17h.01")
    val Globe = icon("${DISC}M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20M2 12h20")
    val Compass = icon("${DISC}M16.24 7.76l-1.804 5.411a2 2 0 0 1-1.265 1.265L7.76 16.24l1.804-5.411a2 2 0 0 1 1.265-1.265z")
    val People = icon(
        "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M16 3.128a4 4 0 0 1 0 7.744M22 21v-2a4 4 0 0 0-3-3.87M5 7a4 4 0 1 0 8 0a4 4 0 1 0 -8 0"
    )
    val Person = icon("M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2M8 7a4 4 0 1 0 8 0a4 4 0 1 0-8 0")
    val Key = icon("M2.586 17.414A2 2 0 0 0 2 18.828V21a1 1 0 0 0 1 1h3a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h1a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h.172a2 2 0 0 0 1.414-.586l.814-.814a6.5 6.5 0 1 0-4-4zM16.5 7.5h.01")
    val Wrench = icon(
        "M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.106-3.105c.32-.322.863-.22.983.218a6 6 0 0 1-8.259 7.057l-7.91 7.91" +
            "a1 1 0 0 1-2.999-3l7.91-7.91a6 6 0 0 1 7.057-8.259c.438.12.54.662.219.984z"
    )
    val Sparkles = icon(
        "M11.017 2.814a1 1 0 0 1 1.966 0l1.051 5.558a2 2 0 0 0 1.594 1.594l5.558 1.051a1 1 0 0 1 0 1.966l-5.558 1.051" +
            "a2 2 0 0 0-1.594 1.594l-1.051 5.558a1 1 0 0 1-1.966 0l-1.051-5.558a2 2 0 0 0-1.594-1.594l-5.558-1.051" +
            "a1 1 0 0 1 0-1.966l5.558-1.051a2 2 0 0 0 1.594-1.594zM20 2v4M22 4h-4M2 20a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"
    )
    /** The iPhone's sparkles: three filled stars. */
    val Stars = solid(
        "M14.3,6.6Q15.6,13.6 22.6,14.9Q15.6,16.2 14.3,23.2Q13,16.2 6,14.9Q13,13.6 14.3,6.6z" +
            "M6.3,4.2Q7,7.7 10.5,8.4Q7,9.1 6.3,12.6Q5.6,9.1 2.1,8.4Q5.6,7.7 6.3,4.2zM12.2,0.8Q12.7,3.1 15,3.6Q12.7,4.1 12.2,6.4Q11.7,4.1 9.4,3.6Q11.7,3.1 12.2,0.8z"
    )
    val Scan = icon(
        "M17 12v4a1 1 0 0 1-1 1h-4M17 3h2a2 2 0 0 1 2 2v2M17 8V7M21 17v2a2 2 0 0 1-2 2h-2M3 7V5a2 2 0 0 1 2-2h2M7 17h.01" +
            "M7 21H5a2 2 0 0 1-2-2v-2M8 7h3a1 1 0 0 1 1 1v3a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1z"
    )
    val Keyboard = icon(
        "M10 8h.01M12 12h.01M14 8h.01M16 12h.01M18 8h.01M6 8h.01M7 16h10M8 12h.01M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4" +
            "a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z"
    )
    val Trash = icon("M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M10 11v6M14 11v6")
    val Dial = icon("${DISC}M11.6 12.6l4-4.4M6.8 12.4h.01M8.3 8.6h.01M12 6.9h.01M17.2 12.4h.01M8.6 16h.01M15.4 16h.01")
    val Gauge = icon("M12 14l4-4M3.34 19a10 10 0 1 1 17.32 0")
    val Bell = icon(
        "M10.268 21a2 2 0 0 0 3.464 0M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8" +
            "c0 4.499-1.411 5.956-2.738 7.326"
    )
    val Brain = icon(
        "M12 18V5M15 13a4.17 4.17 0 0 1-3-4 4.17 4.17 0 0 1-3 4M17.598 6.5A3 3 0 1 0 12 5a3 3 0 1 0-5.598 1.5M17.997 5.125a4 4 0 0 1 2.526 5.77" +
            "M18 18a4 4 0 0 0 2-7.464M19.967 17.483A4 4 0 1 1 12 18a4 4 0 1 1-7.967-.517M6 18a4 4 0 0 1-2-7.464M6.003 5.125a4 4 0 0 0-2.526 5.77"
    )
    val Ear = icon("M6 8.5a6.5 6.5 0 1 1 13 0c0 6-6 6-6 10a3.5 3.5 0 1 1-7 0M15 8.5a2.5 2.5 0 0 0-5 0v1a2 2 0 1 1 0 4")
    val Shield = icon(
        "M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0" +
            "C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1zM9 12l2 2 4-4"
    )
    val Mic = icon("M12 19v3M19 10v2a7 7 0 0 1-14 0v-2M12 2a3 3 0 0 1 3 3v7a3 3 0 0 1-6 0V5a3 3 0 0 1 3-3z")
    val MicOff = icon(
        "M12 19v3M15 9.34V5a3 3 0 0 0-5.68-1.33M16.95 16.95A7 7 0 0 1 5 12v-2M18.89 13.23A7 7 0 0 0 19 12v-2M2 2l20 20M9 9v3a3 3 0 0 0 5.12 2.12"
    )
    val HangUp = icon(
        "M10.1 13.9a14 14 0 0 0 3.732 2.668 1 1 0 0 0 1.213-.303l.355-.465A2 2 0 0 1 17 15h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2" +
            "a18 18 0 0 1-12.728-5.272M22 2L2 22M4.76 13.582A18 18 0 0 1 2 4a2 2 0 0 1 2-2h3a2 2 0 0 1 2 2v3a2 2 0 0 1-.8 1.6" +
            "l-.468.351a1 1 0 0 0-.292 1.233 14 14 0 0 0 .244.473"
    )
    val Waveform = icon("M2 10v3M6 6v11M10 3v18M14 8v7M18 5v13M22 10v3", 2.3f)
    val Speaker = icon(
        "M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416" +
            "a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298zM16 9a5 5 0 0 1 0 6M19.364 18.364a9 9 0 0 0 0-12.728"
    )
    val Download = icon("${DISC}M12 8v8M8 12l4 4 4-4")
    val Reply = icon("M20 18v-2a4 4 0 0 0-4-4H4M9 17l-5-5 5-5")
    val Undo = icon("M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5")
    val Retry = icon("M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8M21 3v5h-5")

    val Play = solid("M8,5v14l11,-7z")
    val Pause = solid("M8,5h2.5a0.5,0.5 0 0 1 0.5,0.5v13a0.5,0.5 0 0 1 -0.5,0.5h-2.5a0.5,0.5 0 0 1 -0.5,-0.5v-13a0.5,0.5 0 0 1 0.5,-0.5zM14,5h2.5a0.5,0.5 0 0 1 0.5,0.5v13a0.5,0.5 0 0 1 -0.5,0.5h-2.5a0.5,0.5 0 0 1 -0.5,-0.5v-13a0.5,0.5 0 0 1 0.5,-0.5z")
    val Stop = solid("M8.5,7h7a1.5,1.5 0 0 1 1.5,1.5v7a1.5,1.5 0 0 1 -1.5,1.5h-7a1.5,1.5 0 0 1 -1.5,-1.5v-7a1.5,1.5 0 0 1 1.5,-1.5z")

    private fun blank() = ImageVector.Builder(defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)

    private fun icon(path: String, width: Float = 2f): ImageVector = blank().addPath(
        addPathNodes(path), stroke = SolidColor(Color.Black), strokeLineWidth = width,
        strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round,
    ).build()

    private fun solid(path: String): ImageVector = blank().addPath(addPathNodes(path), fill = SolidColor(Color.Black)).build()
}
