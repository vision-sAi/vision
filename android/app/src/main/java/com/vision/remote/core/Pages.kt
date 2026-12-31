package com.vision.remote.core

import kotlinx.serialization.json.JsonObject
import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.format.TextStyle
import java.time.temporal.ChronoUnit
import java.util.Locale
import kotlin.math.ceil

// What the pages behind Settings show: the Library, memory, what is coming up, usage and permissions.

/**
 * The Library's pictures under Today, Yesterday, This week and then month headers ("March", "March 2025" from another
 * year), newest first as they come: a header each time the bucket changes.
 */
fun byDate(items: List<LibraryItem>, now: ZonedDateTime, locale: Locale = Locale.getDefault()): List<Pair<String, List<LibraryItem>>> {
    val out = mutableListOf<Pair<String, MutableList<LibraryItem>>>()
    for (item in items) {
        val day = Instant.ofEpochMilli((item.time * 1000).toLong()).atZone(now.zone).toLocalDate()
        val days = ChronoUnit.DAYS.between(day, now.toLocalDate())
        val title = when {
            days <= 0 -> "Today"
            days == 1L -> "Yesterday"
            days < 7 -> "This week"
            else -> day.month.getDisplayName(TextStyle.FULL_STANDALONE, locale) + if (day.year == now.year) "" else " ${day.year}"
        }
        if (out.lastOrNull()?.first == title) out.last().second += item else out += title to mutableListOf(item)
    }
    return out
}

/** A picture, video or file the computer has kept (GET /library). */
data class LibraryItem(
    val kind: String,    // image | video | file
    val source: String,  // vision | you | thread
    val path: String, val name: String, val caption: String,
    val time: Double, val size: Long,
    val thread: String,  // the project thread that made it
) {
    companion object {
        fun from(o: JsonObject): LibraryItem? = o.string("path")?.let { path ->
            LibraryItem(
                o.string("kind") ?: "file", o.string("source").orEmpty(), path, o.string("name") ?: Message.baseName(path),
                o.string("caption").orEmpty(), o.double("time") ?: 0.0, o.double("size")?.toLong() ?: 0,
                o.string("thread").orEmpty(),
            )
        }
    }
}

/** One remembered fact: its whole line in the file, which is what the computer drops it by, the words in it and the file it is in. */
data class MemoryFact(val line: String, val text: String, val file: String = "")

/** One memory file: the core, named "", is in every conversation; the others are read when one touches what they cover. */
data class MemoryFile(val name: String, val about: String, val updated: Double?) {
    /** Its own heading when it has one ("Acme: the user's…" is "Acme"), else its file name. */
    val title: String
        get() {
            if (name.isEmpty()) return "Profile"
            val heading = about.substringBefore(':', "").trim()
            if (heading.length in 1..30) return heading
            return name.replace('-', ' ').replaceFirstChar(Char::uppercase)
        }
}

/** GET /memory: one file's facts, and with the core the other files there are. */
data class MemoryPage(val facts: List<MemoryFact>, val files: List<MemoryFile>) {
    companion object {
        fun from(o: JsonObject) = MemoryPage(
            o.objects("facts").mapNotNull { f -> f.string("line")?.let { MemoryFact(it, f.string("text") ?: it, f.string("topic").orEmpty()) } },
            o.objects("topics").mapNotNull { t -> t.string("name")?.let { MemoryFile(it, t.string("about").orEmpty(), t.double("updated")) } },
        )
    }
}

