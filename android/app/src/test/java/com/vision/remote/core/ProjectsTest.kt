package com.vision.remote.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneOffset
import java.time.ZonedDateTime
import java.util.Locale

/** Projects and their threads, as `vision serve` sends them. */
class ProjectsTest {
    private val now = ZonedDateTime.of(2026, 12, 10, 9, 0, 0, 0, ZoneOffset.UTC)  // a Thursday
    private val at = now.toEpochSecond()

    private fun project(json: String) = Project.from(parseObject(json)!!)!!
    private fun thread(json: String) = ProjectThread.from(parseObject(json)!!, "p")!!
    private fun line(json: String, counts: Map<String, Int> = emptyMap()) =
        project(json).line(counts, now, Locale.UK).replace(' ', ' ')

    @Test fun `a project reads with what an older computer leaves out`() {
        val p = project("""{"id":"p","title":"Shop"}""")
        assertEquals("Shop", p.name)
        assertEquals("asleep", p.mood)
        assertTrue(p.waits)
        assertEquals("worktree", p.settings["isolation"])
        assertEquals(3, p.settings.threadsAtOnce)
        assertNull(p.schedule)
        assertNull(Project.from(parseObject("""{"title":"no id"}""")!!))
        assertFalse(project("""{"id":"p","settings":{"leash":"autonomous"}}""").waits)
    }

    @Test fun `a scout is listed by its task and called by its name`() {
        val p = project("""{"id":"p","title":"Shop release","goal":"Ship it\nby Friday","scout":{"name":"Atlas"}}""")
        assertEquals("Shop release" to "Atlas", p.task to p.name)
        assertEquals("Ship it", project("""{"id":"p","goal":"Ship it\nby Friday"}""").task)
        assertEquals("Untitled scout", project("""{"id":"p"}""").name)
        assertTrue(p.holds("RELEASE") && p.holds("atl") && p.holds("friday"))
        assertFalse(p.holds("homelab"))
    }

    @Test fun `only what was picked of a look is sent`() {
        val drafted = Look("Pip", 32, "ears")
        assertNull(ScoutPick(name = " ").body())
        val pick = ScoutPick().picking(drafted.copy(hue = 140), drafted)
        assertEquals(mapOf("hue" to 140), pick.body())
        // The suggestion changes as the words do; what was picked by hand stays.
        assertEquals(Look("Moss", 140, "curl"), pick.over(Look("Moss", 205, "curl")))
        assertEquals(mapOf("name" to "Ada", "hue" to 140), pick.copy(name = " Ada ").body())
    }

    @Test fun `finished work to review is read, and nothing else that needs you`() {
        val review = Review.from(parseObject("""{"kind":"review","id":"t","project":"p","task":"Shop","name":"Pip","hue":32,"trait":"ears","title":"Fix it","can_apply":true,"at":5}""")!!)!!
        assertEquals("Shop · Pip", review.whose)
        assertTrue(review.canApply)
        assertNull(Review.from(parseObject("""{"kind":"approval","id":"a","project":"p"}""")!!))
    }

    @Test fun `its line says what there is to review before anything else`() {
        assertEquals("2 to review", line("""{"id":"p","mood":"focused"}""", mapOf("waiting_on_you" to 1, "ready_for_review" to 2, "working" to 4)))
        assertEquals("Paused", line("""{"id":"p","status":"paused","mood":"focused"}"""))
        assertEquals("Working", line("""{"id":"p","checkin":{"running":5.0}}"""))
        assertEquals("Working", line("""{"id":"p","mood":"focused"}"""))
        assertEquals("Resting", line("""{"id":"p"}"""))
        fun next(seconds: Long) = line("""{"id":"p","checkin":{"schedule":{"repeat":"daily","next_run":${at + seconds}.0}}}""")
        assertEquals("In 40 min", next(2400))
        assertEquals("At 14:00", next(5 * 3600))
        assertEquals("08:00 tomorrow", next(23 * 3600))
        assertEquals("Sat 09:00", next(48 * 3600))
    }

