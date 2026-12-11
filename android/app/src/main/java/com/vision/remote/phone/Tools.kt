package com.vision.remote.phone

import android.content.Context
import com.google.ai.edge.litertlm.OpenApiTool
import com.vision.remote.core.PhoneTime
import com.vision.remote.core.PhoneWeather
import com.vision.remote.core.PhoneWeb
import com.vision.remote.core.objects
import com.vision.remote.core.parseObject
import com.vision.remote.core.toJson
import java.io.IOException
import java.time.LocalDate
import java.util.Locale
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

/**
 * What a model on the phone can use mid-reply: the weather, the web, and the phone itself. Each use is a row in the reply,
 * as the computer's are. `inFront`: the app is on the screen, without which the phone lets it open nothing.
 */
class Tools(context: Context, asking: Asking, private val inFront: () -> Boolean, musicApp: () -> String?) {
    /** What a model called a tool with. Small ones get the kinds wrong, so a number may come as words. */
    class Given(private val fields: Map<String, Any?>) {
        fun words(key: String): String = fields[key]?.toString()?.trim()?.trim('"').orEmpty()
        fun number(key: String): Double = words(key).toDoubleOrNull() ?: 0.0
    }

    class Field(val name: String, val about: String, val kind: String = "string", val oneOf: List<String> = emptyList())

    /** `shown`: its row's name and what it is at. `acts`: it does something, rather than find something out. `run` throws an [IOException] that says what is wrong. */
    class Tool(val name: String, about: String, vararg fields: Field, val shown: (Given) -> Pair<String, String>, val acts: Boolean = false, val run: suspend (Given) -> String) : OpenApiTool {
        private val description = mapOf(
            "name" to name, "description" to about,
            "parameters" to mapOf(
                "type" to "object", "required" to emptyList<String>(),
                "properties" to fields.associate { it.name to mapOf("type" to it.kind, "description" to it.about, "enum" to it.oneOf.ifEmpty { null }) },
            ),
        ).toJson().toString()

        override fun getToolDescriptionJsonString() = description
        override fun execute(paramsJsonString: String): String = error("Runner runs the tools itself")
    }

    private val life = Life(context, asking)
    private val actions = Actions(context, musicApp)

    private suspend fun opening(what: suspend () -> String): String =
        if (inFront()) what() else throw IOException("Vision isn't on the screen, and the phone only lets it do that from there.")

