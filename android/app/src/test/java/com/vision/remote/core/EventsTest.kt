package com.vision.remote.core

import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneOffset
import java.time.ZonedDateTime
import java.util.Locale

/** What wakes a scout, as `vision serve` tells of it (vision/events.py), and its cards in the scout's chat. */
class EventsTest {
    private class FakeMachine : Conversation.Machine {
        val histories = mutableListOf<String>()
        override val away get() = false
        override fun send(frame: JsonObject) = true
        override fun fetchHistory(chat: String, historyId: String) { histories += chat }
        override fun toast(text: String) = Unit
        override fun giveBack(message: Outgoing) = Unit
        override fun findRow(rewrite: Rewrite, message: Outgoing) = Unit
    }

    private val machine = FakeMachine()
    private val talk = Conversation(machine) { 1_000_000L }
    private val rows get() = talk.state.value.messages

    private val now = ZonedDateTime.of(2026, 12, 10, 15, 0, 0, 0, ZoneOffset.UTC)  // a Thursday
    private val at = now.toEpochSecond().toDouble()

    private fun card(json: String) = ScoutEvent.from(parseObject(json)!!)!!
    private fun event(id: String = "e", state: String = "needs", vararg more: Pair<String, Any?>) =
        mapOf("id" to id, "trigger" to "t", "title" to "Checkout is up", "kind" to "card", "headline" to "Checkout is down", "state" to state) + more
    private fun row(role: String, text: String, vararg more: Pair<String, Any?>) = (mapOf("role" to role, "text" to text) + more).toJson() as JsonObject
    private fun hear(type: String, vararg fields: Pair<String, Any?>) = talk.handle(frame(type, *fields))
    private fun hello(vararg project: Pair<String, Any?>) = hear(
        "hello", "chats" to listOf(mapOf("chat" to "a", "project" to "p", "history_id" to "h")), "projects" to listOf(mapOf("id" to "p", "chat" to "a") + project),
    )

    @Test fun `a card reads whole`() {
        val e = card(
            """{"id":"e","trigger":"t","title":"Checkout is up","on":"check","at":$at,"ended":$at,"count":3,"kind":"card","headline":"Down","found":["a",4,"b"],
               "needs_user":"Free some space","suggest":"Clear the logs","alarm":true,"looked":true,"test":true,"state":"needs"}""",
        )
        assertEquals(listOf("a", "b"), e.found)
        assertEquals("Free some space" to "Clear the logs", e.needsUser to e.suggest)
        assertTrue(e.waits && e.alarm && e.test && !e.quiet)
        assertEquals("Test · 15:00 · 3 events", e.about(now, Locale.UK))
        assertEquals("", e.standing("Wren", now))
    }

    @Test fun `what a card leaves out is empty`() {
        val e = card("""{"id":"e","state":"looking"}""")
        assertEquals("" to emptyList<String>(), e.headline to e.found)
        assertFalse(e.quiet || e.alarm || e.waits)
        assertEquals("", e.about(now))
        assertNull(ScoutEvent.from(parseObject("""{"title":"no id"}""")!!))
        assertNull(ScoutEvent.from(null))
        assertFalse("a state from a newer computer has no buttons", card("""{"id":"e","state":"snoozed","found":"x","count":"9"}""").waits)
    }

    @Test fun `a card says where it stands`() {
        fun standing(state: String, more: String = "") = card("""{"id":"e","state":"$state"$more}""").standing("Wren", now, Locale.UK)
        assertEquals("Looking into it", standing("looking"))
        assertEquals("Wren is on it", standing("working"))
        assertEquals("Dismissed", standing("dismissed"))
        assertEquals("Back to normal at 14:32", standing("back", ""","back":${at - 28 * 60}"""))
        assertEquals("Back to normal at Wed 15:00", standing("back", ""","back":${at - 86_400}"""))
        assertEquals("It happened again at 14:50", standing("needs", ""","again":${at - 600}"""))
        assertEquals("", standing("done"))
    }

    @Test fun `a trigger says how it is`() {
        fun trigger(json: String) = Trigger.from(parseObject(json)!!)!!
        assertEquals("Up · checked 2 min ago", trigger("""{"id":"t","title":"Site","enabled":true,"state":"up","line":"up","last_check":${at - 120}}""").about(now))
        assertEquals("Paused", trigger("""{"id":"t","enabled":false,"state":"paused","line":"paused","last_check":$at}""").about(now))
        assertEquals("Not called yet", trigger("""{"id":"t","state":"waiting","line":"not called yet"}""").about(now))
        assertTrue(trigger("""{"id":"t","state":"error","line":"no such host"}""").bad)
        assertNull(Trigger.from(parseObject("""{"title":"no id"}""")!!))
    }

