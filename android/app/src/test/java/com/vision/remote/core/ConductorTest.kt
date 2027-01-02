package com.vision.remote.core

import com.vision.remote.core.ConductorItem.Stand
import java.time.Instant
import java.time.ZoneOffset
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the computer says about Conductor, and what its chat and a tap make of it. */
class ConductorTest {
    private class FakeMachine : Conversation.Machine {
        val histories = mutableListOf<String>()
        var rows = emptyList<JsonObject>()
        override val away get() = false
        override fun send(frame: JsonObject) = true
        override fun fetchHistory(chat: String, historyId: String) { histories += chat }
        override fun toast(text: String) = Unit
        override fun giveBack(message: Outgoing) = Unit
        override fun findRow(rewrite: Rewrite, message: Outgoing) = Unit
        override fun fetchChats(then: (List<JsonObject>) -> Unit) = then(rows)
    }

    private val machine = FakeMachine()
    private val talk = Conversation(machine) { 1_000_000L }
    private val state get() = talk.state.value
    private val board get() = talk.board.value

    private fun json(vararg fields: Pair<String, Any?>) = mapOf(*fields).toJson() as JsonObject
    private fun job(state: String = "working", vararg more: Pair<String, Any?>): Map<String, Any?> = mapOf(
        "id" to "job:c/w1", "kind" to "job", "place" to "Website", "title" to "Login bug", "state" to state, "chat" to "c", "agent" to "w1", "mine" to true,
    ) + more

    private val question = mapOf("id" to "question:q1", "kind" to "question", "state" to "question", "title" to "Which colour…", "text" to "Which colour should it be?", "chat" to "c")
    private fun list(vararg parts: Pair<String, Any?>) = arrayOf<Pair<String, Any?>>("chat" to "c") + parts
    private fun item(fields: Map<String, Any?>) = ConductorItem.from(fields.toJson() as JsonObject)!!
    private fun hear(type: String, vararg fields: Pair<String, Any?>) = talk.handle(frame(type, *fields))
    private fun chat(id: String, vararg more: Pair<String, Any?>) = mapOf("chat" to id, "title" to "Chat $id", "history_id" to "h$id") + more
    private fun hello(vararg parts: Pair<String, Any?>) =
        hear("hello", "chats" to listOf(chat("a"), chat("c", "conductor" to true)), "conductor" to mapOf(*list(*parts)))

    @Test fun `an item says whose it is and what it can do`() {
        val one = item(job("merge", "computer" to "Mac mini", "files" to mapOf("n" to 2, "added" to 18, "removed" to 4)))
        assertEquals("Website · Mac mini: Login bug", one.headline)
        assertEquals("2 files", one.files?.words)
        assertEquals("job:c/w1", one.job?.item)
        assertTrue(one.needsYou)
        assertNull(item(job() + ("mine" to false)).job)
        assertEquals("A question for you", item(question).cardTitle)
        assertEquals(Stand.Other, item(job("dreaming")).state)
        assertEquals("Couldn't be merged: no.", item(job("merge", "line" to "Couldn't be merged: no")).whyNotMerged)
    }

    @Test fun `its chat is never the one that comes up by itself`() {
        hello("working" to listOf(job()))
        assertEquals("c", state.conductorChat)
        assertEquals("a", state.active?.id)
        talk.openConductor()
        assertTrue(state.onConductor)
        hear("chat_closed", "chat" to "a")
        assertTrue(state.onConductor)
        hear("conductor", "chat" to JsonNull)
        assertNull(board.state)
    }

    @Test fun `a question is answered in words until it is answered elsewhere`() {
        hello("needs" to listOf(question))
        talk.answerInWords(board.state!!.needs[0])
        assertTrue(state.onConductor && state.answering?.ownId == "q1")
        hear("conductor", *list("needs" to listOf(question), "working" to listOf(job())))
        assertEquals("q1", state.answering?.ownId)
        hear("conductor", *list("working" to listOf(job())))
        assertNull(state.answering)
        talk.answerInWords(item(question))
        talk.select("a")
        assertNull(state.answering)
    }

