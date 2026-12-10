package com.vision.remote.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts.RequestPermission
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.view.CameraController
import androidx.camera.view.LifecycleCameraController
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicSecureTextField
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader
import com.vision.remote.core.Address
import com.vision.remote.core.PairingCode
import com.vision.remote.net.VisionClient
import com.vision.remote.phone.Models
import java.util.concurrent.Executors
import kotlinx.coroutines.launch

/** Meet a Vision: scan the code `vision serve` shows, or type its address and key. `onAlone`: or do without one. */
@Composable
fun PairScreen(client: VisionClient, onDone: () -> Unit, onBack: (() -> Unit)?, onAlone: (() -> Unit)? = null) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var scanning by rememberSaveable { mutableStateOf(false) }
    var typing by rememberSaveable { mutableStateOf(false) }
    var checking by remember { mutableStateOf(false) }
    var problem by rememberSaveable { mutableStateOf<String?>(null) }

    fun pair(code: PairingCode) {
        problem = Address.problem(code.url)
        if (problem != null || checking) return
        checking = true
        scope.launch {
            problem = client.pair(code)
            checking = false
            if (problem == null) onDone()
        }
    }

    val camera = rememberLauncherForActivityResult(RequestPermission()) { allowed ->
        if (allowed) scanning = true
        else problem = "Vision can't use the camera. Allow it in the phone's settings, or type the address instead."
    }
    BackHandler(scanning || typing || onBack != null) {
        if (scanning) scanning = false else if (typing) typing = false else onBack?.invoke()
    }
    if (scanning) {
        Scanner(onClose = { scanning = false }) { payload ->
            scanning = false
            val code = PairingCode.parse(payload)
            if (code == null) problem = "That isn't a Vision pairing code. Run `vision pair` on the computer to show it." else pair(code)
        }
        return
    }
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Column(
        Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(horizontal = 24.dp, vertical = 20.dp),
        Arrangement.spacedBy(18.dp, Alignment.CenterVertically), Alignment.CenterHorizontally,
    ) {
        Scout(if (checking) Mood.Focused else if (problem != null) Mood.Worried else Mood.Curious, 121.dp)
        Text("Vision", style = MaterialTheme.typography.displaySmall)
        Text(
            "Vision runs on your computer. This is how you chat with it from your phone.", Modifier.widthIn(max = 340.dp),
            textAlign = TextAlign.Center, color = quiet,
        )
        Column(Modifier.widthIn(max = 420.dp).fillMaxWidth().padding(vertical = 10.dp), Arrangement.spacedBy(14.dp)) {
            Step(1) {
                Text(buildAnnotatedString {
                    append("On the computer, run ")
                    withStyle(SpanStyle(fontFamily = FontFamily.Monospace)) { append("vision serve") }
                })
            }
            Step(2) { Text("Scan the code it shows") }
        }
        problem?.let {
            Text(it.replace("`", ""), Modifier.widthIn(max = 360.dp), color = LocalPanes.current.red, textAlign = TextAlign.Center, style = MaterialTheme.typography.bodyMedium)
        }
        Column(Modifier.widthIn(max = 420.dp).fillMaxWidth(), Arrangement.spacedBy(6.dp), Alignment.CenterHorizontally) {
            // Still there while it checks: a wrong key is corrected, not typed again with the address.
            if (typing) ByHand(checking, ::pair)
            else BigButton(if (checking) "Connecting…" else "Scan pairing code", Icons.Scan, enabled = !checking) {
                problem = null
                val allowed = ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
                if (allowed) scanning = true else camera.launch(Manifest.permission.CAMERA)
            }
            if (!checking) Quiet(if (typing) "Scan a code instead" else "Enter address manually") {
                typing = !typing
                problem = null
            }
            if (onAlone != null && !checking && Models.possible) Quiet("Use it on this phone instead", onAlone)
            if (onBack != null && !checking) Quiet("Cancel", onBack)
        }
    }
}

@Composable
private fun Quiet(label: String, onClick: () -> Unit) = Text(
    label, Modifier.press(onClick = onClick).padding(horizontal = 16.dp, vertical = 11.dp), color = MaterialTheme.colorScheme.primary,
    style = MaterialTheme.typography.bodyLarge,
)

