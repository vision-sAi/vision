package com.vision.remote.core

import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The chats against the frames `vision serve` sends, with no phone and no network. */
class ConversationTest {
    private class FakeMachine : Conversation.Machine {
        var online = true
        val sent = mutableListOf<JsonObject>()
        val histories = mutableListOf<Pair<String, String>>()
        val toasts = mutableListOf<String>()
        val givenBack = mutableListOf<Outgoing>()
        override val away get() = !online

        override fun send(frame: JsonObject): Boolean = online.also { if (it) sent += frame }
        override fun fetchHistory(chat: String, historyId: String) { histories += chat to historyId }
        override fun toast(text: String) { toasts += text }
        override fun giveBack(message: Outgoing) { givenBack += message }
    }

    private val machine = FakeMachine()
    private var clock = 1_000_000L
    private val talk = Conversation(machine) { clock }
    private val state get() = talk.state.value
    private val said get() = state.messages.map { it.role to it.text }

    private fun hear(type: String, vararg fields: Pair<String, Any?>) = talk.handle(frame(type, *fields))

    private fun chat(id: String = "a", vararg fields: Pair<String, Any?>): Map<String, Any?> =
        mapOf("chat" to id, "title" to "Chat $id", "history_id" to "h$id") + fields

    private fun hello(vararg chats: Map<String, Any?>) = hear("hello", "chats" to chats.toList())

    private fun row(role: String, text: String, vararg fields: Pair<String, Any?>) =
        JsonObject((mapOf("role" to role, "text" to text) + fields).toJson() as JsonObject)

    @Test fun `what is sent in a call is answered aloud`() {
        hear("hello", "chats" to listOf(chat("a")), "voice_on" to true, "transcribe" to true, "read_aloud" to true)
        assertTrue(state.voiceOn && state.canSwitchVoice && state.canTranscribe && state.canReadAloud)
        val flags = { machine.sent.last().let { listOf(it.bool("speak"), it.bool("voice"), it.bool("talk")) } }
        talk.send(Outgoing("typed"))
        assertEquals(listOf(false, false, false), flags())
        talk.inCall = true
        talk.send(Outgoing("typed in a call"))
        assertEquals(listOf(true, false, true), flags())
        talk.send(Outgoing("said", spoken = true))
        assertEquals(listOf(true, true, true), flags())
        hear("start", "chat" to "a", "text" to "said")
        assertFalse(talk.replyStarted)
        talk.send(Outgoing("typed behind it"))
        assertEquals(listOf(false, false, true), flags())
        hear("delta", "chat" to "a", "text" to "Yes")
        assertTrue(talk.replyStarted)
        hear("voice_power", "on" to false)
        assertFalse(state.voiceOn)
        hear("hello", "chats" to listOf(chat("a")))  // a Vision from before the switch
        assertTrue(state.voiceOn && !state.canSwitchVoice && !state.canTranscribe && !state.canReadAloud)
    }

    @Test fun `keep voice loaded follows hello and its frame`() {
        hear("hello", "chats" to listOf(chat("a")), "voice_on" to true, "voice_warm" to true)
        assertEquals(true, state.voiceWarm)
        hear("voice_warm", "on" to false)
        assertEquals(false, state.voiceWarm)
        hear("hello", "chats" to listOf(chat("a")), "voice_on" to true)  // a Vision from before the switch
        assertEquals(null, state.voiceWarm)
    }

    @Test fun `voice mode open and closed is told to the computer, and again after a reconnect`() {
        val modes = { machine.sent.filter { it.string("type") == "voice_mode" }.map { it.bool("on") } }
        hear("hello", "chats" to listOf(chat("a")))  // a Vision from before voice_mode frames
        talk.inCall = true
        assertEquals(emptyList<Boolean?>(), modes())
        talk.inCall = false
        hear("hello", "chats" to listOf(chat("a")), "voice_mode" to true)
        talk.inCall = true
        talk.inCall = true
        assertEquals(listOf<Boolean?>(true), modes())
        hear("hello", "chats" to listOf(chat("a")), "voice_mode" to true)  // reconnected mid-call
        assertEquals(listOf<Boolean?>(true, true), modes())
        talk.inCall = false
        assertEquals(listOf<Boolean?>(true, true, false), modes())
    }

