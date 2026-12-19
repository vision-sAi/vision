package com.vision.remote.core

/** Dictated words, a space apart from the characters they land between (null: the start or the end of the message). */
fun spaced(words: String, before: Char?, after: Char?): String {
    val lead = if (before == null || before.isWhitespace()) "" else " "
    val tail = if (after == null || after.isWhitespace() || after in ".,;:!?)]}…") "" else " "
    return lead + words + tail
}
