package com.vision.remote.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZonedDateTime
import java.util.Locale

class PagesTest {
    private val now = ZonedDateTime.parse("2026-12-10T12:00:00Z")
    private fun at(text: String) = ZonedDateTime.parse(text).toEpochSecond().toDouble()
    private fun plain(text: String) = text.replace('\u202f', ' ')  // newer Javas put a narrow space before AM

    @Test
    fun memoryFilesAreNamedByTheirHeading() {
        assertEquals("Profile", MemoryFile("", "", null).title)
        assertEquals("Acme", MemoryFile("acme-inc", "Acme: the user's client", null).title)
        assertEquals("Home lab", MemoryFile("home-lab", "what runs at home", null).title)
    }

    @Test
    fun scheduledTasksSayWhen() {
        fun task(json: String) = ScheduledTask.from(parseObject(json)!!)
        fun said(json: String) = plain(task(json)!!.summary(Locale.US))
        assertEquals("Weekdays at 7:05 AM", said("""{"id":"a","repeat":"weekdays","time":"07:05"}"""))
        assertEquals("Sundays at 6:00 PM", said("""{"id":"a","repeat":"weekly","time":"18:00","weekday":6}"""))
        assertEquals("Once, Dec 24 at 9:00 AM", said("""{"id":"a","repeat":"once","time":"09:00","date":"2026-12-24"}"""))
        assertEquals("Every 2 hours", said("""{"id":"a","repeat":"every","every_minutes":120}"""))
        assertEquals("Every 45 minutes", said("""{"id":"a","repeat":"every","every_minutes":45}"""))
        assertNull("a scout's report is the scout's", task("""{"id":"a","kind":"checkin"}"""))
    }

    @Test
    fun aSavedTaskKeepsOnlyWhatItsRepeatUses() {
        val task = ScheduledTask.from(parseObject("""{"id":"a","prompt":"p","repeat":"once","date":"2026-12-24","weekday":3}""")!!)!!
        assertEquals("2026-12-24", task.body().string("date"))
        assertNull(task.body().int("weekday"))
        val weekly = task.copy(repeat = "weekly").body()
        assertNull(weekly.string("date"))
        assertEquals(3, weekly.int("weekday"))
    }

    @Test
    fun usageSaysWhenALimitResets() {
        fun reset(time: String) = plain(UsageCard.Window("Current week", 10.0, at(time), "").reset(now, Locale.US))
        assertEquals("Already reset", reset("2026-12-10T11:00:00Z"))
        assertEquals("Resets in 45m", reset("2026-12-10T12:45:00Z"))
        assertEquals("Resets in 4h 12m", reset("2026-12-10T16:12:00Z"))
        assertEquals("Resets in 2h", reset("2026-12-10T14:00:00Z"))
        assertEquals("Resets Sun 11:00 PM", reset("2026-12-13T23:00:00Z"))
        assertEquals("Not reported", UsageCard.Window("Week", null, null, "").reset(now))
    }

    @Test
    fun savedResetsAreListedOneByOneWhateverTheComputerSends() {
        fun banked(json: String) = UsageCard.from(parseObject("""{"provider":"claude","banked":$json}""")!!)!!.banked
        assertEquals(listOf("r1", "r2"), banked("""{"count":2,"items":[{"id":"r1","kind":"Full Reset"},{"id":"r2"}]}""").map { it.id })
        assertEquals(3, banked("""{"count":3,"resets":[{"count":2,"kind":"Session Reset"},{"count":1}]}""").size)
        assertEquals(2, banked("""{"count":2,"expires_at":1796900000}""").size)
        assertEquals(0, banked("""{"count":0}""").size)
        val soon = UsageCard.Reset("r", "Weekly Reset", at("2026-12-12T12:00:00Z"))
        assertEquals("Expires Dec 12 · 2 days left", soon.expiry(now, Locale.US))
        assertEquals("your Claude weekly limit", soon.clears("Claude"))
    }

    @Test
    fun whatIsTypedBecomesARule() {
        assertEquals("Bash(git push:*)", Permissions.rule(" git push "))
        assertEquals("Bash(git push:*)", Permissions.rule("git push *"))
        assertEquals("Edit(.env)", Permissions.rule("Edit(.env)"))
        assertEquals("Edit(.env", Permissions.rule("Edit(.env"))  // a slip, for the computer to explain
        assertEquals("mcp__mail__send", Permissions.rule("mcp__mail__send"))
        assertEquals("", Permissions.rule("  "))
    }

    @Test
    fun rulesReadAsWords() {
        assertEquals("Run commands starting with git push", Permissions.describe("Bash(git push:*)"))
        assertEquals("Run exactly make clean", Permissions.describe("Bash(make clean)"))
        assertEquals("Run any shell command", Permissions.describe("Bash(*)"))
        assertEquals("Edit files matching .env", Permissions.describe("Edit(.env)"))
        assertEquals("Fetch pages from example.com", Permissions.describe("WebFetch(domain:example.com)"))
        assertEquals("Use send from mail", Permissions.describe("mcp__mail__send"))
    }

