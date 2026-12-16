package com.vision.remote.core

import kotlinx.serialization.json.JsonObject

// The Changes sheet's data (GET /chats/{id}/changes): before each turn the computer records the chat's folder, and
// each such checkpoint lists what has changed in the folder since. POST /chats/{id}/rewind {checkpoint: id} puts it back.

/** The chat's checkpoints, newest first; `busy` while it replies (Undo waits), `enabled` unless checkpoints are off. */
data class Changes(val folder: String, val enabled: Boolean, val busy: Boolean, val checkpoints: List<Checkpoint>) {
    /** The ones with something to show: files changed since, or why they couldn't be read. */
    val changed: List<Checkpoint> get() = checkpoints.filter { it.files.isNotEmpty() || it.error.isNotEmpty() }

    /** One message's checkpoint: `id` is the tree the rewind takes, `text` the message that started the turn. */
    data class Checkpoint(val id: String, val at: Double, val text: String, val files: List<File>, val truncated: Boolean, val error: String) {
        val added: Int get() = files.sumOf { it.added }
        val removed: Int get() = files.sumOf { it.removed }
    }

    data class File(val path: String, val added: Int, val removed: Int, val hunks: List<DiffHunk>)

    companion object {
        fun from(o: JsonObject) = Changes(
            o.string("folder").orEmpty(), o.bool("enabled") ?: true, o.bool("busy") ?: false,
            o.objects("checkpoints").mapNotNull { cp ->
                val id = cp.string("id")?.takeIf(String::isNotEmpty) ?: return@mapNotNull null
                Checkpoint(
                    id, cp.double("at") ?: 0.0, cp.string("text").orEmpty(),
                    cp.objects("files").mapNotNull { f ->
                        f.string("path")?.let { path ->
                            File(path, f.int("added") ?: 0, f.int("removed") ?: 0, f.objects("hunks").map { DiffHunk(it.int("old") ?: 0, it.int("new") ?: 0, it.strings("lines")) })
                        }
                    },
                    cp.bool("truncated") ?: false, cp.string("error").orEmpty(),
                )
            },
        )
    }
}
