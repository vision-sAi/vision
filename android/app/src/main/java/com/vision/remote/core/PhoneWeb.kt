package com.vision.remote.core

import java.net.URLDecoder
import java.util.Locale
import kotlin.math.roundToInt
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.doubleOrNull

// What a model on the phone gets to read of the web and the weather: kept short, as it has little room.

/** Web pages as text, and DuckDuckGo's plain results page as results. */
object PhoneWeb {
    data class Hit(val title: String, val url: String, val snippet: String)

    private val LAX = setOf(RegexOption.DOT_MATCHES_ALL, RegexOption.IGNORE_CASE)
    private val LINK = Regex("""class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>""", LAX)
    private val SNIPPET = Regex("""class="result__snippet"[^>]*>(.*?)</a>""", LAX)

    /** The first five results, without the ads. */
    fun hits(page: String): List<Hit> {
        val links = LINK.findAll(page).toList()
        return links.mapIndexedNotNull { i, link ->
            // Each result's words come before the next one's link.
            val until = links.getOrNull(i + 1)?.range?.first ?: page.length
            val snippet = SNIPPET.find(page, link.range.last)?.takeIf { it.range.first < until }?.groupValues?.get(1).orEmpty()
            target(entities(link.groupValues[1]))?.let { Hit(text(link.groupValues[2]), it, text(snippet)) }
        }.take(5)
    }

    fun describe(hits: List<Hit>, query: String): String =
        if (hits.isEmpty()) "No results for $query." else hits.mapIndexed { i, hit -> "${i + 1}. ${hit.title}\n${hit.url}\n${hit.snippet}" }.joinToString("\n\n")

    /** DuckDuckGo's redirect (//duckduckgo.com/l/?uddg=…) undone; an ad's is null. */
    private fun target(href: String): String? {
        val full = if (href.startsWith("//")) "https:$href" else href
        if ("duckduckgo.com/y.js" in full || !full.startsWith("http")) return null
        val inner = Regex("""duckduckgo\.com/l/\?(?:.*&)?uddg=([^&]+)""").find(full)?.groupValues?.get(1) ?: return full
        return runCatching { URLDecoder.decode(inner, "UTF-8") }.getOrNull()?.takeUnless { "duckduckgo.com/y.js" in it }
    }

    /** A page's title and the start of what it says. */
    fun read(page: String, room: Int = 2500): String {
        if (!page.contains("<html", true) && !page.contains("<body", true)) return shorten(page.trim(), room)
        val title = Regex("<title[^>]*>(.*?)</title>", LAX).find(page)?.groupValues?.get(1)?.let(::text).orEmpty()
        var body = page.replace(Regex("""<!--.*?-->|<(script|style|noscript|svg|nav|header|footer|form|aside|head)\b.*?</\1>""", LAX), " ")
        Regex("""<(main|article)\b[^>]*>(.*)</\1>""", LAX).find(body)?.groupValues?.get(2)?.let { if (it.length > 500) body = it }
        val lines = body.replace(Regex("""<(br|/p|/h[1-6]|/li|/tr|/div)\b[^>]*>""", LAX), "\n").lines().map(::text).filter(String::isNotEmpty)
        return listOf(title, shorten(lines.joinToString("\n"), room)).filter(String::isNotEmpty).joinToString("\n\n")
    }

    private fun shorten(text: String, room: Int) = if (text.length <= room) text else text.take(room) + "…"
    private fun text(html: String) = entities(html.replace(Regex("<[^>]*>"), " ")).replace(Regex("[\\s\\u00A0]+"), " ").trim()

    private val NAMED = mapOf(
        "lt" to "<", "gt" to ">", "quot" to "\"", "apos" to "'", "nbsp" to " ", "ndash" to "–", "mdash" to "—", "hellip" to "…", "rsquo" to "’", "lsquo" to "‘",
        "rdquo" to "”", "ldquo" to "“", "middot" to "·", "bull" to "•", "copy" to "©", "reg" to "®", "trade" to "™", "deg" to "°", "euro" to "€", "pound" to "£",
        "times" to "×", "amp" to "&",
    )

    private fun entities(s: String) = Regex("&(?:#(x?)([0-9a-fA-F]{1,6})|([a-zA-Z]+));").replace(s) { m ->
        val (hex, digits, name) = m.destructured
        if (name.isNotEmpty()) NAMED[name.lowercase()] ?: m.value
        else digits.toIntOrNull(if (hex.isEmpty()) 10 else 16)?.takeIf(Character::isValidCodePoint)?.let { String(Character.toChars(it)) } ?: m.value
    }
}

/** Open-Meteo's answers in words. */
object PhoneWeather {
    class Place(val name: String, val lat: Double, val lon: Double)