    @Test fun `the first words of a call open its chat`() {
        hear("hello", "chats" to listOf(chat("a")))
        talk.startNewChat()
        talk.inCall = true
        talk.send(Outgoing("hi", spoken = true))
        assertNull(talk.opened)
        hear("chat", *chat("b").toList().toTypedArray(), "opened" to true)
        assertEquals("b", talk.opened)
        assertEquals(true, machine.sent.last().bool("voice"))
    }

    @Test fun `projects and their threads follow the frames`() {
        fun project(vararg more: Pair<String, Any?>) = mapOf("id" to "p", "title" to "Shop", "threads" to mapOf("working" to 2)) + more
        hear("hello", "chats" to listOf(chat("a", "project" to "p")), "projects" to listOf(project("scout" to mapOf("name" to "Pip"))))
        val pip = { state.projects.single() }
        assertEquals("Pip", state.name(state.chats.single()))
        assertEquals("Pip", state.project?.name)
        assertEquals(mapOf("working" to 2), state.counts(pip()))
        // One thread's frame is not the list: the computer's own count stands until that is here.
        hear("thread", "project" to "p", "thread" to mapOf("id" to "t", "state" to "waiting_on_you"))
        assertEquals(mapOf("working" to 2), state.counts(pip()))
        talk.keepAll("p", listOf(ProjectThread.from(parseObject("""{"id":"t","state":"working","runs":[{"at":1.0}]}""")!!, "p")!!))
        hear("thread", "project" to "p", "thread" to mapOf("id" to "t", "state" to "waiting_on_you"))
        assertEquals(1, state.threads["p"]?.single()?.runs?.size)  // kept: a frame carries none
        hear("approval", "project" to "p", "approval" to mapOf("id" to "x", "command" to "git push", "state" to "pending"))
        assertEquals(2, state.needs)
        hear("approval", "project" to "p", "approval" to mapOf("id" to "x", "state" to "approved"))
        assertEquals(1, state.needs)
        hear("checkin", "project" to "p", "state" to "started", "started" to 5.0)
        assertTrue(pip().reporting)
        hear("checkin", "project" to "p", "state" to "done")
        assertFalse(pip().reporting)
        hear("project_removed", "project" to "p")
        assertTrue(state.projects.isEmpty())
    }

    @Test fun `opening a project goes to its chat, or has the computer open one`() {
        hear("hello", "chats" to listOf(chat("a"), chat("b")), "projects" to listOf(mapOf("id" to "p", "chat" to "a"), mapOf("id" to "q", "chat" to "gone")))
        talk.openProject(state.projects[0])
        assertEquals("a", state.active?.id)
        talk.openProject(state.projects[1])
        assertEquals("q", machine.sent.single { it.string("type") == "new" }.string("project"))
        hear("chat", "chat" to "c", "project" to "q", "opened" to true)
        assertEquals("c", state.active?.id)
    }

    @Test fun `a status report is a card in the history`() {
        hello(chat())
        talk.applyHistory("a", "ha", listOf(row("checkin", "All quiet", "label" to "Morning report", "started" to 5.0, "needs_you" to 2)))
        assertEquals(ReportCard("Morning report", 5.0, null, 2), state.messages.single().report)
        assertEquals("All quiet", state.messages.single().text)
    }

    @Test fun `a message streams its reply in and finishes on the computer's text`() {
        hello(chat())
        assertTrue(talk.send(Outgoing("hi")))
        assertEquals("hi", machine.sent.single().string("text"))
        hear("start", "chat" to "a", "text" to "hi")
        hear("delta", "chat" to "a", "text" to "Hel")
        hear("delta", "chat" to "a", "text" to "lo")
        hear("status", "chat" to "a", "tool" to "Bash")
        assertEquals("using Bash…", state.messages.last().status)
        assertEquals(listOf(Role.User to "hi", Role.Assistant to "Hello"), said)
        assertTrue(state.active!!.busy)
        hear("done", "chat" to "a", "text" to "Hello there", "error" to "", "duration_ms" to 2500)
        assertEquals(listOf(Role.User to "hi", Role.Assistant to "Hello there"), said)
        assertEquals(2500L, state.messages.last().durationMs)
        assertFalse(state.messages.last().streaming)
        assertFalse(state.active!!.busy)
    }

