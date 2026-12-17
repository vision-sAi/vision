package com.vision.remote.core

import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject

/** Whether a chat runs on the phone itself: the computer knows nothing of it. */
fun isPhoneChat(id: String?): Boolean = id?.startsWith("phone-") == true

/** What was said before, as a model is given it. */
data class PhoneTurn(val user: Boolean, val text: String)

/**
 * The chats with a model on the phone itself. It takes the same frames as `vision serve` and answers with the same
 * ([emit]), so [Conversation] draws these chats as it does the computer's. `scope` is the main thread's.
 */
class PhoneVision(
    private val brain: Brain, private val store: Store, private val scope: CoroutineScope,
    private val now: () -> Long = System::currentTimeMillis, private val emit: (JsonObject) -> Unit,
) {
    /** What runs the models. */
    interface Brain {
        /** What a model is called; null for one that isn't on the phone. */
        fun label(model: String): String?

        /** In memory already, so its reply needn't wait for it. */
        fun loaded(model: String): Boolean

        /** Back when the reply is over; [IOException] says why it couldn't be. */
        suspend fun reply(chat: String, model: String, history: List<PhoneTurn>, prompt: String, hear: (Heard) -> Unit)
        fun forget(chat: String)
    }

    /** What comes of a reply on its way. */
    sealed interface Heard {
        data class Words(val more: String) : Heard
        /** A tool it uses: told when it starts, and again when it is done. */
        data class Tool(val id: String, val name: String, val detail: String, val done: Boolean = false, val output: String = "", val failed: Boolean = false) : Heard
    }

    interface Store {
        fun read(): String?
        fun write(text: String)
    }

    private class Turn(val user: Boolean, val text: String, val error: String = "", val ms: Long? = null, val tools: List<Map<String, Any?>> = emptyList()) {
        fun toFields() = mapOf(
            "role" to if (user) "user" else "assistant", "text" to text, "error" to error.ifEmpty { null }, "duration_ms" to ms, "tools" to tools.ifEmpty { null },
        )

        /** …as GET /history would give it. */
        fun row() = toFields().let { if (error == CANCELLED) it + mapOf("error" to null, "text" to listOf(text, "($CANCELLED)").filter(String::isNotEmpty).joinToString("\n\n")) else it }
    }

    private class Chat(val id: String, var title: String, var model: String, var label: String, var updated: Double, var pinned: Boolean, val turns: MutableList<Turn>) {
        val waiting = ArrayDeque<Pair<String, Boolean>>()  // sent while a reply is on, and whether it was said aloud in a call
        var running: Job? = null
        var asked = ""
    }

    private val chats = mutableListOf<Chat>()
    private var made = 0

    /** During a call: a sentence of the reply in this chat, to be said. */
    var onSentence: ((chat: String, words: String) -> Unit)? = null

    /** The chats kept from before. */
    fun open() {
        for (o in store.read()?.let(::parseArray).orEmpty().filterIsInstance<JsonObject>()) {
            val id = o.string("id")?.takeIf(::isPhoneChat) ?: continue
            val turns = o.objects("turns").mapTo(mutableListOf()) { t ->
                Turn(t.string("role") == "user", t.string("text").orEmpty(), t.string("error").orEmpty(), t.double("duration_ms")?.toLong(), t.objects("tools"))
            }
            // The phone stops an app that takes too much memory, with no word to it.
            if (turns.lastOrNull()?.user == true) turns += Turn(false, "", CUT_OFF)
            val model = o.string("model").orEmpty()
            chats += Chat(id, o.string("title").orEmpty(), model, o.string("label") ?: model, o.double("updated") ?: 0.0, o.bool("pinned") ?: false, turns)
        }
        chats.forEach(::tell)
    }

    fun history(chat: String): List<JsonObject> = chats.firstOrNull { it.id == chat }?.turns.orEmpty().map { it.row().toJson() as JsonObject }

    fun take(ev: JsonObject) {
        if (ev.string("type") == "new") {
            val model = ev.string("model").orEmpty()
            val label = brain.label(model) ?: return emit(frame("error", "text" to GONE))
            made += 1
            val chat = Chat("phone-${now()}-$made", "", model, label, now() / 1000.0, false, mutableListOf())
            chats += chat
            return tell(chat, opened = true)
        }
        val chat = chats.firstOrNull { it.id == ev.string("chat") } ?: return
        val text = ev.string("text").orEmpty()
        when (ev.string("type")) {
            "message" -> {
                val aloud = ev.bool("speak") == true || ev.bool("talk") == true
                if (chat.running == null) return begin(chat, text, aloud)
                // Said in a call over the reply: that one stops, and this goes next.
                if (ev.bool("voice") == true) {
                    chat.waiting.addFirst(text to aloud)
                    chat.running?.cancel()
                } else chat.waiting.addLast(text to aloud)
                tell(chat)
            }
            "unqueue" -> {
                chat.waiting.indexOfFirst { it.first == text }.takeIf { it >= 0 }?.let(chat.waiting::removeAt)
                tell(chat)
            }
            "steer" -> emit(frame("toast", "text" to "A model on the phone can't take that mid-reply. It goes next."))
            "cancel" -> chat.running?.cancel()
            "close" -> {
                chats -= chat
                chat.waiting.clear()
                chat.running?.cancel()
                brain.forget(chat.id)
                save()
                emit(frame("chat_closed", "chat" to chat.id))
            }
            "rename" -> {
                chat.title = ev.string("title").orEmpty().ifEmpty { return }
                save()
                tell(chat)
            }
            "pin" -> {
                chat.pinned = ev.bool("pinned") ?: false
                save()
                tell(chat)
            }
            "model" -> {
                val model = ev.string("model").orEmpty()
                chat.label = brain.label(model) ?: return emit(frame("toast", "text" to GONE))
                chat.model = model
                brain.forget(chat.id)
                save()
                tell(chat)
            }
        }
    }

    private fun begin(chat: Chat, text: String, aloud: Boolean) {
        // Only what was answered: a model expects the two sides to take turns.
        val history = chat.turns.zipWithNext().filter { (asked, said) -> asked.user && !said.user && said.text.isNotEmpty() && said.error in setOf("", CANCELLED) }
            .flatMap { (asked, said) -> listOf(PhoneTurn(true, asked.text), PhoneTurn(false, said.text)) }
        val began = now()
        chat.turns += Turn(true, text)
        chat.updated = began / 1000.0
        if (chat.title.isEmpty()) {
            chat.title = title(text)
            tell(chat)
        }
        save()
        chat.asked = text
        // Held before it runs: a reply that ends at once must find itself there.
        val job = scope.launch(start = CoroutineStart.LAZY) { answer(chat, history, text, aloud, began) }
        chat.running = job
        emit(frame("start", "chat" to chat.id, "text" to text))
        emit(frame("status", "chat" to chat.id, "label" to if (brain.loaded(chat.model)) "thinking…" else "loading ${chat.label}…"))
        job.invokeOnCompletion { if (it is CancellationException && chat.running === job) scope.launch { end(chat, Reply(), CANCELLED, aloud, began) } }
        job.start()
    }

    private class Reply {
        var raw = ""
        var shown = ""
        val tools = linkedMapOf<String, Map<String, Any?>>()
        val cutter = SentenceCutter()
    }

    private suspend fun answer(chat: Chat, history: List<PhoneTurn>, text: String, aloud: Boolean, began: Long) {
        val reply = Reply()
        val error = try {
            if (brain.label(chat.model) == null) throw IOException(GONE)
            brain.reply(chat.id, chat.model, history, text) { hear(chat, reply, it, aloud) }
            if (reply.shown.isEmpty() && reply.tools.isEmpty()) "It had nothing to say. Try asking another way." else ""
        } catch (_: CancellationException) {
            CANCELLED
        } catch (e: IOException) {
            e.message ?: "The model stopped."
        }
        end(chat, reply, error, aloud, began)
    }

    private fun hear(chat: Chat, reply: Reply, heard: Heard, aloud: Boolean) {
        when (heard) {
            is Heard.Words -> {
                reply.raw += heard.more
                val (text, thinking) = Thinking.visible(reply.raw)
                if (text.length > reply.shown.length && text.startsWith(reply.shown)) {
                    emit(frame("delta", "chat" to chat.id, "text" to text.drop(reply.shown.length)))
                    reply.shown = text
                    if (aloud) reply.cutter.take(text)?.let { onSentence?.invoke(chat.id, it) }
                } else if (thinking || text.isEmpty()) emit(frame("status", "chat" to chat.id, "label" to "thinking…"))
            }
            is Heard.Tool -> {
                // What it writes after a tool starts on a line of its own.
                if (!heard.done && reply.shown.isNotEmpty()) reply.raw = reply.raw.trimEnd() + "\n\n"
                val at = reply.tools[heard.id]?.get("at") ?: reply.shown.codePointLength()
                val row = mapOf(
                    "id" to heard.id, "at" to at, "name" to heard.name, "detail" to heard.detail, "done" to heard.done, "output" to heard.output.take(4000), "is_error" to heard.failed,
                )
                reply.tools[heard.id] = row
                emit(JsonObject(frame("tool", "chat" to chat.id) + (row.toJson() as JsonObject)))
                emit(frame("status", "chat" to chat.id, "label" to if (heard.done) "thinking…" else "using ${heard.name}…"))
            }
        }
    }

    private fun end(chat: Chat, reply: Reply, error: String, aloud: Boolean, began: Long) {
        chat.running = null
        if (chat !in chats) return  // closed under it
        if (aloud && error != CANCELLED) reply.cutter.take(reply.shown, over = true)?.let { onSentence?.invoke(chat.id, it) }
        // A call cut off by Stop is over too.
        for ((id, row) in reply.tools) if (row["done"] == false) {
            reply.tools[id] = row + mapOf("done" to true, "is_error" to true)
            emit(JsonObject(frame("tool", "chat" to chat.id) + (reply.tools.getValue(id).toJson() as JsonObject)))
        }
        val ms = now() - began
        chat.turns += Turn(false, reply.shown, error, ms, reply.tools.values.toList())
        chat.updated = now() / 1000.0
        save()
        val next = chat.waiting.removeFirstOrNull()
        emit(frame("done", "chat" to chat.id, "text" to reply.shown, "error" to error, "duration_ms" to ms, "busy" to (next != null)))
        if (next != null) begin(chat, next.first, next.second)
        tell(chat)
    }

    private fun tell(chat: Chat, opened: Boolean = false) = emit(
        frame(
            "chat", "chat" to chat.id, "source" to "phone", "title" to chat.title, "model" to chat.label, "model_id" to chat.model, "pinned" to chat.pinned,
            "updated" to chat.updated, "history_id" to chat.id, "busy" to (chat.running != null), "user_text" to if (chat.running == null) null else chat.asked,
            "queued" to chat.waiting.map { it.first }, "opened" to if (opened) true else null,
        )
    )

    private fun save() = store.write(
        chats.filter { it.turns.isNotEmpty() }.map { c ->
            mapOf("id" to c.id, "title" to c.title, "model" to c.model, "label" to c.label, "updated" to c.updated, "pinned" to c.pinned, "turns" to c.turns.map(Turn::toFields))
        }.toJson().toString()
    )

    companion object {
        private const val CANCELLED = "cancelled"  // the word Conversation knows a stopped reply by
        private const val CUT_OFF = "Vision was closed before it could answer. If that keeps happening, the model may be too big for this phone."
        private const val GONE = "That model isn't on this phone. Download it in Settings, or pick another."

        /** A chat's name from its first message: the first line, cut at a word near 40 characters. */
        fun title(text: String): String {
            val line = text.trim().lineSequence().first()
            if (line.length <= 40) return line
            val cut = line.take(40)
            return cut.substringBeforeLast(' ', cut).trimEnd() + "…"
        }
    }
}
