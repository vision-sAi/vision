package com.vision.remote.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.Locale

class WidgetDataTest {
    private val now = ZonedDateTime.of(2026, 12, 10, 14, 0, 0, 0, ZoneId.of("America/New_York"))  // a Thursday
    private fun at(days: Long, hour: Int) = now.plusDays(days).withHour(hour).toEpochSecond().toDouble()

    // Newer Javas put a narrow space before AM and PM.
    private fun String.plain() = replace(' ', ' ')

    @Test fun readsTheComputersAnswer() {
        val data = WidgetData.from(parseObject("""{"name":"den","at":100.5,
            "threads":{"working":1,"needsYou":2,"ready":0,"projects":3,"rows":[{"title":"Pick one","state":"waiting_on_you","project":"p1","project_title":"Shop"}]},
            "usage":[{"provider":"claude","label":"Claude","windows":[{"label":"Current session","used_percent":24,"resets_at":900},{"label":"Current week","used_percent":null,"resets_at":null}]}],
            "next":{"id":"a","title":"Call","kind":"remind","at":5},
            "upcoming":[{"id":"a","title":"Call","kind":"remind","at":5},{"id":"b","title":"Build","kind":"task","at":6}],
            "computer":{"name":"den","cpu":12,"memory":null,"disk":63,"uptime":7200,"voice_on":true,"update":null,"working":2}}""")!!)
        assertEquals(ThreadSummary.Row("Pick one", "waiting_on_you", "p1", "Shop"), data.threads.rows.single())
        assertEquals("Session", data.usage.single().windows[0].title)
        assertNull(data.usage.single().windows[1].used)
        assertEquals(listOf(true, false), data.upcoming.map { it.reminder })
        assertEquals(WidgetData.Computer("den", 12, null, 63, 7200.0, update = false, working = 2), data.computer)
        assertEquals("2 working", data.computer!!.status)
        assertEquals("Up 2 h", data.computer!!.copy(working = 0).status)
    }

    @Test fun anOlderVisionLeavesTheNewerPartsOut() {
        val data = WidgetData.from(parseObject("""{"name":"den","at":1,"threads":{"working":0},"usage":[],"next":{"title":"Call","kind":"remind","at":5}}""")!!)
        assertEquals("Call", data.upcoming.single().title)
        assertNull(data.going)
        assertNull(data.computer)
        assertNull(data.card)
    }

    @Test fun theChatsAtWorkAreTheirOwnList() {
        val data = WidgetData.from(parseObject("""{"at":1,"threads":{"working":0},"card":{"rows":[{"title":"Login","state":"working","chat":"a","since":5},{"title":"Trip","state":"done","text":"Booked."}],"working":1,"needsYou":0,"ready":0,"open":true}}""")!!)
        assertFalse(data.threads.active)
        assertEquals(listOf("Working" to "Login", "Done" to "Trip"), data.card!!.rows.map { it.says to it.title })
        assertEquals("1 working", data.card!!.headline)
    }

    @Test fun threadsInAFewWords() {
        fun says(working: Int, needsYou: Int, ready: Int) = ThreadSummary(emptyList(), working, needsYou, ready).headline
        assertEquals("2 working · 1 needs you · 1 to review", says(2, 1, 1))
        assertEquals("2 need you", says(0, 2, 0))
        assertEquals("All done · 1 to review", says(0, 0, 1))
        assertEquals("All done", says(0, 0, 0))
        assertFalse(ThreadSummary(emptyList(), 0, 0, 3).active)
    }

    @Test fun times() {
        assertEquals("5:00 PM", shortTime(at(0, 17), now, Locale.US).plain())
        assertEquals("Mon 5:00 PM", shortTime(at(4, 17), now, Locale.US).plain())
        assertEquals("Today 6:00 PM", dayAndTime(at(0, 18), now, Locale.US).plain())
        assertEquals("Tomorrow 9:00 AM", dayAndTime(at(1, 9), now, Locale.US).plain())
        assertEquals("Sat 9:00 AM", dayAndTime(at(2, 9), now, Locale.US).plain())
        assertEquals(listOf("3 d", "5 h", "12 min", "1 min"), listOf(3 * 86_400.0 + 5, 5 * 3600.0, 720.0, 3.0).map(::upFor))
    }

    @Test fun whenALimitIsFreeAgain() {
        val at = now.toEpochSecond().toDouble()
        assertEquals(listOf("resets now", "resets in 48m", "resets in 3h 12m", "resets Sat"), listOf(-5.0, 2880.0, 11_520.0, 2 * 86_400.0).map { resetsIn(at + it, now, Locale.US) })
    }

    @Test fun linksLeadBackToWhereTheyCameFrom() {
        val all = listOf(
            Destination.Compose, Destination.Usage, Destination.Scheduled, Destination.Chats, Destination.Talk, Destination.Conductor,
            Destination.Chat("c/2"), Destination.Chat("c2", "m1"),
        )
        assertEquals(all, all.map { Destination.parse(it.link) })
        assertEquals(Destination.Chats, Destination.parse("vision://chat/"))
        assertNull(Destination.parse("vision://elsewhere"))
        assertNull(Destination.parse("https://example.com/usage"))
    }
}
