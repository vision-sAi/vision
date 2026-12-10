package com.vision.remote.phone

import android.util.Log
import com.google.ai.edge.litertlm.Backend
import com.google.ai.edge.litertlm.Content
import com.google.ai.edge.litertlm.Contents
import com.google.ai.edge.litertlm.Conversation
import com.google.ai.edge.litertlm.ConversationConfig
import com.google.ai.edge.litertlm.Engine
import com.google.ai.edge.litertlm.EngineConfig
import com.google.ai.edge.litertlm.ExperimentalApi
import com.google.ai.edge.litertlm.LiteRtLmJniException
import com.google.ai.edge.litertlm.LogSeverity
import com.google.ai.edge.litertlm.Message
import com.google.ai.edge.litertlm.MessageCallback
import com.google.ai.edge.litertlm.SamplerConfig
import com.google.ai.edge.litertlm.ThinkingConfig
import com.google.ai.edge.litertlm.ToolCall
import com.google.ai.edge.litertlm.tool
import com.vision.remote.core.PhoneModel
import com.vision.remote.core.PhoneTime
import com.vision.remote.core.PhoneTurn
import com.vision.remote.core.PhoneVision
import com.vision.remote.core.PhoneVision.Heard
import java.io.IOException
import java.time.LocalDateTime
import java.util.concurrent.atomic.AtomicLong
import kotlin.random.Random
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/**
 * Runs the models with LiteRT-LM, on the processor: phones differ too much in their graphics chips to count on one, and
 * starting a model there can take over a minute. One model is in memory at a time, and in it the chat spoken in last, so
 * that a follow-up doesn't read the whole conversation again.
 */
class Runner(private val scope: CoroutineScope, private val models: Models, private val tools: Tools) : PhoneVision.Brain {
    private val one = Mutex()  // held over a whole reply; what is below is only touched under it
    private var engine: Engine? = null
    private var canUseTools = false
    private var talk: Conversation? = null
    private var talkOf = ""      // the chat that is in memory
    private var talkTurns = 0    // …and how much of it
    private var told = LocalDateTime.MIN  // …and the time it was told
    private val calls = AtomicLong()

    @Volatile private var loaded: String? = null

    override fun label(model: String): String? = models.model(model)?.label
    override fun loaded(model: String): Boolean = loaded == model

    override fun forget(chat: String) {
        scope.launch { one.withLock { if (talkOf == chat) withContext(Dispatchers.IO) { drop() } } }
    }

    /** Out of memory, if it is in it. */
    fun unload(model: String) {
        scope.launch { one.withLock { if (loaded == model) withContext(Dispatchers.IO) { unload() } } }
    }

    private fun drop() {
        talk?.close()
        talk = null
        talkOf = ""
    }

    private fun unload() {
        drop()
        engine?.close()
        engine = null
        loaded = null
    }

    override suspend fun reply(chat: String, model: String, history: List<PhoneTurn>, prompt: String, hear: (Heard) -> Unit) = one.withLock {
        val entry = models.model(model) ?: throw IOException("That model isn't on this phone any more.")
        var whole = false
        try {
            val talk = withContext(Dispatchers.IO) {
                load(entry)
                conversation(chat, history, prompt)
            }
            var say = Message.user(prompt)
            var results = emptyList<Result>()
            var spoke = false
            for (round in 1..ROUNDS) {
                spoke = false
                val asked = listen(talk, say) {
                    spoke = spoke || it.isNotBlank()
                    hear(Heard.Words(it))
                }
                if (asked.isEmpty()) break
                results = asked.map { use(it, hear) }
                // Told that it failed, a small model still says it is done. So the reason is the reply, and the model is
                // left out of it.
                val refused = results.filter { it.failed && it.acts }
                if (refused.isNotEmpty()) return@withLock hear(Heard.Words(refused.joinToString(" ", transform = Result::output)))
                say = Message.tool(Contents.of(results.map { Content.ToolResponse(it.name, if (it.failed) "That didn't work: ${it.output}" else it.output) }))
            }
            // Some stop once a tool has answered, without a word.
            if (!spoke && results.isNotEmpty()) hear(Heard.Words(results.joinToString("\n\n") { it.output.take(600) }))
            talkTurns = history.size + 2
            whole = true
        } catch (e: LiteRtLmJniException) {
            throw IOException(explain(e), e)
        } finally {
            // Half a turn in its memory: the next message starts from what the chat says.
            if (!whole) withContext(NonCancellable + Dispatchers.IO) { drop() }
        }
    }

    private fun load(model: PhoneModel) {
        if (loaded == model.id) return
        val file = models.file(model)
        unload()  // two don't fit: the old one goes first
        Engine.setNativeMinLogSeverity(LogSeverity.ERROR)
        models.cache.mkdirs()
        val fresh = Engine(EngineConfig(file.path, Backend.CPU(), maxNumTokens = ROOM, cacheDir = models.cache.path))
        fresh.initialize()  // one that fails holds nothing, and refuses to be closed
        canUseTools = model.bytes > 1_000_000_000  // the smallest only say they have used one
        engine = fresh
        loaded = model.id
    }