    @Test fun `streamed text drips without cutting an emoji in half`() {
        hello(chat("a", "busy" to true, "user_text" to "hi"))
        hear("delta", "chat" to "a", "text" to "😀😀😀")
        talk.drip(0.0)
        assertEquals("😀", state.messages.last().text)
        while (talk.dripping) talk.drip(0.016)
        assertEquals("😀😀😀", state.messages.last().text)
    }

    @Test fun `a message with no chat open opens one and is sent into it`() {
        hello()
        talk.switchModel("sonnet", "high")
        assertTrue(talk.send(Outgoing("first")))
        val opening = machine.sent.single()
        assertEquals(listOf("new", "sonnet", "high"), listOf("type", "model", "effort").map(opening::string))
        assertFalse("one chat at a time", talk.send(Outgoing("again")))
        hear("chat", *chat("other").toList().toTypedArray())  // somebody else's, meanwhile
        hear("chat", *chat("mine", "opened" to true).toList().toTypedArray())
        assertEquals("mine", state.activeId)
        assertEquals("mine", machine.sent.last().string("chat"))
        assertEquals("first", machine.sent.last().string("text"))
        assertNull(state.nextModel)
    }

    @Test fun `a new chat that never opens gives its message back`() {
        hello()
        talk.send(Outgoing("first"))
        talk.connectionLost()
        assertEquals(listOf(Outgoing("first")), machine.givenBack)
        talk.send(Outgoing("second"))
        hear("error", "text" to "no such model")
        assertEquals(listOf("no such model"), machine.toasts)
        assertEquals(Outgoing("second"), machine.givenBack.last())
    }

    @Test fun `offline, a message stays with the composer`() {
        hello(chat())
        machine.online = false
        assertFalse(talk.send(Outgoing("hi")))
        assertTrue(state.messages.isEmpty())
    }

    @Test fun `a message sent mid-reply waits its turn at the bottom`() {
        hello(chat())
        talk.send(Outgoing("one"))
        hear("start", "chat" to "a", "text" to "one")
        talk.send(Outgoing("two"))
        talk.send(Outgoing("three"))
        assertEquals(listOf(false, false, true, true), state.messages.map(Message::queued))
        hear("done", "chat" to "a", "text" to "1", "busy" to true)
        hear("start", "chat" to "a", "text" to "two")
        assertEquals(
            listOf(Role.User to "one", Role.Assistant to "1", Role.User to "two", Role.Assistant to "", Role.User to "three"), said,
        )
        assertTrue(state.messages.last().queued)
    }

    @Test fun `the computer's queue wins, but not over a message still on its way`() {
        hello(chat("a", "busy" to true, "user_text" to "one"))
        talk.send(Outgoing("two"))
        hear("chat", *chat("a", "busy" to true, "user_text" to "one").toList().toTypedArray())
        assertTrue("not listed yet", state.messages.any { it.text == "two" })
        hear("chat", *chat("a", "busy" to true, "user_text" to "one", "queued" to listOf("two", "theirs")).toList().toTypedArray())
        assertEquals(listOf("two", "theirs"), state.messages.filter(Message::queued).map(Message::text))
        hear("chat", *chat("a", "busy" to true, "user_text" to "one", "queued" to listOf("theirs")).toList().toTypedArray())
        assertEquals(listOf("theirs"), state.messages.filter(Message::queued).map(Message::text))
    }

    @Test fun `editing a queued message gives it back and keeps it out`() {
        hello(chat("a", "busy" to true, "user_text" to "one"))
        talk.send(Outgoing("two", listOf("/up/1.jpg")))
        talk.unqueue(state.messages.last())
        assertEquals(listOf(Outgoing("two", listOf("/up/1.jpg"))), machine.givenBack)
        assertEquals(true, machine.sent.last().bool("keep"))
        val listed = "two\n[Attached image: /up/1.jpg]"
        hear("chat", *chat("a", "busy" to true, "user_text" to "one", "queued" to listOf(listed)).toList().toTypedArray())
        assertTrue(state.messages.none(Message::queued))
    }