    val all: List<Tool> = listOf(
        Tool(
            "weather", "The weather now and for three days. With no place named, it uses where the user is: leave the place empty rather than asking them.",
            Field("place", "The town the user named, with its state or country, like \"Austin, TX\". Empty when they named none."),
            shown = { "Weather" to it.words("place").ifEmpty { "here" } },
        ) { weather(it.words("place")) },
        Tool(
            "search_web", "Searches the web, for news, prices, opening hours, scores and anything recent. Gives the top results with their addresses.",
            Field("query", "What to search for, in a few words"),
            shown = { "WebSearch" to it.words("query") },
        ) { given ->
            val query = given.words("query")
            val page = Web.read("https://html.duckduckgo.com/html/".toHttpUrl().newBuilder().addQueryParameter("q", query).build()).text
            val hits = PhoneWeb.hits(page)
            if (hits.isEmpty() && "anomaly" in page) throw IOException("DuckDuckGo wants a check that this isn't a robot. Try again in a minute.")
            PhoneWeb.describe(hits, query)
        },
        Tool(
            "read_page", "Reads a web page as text, usually one that search_web found, when its snippet isn't enough.",
            Field("url", "The page's full address, starting https://"),
            shown = { "WebFetch" to it.words("url") },
        ) { given ->
            val typed = given.words("url")
            val page = Web.read((if ("://" in typed) typed else "https://$typed").toHttpUrlOrNull() ?: throw IOException("That isn't a web address."))
            if (page.type.isNotEmpty() && listOf("html", "text", "json").none { it in page.type }) throw IOException("That is a file (${page.type}), not a page.")
            PhoneWeb.read(page.text)
        },
        // One job each: a small model given a tool with two sets the timer for an alarm, and adds to the calendar it was to read.
        Tool(
            "calendar", "Lists what is on the user's calendar.",
            Field("day", "The first day to look at, written 2026-12-10; for tomorrow, tomorrow's date"),
            Field("days", "How many days from there: 1 for that day alone, 7 for a week", "integer"),
            shown = { "Calendar" to from(it).let { day -> PhoneTime.show(day.atStartOfDay(), timed = false) + days(it).let { n -> if (n == 1) "" else ", $n days" } } },
        ) { life.events(from(it), days(it)) },
        Tool(
            "add_event", "Adds an event to the user's calendar.",
            Field("title", "The event's name"),
            Field("start", "When it starts, written 2026-12-10 15:00, or a date alone for all day"),
            Field("minutes", "How long it lasts, 60 if they didn't say", "integer"),
            shown = { "Add event" to it.words("title") },
            acts = true,
        ) { life.addEvent(it.words("title"), it.words("start"), it.number("minutes").toInt()) },
        Tool(
            "reminder", "Reminds the user of something at a time, with an alert from their calendar.",
            Field("title", "What to remind them of, short, like \"Call the dentist\""),
            Field("due", "When, written 2026-12-10 15:00"),
            shown = { "Add reminder" to it.words("title") },
            acts = true,
        ) { life.remind(it.words("title"), it.words("due")) },
        Tool("where_am_i", "The town the user is in now, and the time there.", shown = { "Location" to "" }) { life.whereabouts() },
        Tool(
            "music", "Plays a song, album, artist or playlist, or pauses, resumes or skips what is playing.",
            Field("action", "What to do", oneOf = listOf("play", "pause", "resume", "next", "previous")),
            Field("query", "For play: what, like \"Bohemian Rhapsody Queen\""),
            shown = { "Music" to it.words("query").ifEmpty { it.words("action") } },
            acts = true,
        ) { given ->
            val query = given.words("query")
            if (given.words("action") == "play" && query.isNotEmpty()) opening { actions.play(query) } else actions.music(given.words("action"))
        },
        Tool(
            "set_alarm", "Sets an alarm for a time of day, to wake the user or tell them it is that time.",
            Field("time", "The time, like 07:30"),
            Field("label", "What it is for, short; may be empty"),
            shown = { "Alarm" to it.words("time") },
            acts = true,
        ) { opening { actions.alarm(it.words("time"), it.words("label")) } },
        Tool(
            "set_timer", "Starts a countdown of some minutes.",
            Field("minutes", "How many minutes", "number"),
            Field("label", "What it is for, short, like \"Pasta\"; may be empty"),
            shown = { "Timer" to PhoneTime.length((it.number("minutes") * 60).toLong()) },
            acts = true,
        ) { opening { actions.timer(it.number("minutes"), it.words("label")) } },
        Tool(
            "open", "Opens an app on the phone by its name, or a website.",
            Field("name", "The app's name, or the web address"),
            shown = { "Open" to it.words("name") },
            acts = true,
        ) { opening { actions.open(it.words("name")) } },
    )

    private fun from(given: Given): LocalDate = PhoneTime.parse(given.words("day"))?.date ?: LocalDate.now()
    private fun days(given: Given) = given.number("days").toInt().coerceIn(1, 31)

    private suspend fun weather(asked: String): String {
        val place = if (asked.lowercase() in HERE) life.here().let { PhoneWeather.Place(life.town(it) ?: "Where you are", it.latitude, it.longitude) } else {
            val found = json("https://geocoding-api.open-meteo.com/v1/search", "name" to asked.substringBefore(',').trim(), "count" to "10", "language" to "en")
            PhoneWeather.choose(asked, found.objects("results")) ?: throw IOException("There is no place called $asked.")
        }
        val us = Locale.getDefault().country in setOf("US", "LR", "MM")
        return PhoneWeather.report(
            place.name,
            json(
                "https://api.open-meteo.com/v1/forecast", "latitude" to "${place.lat}", "longitude" to "${place.lon}", "timezone" to "auto", "forecast_days" to "3",
                "current" to "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation",
                "hourly" to "temperature_2m,precipitation_probability,weather_code",
                "daily" to "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "temperature_unit" to if (us) "fahrenheit" else "celsius", "wind_speed_unit" to if (us) "mph" else "kmh",
            ),
            us,
        )
    }

    private suspend fun json(address: String, vararg query: Pair<String, String>) = parseObject(Web.read(url(address, *query)).text) ?: throw IOException("The weather service made no sense.")
    private fun url(address: String, vararg query: Pair<String, String>): HttpUrl =
        address.toHttpUrl().newBuilder().apply { for ((key, value) in query) addQueryParameter(key, value) }.build()

    private companion object {
        val HERE = setOf("", "here", "my location", "current location", "where i am", "none", "null")
    }
}
