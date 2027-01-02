package com.vision.remote.core

import kotlinx.serialization.json.JsonObject
import java.time.Instant
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.format.TextStyle
import java.time.temporal.ChronoUnit
import java.util.Locale

// What the computer lists when asked, beside the chats themselves.

/** A folder on the computer: where it is, and the path to show for it (home written as ~). */
data class Place(val path: String, val label: String)

/** One folder and what is in it (GET /folders). */
data class FolderListing(
    val here: Place,
    val parent: String,         // "" at the top
    val folders: List<Place>,   // labelled by their names alone
    val recent: List<Place>,    // only where the picker starts: the default folder and where work has been
    val more: Int,              // subfolders left out of a very large folder
) {
    companion object {
        private fun places(from: List<JsonObject>, name: String) =
            from.mapNotNull { o -> o.string("path")?.let { Place(it, o.string(name) ?: it) } }

        fun from(o: JsonObject): FolderListing? = o.string("path")?.let { path ->
            FolderListing(
                Place(path, o.string("label") ?: path), o.string("parent").orEmpty(), places(o.objects("folders"), "name"),
                places(o.objects("recent"), "label"), o.int("more") ?: 0,
            )
        }
    }
}

/** An earlier conversation, with any provider (GET /sessions). */
data class SavedChat(
    val id: String, val provider: String, private val rawTitle: String, val brain: String,
    val updated: Double?,   // seconds; absent from an older computer, which tells only its `age`
    val age: String, val open: Boolean,
    val machine: String? = null, val machineName: String = "",  // the paired computer it is on, where several are asked
) {
    /** Told apart from every other one, the same conversation synced to another computer included. */
    val key: String get() = "$machine:$provider:$id"

    val hasAttachment: Boolean get() = "[Attached" in rawTitle

    /**
     * One begun with a photo is titled "[Attached image: /long/path…]" on the computer: the words with it, wherever the tag
     * sits ("why [Attached image: C:\…]" too, and one cut off by the title's length without its closing bracket), else what it was.
     */
    val title: String
        get() {
            if (!hasAttachment) return rawTitle.ifEmpty { "Untitled" }
            var rest = rawTitle
            while (true) {
                val start = rest.indexOf("[Attached").takeIf { it >= 0 } ?: break
                val end = rest.indexOf(']', start).let { if (it < 0) rest.length else it + 1 }
                rest = rest.replaceRange(start, end, " ")
            }
            val words = rest.split(Regex("\\s+")).filter(String::isNotEmpty).joinToString(" ")
            return words.ifEmpty { if (rawTitle.startsWith("[Attached file")) "File" else "Photo" }
        }

    /** The time for today and yesterday, the weekday within the week, the date beyond. */
    fun stamp(now: ZonedDateTime, locale: Locale = Locale.getDefault()): String {
        val at = moment(now.zone) ?: return age
        val days = ChronoUnit.DAYS.between(at.toLocalDate(), now.toLocalDate())
        return when {
            days < 2 -> at.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withLocale(locale))
            days < 7 -> at.dayOfWeek.getDisplayName(TextStyle.FULL, locale)
            else -> "${at.month.getDisplayName(TextStyle.SHORT, locale)} ${at.dayOfMonth}"
        }
    }

    private fun moment(zone: ZoneId) = updated?.let { Instant.ofEpochMilli((it * 1000).toLong()).atZone(zone) }

    companion object {
        fun from(o: JsonObject): SavedChat? = o.string("id")?.let { id ->
            val provider = o.string("provider").orEmpty()
            val brain = listOfNotNull(o.string("model"), o.string("effort")).filter(String::isNotEmpty).joinToString(" ")
            SavedChat(
                id, provider, o.string("title").orEmpty(), brain.ifEmpty { provider.replaceFirstChar(Char::uppercase) },
                o.double("updated"), o.string("age").orEmpty(), o.bool("current") ?: false,
            )
        }

        /** Newest first under Today, Yesterday, Previous 7 days, Previous 30 days, then month by month. */
        fun grouped(chats: List<SavedChat>, now: ZonedDateTime, locale: Locale = Locale.getDefault()): List<Pair<String, List<SavedChat>>> =
            chats.sortedByDescending { it.updated ?: 0.0 }.groupBy { chat ->
                val at = chat.moment(now.zone) ?: return@groupBy ""
                val days = ChronoUnit.DAYS.between(at.toLocalDate(), now.toLocalDate())
                val month = at.month.getDisplayName(TextStyle.FULL_STANDALONE, locale)
                when {
                    days < 1 -> "Today"
                    days < 2 -> "Yesterday"
                    days < 7 -> "Previous 7 days"
                    days < 30 -> "Previous 30 days"
                    at.year == now.year -> month
                    else -> "$month ${at.year}"
                }
            }.toList()
    }
}

/** A conversation that holds the words searched for (GET /search): an open chat, or a saved one when `chat` is empty. */
data class SearchHit(
    val chat: String, val role: String, val snippet: String, val title: String = "", val provider: String = "", val session: String = "",
    val ref: String? = null,  // which message, for the computer to find it again; absent from an older one
    val model: String = "",
) {
    val inTitle: Boolean get() = role == "title"
    val key: String get() = chat.ifEmpty { "$provider:$session" }
    /** Whose words they are. */
    val who: String get() = when (role) { "title" -> "Conversation title"; "user" -> "You"; "assistant" -> "Vision"; else -> "Note" }

    companion object {
        fun from(o: JsonObject): SearchHit? {
            val hit = SearchHit(
                o.string("chat").orEmpty(), o.string("role").orEmpty(), o.string("snippet").orEmpty(), o.string("title").orEmpty(),
                o.string("provider").orEmpty(), o.string("session_id").orEmpty(), o.string("ref"), o.string("model").orEmpty(),
            )
            return hit.takeIf { it.chat.isNotEmpty() || (it.session.isNotEmpty() && it.provider.isNotEmpty()) }
        }
    }
}

/** The newest message holding every word of `query`, the way the computer searches; -1 when none here does. */
fun List<Message>.lastHolding(query: String): Int {
    val words = query.lowercase().split(Regex("\\s+")).filter(String::isNotEmpty)
    return if (words.isEmpty()) -1 else indexOfLast { m -> m.text.lowercase().let { text -> words.all(text::contains) } }
}

/** The last two things you said in a chat and what came back, for a look at it without opening it. */
fun List<Message>.lastExchanges(): List<Message> {
    val said = filter { it.role != Role.Note && it.text.isNotBlank() }
    val asked = said.indices.filter { said[it].role == Role.User }
    return said.drop(asked.takeLast(2).firstOrNull() ?: 0).takeLast(6)
}

/** A folder by its own name ("src", "~" for home), for a row with no room for its whole path; null when there is none to say. */
fun folderName(folder: String): String? = folder.trimEnd('/', '\\').let { if (it.isEmpty()) folder.ifEmpty { null } else Message.baseName(it) }

/** How far into a video, or how long it is: "0:07", "1:02:03". */
fun playTime(ms: Int): String {
    val seconds = ms / 1000
    val rest = "${(seconds / 60 % 60).toString().padStart(if (seconds >= 3600) 2 else 1, '0')}:${(seconds % 60).toString().padStart(2, '0')}"
    return if (seconds >= 3600) "${seconds / 3600}:$rest" else rest
}
