package com.vision.remote.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.Locale

class ListsTest {
    private val now = ZonedDateTime.of(2026, 12, 10, 9, 0, 0, 0, ZoneId.of("America/New_York"))
    private fun saved(title: String, at: ZonedDateTime?) =
        SavedChat(title, "claude", title, "", at?.toEpochSecond()?.toDouble(), "3d ago", false)

    @Test fun `earlier conversations are filed by the day they were last used`() {
        val rows = listOf(
            saved("last year", now.minusYears(1)), saved("today", now.minusHours(8)), saved("yesterday", now.minusHours(10)),
            saved("this week", now.minusDays(4)), saved("this month", now.minusDays(20)), saved("october", now.minusDays(45)),
        )
        val groups = SavedChat.grouped(rows, now, Locale.US)
        assertEquals(
            listOf("Today", "Yesterday", "Previous 7 days", "Previous 30 days", "October", "December 2025"), groups.map { it.first },
        )
        assertEquals("Sunday", rows[3].stamp(now, Locale.US))
        assertEquals("Nov 20", rows[4].stamp(now, Locale.US))
        assertEquals("3d ago", saved("old computer", null).stamp(now, Locale.US))
    }

    @Test fun `a conversation begun with a file is not titled by its path`() {
        assertEquals("what is this", saved("[Attached image: /a/b.jpg] what is this", null).title)
        assertEquals("Photo", saved("[Attached image: /a/b.jpg]", null).title)
        assertEquals("File", saved("[Attached file: /a/very/long", null).title)
        assertEquals("Untitled", saved("", null).title)
    }

    @Test fun `a folder listing reads, and one without a path is none`() {
        val listing = FolderListing.from(
            parseObject("""{"path": "/h/src", "label": "~/src", "parent": "/h", "more": 2,
                "folders": [{"name": "app", "path": "/h/src/app"}], "recent": [{"path": "/h", "label": "~"}]}""")!!
        )!!
        assertEquals(Place("/h/src/app", "app"), listing.folders.single())
        assertEquals(Place("/h", "~"), listing.recent.single())
        assertEquals(2, listing.more)
        assertNull(FolderListing.from(parseObject("{}")!!))
    }

    @Test fun `a search lands on the newest message with every word`() {
        val said = listOf("Fix the build", "the BUILD is fixed", "thanks").map { Message(Role.User, it) }
        assertEquals(1, said.lastHolding("build the"))
        assertEquals(-1, said.lastHolding("deploy"))
        assertEquals(-1, said.lastHolding(" "))
    }

    @Test
    fun attachmentTagsLeaveTheTitleWhereverTheySit() {
        fun title(raw: String) = SavedChat("s", "claude", raw, "", null, "", false).title
        assertEquals("what is this", title("[Attached image: /tmp/a.jpg] what is this"))
        assertEquals("why is it red", title("why is it [Attached image: C:/x/a.jpg] red"))
        assertEquals("look", title("look [Attached image: /very/long/path/cut"))
        assertEquals("File", title("[Attached file: /tmp/a.pdf]"))
        assertEquals("Photo", title("[Attached image: /tmp/a.jpg]"))
        assertEquals("Untitled", title(""))
    }

    @Test
    fun pairingCodesCarryTheComputersOwnId() {
        assertEquals("abc123", PairingCode.parse("""{"url":"https://pc.ts.net","token":"t","machine":"abc123"}""")?.machine)
        assertNull(PairingCode.parse("""{"url":"https://pc.ts.net","token":"t"}""")?.machine)
    }

    @Test fun `a glance at a chat is the last two things said and what came back`() {
        fun says(role: Role, text: String) = Message(role, text)
        val chat = listOf(
            says(Role.User, "one"), says(Role.Assistant, "1"), says(Role.User, "two"), says(Role.Note, "Scheduled run"), says(Role.Assistant, "2"), says(Role.User, "three"),
        )
        assertEquals(listOf("two", "2", "three"), chat.lastExchanges().map { it.text })
        assertEquals(listOf("Morning"), listOf(says(Role.Assistant, "Morning")).lastExchanges().map { it.text })
    }

    @Test fun `a folder by its own name`() {
        assertEquals(listOf("vision", "src", "~", "/", null), listOf("~/src/vision", "C:\\src\\", "~", "/", "").map(::folderName))
    }

    @Test fun `how far into a video`() {
        assertEquals(listOf("0:00", "0:07", "12:05", "1:02:03"), listOf(999, 7_400, 725_000, 3_723_000).map(::playTime))
    }
}
