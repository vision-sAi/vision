package com.vision.remote.phone

import com.vision.remote.core.double
import com.vision.remote.core.string
import java.io.IOException
import kotlinx.serialization.json.JsonObject

/** What the computer asks of the phone (`vision phone …`, vision/phoneactions.py), done as a model on the phone has it done. */
class Remote(private val actions: Actions, private val inFront: () -> Boolean) {
    /** What was done, in words; an [IOException] says why it wasn't. */
    fun run(action: String, args: JsonObject): String {
        fun words(key: String) = args.string(key).orEmpty().trim()
        if (action !in CAN) throw IOException("This phone's Vision can't do that.")
        // Android drops what an app behind another one tries to open, without a word.
        if (action != "music" && !inFront()) throw IOException("The phone is locked or in another app, and Vision can only do that while it is on the screen.")
        return when (action) {
            "play" -> actions.play(words("query").ifEmpty { throw IOException("Say what to play.") }, words("app"))
            "music" -> actions.music(words("control"))
            "timer" -> actions.timer(args.double("minutes") ?: 0.0, words("label"))
            "alarm" -> actions.alarm(words("time"), words("label"))
            else -> actions.open(words("name"))
        }
    }

    companion object {
        /** The actions, as the computer names them. Not reminders, the calendar or where the phone is: those would leave it. */
        val CAN = listOf("play", "music", "timer", "alarm", "open")
    }
}