    @Test fun `a message sent into the running reply splits it there`() {
        hello(chat())
        talk.send(Outgoing("go"))
        hear("start", "chat" to "a", "text" to "go")
        hear("delta", "chat" to "a", "text" to "Part 😀 ")
        hear("tool", "chat" to "a", "id" to "t1", "name" to "Bash", "detail" to "ls", "at" to 7)
        talk.send(Outgoing("also"))
        hear("steered", "chat" to "a", "text" to "also")
        hear("delta", "chat" to "a", "text" to "rest")
        hear("tool", "chat" to "a", "id" to "t1", "done" to true, "output" to "files")
        hear("tool", "chat" to "a", "id" to "t2", "name" to "Read", "at" to 9)
        hear("done", "chat" to "a", "text" to "Part 😀 rest.")
        assertEquals(
            listOf(Role.User to "go", Role.Assistant to "Part 😀 ", Role.User to "also", Role.Assistant to "rest."), said,
        )
        val (first, second) = state.messages.filter { it.role == Role.Assistant }
        assertEquals("files", first.tools.single().output)
        assertEquals(2, second.tools.single().at)
    }

    @Test fun `a question waits, holds the timer, and shows as answered`() {
        hello(chat())
        talk.send(Outgoing("go"))
        hear("start", "chat" to "a", "text" to "go")
        val questions = listOf(mapOf("question" to "Which?", "options" to listOf(mapOf("label" to "Red"), mapOf("label" to "Blue"))))
        clock += 1000
        hear("question", "chat" to "a", "questions" to questions)
        assertEquals("Which?", state.form.single().title)
        clock += 60_000
        talk.answer(mapOf("Which?" to "Red"))
        assertEquals("Red", machine.sent.last().obj("answers")!!.string("Which?"))
        assertTrue(state.form.isEmpty())
        hear("answered", "chat" to "a", "questions" to questions, "answers" to mapOf("Which?" to "Red"))
        clock += 1000
        hear("done", "chat" to "a", "text" to "Red it is")
        assertEquals(2000L, state.messages.last().durationMs)
        assertEquals(listOf(AnsweredForm.Row("Which?", "Red")), state.messages.last().answered.single().rows)
    }

    @Test fun `declining a question says so with a null`() {
        hello(chat("a", "busy" to true, "waiting" to true, "questions" to listOf(mapOf("question" to "Which?", "options" to emptyList<Any>()))))
        assertEquals(1, state.form.size)
        talk.answer(null)
        assertEquals(JsonNull, machine.sent.last()["answers"])
    }

    @Test fun `a reply that ended while away is closed and fetched`() {
        hello(chat())
        talk.send(Outgoing("hi"))
        hear("start", "chat" to "a", "text" to "hi")
        hear("delta", "chat" to "a", "text" to "Hel")
        talk.connectionLost()
        machine.histories.clear()
        hello(chat())
        assertTrue(state.messages.none(Message::streaming))
        assertEquals(listOf("a" to "ha"), machine.histories)
        talk.applyHistory("a", "ha", listOf(row("user", "hi"), row("assistant", "Hello")))
        assertEquals(listOf(Role.User to "hi", Role.Assistant to "Hello"), said)
    }

    @Test fun `opening mid-reply shows what there is so far, with the past above it`() {
        hello(chat("a", "busy" to true, "user_text" to "now", "partial" to "So f", "elapsed_ms" to 5000,
            "tools" to listOf(mapOf("id" to "t", "name" to "Read", "detail" to "/x/a.py", "at" to 2))))
        assertEquals(clock - 5000, state.messages.last().startedAt)
        talk.applyHistory("a", "ha", listOf(row("user", "before"), row("assistant", "yes"), row("user", "now")))
        assertEquals(
            listOf(Role.User to "before", Role.Assistant to "yes", Role.User to "now", Role.Assistant to "So f"), said,
        )
        assertEquals(2, state.messages.last().tools.single().at)
    }