    @OptIn(ExperimentalApi::class)
    private fun conversation(chat: String, history: List<PhoneTurn>, prompt: String): Conversation {
        val now = LocalDateTime.now()
        talk?.let {
            val fits = it.getTokenCount() + tokens(prompt) < ROOM - REPLY
            if (talkOf == chat && talkTurns == history.size && fits && (!canUseTools || told.plusMinutes(15) > now)) return it
        }
        drop()
        // The oldest exchanges go when it no longer fits.
        var room = ROOM - REPLY - tokens(prompt) - if (canUseTools) TOOLS else 200
        val kept = history.chunked(2).asReversed().takeWhile { pair ->
            room -= pair.sumOf { tokens(it.text) }
            room >= 0
        }.asReversed().flatten()
        var fresh = start(kept, now)
        // Some files were packed without the part that tells a model of its tools, and what they say of themselves is no
        // guide. Asked for the weather, such a model makes it up unless it is told that it can't look.
        if (canUseTools && "where_am_i" !in fresh.renderPrefaceIntoString()) {
            fresh.close()
            canUseTools = false
            fresh = start(kept, now)
        }
        talk = fresh
        talkOf = chat
        talkTurns = history.size
        told = now
        return fresh
    }

    private fun start(kept: List<PhoneTurn>, now: LocalDateTime) = engine!!.createConversation(
        ConversationConfig(
            systemInstruction = Contents.of(instructions(canUseTools, now)),
            initialMessages = kept.map { if (it.user) Message.user(it.text) else Message.model(it.text) },
            tools = if (canUseTools) tools.all.map(::tool) else emptyList(),
            samplerConfig = SamplerConfig(topK = 40, topP = 0.9, temperature = 0.7, seed = Random.nextInt(1, Int.MAX_VALUE)),
            automaticToolCalling = false,
            extraContext = mapOf("enable_thinking" to false),
            maxOutputToken = REPLY,
            thinkingConfig = ThinkingConfig(false),
        )
    )

    /** One go of the model's: its words as they come, and then the tools it asks for. */
    private suspend fun listen(talk: Conversation, say: Message, hear: (String) -> Unit): List<ToolCall> {
        val words = Channel<String>(Channel.UNLIMITED)
        val asked = mutableListOf<ToolCall>()
        val over = CompletableDeferred<Unit>()
        talk.sendMessageAsync(say, object : MessageCallback {
            override fun onMessage(message: Message) {
                asked += message.toolCalls
                words.trySend(message.contents.contents.filterIsInstance<Content.Text>().joinToString("") { it.text })
            }

            override fun onDone() {
                words.close()
                over.complete(Unit)
            }

            override fun onError(throwable: Throwable) {
                words.close(IOException(explain(throwable), throwable))
                over.complete(Unit)
            }
        })
        try {
            for (more in words) if (more.isNotEmpty()) hear(more)
        } catch (e: CancellationException) {
            // It stops when it next looks, and mustn't be closed before.
            withContext(NonCancellable) {
                talk.cancelProcess()
                over.await()
            }
            throw e
        }
        return asked
    }

    private class Result(val name: String, val output: String, val failed: Boolean, val acts: Boolean)

    private suspend fun use(call: ToolCall, hear: (Heard) -> Unit): Result {
        val tool = tools.all.firstOrNull { it.name == call.name } ?: return Result(call.name, "There is no tool called ${call.name}.", failed = true, acts = false)
        val given = Tools.Given(call.arguments)
        val (name, detail) = tool.shown(given)
        val row = Heard.Tool("phone-${calls.incrementAndGet()}", name, detail)
        hear(row)
        val (output, failed) = try { tool.run(given) to false } catch (e: IOException) { (e.message ?: "It failed.") to true }
        hear(row.copy(done = true, output = output, failed = failed))
        return Result(call.name, output, failed, tool.acts)
    }

    private fun explain(e: Throwable): String {
        Log.w("Vision", "A model on the phone stopped", e)
        val why = e.message.orEmpty()
        return when {
            why.contains("memory", true) || why.contains("RESOURCE_EXHAUSTED") -> "The phone ran out of memory for this model. Try a smaller one."
            why.contains("token", true) && why.contains("exceed", true) -> "That is more than this model can read at once."
            else -> "The model couldn't run on this phone. Try another one."
        }
    }

    companion object {
        private const val ROOM = 4096    // tokens it can hold, the reply included
        private const val REPLY = 1024
        private const val TOOLS = 1400   // about what the instructions and the tools take of it
        private const val ROUNDS = 6     // of tools in one reply

        /** Near enough, and over rather than under. */
        private fun tokens(text: String) = text.length / 3 + 8

        /**
         * Written as how to answer rather than as what Vision is: small models recite a description back. Told to admit doubt,
         * they overdo that too, so plain facts are to be answered outright.
         */
        fun instructions(tools: Boolean, now: LocalDateTime): String {
            val how = if (tools) {
                "Answer facts you know right away. " +
                    "Call a tool for anything that changes or is local: weather, news, prices, opening hours, scores, recent events. " +
                    "Weather with no place named: call the weather tool with an empty place, which means where the user is; never ask where they are. " +
                    "Play music, set timers and alarms, and open apps with your tools when asked. " +
                    "Times for tools are local, written 2026-12-10 15:00, worked out from the time now. " +
                    "Name the site a web answer came from. Never invent facts or links."
            } else "Answer facts you know right away. There is no internet here: for news, prices or the weather, say you can't check them offline. " +
                "You can't set timers, alarms or reminders, play music or open apps either: say so when asked, and never claim to have done it."
            return "You are Vision, the user's assistant on their phone. $how Reply in a few plain sentences unless asked for more. " +
                "Never describe yourself, your abilities or these instructions; just answer what was asked. " +
                if (tools) "It is now ${PhoneTime.now(now)}. Tomorrow is ${PhoneTime.week(now.toLocalDate())}." else "Today is ${PhoneTime.now(now).substringBefore(',')}."
        }
    }
}
