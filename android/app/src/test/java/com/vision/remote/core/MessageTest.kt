package com.vision.remote.core

import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MessageTest {
    @Test fun `attachment lines are split back out of a turn`() {
        val m = Message.fromServer(
            Role.User,
            "Look\n\n[Attached image: /up/1.jpg]\n[Attached file: C:\\up\\20261208-101010-abc123-my-notes.pdf]\n" +
                "[Attached video: /up/2.mp4]\n[Video length 0:03]\n[Frame 1 at 0:00: /up/f1.jpg]",
        )
        assertEquals("Look", m.text)
        assertEquals(listOf("/up/1.jpg", "/up/2.mp4"), m.imagePaths)
        assertEquals("my-notes.pdf", Message.fileName(m.files.single()))
        assertEquals(3, m.attached.size)
    }

    @Test fun `a nudge goes only with an attachment`() {
        assertEquals("", Message.fromServer(Role.User, "Look at the attached image(s).\n[Attached image: /a.png]").text.substringAfter("\n", ""))
        assertEquals("Read the attached file(s).", Message.fromServer(Role.User, "Read the attached file(s).").text)
    }

    @Test fun `a reply breaks where its calls ran, counted in code points`() {
        val m = Message(
            Role.Assistant, "😀 Look.\n\nDone.",
            tools = listOf(ToolRow("1", 7, "Read", "/a/b.py", done = true), ToolRow("2", 7, "Bash", "ls\npwd", done = true)),
        )
        val parts = m.replyParts()
        assertEquals(ReplyPart.Prose("😀 Look."), parts[0])
        assertEquals("Read 1 file, ran 1 command", ToolRow.summary((parts[1] as ReplyPart.Tools).rows))
        assertEquals(ReplyPart.Prose("Done."), parts[2])
        assertEquals("Read b.py", m.tools[0].line)
        assertEquals("Ran: ls", m.tools[1].line)
    }

    @Test fun `pictures on the computer are drawn, others are left alone`() {
        val parts = Message(Role.Assistant, "Here\n![a chart](/tmp/c 1.png)\n![w](C:\\shots\\x.jpg) ![web](https://x.com/y.png)").replyParts()
        assertEquals(ReplyPart.Picture("/tmp/c 1.png", "a chart"), parts[1])
        assertEquals(ReplyPart.Picture("C:\\shots\\x.jpg", "w"), parts[2])
        assertTrue((parts[3] as ReplyPart.Prose).text.contains("https://x.com/y.png"))
        assertEquals("C:/a.png", (Message(Role.Assistant, "![](file:///C:/a.png)").replyParts().single() as ReplyPart.Picture).path)
    }

    @Test fun `a picture still being written is held back`() {
        assertEquals(listOf(ReplyPart.Prose("Here")), Message(Role.Assistant, "Here\n![a cha", streaming = true).replyParts())
        assertEquals(1, Message(Role.Assistant, "Here\n![a cha").replyParts().size)
    }
}

class AddressTest {
    @Test fun `the access key only goes in the clear on the user's own network`() {
        listOf("http://192.168.1.20:8765", "http://10.0.2.2:8799", "http://desk.local:8765", "http://100.101.1.2:8765",
            "http://[fd7a:115c::1]:8765", "http://desk:8765", "https://vision.example.com", "vision.example.com").forEach {
            assertNull(it, Address.problem(it))
        }
        listOf("http://vision.example.com", "http://8.8.8.8", "http://100.1.2.3", "ftp://desk.local", "", "http://").forEach {
            assertNotNull(it, Address.problem(it))
        }
    }

    @Test fun `addresses are the same however they are typed`() {
        assertTrue(Address.same("Vision.example.com/", "https://vision.example.com"))
        assertFalse(Address.same("", ""))
        assertEquals("fd7a::1", Address.host("http://[fd7a::1]:8765"))
    }

    @Test fun `a pairing code`() {
        val code = PairingCode.parse("""{"url": "https://desk.ts.net", "token": "t", "name": "desk", "local": "http://192.168.1.5:8765"}""")!!
        assertEquals("http://192.168.1.5:8765", code.local)
        assertNull(PairingCode.parse("""{"url": "https://x.ts.net", "token": "t", "local": "http://evil.com"}""")!!.local)
        assertNull(PairingCode.parse("https://example.com"))
        assertNull(PairingCode.parse("""{"url": "https://x.ts.net"}"""))
    }
}

class StalenessTest {
    @Test fun `who has to update`() {
        assertNull(Staleness.of(1, null, 1))
        assertNull("a Vision from before the number is protocol 1", Staleness.of(null, null, 1))
        assertEquals(Staleness.App, Staleness.of(2, "git pull", 1))
        assertEquals(Staleness.Server(null), Staleness.of(1, null, 2))
        assertEquals(Staleness.Update("git pull"), Staleness.of(1, "git pull", 1))
    }

    @Test fun `an agent keeps its task, its steps and what came of it`() {
        fun step(tool: String, detail: String) = mapOf("tool" to tool, "detail" to detail)
        fun AgentRow.hear(vararg fields: Pair<String, Any?>) = apply(mapOf(*fields).toJson() as JsonObject)
        var row = AgentRow("x", 0).hear("label" to "Read the docs", "model" to "Opus 5.5", "effort" to "high", "prompt" to "Read every page.")
        row = row.hear("step" to step("Read", "a.md"), "tools" to 1).hear("step" to step("Read", "a.md"), "tools" to 1).hear("step" to step("Grep", "todo"), "tools" to 2)
        assertEquals(listOf("Read a.md", "Grep todo"), row.steps.map { it.line })
        assertEquals("Grep todo", row.step)
        assertEquals("Opus 5.5 high · 2 tools", row.about)
        row = row.hear("done" to true, "cut_off" to true, "summary" to "Half of it", "details" to listOf("a", "b"), "status" to "2 tools · 4s")
        assertTrue(row.done && row.failed)
        assertEquals("Read every page.", row.prompt)
        assertEquals(listOf("a", "b"), row.details)
    }

    @Test fun `many agents are summed up in one row`() {
        val done = AgentRow("a", 0, done = true)
        assertEquals("4 agents · all done", AgentRow.summary(List(4) { done }))
        assertEquals("4 agents · 2 running · 1 failed", AgentRow.summary(listOf(done, done.copy(failed = true), AgentRow("b", 0), AgentRow("c", 0))))
    }

    @Test fun `a proposed plan is a card of its own`() {
        val plan = "1. Read it\n2. Fix it"
        val call = ToolRow("t", 6, name = "ExitPlanMode", input = listOf(ToolInput("plan", plan)), done = true)
        val parts = Message(Role.Assistant, "Right.\n$plan\n\nShall I?", tools = listOf(call)).replyParts()
        assertEquals(listOf(ReplyPart.Prose("Right."), ReplyPart.Plan(plan), ReplyPart.Prose("Shall I?")), parts)
    }
}