    @Test
    fun movingARuleSendsOnlyTheListsItTouches() {
        val held = Permissions.from(parseObject("""{"ask":["A","B"],"allow":["C"],"deny":[]}""")!!)
        val moved = held.moving("A", Permissions.Kind.Deny)
        assertEquals(listOf("B"), moved.strings("ask"))
        assertEquals(listOf("A"), moved.strings("deny"))
        assertNull(moved["allow"])
        assertEquals(setOf("allow"), held.moving("C", null).keys)
    }

    @Test
    fun momentsAreSaidFromHere() {
        assertEquals("just now", relative(at("2026-12-10T12:00:20Z"), now))
        assertEquals("in 1 hour", relative(at("2026-12-10T13:10:00Z"), now))
        assertEquals("yesterday", relative(at("2026-12-09T08:00:00Z"), now))
        assertEquals("in 3 days", relative(at("2026-12-13T12:00:00Z"), now))
        assertEquals("Oct 31", relative(at("2026-10-31T12:00:00Z"), now, Locale.US))
    }

    @Test
    fun theLibraryIsGroupedByWhenItCame() {
        fun item(at: String) = LibraryItem("image", "vision", at, at, "", at(at), 0, "")
        val groups = byDate(
            listOf(
                item("2026-12-10T09:00:00Z"), item("2026-12-09T09:00:00Z"), item("2026-12-06T09:00:00Z"),
                item("2026-11-20T09:00:00Z"), item("2026-11-02T09:00:00Z"), item("2025-03-02T09:00:00Z"),
            ),
            now, Locale.US,
        )
        assertEquals(listOf("Today", "Yesterday", "This week", "November", "March 2025"), groups.map { it.first })
        assertEquals(2, groups[3].second.size)
    }

    @Test
    fun usageIsTheAccountsInUse() {
        fun card(account: String, used: Double) =
            UsageCard("claude", "Claude", "", listOf(UsageCard.Window("Current session", used, null, "")), emptyList(), null, emptyList(), null, Account(account))
        val cards = listOf(card("main", 21.0)).with(card("a2", 64.0))
        assertEquals(2, cards.size)
        assertEquals(64.0, ringPercent(cards.of { "a2" }, "claude")!!, 0.0)
        assertEquals(21.0, ringPercent(cards.of { null }, "claude")!!, 0.0)
        assertNull("never another account's", ringPercent(cards.of { "a3" }, "claude"))
        assertEquals(30.0, ringPercent(cards.with(card("a2", 30.0)).of { "a2" }, "claude")!!, 0.0)
    }

    @Test
    fun theRingShowsTheChatsOwnBrainsSession() {
        fun card(provider: String, vararg windows: Pair<String, Double?>) =
            UsageCard(provider, provider, "", windows.map { (label, used) -> UsageCard.Window(label, used, null, "") }, emptyList(), null, emptyList(), null)
        val cards = listOf(card("claude", "Current week" to 30.0, "Current session" to 12.0), card("codex", "Current month" to 70.0))
        assertEquals(12.0, ringPercent(cards, "claude")!!, 0.0)
        assertEquals(70.0, ringPercent(cards, "codex")!!, 0.0)
        assertEquals(12.0, ringPercent(cards, "")!!, 0.0)
        assertNull(ringPercent(emptyList(), "claude"))
    }

    @Test
    fun aReplyMovesOnlyTheWindowsItSpeaksOf() {
        val card = UsageCard.from(parseObject("""{"provider":"claude","source":"snapshot","at":5,"windows":[{"label":"Current session","used_percent":5},{"label":"Fable","used_percent":40}]}""")!!)!!
        val seen = card.seen(parseObject("""{"provider":"claude","windows":[{"label":"Current session","used_percent":9},{"label":"Current week","used_percent":28}]}""")!!)
        assertEquals(listOf("Current session" to 9.0, "Fable" to 40.0, "Current week" to 28.0), seen.windows.map { it.label to it.used })
        assertNull(seen.asOf)
    }

    @Test
    fun aNewReminderIsForTheNextFullHour() {
        val late = ZonedDateTime.parse("2026-12-10T23:20:00Z")
        val fresh = ScheduledTask.fresh(late).copy(prompt = "Call")
        assertEquals("""{"kind":"reminder","prompt":"Call","repeat":"once","enabled":true,"time":"00:00","date":"2026-12-11"}""", fresh.body().toString())
        val asks = fresh.copy(kind = "task", chat = "c", repeat = "daily")
        assertEquals("""{"kind":"task","chat":"c","prompt":"Call","repeat":"daily","enabled":true,"time":"00:00"}""", asks.body().toString())
        assertFalse(fresh.isPast(late))
        assertTrue(fresh.isPast(late.plusHours(1)))
        assertFalse(asks.isPast(late.plusDays(3)))
    }

    @Test
    fun factsFoundSayWhichFileTheyAreIn() {
        val page = MemoryPage.from(parseObject("""{"facts":[{"line":"- a","text":"a","topic":"acme"},{"line":"- b","text":"b"}]}""")!!)
        assertEquals(listOf("acme", ""), page.facts.map { it.file })
    }
}