    @Test fun `another turn began while away`() {
        hello(chat())
        talk.send(Outgoing("one"))
        hear("start", "chat" to "a", "text" to "one")
        hear("delta", "chat" to "a", "text" to "1")
        talk.connectionLost()
        hello(chat("a", "busy" to true, "user_text" to "two", "partial" to "2"))
        assertEquals(listOf(Role.User to "one", Role.Assistant to "1", Role.User to "two", Role.Assistant to "2"), said)
        assertEquals(1, state.messages.count(Message::streaming))
    }

    @Test fun `history the screen already agrees with leaves its bubbles in place`() {
        hello(chat())
        talk.applyHistory("a", "ha", listOf(row("user", "hi"), row("assistant", "Hello")))
        val ids = state.messages.map(Message::id)
        talk.applyHistory("a", "ha", listOf(row("user", "hi"), row("assistant", "Hello", "duration_ms" to 900)))
        assertEquals(ids, state.messages.map(Message::id))
        assertEquals(900L, state.messages.last().durationMs)
        talk.applyHistory("a", "older", listOf(row("user", "stale")))
        assertEquals(ids, state.messages.map(Message::id))
    }

    @Test fun `errors are said once`() {
        hello(chat())
        talk.send(Outgoing("hi"))
        hear("start", "chat" to "a", "text" to "hi")
        hear("done", "chat" to "a", "text" to "", "error" to "usage limit")
        assertEquals("Vision could not answer: usage limit", state.messages.last().text)
        assertTrue(state.messages.last().isError)
        hear("start", "chat" to "a", "text" to "again")
        hear("done", "chat" to "a", "text" to "Half", "error" to "cancelled")
        assertEquals("Half\n\n(cancelled)", state.messages.last().text)
        assertFalse(state.messages.last().isError)
    }

    @Test fun `a closed chat stays closed, and the next one takes the screen`() {
        hello(chat("a"), chat("b"))
        talk.select("a")
        hear("chat_closed", "chat" to "a")
        assertEquals("b", state.active!!.id)
        hear("done", "chat" to "a", "text" to "late")
        hear("chat", *chat("a").toList().toTypedArray())
        assertEquals(listOf("b"), state.chats.map(ChatInfo::id))
    }

    @Test fun `fields of the wrong type don't cost the frame`() {
        hear("hello", "chats" to listOf(mapOf("chat" to "a", "title" to 7, "busy" to "yes", "queued" to "x", "context" to 3), "junk"))
        assertEquals(listOf("a"), state.chats.map(ChatInfo::id))
        assertFalse(state.active!!.busy)
        hear("something_new", "chat" to "a")
    }

    @Test fun `a folder picked on an untouched chat opens the next one there`() {
        hello(chat("a"))
        talk.moveTo(Place("/src/app", "~/src/app"))
        assertEquals("close", machine.sent.single().string("type"))
        assertTrue(state.drafting)
        assertTrue(talk.send(Outgoing("go")))
        assertEquals("/src/app", machine.sent.last().string("workdir"))
        hear("chat", *chat("b", "opened" to true).toList().toTypedArray())
        assertNull(state.nextFolder)
    }

    @Test fun `a model picked for a new chat that was never sent goes with it`() {
        hello(chat("a"))
        talk.startNewChat()
        talk.switchModel("sonnet", "high")
        talk.moveTo(Place("/src", "~/src"))  // the same new chat, in another folder
        assertEquals(listOf("sonnet", "high"), listOf(state.nextModel, state.nextEffort))
        talk.startNewChat()
        assertEquals(listOf(null, null), listOf(state.nextModel, state.nextEffort))
        talk.switchModel("sonnet", "high")
        talk.select("a")
        talk.moveTo(Place("/src", "~/src"))  // from a chat, so a new one
        assertTrue(talk.send(Outgoing("go")))
        val opening = machine.sent.last()
        assertEquals(listOf("new", null, null), listOf("type", "model", "effort").map(opening::string))
    }

    @Test fun `a folder picked over a terminal's chat leaves the terminal alone`() {
        hello(chat("a", "source" to "terminal"))
        talk.moveTo(Place("/src", "~/src"))
        assertTrue(machine.sent.isEmpty())
    }