/** A reminder or a prompt that comes back to a chat at a set time, by the computer's clock (GET /scheduled). */
data class ScheduledTask(
    val id: String, val title: String, val prompt: String,
    val repeat: String,     // once | daily | weekdays | weekly | every
    val time: String,       // HH:MM
    val date: String?,      // YYYY-MM-DD, for once
    val weekday: Int?,      // 0 is Monday, for weekly
    val every: Int?,        // minutes, for every
    val enabled: Boolean, val nextRun: Double?,
    val kind: String,       // task | reminder: the words come back as they are, with no model run
    val chat: String = "",  // where a prompt is sent
) {
    val isNew: Boolean get() = id.isEmpty()

    val isReminder: Boolean get() = kind == "reminder"
    val clock: LocalTime get() = runCatching { LocalTime.parse(time) }.getOrDefault(LocalTime.of(9, 0))
    val day: LocalDate? get() = date?.let { runCatching { LocalDate.parse(it) }.getOrNull() }

    /** "Every day at 8:30 AM", "Sundays at 6:00 PM", "Once, Sep 26 at 9:00 AM". */
    fun summary(locale: Locale = Locale.getDefault()): String {
        val at = "at " + clock.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(locale))
        return when (repeat) {
            "daily" -> "Every day $at"
            "every" -> (every ?: 0).let { if (it == 60) "Every hour" else if (it > 0 && it % 60 == 0) "Every ${it / 60} hours" else "Every $it minutes" }
            "weekdays" -> "Weekdays $at"
            "weekly" -> "${DayOfWeek.of((weekday ?: 0).coerceIn(0, 6) + 1).getDisplayName(TextStyle.FULL, locale)}s $at"
            else -> day?.let { "Once, ${shortDay(it, locale)} $at" } ?: "Once $at"
        }
    }

    /** It is set for once, at a time already gone. */
    fun isPast(now: ZonedDateTime): Boolean = repeat == "once" && day?.atTime(clock)?.isAfter(now.toLocalDateTime()) == false

    /**
     * What POST /scheduled is sent. For one it has, the fields it isn't (the chat it was set from, its folder) stay as
     * they are there; a new one says what it is, and the chat it comes back to. A prompt needs one: with none it would be made a scout.
     */
    fun body(): JsonObject = mapOf(
        "id" to id.ifEmpty { null }, "kind" to kind.takeIf { isNew }, "chat" to chat.takeIf { isNew && it.isNotEmpty() },
        "title" to title.takeUnless { isNew && it.isEmpty() }, "prompt" to prompt, "repeat" to repeat, "enabled" to enabled, "time" to time.takeIf { repeat != "every" },
        "date" to date.takeIf { repeat == "once" }, "weekday" to (weekday ?: 0).takeIf { repeat == "weekly" },
    ).toJson() as JsonObject

    companion object {
        /** A new reminder, for the next full hour. */
        fun fresh(now: ZonedDateTime): ScheduledTask = now.truncatedTo(ChronoUnit.HOURS).plusHours(1).let {
            ScheduledTask("", "", "", "once", "%02d:00".format(Locale.ROOT, it.hour), it.toLocalDate().toString(), null, null, true, null, "reminder")
        }

        /** Null for a scout's schedule, which is set on the scout. */
        fun from(o: JsonObject): ScheduledTask? {
            val id = o.string("id") ?: return null
            val kind = o.string("kind") ?: "task"
            if (kind == "checkin") return null
            return ScheduledTask(
                id, o.string("title").orEmpty(), o.string("prompt").orEmpty(), o.string("repeat") ?: "once", o.string("time") ?: "09:00",
                o.string("date")?.ifEmpty { null }, o.int("weekday"), o.int("every_minutes"), o.bool("enabled") ?: true, o.double("next_run"), kind, o.string("chat").orEmpty(),
            )
        }
    }
}

/** A provider's subscription usage (GET /usage). */
/**
 * How much of a brain's tightest window is spent, for the top bar's ring: the chat's own brain's session, else the first
 * provider's; a plan with no session limit (only a week or a month) shows that one. Null before there is anything to say.
 */
fun ringPercent(cards: List<UsageCard>, provider: String): Double? {
    val mine = cards.firstOrNull { it.provider == provider } ?: cards.firstOrNull { it.windows.isNotEmpty() }
    val windows = mine?.windows.orEmpty().filter { it.used != null }
    return (windows.firstOrNull { it.label == "Current session" } ?: windows.firstOrNull())?.used
}

/** One card a provider: the account's that `account` names. One not read yet is empty, never another account's figures. */
fun List<UsageCard>.of(account: (String) -> String?): List<UsageCard> = groupBy { it.provider }.map { (provider, cards) ->
    val want = account(provider) ?: return@map cards.first()
    cards.firstOrNull { it.account?.id == want }
        ?: cards.first().copy(plan = "", windows = emptyList(), notes = emptyList(), error = null, banked = emptyList(), asOf = null, account = Account(want))
}

/** With a card in place of the same account's, or added. */
fun List<UsageCard>.with(card: UsageCard): List<UsageCard> {
    fun same(other: UsageCard) = other.provider == card.provider && other.account?.id == card.account?.id
    return if (any(::same)) map { if (same(it)) card else it } else this + card
}