@Composable
private fun Step(number: Int, words: @Composable () -> Unit) = Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
    val accent = MaterialTheme.colorScheme.primary
    Box(Modifier.size(28.dp).clip(CircleShape).background(accent.copy(alpha = 0.16f)), Alignment.Center) {
        Text("$number", color = accent, style = MaterialTheme.typography.labelMedium)
    }
    words()
}

@Composable
private fun ByHand(checking: Boolean, onPair: (PairingCode) -> Unit) {
    var address by rememberSaveable { mutableStateOf("") }
    val key = remember { TextFieldState() }  // a secret: not kept in the saved state
    val ready = !checking && address.isNotBlank() && key.text.isNotBlank()
    val go = { if (ready) onPair(PairingCode(address.trim(), key.text.trim().toString(), null, null)) }
    val ink = MaterialTheme.typography.bodyLarge.copy(color = MaterialTheme.colorScheme.onSurface)
    val cursor = SolidColor(MaterialTheme.colorScheme.primary)
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(22.dp)).background(LocalPanes.current.fill)) {
        BasicTextField(
            address, { address = it }, Modifier.fillMaxWidth(), textStyle = ink, cursorBrush = cursor, singleLine = true,
            keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next),
            decorationBox = { Field("http://192.168.1.20:8765", address.isEmpty(), it) },
        )
        HorizontalDivider(Modifier.padding(start = 18.dp), color = LocalPanes.current.line)
        BasicSecureTextField(
            key, Modifier.fillMaxWidth(), textStyle = ink, cursorBrush = cursor,
            keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
            onKeyboardAction = { go() }, decorator = { Field("Access key", key.text.isEmpty(), it) },
        )
    }
    Box(Modifier.padding(top = 10.dp)) { BigButton(if (checking) "Connecting…" else "Connect", enabled = ready) { go() } }
}

@Composable
private fun Field(hint: String, empty: Boolean, field: @Composable () -> Unit) = Box(Modifier.padding(horizontal = 18.dp, vertical = 14.dp)) {
    if (empty) Text(hint, color = LocalPanes.current.faint, style = MaterialTheme.typography.bodyLarge)
    field()
}

/** The camera, until it sees a QR code. */
@Composable
private fun Scanner(onClose: () -> Unit, onCode: (String) -> Unit) {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val controller = remember { LifecycleCameraController(context) }
    DisposableEffect(owner) {
        val worker = Executors.newSingleThreadExecutor()
        val main = ContextCompat.getMainExecutor(context)
        var found = false  // read and set on the main thread: one code is enough
        controller.setEnabledUseCases(CameraController.IMAGE_ANALYSIS)
        controller.imageAnalysisBackpressureStrategy = ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST
        controller.setImageAnalysisAnalyzer(worker) { frame ->
            val code = frame.use(::readCode)
            if (code != null) main.execute {
                if (!found) {
                    found = true
                    onCode(code)
                }
            }
        }
        controller.bindToLifecycle(owner)
        onDispose {
            found = true
            controller.clearImageAnalysisAnalyzer()
            controller.unbind()
            worker.shutdown()
        }
    }
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        AndroidView({ PreviewView(it).apply { this.controller = controller } }, Modifier.fillMaxSize())
        Row(Modifier.safeDrawingPadding().padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClose) { Icon(Icons.Close, "Close", tint = Color.White) }
            Text("Point at the code on your computer", color = Color.White)
        }
    }
}

private fun readCode(frame: ImageProxy): String? {
    val plane = frame.planes[0]  // brightness alone is all a QR code is
    val bytes = ByteArray(plane.buffer.remaining()).also(plane.buffer::get)
    val source = PlanarYUVLuminanceSource(
        bytes, plane.rowStride, frame.height, 0, 0, minOf(frame.width, plane.rowStride), frame.height, false,
    )
    val hints = mapOf(DecodeHintType.TRY_HARDER to true, DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE))
    // Inverted too: a dark terminal may print the code light on dark.
    for (light in listOf(source, source.invert())) try {
        return QRCodeReader().decode(BinaryBitmap(HybridBinarizer(light)), hints).text
    } catch (_: ReaderException) {
        continue
    }
    return null
}
