package com.vision.remote.core

/** Cuts a reply into whole sentences to say while the rest is still being written. */
class SentenceCutter {
    private var said = 0

    /** What can be said now of `reply`, which only grows; `over`: there is no more of it, so the rest goes too. */
    fun take(reply: String, over: Boolean = false): String? {
        val rest = reply.drop(said)
        val end = if (over) rest.length else {
            val last = rest.indices.toList().dropLast(1).lastOrNull { rest[it] in ".!?\n" && rest[it + 1].isWhitespace() || rest[it] == '\n' } ?: return null
            if (last < 11 && '\n' !in rest.take(last + 1)) return null  // "Hi." alone, and then a pause, sounds wrong
            last + 1
        }
        said += end
        return plain(rest.take(end)).ifEmpty { null }
    }

    companion object {
        /** Markdown as it would be read out: no code, pictures, addresses, stars or list marks. */
        fun plain(text: String): String = text
            .replace(Regex("```[\\s\\S]*?(```|$)"), " ")
            .replace(Regex("!\\[[^\\]]*]\\([^)]+\\)"), "")
            .replace(Regex("\\[([^\\]]+)]\\([^)]+\\)"), "$1")
            .replace(Regex("https?://\\S+"), "")
            .replace(Regex("(?m)^\\s*(#+|[-*•]|\\d+\\.)\\s+"), "")
            .replace(Regex("[*_`#>|]"), "")
            .trim()
    }
}