data class UsageCard(
    val provider: String, val label: String, val plan: String, val windows: List<Window>, val notes: List<String>,
    val error: String?, val banked: List<Reset>,
    val asOf: Double?,  // read from what the provider last left behind, then; null when asked just now
    val account: Account? = null,  // whose figures: a provider with several has a card for each one read
) {
    data class Window(val label: String, val used: Double?, val resetsAt: Double?, val resets: String) {
        val title: String
            get() = when (label) {
                "Current session" -> "Session"
                "Current week" -> "Week"
                "Current month" -> "Month"
                "Current window" -> "Window"
                else -> label
            }

        /** "Resets in 4h 12m" inside a day, the weekday and time beyond it, the computer's own words when it gave no time. */
        fun reset(now: ZonedDateTime, locale: Locale = Locale.getDefault()): String {
            if (resetsAt == null) return if (resets.isNotEmpty()) "Resets $resets" else if (used == null) "Not reported" else ""
            val seconds = resetsAt - now.toEpochSecond()
            val minutes = (seconds / 60).toInt()
            return when {
                seconds < -60 -> "Already reset"
                seconds <= 60 -> "Resets now"
                minutes < 60 -> "Resets in ${minutes}m"
                minutes < 24 * 60 -> "Resets in ${minutes / 60}h" + if (minutes % 60 == 0) "" else " ${minutes % 60}m"
                else -> Instant.ofEpochSecond(resetsAt.toLong()).atZone(now.zone).let {
                    "Resets ${it.dayOfWeek.getDisplayName(TextStyle.SHORT, locale)} " +
                        it.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(locale))
                }
            }
        }
    }

    /** With the windows a reply said the fill of as it ended (a "done" frame's usage) in place of the ones read before; the rest stay. */
    fun seen(row: JsonObject): UsageCard {
        val fresh = windows(row)
        val kept = windows.map { old -> fresh.firstOrNull { it.label == old.label } ?: old }
        return copy(windows = kept + fresh.filter { new -> windows.none { it.label == new.label } }, error = null, asOf = null)
    }

    /** A saved reset that clears a limit early. `id` spends exactly it; null lets the provider pick. */
    data class Reset(val id: String?, val kind: String, val expiresAt: Double?) {
        val title: String get() = kind.ifEmpty { "Usage reset" }

        fun clears(provider: String): String = when (kind) {
            "Full Reset" -> "your $provider session and weekly limits"
            "Session Reset" -> "your $provider session limit"
            "Weekly Reset" -> "your $provider weekly limit"
            else -> "your $provider usage limits"
        }

        fun daysLeft(now: ZonedDateTime): Int? = expiresAt?.let { maxOf(0, ceil((it - now.toEpochSecond()) / 86_400).toInt()) }

        fun expiry(now: ZonedDateTime, locale: Locale = Locale.getDefault()): String {
            val days = daysLeft(now) ?: return "No expiry date"
            val day = Instant.ofEpochSecond(expiresAt!!.toLong()).atZone(now.zone).toLocalDate()
            return "Expires ${shortDay(day, locale)} · " + if (days <= 1) "last day" else "$days days left"
        }
    }

    companion object {
        fun from(o: JsonObject): UsageCard? = o.string("provider")?.let { provider ->
            UsageCard(
                provider, o.string("label") ?: provider.replaceFirstChar(Char::uppercase), o.string("plan").orEmpty(),
                windows(o),
                o.strings("notes"), o.string("error"), o.obj("banked")?.let(::resets).orEmpty(),
                o.double("at").takeIf { o.string("source") in listOf("snapshot", "rollout") }, Account.from(o.obj("account")),
            )
        }

        private fun windows(o: JsonObject) =
            o.objects("windows").map { Window(it.string("label").orEmpty(), it.double("used_percent"), it.double("resets_at"), it.string("resets").orEmpty()) }

        /** One by one, as newer computers list them; an older one tells how many share a date, or only the soonest. */
        private fun resets(banked: JsonObject): List<Reset> {
            if ((banked.int("count") ?: 0) <= 0) return emptyList()
            banked.objects("items").takeIf { it.isNotEmpty() }?.let { items ->
                return items.map { Reset(it.string("id"), it.string("kind").orEmpty(), it.double("expires_at")) }
            }
            return banked.objects("resets").ifEmpty { listOf(banked) }
                .flatMap { g -> List(g.int("count") ?: 1) { Reset(null, g.string("kind").orEmpty(), g.double("expires_at")) } }
        }
    }
}

