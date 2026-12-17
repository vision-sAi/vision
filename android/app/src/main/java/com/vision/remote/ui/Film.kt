package com.vision.remote.ui

import android.content.Context
import android.graphics.SurfaceTexture
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.view.Surface
import android.view.TextureView
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.keepScreenOn
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.net.toUri
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import com.vision.remote.core.playTime
import com.vision.remote.net.VisionClient
import java.io.IOException
import kotlinx.coroutines.delay

/** A video on the computer, played as it comes. */
@Stable
private class Reel(context: Context, source: () -> Pair<String, Map<String, String>>) {
    var playing by mutableStateOf(false)
        private set
    var showing by mutableStateOf(false)  // its first frame is up
        private set
    var failed by mutableStateOf(false)
        private set
    var length by mutableIntStateOf(0)  // milliseconds; 0 until it is known
        private set
    var at by mutableIntStateOf(0)
        private set
    var shape by mutableFloatStateOf(0f)  // how wide it is for its height
        private set

    private val sound = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MOVIE).build()
    private val audio = context.getSystemService(AudioManager::class.java)
    private val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT).setAudioAttributes(sound)
        .setOnAudioFocusChangeListener { if (it == AudioManager.AUDIOFOCUS_LOSS || it == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) pause() }.build()
    private val player = MediaPlayer().apply {
        setAudioAttributes(sound)
        setOnPreparedListener {
            length = it.duration.coerceAtLeast(1)
            play()
        }
        setOnVideoSizeChangedListener { _, wide, high -> if (wide > 0 && high > 0) shape = wide.toFloat() / high }
        setOnInfoListener { _, what, _ -> (what == MediaPlayer.MEDIA_INFO_VIDEO_RENDERING_START).also { if (it) showing = true } }
        setOnCompletionListener {
            at = length
            pause()
        }
        setOnErrorListener { _, _, _ ->
            failed = true
            playing = false
            true
        }
        try {
            val (url, headers) = source()
            setDataSource(context, url.toUri(), headers)
            prepareAsync()
        } catch (_: IOException) {
            failed = true
        }
    }

    fun play() {
        if (length == 0 || failed) return
        if (at >= length) seek(0)
        audio.requestAudioFocus(focus)
        player.start()
        playing = true
    }

    fun pause() {
        if (playing && player.isPlaying) player.pause()
        playing = false
        audio.abandonAudioFocusRequest(focus)
    }

    fun seek(to: Int) {
        if (length == 0 || failed) return
        at = to.coerceIn(0, length)
        player.seekTo(at.toLong(), MediaPlayer.SEEK_CLOSEST)
    }

    /** Where it has got to; asked for while it plays. */
    fun look() { if (playing) at = player.currentPosition.coerceIn(0, length) }

    fun show(on: Surface) { player.setSurface(on) }

    fun end() {
        audio.abandonAudioFocusRequest(focus)
        player.release()
    }
}

/** A video filling the screen: it starts by itself, with where it has got to along the foot. Off the page it is a still. */
@Composable
fun Film(client: VisionClient, shot: Shot, here: Boolean, bare: Boolean, onTap: () -> Unit) = Box(
    Modifier.fillMaxSize().pointerInput(Unit) { detectTapGestures { onTap() } }, Alignment.Center,
) {
    val still = rememberShot(client, shot)
    val poster = @Composable { if (still != null) Image(remember(still) { still.asImageBitmap() }, null, Modifier.fillMaxSize(), contentScale = ContentScale.Fit) }
    if (!here) return@Box poster()
    val context = LocalContext.current
    val reel = remember(shot.path) { Reel(context) { client.video(shot.path, shot.sent, shot.project) } }
    DisposableEffect(reel) { onDispose(reel::end) }
    LifecycleEventEffect(Lifecycle.Event.ON_STOP) { reel.pause() }
    LaunchedEffect(reel.playing) {
        while (reel.playing) {
            reel.look()
            delay(100)
        }
    }
    AndroidView(
        { TextureView(it).apply { surfaceTextureListener = On(reel) } },
        Modifier.then(if (reel.shape > 0) Modifier.aspectRatio(reel.shape) else Modifier.fillMaxSize()).then(if (reel.playing) Modifier.keepScreenOn() else Modifier)
            .semantics { contentDescription = shot.caption.ifEmpty { "Video" } },
    )
    if (!reel.showing) poster()
    if (reel.failed) return@Box Text(
        "This video can't be played here.", Modifier.clip(CircleShape).background(Color(0x99000000)).padding(16.dp, 10.dp), Color.White,
        style = MaterialTheme.typography.bodyMedium,
    )
    if (reel.length == 0) return@Box CircularProgressIndicator(Modifier.size(30.dp), color = Color.White, strokeWidth = 2.5.dp)
    if (bare) return@Box
    Box(
        Modifier.press { if (reel.playing) reel.pause() else reel.play() }.size(66.dp).clip(CircleShape).background(Color(0x99000000)), Alignment.Center,
    ) { Icon(if (reel.playing) Icons.Pause else Icons.Play, if (reel.playing) "Pause" else "Play", Modifier.size(32.dp), tint = Color.White) }
    Row(
        Modifier.align(Alignment.BottomCenter).fillMaxWidth().navigationBarsPadding().padding(16.dp, 8.dp).clip(CircleShape).background(Color(0x99303036))
            .padding(horizontal = 16.dp),
        Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
    ) {
        val style = MaterialTheme.typography.labelMedium.copy(fontFeatureSettings = "tnum")
        Text(playTime(reel.at), color = Color.White, style = style)
        Slider(
            reel.at.toFloat(), { reel.seek(it.toInt()) },
            Modifier.weight(1f).semantics {
                contentDescription = "Where it has got to"
                stateDescription = "${playTime(reel.at)} of ${playTime(reel.length)}"
            },
            valueRange = 0f..reel.length.toFloat(),
            colors = SliderDefaults.colors(Color.White, Color.White, inactiveTrackColor = Color.White.copy(alpha = 0.3f)),
        )
        Text(playTime(reel.length), color = Color.White, style = style)
    }
}

/** The picture goes wherever the view has its surface. */
private class On(private val reel: Reel) : TextureView.SurfaceTextureListener {
    override fun onSurfaceTextureAvailable(texture: SurfaceTexture, width: Int, height: Int) = reel.show(Surface(texture))
    override fun onSurfaceTextureSizeChanged(texture: SurfaceTexture, width: Int, height: Int) = Unit
    override fun onSurfaceTextureUpdated(texture: SurfaceTexture) = Unit
    override fun onSurfaceTextureDestroyed(texture: SurfaceTexture): Boolean = true
}
