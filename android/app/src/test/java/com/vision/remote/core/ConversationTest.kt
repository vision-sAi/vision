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
        val finding = mutableListOf<Pair<Rewrite, Outgoing>>()
        override val away get() = !online

        override fun send(frame: JsonObject): Boolean = online.also { if (it) sent += frame }
        override fun fetchHistory(chat: String, historyId: String) { histories += chat to historyId }
        override fun toast(text: String) { toasts += text }
        override fun giveBack(message: Outgoing) { givenBack += message }
        override fun findRow(rewrite: Rewrite, message: Outgoing) { finding += rewrite to message }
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

    @Test fun `a finished reply holds still while its agents work on`() {
        hello(chat("a"))
        hear("start", "chat" to "a", "text" to "go")
        hear("agent", "chat" to "a", "id" to "w", "label" to "Look", "can_stop" to true)
        hear("delta", "chat" to "a", "text" to "Started.")
        clock += 5_000
        hear("background", "chat" to "a", "label" to "1 agent still working…")
        val live = { state.messages.last() }
        assertTrue(live().held && state.active!!.busy && !state.replying)
        assertEquals(clock, live().pausedAt)
        assertTrue(state.liveAgents["a"]!!.single().canStop)
        talk.stopAgent("a", "w")
        assertEquals("stop_agent" to "w", machine.sent.last().let { it.string("type") to it.string("id") })
        clock += 60_000
        hear("background", "chat" to "a", "label" to "")
        assertTrue(!live().held && state.replying)
        assertEquals(5_000L, clock - live().startedAt!!)  // the wait doesn't count
        hear("done", "chat" to "a", "text" to "Started.")
        assertTrue(state.liveAgents["a"] == null && !live().streaming)
    }

    @Test fun `messages taken in while the phone was away are put back where they went in`() {
        hello(chat("a"))
        hear("start", "chat" to "a", "text" to "go")
        hear("delta", "chat" to "a", "text" to "One.")
        talk.connectionLost()
        hello(chat("a", "busy" to true, "user_text" to "go", "partial" to "One.Two.Three.", "steers" to listOf(
            mapOf("text" to "first", "at" to 4, "agents" to 0, "tools" to 1, "ms" to 1000), mapOf("text" to "second", "at" to 8, "agents" to 0, "tools" to 1),
        ), "tools" to listOf(mapOf("id" to "t1", "name" to "Read", "at" to 2), mapOf("id" to "t2", "name" to "Bash", "at" to 10))))
        assertEquals(
            listOf(Role.User to "go", Role.Assistant to "One.", Role.User to "first", Role.Assistant to "Two.", Role.User to "second", Role.Assistant to "Three."), said,
        )
        assertEquals(listOf("t1" to 2), state.messages[1].tools.map { it.id to it.at })
        assertEquals(listOf("t2" to 2), state.messages[5].tools.map { it.id to it.at })
        assertTrue(state.messages.last().streaming && state.messages[1].durationMs == 1000L)
        val before = state.messages.map { it.id }
        hear("chat", *chat("a", "busy" to true, "user_text" to "go", "partial" to "One.Two.Three.", "steers" to listOf(
            mapOf("text" to "first", "at" to 4), mapOf("text" to "second", "at" to 8))).toList().toTypedArray())
        assertEquals(before, state.messages.map { it.id })  // nothing missing: nothing moves
        hear("done", "chat" to "a", "text" to "One.Two.Three.Four.")
        assertEquals("Three.Four.", state.messages.last().text)
    }

    @Test fun `a chat's own agents outlive its reply`() {
        hello(chat("a", "crew" to listOf(mapOf("id" to "w", "title" to "Fix search", "state" to "working", "activity" to "Reading"))))
        val crew = { state.crew["a"].orEmpty() }
        assertEquals("Reading", crew().single().status)
        hear("crew", "chat" to "a", "agent" to mapOf("id" to "w", "title" to "Fix search", "state" to "finished"))
        assertFalse(crew().single().needsAttention)
        hear("crew", "chat" to "a", "agent" to mapOf("id" to "w", "gone" to true))
        assertTrue(crew().isEmpty())
    }

    @Test fun `a search goes to a message further back than the history shown`() {
        hello(chat("a"))
        talk.applyHistory("a", "ha", listOf(row("user", "new"), row("assistant", "newer")))
        talk.show("a", listOf(row("user", "old"), row("assistant", "the one"), row("user", "new")), 1, 40)
        assertEquals(listOf("old", "the one", "new", "newer"), state.messages.map { it.text })
        assertEquals("the one", state.messages.first { it.id == state.found }.text)
        talk.applyHistory("a", "ha", listOf(row("user", "new"), row("assistant", "newer")))  // asked for again: what was found stays
        assertEquals(listOf("old", "the one", "new", "newer"), state.messages.map { it.text })
        talk.show("a", listOf(row("user", "new")), 0, 42)
        assertEquals("new", state.messages.first { it.id == state.found }.text)
        assertEquals(4, state.messages.size)
    }

    @Test fun `a saved conversation found by a search tells when it is open`() {
        hello(chat("a"))
        var opened = ""
        talk.resume("s1", "claude") { opened = it }
        hear("chat", *chat("x").toList().toTypedArray())  // another app's
        assertEquals("", opened)
        hear("chat", *chat("b").toList().toTypedArray(), "opened" to true)
        assertEquals("b", opened)
    }

    @Test fun `a goal is told by the chat and cleared with a message`() {
        hear("hello", "chats" to listOf(chat("a", "goal" to mapOf("condition" to "the tests pass", "turn" to 3, "max" to 30))), "goal" to true)
        assertEquals(ChatGoal("the tests pass", 3, 30), state.active!!.goal)
        assertTrue(state.canGoal)
        talk.clearGoal()
        assertEquals("/goal clear", machine.sent.last().string("text"))
        assertTrue(ChatGoal.typed(" /Goal it works") && ChatGoal.typed("/goal") && !ChatGoal.typed("/goals"))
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
        assertEquals("Shop", state.name(state.chats.single()))  // its task, as everywhere it is listed
        assertEquals("Pip", state.project?.name)
        assertEquals(mapOf("working" to 2), state.counts(pip()))
        // One thread's frame is not the list: the computer's own count stands until that is here.
        hear("thread", "project" to "p", "thread" to mapOf("id" to "t", "state" to "waiting_on_you"))
        assertEquals(mapOf("working" to 2), state.counts(pip()))
        talk.keepAll("p", listOf(ProjectThread.from(parseObject("""{"id":"t","state":"working","runs":[{"at":1.0}]}""")!!, "p")!!))
        hear("thread", "project" to "p", "thread" to mapOf("id" to "t", "state" to "waiting_on_you"))
        assertEquals(1, state.threads["p"]?.single()?.runs?.size)  // kept: a frame carries none
        assertEquals(0, state.toReview)
        hear("thread", "project" to "p", "thread" to mapOf("id" to "t", "state" to "ready_for_review"))
        assertEquals(1, state.toReview)
        hear("checkin", "project" to "p", "state" to "started", "started" to 5.0)
        assertTrue(pip().running)
        hear("checkin", "project" to "p", "state" to "done")
        assertFalse(pip().running)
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

    @Test fun `the scouts with work to review come first, then by task`() {
        fun project(id: String, title: String, ready: Int = 0) = mapOf("id" to id, "title" to title, "threads" to mapOf("ready_for_review" to ready))
        hear("hello", "chats" to emptyList<Any>(), "projects" to listOf(project("a", "Zebra"), project("b", "apples"), project("c", "Yard", 1)))
        assertEquals(listOf("Yard", "apples", "Zebra"), state.scouts.map { it.task })
    }

    @Test fun `a scheduled run is a note and its reply ordinary, an older computer's report too`() {
        hello(chat())
        talk.applyHistory("a", "ha", listOf(row("note", "Scheduled run"), row("assistant", "All quiet"), row("checkin", "Two landed", "label" to "Morning report", "started" to 5.0)))
        assertEquals(listOf(Role.Note to "Scheduled run", Role.Assistant to "All quiet", Role.Assistant to "Two landed"), said)
    }

    /** A chat where the same words were asked twice, and the first of them taken back to be reworded. */
    private fun rewording(): List<JsonObject> {
        hello(chat())
        val rows = listOf(row("user", "hi"), row("assistant", "Hello"), row("user", "why?"), row("assistant", "Because"), row("user", "hi"), row("assistant", "Again"))
        talk.applyHistory("a", "ha", rows)
        assertTrue(state.canRewrite)
        talk.rewrite(state.messages.first())
        assertEquals("a", state.rewriting?.chat)
        assertTrue(talk.send(Outgoing("hi there")))
        assertNull(state.rewriting)
        return rows
    }

    @Test fun `a reworded message goes off as a chat of its own, from the row it was`() {
        val rows = rewording()
        val (rewrite, message) = machine.finding.single()
        assertFalse(talk.send(Outgoing("another")))  // one new chat at a time
        talk.branch(rewrite, message, rows)
        val sent = machine.sent.last()
        assertEquals(listOf("branch", "a", "hi", "hi there"), listOf("type", "chat", "was", "text").map(sent::string))
        assertEquals(0, sent.int("at"))  // not the second one
        hear("chat", "chat" to "b", "title" to "Chat a", "history_id" to "hb", "opened" to true)
        assertEquals("b", state.active?.id)
        assertEquals(6, state.transcripts["a"]?.size)  // the old chat stays as it was
    }

    @Test fun `a message that can't be reworded comes back to be changed`() {
        rewording()
        val (rewrite, message) = machine.finding.single()
        talk.branch(rewrite, message, emptyList())
        assertEquals(listOf("That message is no longer in this chat."), machine.toasts)
        assertEquals(listOf(Outgoing("hi there")), machine.givenBack)
        assertEquals(rewrite, state.rewriting)
        assertTrue(machine.sent.none { it.string("type") == "branch" })
        talk.keepAsItWas()
        assertNull(state.rewriting)
    }

    @Test fun `a scout's messages are not reworded`() {
        hear("hello", "chats" to listOf(chat("a", "project" to "p")), "projects" to listOf(mapOf("id" to "p", "title" to "Shop")))
        assertFalse(state.canRewrite)
    }

    @Test fun `the question behind a reply is asked again`() {
        hello(chat())
        talk.applyHistory("a", "ha", listOf(row("user", "one"), row("assistant", "1"), row("user", "two"), row("assistant", "2")))
        talk.retry(state.messages[1])
        assertEquals("one", machine.sent.last().string("text"))
        assertEquals(Role.User to "one", said.last())
        talk.applyHistory("a", "ha", listOf(row("user", "one"), row("assistant", "1"), row("note", "Scheduled run"), row("assistant", "All quiet")))
        assertEquals(listOf("one", null), listOf(1, 3).map { state.asked(state.messages[it])?.text })  // nobody asked for the second
    }

    @Test fun `a chat takes the title it is given`() {
        hello(chat())
        talk.rename("a", "  ")
        talk.rename("a", "Chat a")
        assertTrue(machine.sent.isEmpty())
        talk.rename("a", " Trip\n plan ")
        assertEquals("Trip plan", machine.sent.single().string("title"))
        assertEquals("Trip plan", state.chats.single().title)
    }

    @Test fun `a plan waits for a yes, and words typed meanwhile are the answer`() {
        hello(chat("a", "busy" to true))
        hear("question", "chat" to "a", "questions" to listOf(mapOf("question" to "Carry out this plan?", "header" to "Plan", "options" to listOf(mapOf("label" to "Yes"), mapOf("label" to "No")))))
        assertEquals("Carry out this plan?", state.plan?.question)
        assertTrue(talk.send(Outgoing("leave the tests alone")))
        assertEquals("message" to "leave the tests alone", machine.sent.last().let { it.string("type") to it.string("text") })
        assertNull(state.plan)
        assertTrue(state.messages.none { it.queued })
        hear("question", "chat" to "a", "questions" to listOf(mapOf("question" to "Run this?", "header" to "Permission", "options" to emptyList<Any>())))
        assertNull(state.plan)  // any other question has its card
        assertEquals(1, state.form.size)
    }

    @Test fun `what the voice is loading is said until it is ready`() {
        hello(chat())
        hear("voice_loading", "part" to "ears", "name" to "turbo", "stage" to "loading")
        assertEquals("Loading speech recognition (turbo)…", state.voiceLoading)
        hear("voice_loading", "part" to "voice", "name" to "", "stage" to "warming")
        assertEquals("Warming up voice…", state.voiceLoading)
        hear("voice_loading", "part" to "voice", "name" to "", "stage" to "ready")
        assertNull(state.voiceLoading)
        assertTrue(machine.toasts.isEmpty())
        talk.inCall = true
        hear("voice_loading", "part" to "ears", "name" to "turbo", "stage" to "failed", "error" to "no disk space")
        assertEquals(listOf("Speech recognition didn't load: no disk space"), machine.toasts)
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

    private fun twoAccounts() = ModelCatalogue.from(frame("models", "current" to "opus", "tabs" to listOf(
        mapOf(
            "tab" to "Claude", "provider" to "claude", "models" to listOf(mapOf("id" to "opus")), "account" to mapOf("id" to "main"),
            "accounts" to listOf(mapOf("id" to "main", "default" to true), mapOf("id" to "a2", "default" to false)),
        ),
        mapOf(
            "tab" to "Codex", "provider" to "codex", "models" to listOf(mapOf("id" to "gpt")), "account" to mapOf("id" to "main"),
            "accounts" to listOf(mapOf("id" to "main", "default" to true)),
        ),
    )))

    @Test fun `an account is picked for a chat or for the next one`() {
        hello(chat("a", "provider" to "claude", "account" to mapOf("id" to "main")))
        val list = twoAccounts()
        talk.note(list, defaults = true)
        assertTrue(state.canPickAccount(list.tabs[0]))
        assertFalse("another provider's comes with a switch to it", state.canPickAccount(list.tabs[1]))
        assertEquals(setOf("claude"), state.severalAccounts)
        talk.pickAccount("claude", "a2")
        assertEquals(listOf("account", "a", "a2"), listOf("type", "chat", "account").map(machine.sent.last()::string))
        assertEquals("the chat's own until the computer has moved it", "main", state.account("claude"))
        hear("chat", *chat("a", "provider" to "claude", "account" to mapOf("id" to "a2")).toList().toTypedArray())
        assertEquals("a2", state.account(list.tabs[0])?.id)

        talk.startNewChat()
        assertEquals("a new chat starts on the default", "main", state.account("claude"))
        talk.pickAccount("claude", "a2")
        assertEquals("a2", state.account("claude"))
        assertTrue(talk.send(Outgoing("go")))
        assertEquals(listOf("new", "a2"), listOf("type", "account").map(machine.sent.last()::string))
        hear("chat", *chat("b", "opened" to true).toList().toTypedArray())
        assertTrue("spent on that chat", state.nextAccounts.isEmpty())
    }

    @Test fun `a picked account stays behind when another provider's model is`() {
        hello()
        talk.note(twoAccounts(), defaults = true)
        talk.pickAccount("claude", "a2")
        talk.switchModel("gpt", null)
        assertTrue(talk.send(Outgoing("go")))
        assertNull(machine.sent.last().string("account"))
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
        talk.resume("s1", "codex")
        assertEquals(listOf("resume", "s1", "codex"), listOf("type", "session_id", "provider").map(machine.sent.single()::string))
        hear("chat", *chat("a", "opened" to true).toList().toTypedArray())
        assertEquals("a", state.active?.id)
        hear("chat", *chat("c").toList().toTypedArray())
        assertEquals("only the one asked for takes the screen", "a", state.active?.id)
    }

    @Test fun `a conversation that can't be opened again frees the next message`() {
        hello()
        talk.resume("s1", "")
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
