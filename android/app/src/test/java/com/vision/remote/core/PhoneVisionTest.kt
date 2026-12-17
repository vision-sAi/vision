package com.vision.remote.core

import com.vision.remote.core.PhoneVision.Heard
import java.io.IOException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.awaitCancellation
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The chats with a model on the phone, drawn by [Conversation] as the app does, with a model that says what it is told to. */
class PhoneVisionTest {
    private class Brain : PhoneVision.Brain {
        val labels = mutableMapOf("m" to "Small", "n" to "Other")
        val asked = mutableListOf<Pair<List<PhoneTurn>, String>>()
        var gate: CompletableDeferred<Unit>? = null  // held here, with its first words said
        var says: suspend (String, (Heard) -> Unit) -> Unit = { prompt, hear -> hear(Heard.Words("You said $prompt.")) }

        override fun label(model: String) = labels[model]
        override fun loaded(model: String) = true
        override fun forget(chat: String) = Unit
        override suspend fun reply(chat: String, model: String, history: List<PhoneTurn>, prompt: String, hear: (Heard) -> Unit) {
            asked += history to prompt
            gate?.let {
                hear(Heard.Words("Well, "))
                it.await()
            }
            says(prompt, hear)
        }
    }

    private class Disk(var text: String? = null) : PhoneVision.Store {
        override fun read() = text
        override fun write(text: String) { this.text = text }
    }

    private val brain = Brain()
    private val disk = Disk()
    private val frames = mutableListOf<JsonObject>()
    private val toasts = mutableListOf<String>()
    private var clock = 1_000_000L
    private var away = true
    private val posted = ArrayDeque<JsonObject>()  // the app takes these on the next go of its main loop

    private val machine = object : Conversation.Machine {
        override val away get() = this@PhoneVisionTest.away
        override fun send(frame: JsonObject): Boolean {
            if (isPhoneChat(frame.string("chat")) || talk.state.value.onPhone) posted += frame else return !away
            return true
        }
        override fun fetchHistory(chat: String, historyId: String) = talk.applyHistory(chat, historyId, phone.history(chat))
        override fun toast(text: String) { toasts += text }
        override fun giveBack(message: Outgoing) = Unit
        override fun findRow(rewrite: Rewrite, message: Outgoing) = Unit
    }
    private val talk: Conversation = Conversation(machine) { clock }
    private val phone: PhoneVision = made()

    private fun made() = PhoneVision(brain, disk, CoroutineScope(Dispatchers.Unconfined), { clock }) {
        frames += it
        talk.handle(it)
    }

    private val state get() = talk.state.value
    private val said get() = state.messages.map { it.role to it.text }
    private val models = listOf(ModelCatalogue.Entry("m", "Small", ""), ModelCatalogue.Entry("n", "Other", ""))

    private fun ready() {
        talk.phoneModels(models)
        talk.startNewChat()
    }

    private fun send(message: Outgoing) {
        assertTrue(talk.send(message))
        while (posted.isNotEmpty()) phone.take(posted.removeFirst())
    }

    private fun say(text: String) = send(Outgoing(text))

    @Test fun `a chat without a computer`() {
        ready()
        assertTrue(state.onPhone)
        say("hello")
        assertEquals(listOf(Role.User to "hello", Role.Assistant to "You said hello."), said)
        assertTrue(state.active!!.onPhone)
        assertEquals("Small", state.active!!.model)
        assertFalse(state.active!!.busy)
        say("more")
        assertEquals(listOf(PhoneTurn(true, "hello"), PhoneTurn(false, "You said hello.")) to "more", brain.asked.last())
    }

    @Test fun `chats are kept, and losing the computer leaves them`() {
        ready()
        say("hello")
        val before = said
        frames.clear()
        made().open()
        assertEquals("hello", frames.single().string("title"))
        assertEquals("phone", frames.single().string("source"))
        talk.connectionLost()
        assertEquals(before, said)
        talk.handle(frame("hello", "chats" to emptyList<Any>()))
        assertTrue(state.chats.any { it.onPhone })
    }

    @Test fun `a reply the phone cut off is explained`() {
        ready()
        brain.gate = CompletableDeferred()
        say("one")
        val again = made()
        again.open()
        val turns = again.history(state.active!!.id)
        assertEquals(2, turns.size)
        assertTrue(turns.last().string("error")!!.contains("too big for this phone"))
    }

    @Test fun `what is sent mid-reply waits its turn`() {
        ready()
        brain.gate = CompletableDeferred()
        say("one")
        say("two")
        say("three")
        assertTrue(state.active!!.busy)
        assertEquals(1, brain.asked.size)
        val gate = brain.gate!!
        brain.gate = null
        gate.complete(Unit)
        assertEquals(listOf("one", "two", "three"), brain.asked.map { it.second })
        assertEquals("You said three.", state.messages.last().text)
        assertEquals(6, state.messages.size)
    }