/** What Vision's models may do without asking (GET /permissions). */
data class Permissions(
    val rules: Map<Kind, List<String>>,
    val builtin: Set<String>,               // Vision's own defaults among the rules
    val claude: Map<Kind, List<String>>,    // Claude Code's own, which only its settings file changes
    val claudePath: String,
    val scouts: List<ScoutDefault> = emptyList(),
) {
    enum class Kind(val key: String) { Ask("ask"), Allow("allow"), Deny("deny") }

    /** Whether every scout does, asks before or never does something: "" leaves it to each one's leash. */
    data class ScoutDefault(val action: String, val label: String, val rule: String, val asking: String, val alone: String)

    /** What POST /permissions is sent to put a rule in one list, or with null in none: each list it changes, whole. */
    fun moving(rule: String, to: Kind?): JsonObject = Kind.entries.mapNotNull { kind ->
        val had = rules[kind].orEmpty()
        val next = had - rule + if (kind == to) listOf(rule) else emptyList()
        if (next == had) null else kind.key to next
    }.toMap().toJson() as JsonObject

    companion object {
        private fun lists(o: JsonObject?) = Kind.entries.associateWith { o?.strings(it.key).orEmpty() }

        fun from(o: JsonObject) =
            Permissions(
                lists(o), o.strings("builtin").toSet(), lists(o.obj("claude")), o.obj("claude")?.string("path").orEmpty(),
                o.objects("scouts").mapNotNull { row ->
                    val usual = row.obj("leash")
                    row.string("action")?.let {
                        ScoutDefault(it, row.string("label") ?: it, row.string("rule").orEmpty(), usual?.string("checkins").orEmpty(), usual?.string("autonomous").orEmpty())
                    }
                },
            )

        private val RULE = Regex("""([A-Z*?][A-Za-z0-9_*?]*|mcp__[A-Za-z0-9_*?]+)(\(.*\))?""")
        private val ATTEMPT = Regex("""^[A-Z][A-Za-z0-9_]*\(""")

        /** What was typed, as a rule: one, or a try at one, stays as it is for the computer to judge; anything else starts a command. */
        fun rule(typed: String): String {
            val text = typed.trim()
            if (text.isEmpty() || RULE.matches(text) || ATTEMPT.containsMatchIn(text)) return text
            val command = text.replace(Regex("""\s*(:\*|\*)$"""), "").trim()
            return if (command.isEmpty()) "" else "Bash($command:*)"
        }

        private val FILES = mapOf(
            "Edit" to ("Edit any file" to "Edit files matching"), "Write" to ("Create or overwrite any file" to "Create or overwrite files matching"),
            "Read" to ("Read any file" to "Read files matching"), "NotebookEdit" to ("Edit any notebook" to "Edit notebooks matching"),
            "Glob" to ("List files anywhere" to "List files matching"), "Grep" to ("Search inside any file" to "Search inside files matching"),
        )

        /** A rule in words: `Bash(git push:*)` is "Run commands starting with git push". */
        fun describe(rule: String): String {
            val match = Regex("""([A-Za-z0-9_*?]+)(?:\((.*)\))?""").matchEntire(rule) ?: return rule
            val tool = match.groupValues[1]
            val on = match.groupValues[2].takeIf { it.trim() !in listOf("", "*") }
            FILES[tool]?.let { (any, some) -> return if (on == null) any else "$some $on" }
            return when {
                tool == "Bash" -> {
                    val start = on?.let { Regex("""(.*?)(?::\*| \*)""").matchEntire(it) }?.groupValues?.get(1)
                    if (on == null) "Run any shell command" else if (start != null) "Run commands starting with $start" else "Run exactly $on"
                }
                tool == "WebFetch" -> if (on == null) "Fetch any web page" else if (on.startsWith("domain:")) "Fetch pages from ${on.drop(7)}" else "Fetch $on"
                tool == "WebSearch" -> "Search the web"
                tool.startsWith("mcp__") -> {
                    val parts = tool.split("__")
                    val server = parts.getOrElse(1) { "" }
                    val name = parts.getOrElse(2) { "" }
                    if (name.isEmpty() || name == "*") "Use any tool from the $server connector"
                    else "Use ${name.replace("*", "…")} from ${if (server == "*") "any connector" else server}"
                }
                else -> if (on == null) "Use $tool" else "Use $tool on $on"
            }
        }
    }
}

internal fun shortDay(day: LocalDate, locale: Locale) = "${day.month.getDisplayName(TextStyle.SHORT, locale)} ${day.dayOfMonth}"

/** How long ago or how far off a moment is: "just now", "5 min ago", "in 3 hours", "yesterday", "Oct 31". */
fun relative(seconds: Double, now: ZonedDateTime, locale: Locale = Locale.getDefault()): String {
    val at = Instant.ofEpochSecond(seconds.toLong()).atZone(now.zone)
    val minutes = ChronoUnit.MINUTES.between(now, at)
    val size = kotlin.math.abs(minutes)
    fun said(n: Long, unit: String) = if (minutes > 0) "in $n $unit" else "$n $unit ago"
    val days = ChronoUnit.DAYS.between(now.toLocalDate(), at.toLocalDate())
    return when {
        size < 1 -> "just now"
        size < 60 -> said(size, "min")
        size < 24 * 60 -> said(size / 60, if (size / 60 == 1L) "hour" else "hours")
        days == 1L -> "tomorrow"
        days == -1L -> "yesterday"
        days in 2..6 -> "in $days days"
        days in -6..-2 -> "${-days} days ago"
        else -> shortDay(at.toLocalDate(), locale) + if (at.year == now.year) "" else " ${at.year}"
    }
}
