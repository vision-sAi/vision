package com.vision.remote.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class OverviewTest {
    private fun data(board: String?, upcoming: String = "") = WidgetData.from(
        parseObject("""{"at":100,"upcoming":[$upcoming]${if (board == null) "" else ""","board":$board"""}}""")!!,
    )
    private fun board(needs: String = "", working: String = "", done: String = "", count: Int = 0) = """{"needs":[$needs],"working":[$working],"done":[$done],"needs_count":$count,"working_count":0}"""
    private fun item(id: String, at: Int, more: String = "") = """{"id":"$id","title":"T$id","place":"","state":"waiting_on_you","text":"Which?","chat":"c$id","since":$at,"at":$at$more}"""
    private fun ask(asked: String, text: String = "Run npm test") =
        """{"id":"chat:a","title":"Login","state":"waiting_on_you","text":"$text","run":true,"chat":"a","since":5,"at":5,"buttons":[{"label":"Allow","path":"chats/a/answer","body":{"asked":"$asked","decision":"allow"}}]}"""
    private fun seen(id: String, data: WidgetData?, problem: Problem? = null) = Seen(id, id, data, problem)

    @Test fun everyComputersRowsAreOneListAndASharedJobIsInItOnce() {
        val now = Overview(listOf(seen("desk", data(board(item("1", 20) + "," + item("2", 10)))), seen("lap", data(board(item("2", 10) + "," + item("3", 5))))))
        assertEquals(listOf("3" to "lap", "2" to "desk", "1" to "desk"), now.needs.map { it.item.id to it.by })
        assertEquals(3, now.needsCount)
        assertEquals(Destination.Chat("c3", "lap"), now.needs.first().to)
        assertNull(now.problem)
    }

    @Test fun theCountGoesOnWhereTheListStops() = assertEquals(7, Overview(listOf(seen("desk", data(board(item("1", 1), count = 7))))).needsCount)

    @Test fun anotherComputerOutOfReachIsLeftOutTheOneInUseIsAsItLastWas() {
        val desk = data(board(item("1", 20)))
        val away = Overview(listOf(seen("desk", desk), seen("lap", data(board(item("2", 10))), Problem.Offline)))
        assertEquals(listOf("1"), away.needs.map { it.item.id })
        assertNull(away.asOf)
        assertEquals(false, away.complete)
        assertEquals(100.0, Overview(listOf(seen("desk", desk, Problem.Offline))).asOf!!, 0.0)
    }

    @Test fun whatIsWrongWhenThereIsNothingToShow() {
        assertEquals(Problem.NotPaired, Overview(emptyList()).problem)
        assertEquals(Problem.Offline, Overview(listOf(seen("desk", null, Problem.Offline))).problem)
        assertEquals(Problem.Outdated, Overview(listOf(seen("desk", data(null)))).problem)
    }

    @Test fun whatWasJustPressedMakesWay() {
        val now = Overview(listOf(seen("desk", data(board(item("1", 1) + "," + item("2", 2), count = 5), """{"id":"r","title":"Call","kind":"remind","at":9}"""))))
        val after = now.without(setOf("1", "r"))
        assertEquals(listOf("2"), after.needs.map { it.item.id })
        assertEquals(4, after.needsCount)
        assertEquals(emptyList<Any>(), after.coming)
    }

    @Test fun aReminderCanBeMovedOnlyWhereTheComputerTakesIt() {
        val next = """{"id":"r","title":"Call","kind":"remind","at":9}"""
        val now = Overview(listOf(seen("desk", data(board(), next)), seen("old", data(null, next))))
        assertEquals(listOf(true, false), now.coming.map { it.movable })
        assertEquals("scheduled/r/later", now.coming.first().later.path)
        assertEquals("60", now.coming.first().later.body.string("minutes"))
    }

    @Test fun onlyWhatIsNewIsTold() {
        fun at(needs: String, done: String = "") = Overview(listOf(seen("desk", data(board(needs, done = done)))))
        val first = at(ask("1.0"))
        assertEquals(emptyList<Notice>(), Notice.fresh(first, null))  // the first look: all of it is old
        val told = Notice.remember(first, null)
        assertEquals(emptyList<Notice>(), Notice.fresh(first, told))
        val next = Notice.fresh(at(ask("2.0")), told).single()  // the same command again is another asking
        assertEquals(listOf("Login asks to run", "npm test", "chat:a"), listOf(next.title, next.text, next.of))
        assertEquals("allow", next.row.item.buttons.single().body.string("decision"))
        val done = Notice.fresh(at("", item("chat:a", 50) + "," + item("job:k/w", 40)), told)
        assertEquals(listOf(Telling.Done, Telling.Replies), done.map { it.kind })  // oldest first
    }

    @Test fun aComputerOutOfReachForAWhileDoesNotTellItAllAgain() {
        val desk = seen("desk", data(board()))
        val lap = seen("lap", data(board(item("2", 10))))
        val told = Notice.remember(Overview(listOf(desk, lap)), emptySet())
        val meanwhile = Notice.remember(Overview(listOf(desk, lap.copy(problem = Problem.Offline))), told)
        assertEquals(emptyList<Notice>(), Notice.fresh(Overview(listOf(desk, lap)), meanwhile))
        assertTrue(Notice.remember(Overview(listOf(desk, seen("lap", data(board())))), meanwhile).isEmpty())  // over, it is forgotten
    }
}
