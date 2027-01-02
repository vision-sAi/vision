package com.vision.remote.net

import android.content.ContentResolver
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.media.MediaMetadataRetriever
import android.net.Uri
import android.provider.OpenableColumns
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.setTextAndPlaceCursorAtEnd
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.core.content.edit
import android.content.SharedPreferences
import com.vision.remote.core.Message
import com.vision.remote.core.Outgoing
import com.vision.remote.core.spaced
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okio.BufferedSink
import okio.source
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.concurrent.atomic.AtomicLong
import kotlin.math.max

/** A photo or file waiting in the composer. It goes up as soon as it is picked, so sending doesn't wait for it. */
data class Attachment(
    val id: Long,
    val name: String,
    val isMedia: Boolean,
    val picture: Bitmap? = null,
    val path: String? = null,  // where the computer keeps it, once it is up
)

/** What is being written: the words and what goes with them. It outlives the screen being turned. */
class Composer(
    private val scope: CoroutineScope, private val files: ContentResolver, private val client: VisionClient, private val drafts: SharedPreferences? = null,
) {
    val text = TextFieldState()
    val attachments = mutableStateListOf<Attachment>()

    /** Shell mode: what is typed runs on the computer as a command. A "!" typed first turns it on. */
    var shell by mutableStateOf(false)

    /** Whose words these are: the chat on screen's id, or "new" for one not opened yet. Each keeps what was typed and not sent. */
    private var owner = "new"

    init {
        text.setTextAndPlaceCursorAtEnd(drafts?.getString(owner, null).orEmpty())
        // Written as it changes, so a send (which empties it) or the app being closed leaves the store right.
        scope.launch { snapshotFlow { text.text.toString() to shell }.collect { (words, inShell) -> keep(owner, aside ?: if (inShell) "" else words) } }
    }

    /** What was typed and not sent when a sent message's Edit took the composer: it comes back when that is over. */
    private var aside: String? = null

    private fun keep(chat: String, words: String) = drafts?.edit { if (words.isBlank()) remove(chat) else putString(chat, words) }

    /** Another chat on screen: what was typed here is put by for it, and what was put by for that one comes back. */
    fun follow(chat: String) {
        if (chat == owner) return
        keep(owner, aside ?: if (shell) "" else text.text.toString())
        if (aside != null) clear()  // a message being reworded stays as it was
        owner = chat
        shell = false
        text.setTextAndPlaceCursorAtEnd(drafts?.getString(chat, null).orEmpty())
    }

    private val uploads = mutableMapOf<Long, Job>()
    private val ids = AtomicLong()

    val uploading: Boolean get() = attachments.any { it.path == null }
    val canSend: Boolean get() = !uploading && (text.text.isNotBlank() || (attachments.isNotEmpty() && !shell))

    fun send() {
        if (!canSend) return
        if (shell) {
            if (!client.talk.runShell(text.text.toString())) return
            text.clearText()  // what is attached waits for a message
            shell = false
            return
        }
        val typed = aside.orEmpty()
        val now = client.talk.state.value
        if (now.onConductor && client.conductor.board.value.state?.unreachable != null) return  // the bar above says why
        val said = Outgoing(text.text.toString(), attachments.mapNotNull(Attachment::path))
        if (if (now.answering != null) !client.conductor.sendAnswer(said) else !client.talk.send(said)) return
        clear()
        if (typed.isNotEmpty()) text.setTextAndPlaceCursorAtEnd(typed)
    }

    /** A sent message's words and attachments to change; what is sent next takes its place, in a new chat. */
    fun reword(message: Message) {
        client.talk.rewrite(message)
        if (client.talk.state.value.rewriting?.message == message) hold(Outgoing(message.text, message.attachments))
    }

    /** The composer takes the answer to a question of Conductor's: empty, with what was being typed put by. */
    fun beginAnswer() {
        if (aside == null) hold(Outgoing(""))
    }

    /** It is answered, here or elsewhere, or after all not. */
    fun endAnswer() {
        if (aside != null && client.talk.state.value.rewriting == null) bringBack()
    }

    /** …after all not: what was being typed before it comes back. */
    fun leaveAsItWas() {
        client.talk.keepAsItWas()
        bringBack()
    }

    private fun bringBack() {
        val typed = aside.orEmpty()
        clear()
        text.setTextAndPlaceCursorAtEnd(typed)
    }

    private fun hold(message: Outgoing) {
        val typed = aside ?: if (shell) "" else text.text.toString()
        clear()
        aside = typed
        text.setTextAndPlaceCursorAtEnd(message.text)
        attachments.addAll(message.attachments.map(::uploaded))
    }

    /** An attachment the computer has already. */
    private fun uploaded(path: String) = Attachment(ids.incrementAndGet(), Message.fileName(path), Message.isMedia(path), client.cachedPicture(path), path)

    fun clear() {
        aside = null
        uploads.values.forEach(Job::cancel)
        uploads.clear()
        attachments.clear()
        text.clearText()
        shell = false
    }

    /** The caret is in the field. */
    var focused = false

    /** Dictated: where the caret is (over what is selected, as typing goes), or after what is there when it isn't in the field. */
    fun add(words: String) = text.edit {
        val from = if (focused) selection.min else length
        val to = if (focused) selection.max else length
        val piece = spaced(words, asCharSequence().getOrNull(from - 1), asCharSequence().getOrNull(to))
        replace(from, to, piece)
        placeCursorBeforeCharAt(from + piece.length)
    }

    /** A message that comes back (taken out of the queue, or never sent) goes above whatever has been typed since. */
    fun takeBack(message: Outgoing) {
        if (client.talk.state.value.run { rewriting != null || answering != null }) return hold(message)
        shell = false
        val typed = text.text.toString()
        text.setTextAndPlaceCursorAtEnd(listOf(message.text, typed).filter(String::isNotBlank).joinToString("\n"))
        attachments.addAll(0, message.attachments.map(::uploaded))
    }

    fun remove(attachment: Attachment) {
        uploads.remove(attachment.id)?.cancel()
        attachments.removeAll { it.id == attachment.id }
    }

    fun attach(uris: List<Uri>) = uris.forEach(::attach)

    private fun attach(uri: Uri) {
        val type = files.getType(uri).orEmpty()
        val name = nameOf(uri)
        val video = VIDEOS[type]
        val id = ids.incrementAndGet()
        attachments += Attachment(id, name, isMedia = type.startsWith("image/") || video != null)
        uploads[id] = scope.launch {
            try {
                val picture: Bitmap?
                val path: String
                if (type.startsWith("image/") && type != "image/svg+xml") {
                    picture = withContext(Dispatchers.IO) { photo(uri) }
                    change(id) { it.copy(picture = picture) }
                    path = client.upload("photo.jpg", withContext(Dispatchers.Default) { jpeg(picture) })
                } else {
                    picture = if (video == null) null else withContext(Dispatchers.IO) { firstFrame(uri) }
                    change(id) { it.copy(picture = picture) }
                    path = client.upload(video?.let { "video.$it" } ?: name, streamed(uri, type))
                }
                if (picture != null) client.keepPicture(path, picture)
                change(id) { it.copy(path = path) }
            } catch (e: IOException) {
                attachments.removeAll { it.id == id }
                client.toast("$name didn't go up. ${explain(e)}")
            } catch (e: SecurityException) {
                attachments.removeAll { it.id == id }  // whoever shared it took the permission back
                client.toast("$name can't be read any more.")
            } finally {
                uploads -= id
            }
        }
    }

    private fun change(id: Long, change: (Attachment) -> Attachment) {
        val at = attachments.indexOfFirst { it.id == id }
        if (at >= 0) attachments[at] = change(attachments[at])
    }

    private fun nameOf(uri: Uri): String {
        val name = runCatching {
            files.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { if (it.moveToFirst()) it.getString(0) else null }
        }.getOrNull()
        return name?.filter { it >= ' ' && it != '"' }?.ifBlank { null } ?: "file"
    }

    /** Sized for a model to look at, not the camera's full frame, and the right way up whatever its EXIF says. */
    private fun photo(uri: Uri): Bitmap = ImageDecoder.decodeBitmap(ImageDecoder.createSource(files, uri)) { decoder, info, _ ->
        decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
        val longest = max(info.size.width, info.size.height)
        if (longest > LONG_EDGE) {
            val scale = LONG_EDGE.toDouble() / longest
            decoder.setTargetSize(max(1, (info.size.width * scale).toInt()), max(1, (info.size.height * scale).toInt()))
        }
    }

    private fun jpeg(picture: Bitmap): RequestBody {
        val out = ByteArrayOutputStream()
        picture.compress(Bitmap.CompressFormat.JPEG, 85, out)
        return out.toByteArray().toRequestBody("image/jpeg".toMediaTypeOrNull())
    }

    private fun firstFrame(uri: Uri): Bitmap? = runCatching {
        val retriever = MediaMetadataRetriever()
        try {
            files.openFileDescriptor(uri, "r")?.use { retriever.setDataSource(it.fileDescriptor) }
            retriever.getScaledFrameAtTime(0, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 512, 512)
        } finally {
            retriever.release()
        }
    }.getOrNull()

    /** A file's bytes straight from wherever it lives, never all in memory. */
    private fun streamed(uri: Uri, type: String) = object : RequestBody() {
        override fun contentType(): MediaType? = type.toMediaTypeOrNull()
        override fun writeTo(sink: BufferedSink) {
            // On OkHttp's own thread, where anything but an IOException takes the app down.
            val input = try { files.openInputStream(uri) } catch (e: SecurityException) { throw IOException("It can't be read any more.", e) }
                ?: throw IOException("It can't be opened.")
            input.source().use { sink.writeAll(it) }
        }
    }

    private companion object {
        const val LONG_EDGE = 1568
        /** The videos the computer can watch, and the ending it knows each by; any other goes up as a file. */
        val VIDEOS = mapOf("video/mp4" to "mp4", "video/quicktime" to "mov", "video/x-m4v" to "m4v")
    }
}