    /** Which of the places found for "Austin" is "Austin, TX". */
    fun choose(asked: String, found: List<JsonObject>): Place? {
        val hint = asked.substringAfter(',', "").trim().lowercase(Locale.ROOT)
        val wanted = STATES[hint] ?: hint
        fun known(p: JsonObject) = listOf("admin1", "country", "country_code").mapNotNull { p.string(it) }
        val place = found.firstOrNull { p -> wanted.isNotEmpty() && known(p).any { it.lowercase(Locale.ROOT).startsWith(wanted) } } ?: found.firstOrNull() ?: return null
        return Place(
            listOfNotNull(place.string("name"), place.string("admin1"), place.string("country")).joinToString(", "),
            place.double("latitude") ?: return null, place.double("longitude") ?: return null,
        )
    }

    /** The weather now, over the next hours and to the day after tomorrow. `us`: in its units. */
    fun report(name: String, answer: JsonObject, us: Boolean): String {
        val now = answer.obj("current") ?: return "No weather for $name."
        fun degrees(v: Double?) = if (v == null) "?" else "${v.roundToInt()}${if (us) "°F" else "°C"}"
        val time = now.string("time").orEmpty()
        val lines = mutableListOf(
            "$name, local time ${time.takeLast(5)}.",
            "Now: ${degrees(now.double("temperature_2m"))} (feels like ${degrees(now.double("apparent_temperature"))}), ${sky(now.int("weather_code"))}, " +
                "wind ${(now.double("wind_speed_10m") ?: 0.0).roundToInt()} ${if (us) "mph" else "km/h"}${if ((now.double("precipitation") ?: 0.0) > 0) ", raining now" else ""}.",
        )
        answer.obj("hourly")?.let { hourly ->
            val times = hourly.strings("time")
            val start = times.indexOfFirst { it >= time.take(13) + ":00" }
            val hours = if (start < 0) emptyList() else (start + 3 until minOf(start + 15, times.size) step 3).map { i ->
                "${times[i].takeLast(5)} ${degrees(hourly.at("temperature_2m", i))} ${sky(hourly.at("weather_code", i)?.toInt())} ${hourly.at("precipitation_probability", i)?.toInt() ?: 0}% rain"
            }
            if (hours.isNotEmpty()) lines += "Next hours: ${hours.joinToString("; ")}."
        }
        answer.obj("daily")?.let { daily ->
            listOf("Today", "Tomorrow", "The day after").take(daily.strings("time").size).forEachIndexed { i, day ->
                lines += "$day: ${sky(daily.at("weather_code", i)?.toInt())}, high ${degrees(daily.at("temperature_2m_max", i))}, " +
                    "low ${degrees(daily.at("temperature_2m_min", i))}, rain chance ${daily.at("precipitation_probability_max", i)?.toInt() ?: 0}%."
            }
        }
        return lines.joinToString("\n")
    }

    private fun JsonObject.at(key: String, i: Int): Double? = ((this[key] as? JsonArray)?.getOrNull(i) as? JsonPrimitive)?.doubleOrNull

    /** The WMO weather code in plain words. */
    private fun sky(code: Int?) = when (code) {
        0 -> "clear"
        1 -> "mostly clear"
        2 -> "partly cloudy"
        3 -> "cloudy"
        45, 48 -> "fog"
        51, 53, 55 -> "drizzle"
        56, 57 -> "freezing drizzle"
        61 -> "light rain"
        63 -> "rain"
        65 -> "heavy rain"
        66, 67 -> "freezing rain"
        71 -> "light snow"
        73 -> "snow"
        75 -> "heavy snow"
        77 -> "snow grains"
        80, 81 -> "showers"
        82 -> "heavy showers"
        85, 86 -> "snow showers"
        95 -> "thunderstorms"
        96, 99 -> "thunderstorms with hail"
        else -> "unsettled"
    }

    private val STATES = (
        "al alabama,ak alaska,az arizona,ar arkansas,ca california,co colorado,ct connecticut,de delaware,fl florida,ga georgia,hi hawaii,id idaho,il illinois," +
            "in indiana,ia iowa,ks kansas,ky kentucky,la louisiana,me maine,md maryland,ma massachusetts,mi michigan,mn minnesota,ms mississippi,mo missouri," +
            "mt montana,ne nebraska,nv nevada,nh new hampshire,nj new jersey,nm new mexico,ny new york,nc north carolina,nd north dakota,oh ohio,ok oklahoma," +
            "or oregon,pa pennsylvania,ri rhode island,sc south carolina,sd south dakota,tn tennessee,tx texas,ut utah,vt vermont,va virginia,wa washington," +
            "wv west virginia,wi wisconsin,wy wyoming,dc district of columbia,uk united kingdom"
        ).split(',').associate { it.substringBefore(' ') to it.substringAfter(' ') }
}
