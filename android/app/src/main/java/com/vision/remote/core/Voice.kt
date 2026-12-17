package com.vision.remote.core

import kotlinx.serialization.json.JsonObject

/** Whether the computer has its voice, could have it, or is being given it (vision/voicesetup.py). */
data class VoiceSetup(
    val state: String,                   // ready, offered, unavailable, installing, restarting or failed
    val hardware: String = "",           // what the voice would run on
    val download: String = "",
    val warnings: List<String> = emptyList(),
    val reason: String = "",             // unavailable: why
    val error: String = "",              // failed: how
    val step: String = "",               // installing: one of STEPS
    val detail: String = "",
    val fetched: Double = 0.0,           // bytes of the speech models so far
    val elapsed: Double = 0.0,           // seconds
) {
    val underway: Boolean get() = state == "installing" || state == "restarting"

    /** Where it is in [STEPS]; past the last of them once only the restart is left. */
    val at: Int get() = if (state == "restarting") STEPS.size else STEPS.indexOfFirst { it.first == step }.coerceAtLeast(0)

    /** A few words for the row in Settings. */
    val summary: String
        get() = when (state) {
            "installing" -> STEPS.firstOrNull { it.first == step }?.second ?: "Setting up"
            "restarting" -> "Vision is restarting"
            "failed" -> "Didn't finish"
            "unavailable" -> "Not on this computer"
            "ready" -> "Ready"
            else -> "Talk to Vision and hear it answer"
        }

    val doing: String
        get() = if (fetched > 5e7) "${(fetched / 1e8).toInt() / 10.0} GB of speech models so far" else detail.ifEmpty { "Starting…" }

    companion object {
        val STEPS = listOf(
            "packages" to "Installing the voice's packages",
            "models" to "Downloading the speech models",
            "voice" to "Making Vision's voice",
            "ears" to "Getting speech recognition ready",
        )

        fun from(o: JsonObject): VoiceSetup? = o.string("state")?.ifEmpty { null }?.let {
            VoiceSetup(
                it, o.string("hardware").orEmpty(), o.string("download").orEmpty(), o.strings("warnings"), o.string("reason").orEmpty(),
                o.string("error").orEmpty(), o.string("step").orEmpty(), o.string("detail").orEmpty(), o.double("fetched") ?: 0.0, o.double("elapsed_s") ?: 0.0,
            )
        }
    }
}

/** The voices made on the computer, and the one Vision speaks in. */
data class Voices(val now: String, val all: List<Voice>) {
    data class Voice(val id: String, val note: String, val hasSample: Boolean) {
        val name: String get() = id.replaceFirstChar(Char::uppercase)
    }

    companion object {
        fun from(o: JsonObject) = Voices(
            o.string("voice").orEmpty(),
            o.objects("voices").mapNotNull { v -> v.string("id")?.let { Voice(it, v.string("note").orEmpty(), v.bool("sample") ?: false) } },
        )
    }
}

/** What the computer runs for speech, in its own words, and what is wrong with it. */
data class SpeechStatus(val rows: List<Row>, val problems: List<String>) {
    data class Row(val label: String, val value: String, val state: String)  // ready, loading, failed or off

    val loading: Boolean get() = rows.any { it.state == "loading" }

    companion object {
        /** From GET /health. */
        fun from(health: JsonObject): SpeechStatus {
            val status = health.obj("status")
            return SpeechStatus(
                status?.objects("rows").orEmpty().mapNotNull { r -> r.string("label")?.let { Row(it, r.string("value").orEmpty(), r.string("state").orEmpty()) } },
                status?.strings("problems").orEmpty(),
            )
        }
    }
}

/** What the computer is getting ready for a call (its `voice_loading` frames): the voice, or speech recognition. */
data class VoiceLoading(val part: String, val name: String, val stage: String, val error: String) {
    private val ears: Boolean get() = part == "ears"

    /** "Loading speech recognition (turbo)…"; null once it has it, or couldn't. */
    val line: String?
        get() {
            val doing = when (stage) { "loading" -> "Loading"; "warming" -> "Warming up"; else -> return null }
            return "$doing ${if (ears) "speech recognition" else "voice"}${if (name.isEmpty()) "" else " ($name)"}…"
        }

    /** Why it couldn't; null unless it tried and failed. */
    val problem: String?
        get() = if (stage != "failed") null else "${if (ears) "Speech recognition" else "The voice"} didn't load: ${error.ifEmpty { "unknown error" }}"

    companion object {
        fun from(o: JsonObject?): VoiceLoading? = o?.string("stage")?.let { VoiceLoading(o.string("part").orEmpty(), o.string("name").orEmpty(), it, o.string("error").orEmpty()) }
    }
}
