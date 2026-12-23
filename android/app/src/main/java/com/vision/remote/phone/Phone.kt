package com.vision.remote.phone

import android.content.Context
import android.util.AtomicFile
import com.vision.remote.core.PhoneVision
import java.io.File
import java.io.IOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.serialization.json.JsonObject

/** Vision without a computer: the models on the phone itself, and the chats with them. `scope` is the main thread's. */
class Phone(context: Context, scope: CoroutineScope) {
    val models = Models(context, scope)
    val asking = Asking(context)
    val listening = Listening(context)

    /** The app is on the screen. */
    var inFront = false

    /** What the chats have to say, as frames. */
    var onFrame: (JsonObject) -> Unit = {}

    private val actions = Actions(context) { models.musicApp }

    /** What a computer asks of the phone. */
    val remote = Remote(actions) { inFront }

    private val runner = Runner(scope, models, Tools(context, asking, actions) { inFront })
    val chats = PhoneVision(runner, Kept(File(context.filesDir, "phone-chats.json")), scope) { onFrame(it) }

    fun delete(entry: Models.Entry) {
        runner.unload(entry.model.id)
        models.delete(entry.model)
    }

    private class Kept(file: File) : PhoneVision.Store {
        private val file = AtomicFile(file)  // a write cut short leaves the last one whole

        override fun read(): String? = try { file.readFully().decodeToString() } catch (_: IOException) { null }
        override fun write(text: String) {
            val out = try { file.startWrite() } catch (_: IOException) { return }
            try {
                out.write(text.toByteArray())
                file.finishWrite(out)
            } catch (_: IOException) {  // a full phone
                file.failWrite(out)
            }
        }
    }
}