    @Test fun `its line says what its triggers are up to`() {
        assertEquals("Watching 2 things", line("""{"id":"p","triggers":2}"""))
        assertEquals("Watching 1 thing", line("""{"id":"p","triggers":1,"events":{"today":0,"limit":10,"waiting":0,"running":false,"needs":0}}"""))
        assertEquals("one is paused", "Watching 1 thing", line("""{"id":"p","triggers":2,"watching":1}"""))
        assertEquals("all are", "Resting", line("""{"id":"p","triggers":2,"watching":0}"""))
        assertEquals("Looking into something", line("""{"id":"p","triggers":1,"events":{"running":true}}"""))
        assertEquals("Needs a look", line("""{"id":"p","triggers":1,"events":{"running":true,"needs":1}}"""))
        assertEquals("1 to review", line("""{"id":"p","triggers":1,"events":{"needs":1}}""", mapOf("ready_for_review" to 1)))
        assertEquals("Paused", line("""{"id":"p","status":"paused","triggers":2}"""))
        assertEquals("on call, nothing wakes it", "Resting", line("""{"id":"p","leash":"on_call","triggers":2}"""))
        assertEquals("a newer computer's odd values", "Resting", line("""{"id":"p","triggers":[1],"events":"many"}"""))
    }

    @Test fun `a thread says where it is`() {
        assertEquals("Running tests", thread("""{"id":"t","state":"working","activity":"running tests"}""").line)
        assertEquals("Waiting for a free place", thread("""{"id":"t","state":"working","queued":true}""").line)
        assertEquals("Which one?", thread("""{"id":"t","state":"waiting_on_you","last_result":{"question":"Which one?"}}""").line)
        assertEquals("Out of disk", thread("""{"id":"t","state":"idle","error":"Out of disk"}""").line)
        assertEquals("Closed", thread("""{"id":"t","state":"resolved"}""").line)
        assertTrue(thread("""{"id":"t","state":"ready_for_review","branch":"b"}""").canLand)
        assertFalse(thread("""{"id":"t","state":"ready_for_review","branch":null}""").canLand)
        assertTrue(ProjectThread.STAGES.contains(thread("""{"id":"t","state":"landing"}""").stage))
    }

    @Test fun `the run whose result is on show isn't listed again`() {
        val runs = """"runs":[{"at":1.0,"kind":"start","summary":"First"},{"at":2.0,"kind":"continue","summary":"Did it all…"}]"""
        assertEquals(listOf("First"), thread("""{"id":"t","last_result":{"summary":"Did it\n all, twice"},$runs}""").earlier.map { it.summary })
        assertEquals(listOf("Did it all…", "First"), thread("""{"id":"t",$runs}""").earlier.map { it.summary })
        assertEquals(
            "Continued · 2 hours ago · timed out · 2m 29s",
            ThreadRun(at - 7200.0, "continue", "timed_out", "", 149.4).about(now),
        )
    }

    @Test fun `a patch becomes numbered hunks`() {
        val patch = "diff --git a/x b/x\nindex 1..2 100644\n--- a/x\n+++ b/x\n@@ -3,2 +3,3 @@ fun a()\n one\n-two\n+2\n+3\n\\ No newline at end of file\n@@ -9 +10 @@\n-z\n+y\n"
        val hunks = ThreadDiff.hunks(patch)
        assertEquals(listOf(3 to 3, 9 to 10), hunks.map { it.old to it.new })
        assertEquals(listOf(" one", "-two", "+2", "+3"), hunks[0].lines)
        assertEquals(listOf("-z", "+y"), hunks[1].lines)
        assertEquals("1 commit · +4 −1", ThreadDiff(1, listOf(ThreadDiff.File("a", 4, 1), ThreadDiff.File("b.png", -1, -1)), 0, emptyList(), false).about)
    }

    @Test fun `markdown on one line`() {
        assertEquals("Done A token fix_it 2 * 3", oneLine("## Done\n\n- **A token** `fix_it`\n 2 * 3"))
    }

    @Test fun runNowIsForAnIdleScout() {
        val idle = project("""{"id":"p1","chat":"c1","threads":{"ready_for_review":1}}""")
        assertTrue(ChatsState(projects = listOf(idle)).canRun(idle))
        for (other in listOf(
            """{"id":"p1","status":"paused"}""", """{"id":"p1","threads":{"working":1}}""", """{"id":"p1","threads":{"landing":1}}""",
            """{"id":"p1","checkin":{"running":5.0}}""",
        )) assertFalse(other, ChatsState().canRun(project(other)))
        val chat = ChatInfo.from(parseObject("""{"chat":"c1","busy":true}""")!!)!!
        assertFalse(ChatsState(chats = listOf(chat)).canRun(idle))
    }
}