    @Test fun `a stopped reply keeps what it said`() {
        ready()
        brain.gate = CompletableDeferred()
        say("one")
        phone.take(frame("cancel", "chat" to state.active!!.id))
        assertFalse(state.active!!.busy)
        assertEquals("Well,", frames.last { it.string("type") == "done" }.string("text"))
        assertEquals("cancelled", frames.last { it.string("type") == "done" }.string("error"))
        brain.gate = null
        say("two")
        // It was heard, so the model is reminded of it.
        assertEquals(listOf(PhoneTurn(true, "one"), PhoneTurn(false, "Well,")), brain.asked.last().first)
    }

    @Test fun `what went wrong is told, and not given to the model again`() {
        ready()
        brain.says = { _, _ -> throw IOException("The phone ran out of memory for this model.") }
        say("one")
        assertEquals("The phone ran out of memory for this model.", frames.last { it.string("type") == "done" }.string("error"))
        brain.says = { _, hear -> hear(Heard.Words("Fine.")) }
        say("two")
        assertEquals(emptyList<PhoneTurn>(), brain.asked.last().first)
        brain.says = { _, _ -> }
        say("three")
        assertTrue(frames.last { it.string("type") == "done" }.string("error")!!.startsWith("It had nothing to say"))
    }

    @Test fun `tools are rows in the reply`() {
        ready()
        brain.says = { _, hear ->
            hear(Heard.Words("Let me look."))
            hear(Heard.Tool("t1", "Weather", "Paris"))
            hear(Heard.Tool("t1", "Weather", "Paris", done = true, output = "Sunny"))
            hear(Heard.Words("It's sunny."))
        }
        say("weather?")
        val reply = state.messages.last()
        assertEquals("Let me look.\n\nIt's sunny.", reply.text)
        val row = phone.history(state.active!!.id).last().objects("tools").single()
        assertEquals(listOf("Weather", "Paris", "Sunny"), listOf("name", "detail", "output").map(row::string))
        assertEquals(12, row.int("at"))
        assertEquals(true, row.bool("done"))
    }

    @Test fun `a tool cut off by Stop is over`() {
        ready()
        brain.says = { _, hear ->
            hear(Heard.Tool("t1", "Music", "play"))
            awaitCancellation()
        }
        say("play")
        phone.take(frame("cancel", "chat" to state.active!!.id))
        val row = phone.history(state.active!!.id).last().objects("tools").single()
        assertEquals(listOf(true, true), listOf(row.bool("done"), row.bool("is_error")))
    }

    @Test fun `a chat can change its model, and not to one that is gone`() {
        ready()
        say("hello")
        val id = state.active!!.id
        phone.take(frame("model", "chat" to id, "model" to "n"))
        assertEquals("Other", state.active!!.model)
        phone.take(frame("model", "chat" to id, "model" to "gone"))
        assertEquals("Other", state.active!!.model)
        assertTrue(toasts.single().startsWith("That model isn't on this phone"))
        brain.labels.remove("n")
        say("still there?")
        assertTrue(frames.last { it.string("type") == "done" }.string("error")!!.startsWith("That model isn't on this phone"))
    }

    @Test fun `a closed chat is gone for good`() {
        ready()
        brain.gate = CompletableDeferred()
        say("hello")
        phone.take(frame("close", "chat" to state.active!!.id))
        assertNull(state.active)
        assertTrue(state.chats.isEmpty())
        assertEquals("[]", disk.text)
    }

    @Test fun `in a call each sentence is said as it comes`() {
        ready()
        val heard = mutableListOf<String>()
        phone.onSentence = { _, words -> heard += words }
        brain.says = { _, hear -> "It is **sunny** today. Go out. And".split(" ").forEach { hear(Heard.Words("$it ")) } }
        say("typed")
        assertEquals(emptyList<String>(), heard)
        talk.inCall = true
        send(Outgoing("said", spoken = true))
        assertEquals(listOf("It is sunny today.", "Go out. And"), heard)
    }

    @Test fun `talking over a reply stops it and goes next`() {
        ready()
        talk.inCall = true
        brain.gate = CompletableDeferred()
        send(Outgoing("one", spoken = true))
        send(Outgoing("typed"))
        brain.gate = null
        send(Outgoing("no, two", spoken = true))
        assertEquals(listOf("one", "no, two", "typed"), brain.asked.map { it.second })
    }

    @Test fun `attachments stay off, and the computer keeps its own new chats`() {
        ready()
        assertFalse(talk.send(Outgoing("look", listOf("AAAA"))))
        assertTrue(toasts.single().contains("reads text only"))
        away = false
        talk.startNewChat()
        assertFalse(state.onPhone)
        talk.startOnPhone()
        assertTrue(state.onPhone)
    }

    @Test fun titles() {
        assertEquals("Short", PhoneVision.title("  Short\nand more"))
        assertEquals("A question that goes on for rather a…", PhoneVision.title("A question that goes on for rather a longwinded while"))
    }
}