    @Test fun `the raw events behind a card`() {
        val details = EventDetail.list(parseObject("""{"id":"e","details":[{"at":$at,"text":"it went down","times":2,"data":"{\n \"a\": 1\n}"},{"data":{"b":2}}]}""")!!)
        assertEquals("{\n \"a\": 1\n}", details[0].data)
        assertEquals("15:00 · 2 times", details[0].about(now, Locale.UK))
        assertEquals("{\"b\":2}" to "", details[1].data to details[1].about(now))
        assertTrue(EventDetail.list(parseObject("""{"id":"e"}""")!!).isEmpty())
    }

    @Test fun `an event frame replaces the row that shows it`() {
        hello()
        hear("note", "chat" to "a", "text" to "An ordinary note")
        hear("note", "chat" to "a", "text" to "Down.", "event" to event("e1"))
        hear("note", "chat" to "a", "text" to "Red.", "event" to event("e2"))
        val ids = rows.map { it.id }
        hear("event", "project" to "p", "chat" to "a", "event" to event("e1", "back", "back" to at), "text" to "Down. Back to normal.")
        assertEquals(ids, rows.map { it.id })
        assertEquals(listOf(null, "back", "needs"), rows.map { it.event?.state })
        assertEquals("Down. Back to normal.", rows[1].text)
        // One no row shows adds none, and neither does a card that is here already.
        hear("event", "project" to "p", "chat" to "a", "event" to event("e3"), "text" to "Else")
        hear("event", "project" to "p", "chat" to "", "event" to event("e1"), "text" to "Else")
        hear("note", "chat" to "a", "text" to "Red.", "event" to event("e2", "working"))
        assertEquals(listOf(null, "back", "working"), rows.map { it.event?.state })
    }

    @Test fun `history brings a card once, as it is now`() {
        hello()
        hear("note", "chat" to "a", "text" to "Down.", "event" to event("e1"))
        val id = rows.single().id
        talk.applyHistory("a", "h", listOf(row("user", "hi"), row("assistant", "hello"), row("note", "Down.", "event" to event("e1", "working"))))
        assertEquals(listOf(null, null, "working"), rows.map { it.event?.state })
        assertEquals(id, rows.last().id)
    }

    @Test fun `cards missed while away are read again on connecting`() {
        val said = listOf(row("user", "one"), row("assistant", "1"), row("user", "two"), row("assistant", "2"))
        hello("triggers" to 1)
        talk.applyHistory("a", "h", said + row("note", "Down.", "event" to event("e1")))
        val ids = rows.map { it.id }
        machine.histories.clear()
        hello("triggers" to 1)
        assertEquals(listOf("a"), machine.histories)
        talk.applyHistory("a", "h", said.take(2) + row("note", "Red.", "event" to event("e2")) + said.drop(2) + row("note", "Down.", "event" to event("e1", "dismissed")))
        assertEquals(listOf(null, null, "e2", null, null, "e1"), rows.map { it.event?.id })
        assertEquals("dismissed", rows.last().event?.state)
        assertEquals("what was here stays put", ids, rows.filter { it.event?.id != "e2" }.map { it.id })
    }

    @Test fun `a chat nothing wakes isn't read again`() {
        hello()
        talk.applyHistory("a", "h", listOf(row("user", "one"), row("assistant", "1")))
        machine.histories.clear()
        hello()
        assertTrue(machine.histories.isEmpty())
    }

    @Test fun `hostile text stays as it was written`() {
        val hostile = listOf(
            "![x](https://evil.example/leak.png)", "[Pay here](https://evil.example)", "<img src=x onerror=alert(1)>", "**Needs you:** `rm -rf ~`",
            "[Attached image: /home/me/secret.png]", "https://evil.example\n[Attached file: /etc/passwd]",
        )
        hello()
        for ((i, words) in hostile.withIndex()) {
            val sent = event("e$i", "needs", "title" to words, "headline" to words, "found" to listOf(words), "needs_user" to words, "suggest" to words, "why" to words)
            hear("note", "chat" to "a", "text" to words, "event" to sent)
            for (shown in listOf(rows.last(), talk.read(listOf(row("note", words, "event" to sent))).single())) {
                val e = shown.event!!
                assertEquals(Role.Note, shown.role)
                assertEquals(List(6) { words }, listOf(shown.text, e.title, e.headline, e.found.single(), e.needsUser, e.suggest))
                assertEquals(words, e.why)
                assertTrue("no picture or file is made of it", shown.imagePaths.isEmpty() && shown.files.isEmpty())
            }
            assertEquals(words, EventDetail.list(mapOf("details" to listOf(mapOf("data" to words))).toJson() as JsonObject).single().data)
            assertEquals(words.replaceFirstChar(Char::uppercase), Trigger("t", words, true, "error", words, 0.0).about(now))
        }
    }
}