    @Test fun `a card follows its thing and is settled by the list`() {
        val card = item(job("merge"))
        hello("needs" to listOf(job("merge", "at" to 5.0)))
        talk.editBoard { it.begin(card.id, "Merging…") }
        hear("conductor", *list("working" to listOf(job("working", "line" to "Merging", "at" to 6.0))))
        assertEquals(Stand.Merge, board.current(card).state)  // it stays where it is while its button is at work
        talk.editBoard { it.refuse(card.id, "Not merged: the tests failed.") }
        hear("conductor", *list("needs" to listOf(job("merge", "at" to 7.0))))
        assertEquals("Not merged: the tests failed.", board.refused[card.id])
        talk.editBoard { it.begin(card.id, "Merging…").finish(card.id, "Merged") }
        assertEquals("Merged", board.current(card).ending)
        assertTrue(board.waiting.isEmpty())
        hear("conductor", *list())
        assertEquals("Merged", board.current(card).ending)
        assertEquals("Settled", board.copy(settled = emptyMap()).current(card).ending)  // on another device
    }

    @Test fun `a job's card where it was started shows how it goes, then how it went`() {
        val card = item(job("working", "started" to 3.0))
        hello("working" to listOf(job("working", "line" to "Running the tests")))
        assertTrue(board.current(card).isUnderWay)
        assertEquals("Running the tests", board.current(card).line)
        hear("conductor", *list("needs" to listOf(job("question"))))
        assertEquals("Came back with a question", board.current(card).ending)
    }

    @Test fun `put off moves at once and comes back`() {
        hello("needs" to listOf(job("merge"), question))
        talk.editBoard { it.putOff("job:c/w1", true) }
        assertEquals(listOf("question:q1", "job:c/w1"), board.waiting.map { it.id })
        assertEquals(1, board.state?.needsCount)
        talk.editBoard { it.putOff("job:c/w1", false) }
        assertEquals(2, board.state?.needsCount)
    }

    @Test fun `what jobs say joins into one message and is not said twice`() {
        hello("working" to listOf(job()))
        fun said(text: String, at: Double) = mapOf("agent" to "w1", "chat" to "c", "place" to "Website", "title" to "Login bug", "text" to text, "at" to at, "kind" to "point")
        hear("note", "chat" to "c", "text" to "x", "update" to said("Found the cause", 1.0))
        hear("note", "chat" to "c", "text" to "x", "update" to said("Running the tests", 2.0))
        hear("note", "chat" to "c", "text" to "x", "update" to said("Running the tests", 2.0))
        val news = state.transcripts["c"].orEmpty().single()
        assertEquals(listOf("Found the cause", "Running the tests"), news.updates.map { it.text })
        assertEquals("Website, Login bug: Found the cause\nWebsite, Login bug: Running the tests", news.text)
    }

    @Test fun `one open card each, under the newest reply about it`() {
        val open = item(job("merge"))
        val list = listOf(Message(Role.Assistant, "one", cards = listOf(open)), Message(Role.Assistant, "two", cards = listOf(open))).oneCardEach()
        assertEquals(listOf(0, 1), list.map { it.cards.size })
        val settled = open.copy(settled = "Merged")
        assertEquals(listOf(1, 1), listOf(Message(Role.Assistant, "one", cards = listOf(settled)), Message(Role.Assistant, "two", cards = listOf(open))).oneCardEach().map { it.cards.size })
    }

    @Test fun `another computer with the same Conductor keeps its chat on screen`() {
        hello("working" to listOf(job()))
        talk.openConductor()
        talk.clear(shared = true)
        assertTrue(state.onConductor)
        assertEquals(1, board.state?.workingCount)
        assertEquals(listOf("c"), state.chats.map { it.id })
        talk.clear()
        assertNull(state.conductorChat)
        assertNull(board.state)
    }

    @Test fun `linked to another's Conductor, whoever was reading it goes on there`() {
        hello("working" to listOf(job()))
        talk.openConductor()
        machine.rows = listOf(frame("chat", "chat" to "k", "history_id" to "hk", "conductor" to true))
        hear("conductor", "chat" to "k", "working" to listOf(job()))
        assertEquals("k", state.active?.id)
        assertFalse(state.chats.any { it.id == "c" })
        assertTrue("k" in machine.histories)
    }

