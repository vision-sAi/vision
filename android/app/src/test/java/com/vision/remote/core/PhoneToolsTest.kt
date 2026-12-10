package com.vision.remote.core

import java.time.LocalDateTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** What a model on the phone is fetched from, and what it reads and writes. */
class PhoneToolsTest {
    private fun files(vararg paths: String) = paths.map { frame("file", "path" to it, "size" to 2_000_000_000L) }
    private fun refusal(run: () -> Unit) = assertThrows(ModelCheck.Refusal::class.java, run).message.orEmpty()

    @Test fun `a model by its name or link`() {
        val repo = "litert-community/Qwen3-0.6B"
        for (typed in listOf(repo, " https://huggingface.co/$repo ", "hf.co/$repo/tree/main?x=1")) assertEquals(repo to null, ModelCheck.repo(typed))
        assertEquals(repo to "a/b.litertlm", ModelCheck.repo("https://huggingface.co/$repo/blob/main/a/b.litertlm"))
        for (typed in listOf("", "qwen", "https://huggingface.co/", "a b/c")) refusal { ModelCheck.repo(typed) }
    }

    @Test fun `the file that runs on any phone`() {
        val model = ModelCheck.pick("org/Tiny", null, files("README.md", "Tiny.litertlm", "Tiny-web.litertlm", "Tiny.qualcomm.sm8750.litertlm", "Tiny_gpu.litertlm"))
        assertEquals("org/Tiny/Tiny.litertlm", model.id)
        assertEquals("Tiny", model.label)
        assertEquals("https://huggingface.co/org/Tiny/resolve/main/Tiny.litertlm?download=true", model.url)
        assertEquals(5, model.ramGb)
        assertEquals("Tiny_gpu", ModelCheck.pick("org/Tiny", "Tiny_gpu.litertlm", files("Tiny.litertlm", "Tiny_gpu.litertlm")).label)
        assertTrue(refusal { ModelCheck.pick("org/Tiny", null, files("Tiny.Q4.gguf")) }.contains("GGUF"))
        assertTrue(refusal { ModelCheck.pick("org/Tiny", null, files("Tiny_npu.litertlm")) }.contains("one kind of chip"))
        refusal { ModelCheck.pick("org/Tiny", "Gone.litertlm", files("Tiny.litertlm")) }
        assertEquals(model, PhoneModel.from(model.toFields().toJson().toString().let(::parseObject)!!))
    }

    @Test fun `thinking stays out of sight`() {
        assertEquals("" to true, Thinking.visible("<think>hm"))
        assertEquals("Yes" to false, Thinking.visible("<think>hm</think>\n\nYes"))
        assertEquals("Yes" to false, Thinking.visible("Yes <thi"))
        assertEquals("a < b" to false, Thinking.visible("a < b"))
    }

    @Test fun `sentences to say`() {
        val cutter = SentenceCutter()
        assertNull(cutter.take("Hi. "))
        assertEquals("Hi. It is 3.5 miles.", cutter.take("Hi. It is 3.5 miles. And"))
        assertNull(cutter.take("Hi. It is 3.5 miles. And"))
        assertEquals("And back", cutter.take("Hi. It is 3.5 miles. And back", over = true))
        assertEquals("Look at this and that", SentenceCutter.plain("## Look at [this](https://a.b/c)\n```\ncode\n```".substringBefore('\n') + " and `that`"))
        assertEquals("one\ntwo", SentenceCutter.plain("- one\n- two"))
    }

    @Test fun times() {
        val now = LocalDateTime.of(2026, 12, 10, 14, 32)
        assertEquals("Thursday 10 December 2026, 14:32", PhoneTime.now(now))
        assertEquals(now, PhoneTime.parse("2026-12-10T14:32:00")!!.start)
        assertNull(PhoneTime.parse("2026-12-10")!!.time)
        for (bad in listOf("tomorrow", "2026-13-40 10:00", "")) assertNull(PhoneTime.parse(bad))
        assertEquals(LocalDateTime.of(2026, 12, 11, 7, 30), PhoneTime.alarm("7:30", now))
        assertEquals(LocalDateTime.of(2026, 12, 10, 18, 0), PhoneTime.alarm("18:00", now))
        assertEquals(LocalDateTime.of(2026, 12, 11, 9, 0), PhoneTime.alarm("2026-12-10 09:00", now))
        for (bad in listOf("2026-12-09 09:00", "25:00", "soon")) assertNull(PhoneTime.alarm(bad, now))
        assertEquals("1 hour 20 minutes", PhoneTime.length(4800))
        assertTrue(PhoneTime.week(now.toLocalDate()).startsWith("Friday 2026-12-11, then Saturday 2026-12-12, then "))
        assertEquals("1 second", PhoneTime.length(1))
    }

    @Test fun `search results without the ads`() {
        val page = """
            <a rel="nofollow" class="result__a" href="https://duckduckgo.com/y.js?ad_domain=x">Ad</a> <a class="result__snippet" href="#">Buy</a>
            <a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa%3Fb%3D1&amp;rut=9">A <b>page</b> &amp; more</a>
            <a class="result__snippet" href="#">What it&#x27;s <b>about</b></a>
            <a rel="nofollow" class="result__a" href="https://example.org/">No words</a>"""
        val hits = PhoneWeb.hits(page)
        assertEquals(
            listOf(PhoneWeb.Hit("A page & more", "https://example.com/a?b=1", "What it's about"), PhoneWeb.Hit("No words", "https://example.org/", "")), hits,
        )
        assertEquals("No results for x.", PhoneWeb.describe(emptyList(), "x"))
    }

    @Test fun `a page as text`() {
        val page = "<html><head><title>T &amp; U</title><style>p{}</style></head><body><nav>Menu</nav><p>One <i>two</i></p><script>x()</script><p>Three</p></body></html>"
        assertEquals("T & U\n\nOne two\nThree", PhoneWeb.read(page))
        assertEquals("T & U\n\nOne…", PhoneWeb.read(page, 3))
        assertEquals("plain", PhoneWeb.read(" plain "))
    }

    @Test fun `weather in words`() {
        val found = listOf(
            frame("p", "name" to "Paris", "admin1" to "Île-de-France", "country" to "France", "country_code" to "FR", "latitude" to 48.9, "longitude" to 2.3),
            frame("p", "name" to "Paris", "admin1" to "Texas", "country" to "United States", "country_code" to "US", "latitude" to 33.7, "longitude" to -95.6),
        )
        assertEquals("Paris, Île-de-France, France", PhoneWeather.choose("Paris", found)!!.name)
        assertEquals("Paris, Texas, United States", PhoneWeather.choose("Paris, TX", found)!!.name)
        assertNull(PhoneWeather.choose("Nowhere", emptyList()))
        val report = PhoneWeather.report(
            "Paris",
            frame(
                "w", "current" to mapOf("time" to "2026-12-10T14:15", "temperature_2m" to 11.6, "apparent_temperature" to 9.0, "weather_code" to 61, "wind_speed_10m" to 12.2, "precipitation" to 0.3),
                "daily" to mapOf(
                    "time" to listOf("2026-12-10"), "weather_code" to listOf(3), "temperature_2m_max" to listOf(12.0), "temperature_2m_min" to listOf(8.0),
                    "precipitation_probability_max" to listOf(90),
                ),
            ),
            us = false,
        )
        assertEquals(
            "Paris, local time 14:15.\nNow: 12°C (feels like 9°C), light rain, wind 12 km/h, raining now.\nToday: cloudy, high 12°C, low 8°C, rain chance 90%.", report,
        )
    }
}