    @Test fun `an earlier conversation comes back on screen, even as a chat closed here before`() {
        hello(chat("a"), chat("b"))
        hear("chat_closed", "chat" to "a")
        talk.resume(SavedChat("s1", "codex", "Old", "Codex", 1.0, "", false))
        assertEquals(listOf("resume", "s1", "codex"), listOf("type", "session_id", "provider").map(machine.sent.single()::string))
        hear("chat", *chat("a", "opened" to true).toList().toTypedArray())
        assertEquals("a", state.active?.id)
        hear("chat", *chat("c").toList().toTypedArray())
        assertEquals("only the one asked for takes the screen", "a", state.active?.id)
    }

    @Test fun `a conversation that can't be opened again frees the next message`() {
        hello()
        talk.resume(SavedChat("s1", "", "Old", "", 1.0, "", false))
        hear("error", "text" to "no such conversation")
        assertTrue(machine.givenBack.isEmpty())
        assertTrue(talk.send(Outgoing("hi")))
    }

    @Test fun `a command runs in its own row and can be stopped while it does`() {
        hear("hello", "chats" to listOf(chat()), "shell" to true)
        assertTrue(state.canShell)
        talk.runShell(" ls ")
        assertEquals("ls", machine.sent.last().string("text"))
        hear("shell", "chat" to "a", "text" to "ls", "running" to true)
        assertTrue(state.active!!.shellRunning)
        hear("shell_output", "chat" to "a", "text" to "ls", "output" to "one")
        assertEquals("one", state.messages.single().shellOutput)
        hear("shell", "chat" to "a", "text" to "ls", "output" to "one two", "code" to 0)
        assertFalse(state.active!!.shellRunning)
        assertEquals(0, state.messages.single().shellCode)
    }

    @Test fun `plan mode and compacting ask the computer for the chat on screen`() {
        hear("hello", "chats" to listOf(chat("a", "mode" to "plan")), "compact" to true)
        assertEquals("plan", state.active!!.mode)
        assertTrue(state.canCompact)
        talk.setMode("auto")
        talk.compact()
        assertEquals(listOf("mode", "compact"), machine.sent.map { it.string("type") })
        assertEquals(listOf("a", "a"), machine.sent.map { it.string("chat") })
    }

    @Test fun `another computer's chat opens as soon as that computer has said hello`() {
        hello(chat("a"))
        val row = ChatInfo.from(frame("chat", *chat("b").toList().toTypedArray()))!!.elsewhere("mac", "Mac mini")
        assertEquals("mac/b", row.id)
        assertTrue(row.isElsewhere)
        // Switched to it: what was put by of it and its row as last seen stand in, the chat on screen and opening.
        talk.clear()
        talk.restore(Shelf(mapOf("b" to listOf(Message(Role.User, "kept"))), "opus", "high", null), listOf(row.landed()))
        talk.expect("b")
        assertEquals("b", state.active?.id)
        assertEquals("b", state.landing)
        assertEquals(listOf(Role.User to "kept"), said)
        assertEquals("opus", state.nextModel)
        hello(chat("b"))
        assertEquals("b", state.landing)  // until its history is here
        talk.applyHistory("b", "hb", listOf(row("user", "kept"), row("assistant", "yes")))
        assertNull(state.landing)
        assertEquals(listOf(Role.User to "kept", Role.Assistant to "yes"), said)
    }

    @Test fun `a chat closed over there before hello is no longer opening`() {
        talk.expect("gone")
        hello(chat("a"))
        assertNull(state.landing)
        assertEquals("a", state.active?.id)
    }

    @Test fun `the shelf keeps finished turns and not the phone's chats`() {
        hello(chat("a"))
        talk.applyHistory("a", "ha", listOf(row("user", "hi"), row("assistant", "hello")))
        hear("start", "chat" to "a", "text" to "more")
        val shelf = talk.shelf()
        assertEquals(listOf("hi", "hello", "more"), shelf.transcripts["a"]?.map { it.text })  // not the reply in flight
    }
}
