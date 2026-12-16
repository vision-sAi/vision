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
        assertTrue(p.asks)
        assertEquals("worktree", p.settings["isolation"])
        assertEquals(3, p.settings.threadsAtOnce)
        assertNull(p.reports)
        assertNull(Project.from(parseObject("""{"title":"no id"}""")!!))
        assertFalse(project("""{"id":"p","settings":{"leash":"autonomous"}}""").asks)
    }

    @Test fun `what a scout may do alone is said in one line`() {
        val p = project("""{"id":"p","rules":[{"action":"land","label":"Land","rule":"does"},{"action":"publish","label":"Push","rule":"does"},
            {"action":"send","label":"Send","rule":"never"},{"action":"fly","label":"Fly a kite","rule":"asks"}]}""")
        assertEquals("On its own: landing branches; pushing and opening pull requests. Asks first: fly a kite. " +
            "Never: sending email, messages or comments.", aloneWords(p.rules))
        assertEquals("", aloneWords(emptyList()))
    }

    @Test fun `its line says what needs you before anything else`() {
        val asking = """{"id":"p","mood":"focused","approvals":[{"id":"a","state":"pending"},{"id":"b","state":"denied"}]}"""
        assertEquals("1 needs you", line(asking))
        assertEquals("3 need you", line(asking, mapOf("waiting_on_you" to 1, "ready_for_review" to 1, "working" to 4)))
        assertEquals("Paused", line("""{"id":"p","status":"paused","mood":"focused"}"""))
        assertEquals("Reporting…", line("""{"id":"p","checkin":{"running":5.0}}"""))
        assertEquals("Working", line("""{"id":"p","mood":"focused"}"""))
        assertEquals("Resting", line("""{"id":"p"}"""))
        fun next(seconds: Long) = line("""{"id":"p","checkin":{"schedule":{"repeat":"daily","next_run":${at + seconds}.0}}}""")
        assertEquals("Next report in 40 min", next(2400))
        assertEquals("Next report at 14:00", next(5 * 3600))
        assertEquals("Next report 08:00 tomorrow", next(23 * 3600))
        assertEquals("Next report Sat 09:00", next(48 * 3600))
    }

    @Test fun `when it reports, in words and as it is sent back`() {
        val weekly = Reports("weekly", "18:30", weekday = 6)
        assertEquals("Sundays at 18:30", weekly.words(Locale.UK))
        assertEquals("""{"repeat":"weekly","time":"18:30","weekday":6}""", weekly.body().toString())
        assertEquals("""{"repeat":"every","every_minutes":180}""", Reports("every", everyMinutes = 180).body().toString())
        assertEquals("Only when asked", (null as Reports?).words())
        assertEquals("Only when asked", weekly.copy(enabled = false).words())
        assertNull(Reports.from(parseObject("""{"repeat":"off"}""")))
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

    @Test fun `a report's note names its threads`() {
        assertEquals(listOf("“Fix it” finished: done"), reportLines("Thread “Fix it” finished: done"))
        assertEquals(listOf("“A” finished: x", "“B” needs you: y?"), reportLines("2 threads stopped: “A” finished: x · “B” needs you: y?"))
        assertNull(reportLines("Model switched to Opus"))
    }

    @Test fun `markdown on one line`() {
        assertEquals("Done A token fix_it 2 * 3", oneLine("## Done\n\n- **A token** `fix_it`\n 2 * 3"))
    }
}