    @Test fun `several computers and the one that can't be reached`() {
        val home = mapOf("machine" to "m1", "name" to "Desk", "here" to false, "online" to false)
        val computers = listOf(mapOf("machine" to "m1", "name" to "Desk", "home" to true, "online" to false), mapOf("machine" to "m2", "name" to "Laptop", "places" to 1))
        val now = ConductorState.from(json(*list("home" to home, "computers" to computers)))!!
        assertTrue(now.isShared && now.worksOn("m2") && !now.worksOn(""))
        assertEquals("Desk", now.unreachable)
        assertEquals(listOf("Can't be reached right now.", "1 project"), now.computers.map { it.standing })
        assertEquals("Desk can't be reached", ConductorWords.glance(now))
        assertNull(ConductorBoard(now).move("m1").state?.unreachable)
        val alone = ConductorBoard(now).take(emptyList(), "m2").state!!
        assertEquals("Laptop", alone.home?.name)
        assertFalse(alone.isShared)
    }

    @Test fun `a session goes on from what is held`() {
        fun row(n: Int, role: String, text: String, vararg tools: Map<String, Any?>) = mapOf("n" to n, "role" to role, "text" to text, "tools" to tools.toList())
        fun page(total: Int, working: Boolean, session: String, vararg rows: Map<String, Any?>) =
            WorkLog.Page.from(json("rows" to rows.toList(), "total" to total, "rev" to total, "session" to session, "working" to working))
        val log = WorkLog.begin(page(3, true, "s", row(1, "assistant", "Looking"), row(2, "assistant", "", mapOf("id" to "t", "name" to "Bash", "done" to false))))
        assertTrue(log.hasEarlier)
        assertEquals(1, log.parts.size)
        val next = log.follow(page(4, false, "s", row(3, "assistant", "Done")))!!
        assertEquals(3, next.rows.size)
        assertTrue(next.rows[1].calls[0].done)  // stopped in the middle of it
        assertEquals(0, next.before(page(4, false, "s", row(0, "user", "Do it"))).rows[0].id)
        assertNull(log.follow(page(1, true, "fresh", row(0, "user", "Do it"))))
        assertNull(log.follow(page(9, true, "s", row(8, "assistant", "Much later"))))
    }

    @Test fun `a patch line by line`() {
        val diff = WorkDiff.from(json("files" to listOf(mapOf("path" to "a/b.kt", "added" to 1, "removed" to 1)), "patch" to "diff --git a b\n--- a\n+++ b\n@@ -3,2 +4,2 @@ fun\n same\n-old\n+new\n\\ No newline"))
        assertEquals(listOf("Line 4", "same", "old", "new"), diff.lines.map { it.text })
        assertEquals(WorkDiff.Kind.Added, diff.lines.last().kind)
    }

    @Test fun `times in words`() {
        val now = Instant.parse("2027-01-01T12:00:00Z")
        fun ts(at: String) = Instant.parse(at).epochSecond.toDouble()
        assertEquals("3:40 PM", ConductorWords.at(ts("2027-01-01T15:40:00Z"), now, ZoneOffset.UTC))
        assertEquals("tomorrow", ConductorWords.goesOn(ts("2027-01-02T09:00:00Z"), now, ZoneOffset.UTC))
        assertEquals("on Tuesday", ConductorWords.goesOn(ts("2027-01-05T09:00:00Z"), now, ZoneOffset.UTC))
        assertEquals("Jan 20", ConductorWords.at(ts("2027-01-20T09:00:00Z"), now, ZoneOffset.UTC))
        assertEquals(listOf("now", "6m", "1h 5m", "2h", "2d"), listOf(20.0, 370.0, 3900.0, 7200.0, 180_000.0).map(ConductorWords::clock))
        assertEquals("12 projects and 1 job from Mac mini", ConductorWords.added(json("name" to "Mac mini", "places" to 12, "jobs" to 1), "x"))
    }
}
