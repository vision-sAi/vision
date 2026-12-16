package com.vision.remote.core

import kotlinx.serialization.json.JsonObject

// The Changes sheet's data (GET /chats/{id}/changes?by=reply): the computer records the chat's folder before and after
// each reply, and the files a reply's edit tools change outside it, so each row is what that one reply changed; rows of
// kind "between" are what changed while no reply ran. POST /chats/{id}/undo {checkpoint: id} takes back just that reply;
// POST /chats/{id}/rewind {checkpoint: tree} puts the whole folder back. A computer from before ?by=reply answers with
// what has changed since each message (`byReply` false), and only the rewind.

/** The chat's rows, newest first; `busy` while it replies (Undo waits), `enabled` unless checkpoints are off. */
data class Changes(val folder: String, val enabled: Boolean, val busy: Boolean, val byReply: Boolean, val checkpoints: List<Checkpoint>) {
    /** The ones with something to show: files changed, or why they couldn't be read. */
    val changed: List<Checkpoint> get() = checkpoints.filter { it.files.isNotEmpty() || it.error.isNotEmpty() }

    /**
     * One reply's row: `id` is what …/undo takes (and, from an older computer, what …/rewind takes), `tree` what …/rewind
     * takes, `text` the message that started it. `kind` "between" for what changed between replies (no Undo), "undo" or
     * "rewind" for the record of one; `since` when it shows everything since (from before ends were recorded).
     */
    data class Checkpoint(
        val id: String, val at: Double, val text: String, val files: List<File>, val truncated: Boolean, val error: String,
        val kind: String = "reply", val tree: String = id, val since: Boolean = false, val undo: Boolean = false, val rewind: Boolean = true,
    ) {
        val added: Int get() = files.sumOf { it.added }
        val removed: Int get() = files.sumOf { it.removed }
        val between: Boolean get() = kind == "between"
    }

    /** `outside`: a file outside the chat's folder, recorded from the edit tool that changed it. */
    data class File(val path: String, val added: Int, val removed: Int, val hunks: List<DiffHunk>, val outside: Boolean = false)

    companion object {
        fun from(o: JsonObject): Changes {
            val byReply = o.string("by") == "reply"
            return Changes(
                o.string("folder").orEmpty(), o.bool("enabled") ?: true, o.bool("busy") ?: false, byReply,
                o.objects("checkpoints").mapNotNull { cp ->
                    val id = cp.string("id")?.takeIf(String::isNotEmpty) ?: return@mapNotNull null
                    Checkpoint(
                        id, cp.double("at") ?: 0.0, cp.string("text").orEmpty(),
                        cp.objects("files").mapNotNull { f ->
                            f.string("path")?.let { path ->
                                File(
                                    path, f.int("added") ?: 0, f.int("removed") ?: 0,
                                    f.objects("hunks").map { DiffHunk(it.int("old") ?: 0, it.int("new") ?: 0, it.strings("lines")) },
                                    f.bool("outside") ?: false,
                                )
                            }
                        },
                        cp.bool("truncated") ?: false, cp.string("error").orEmpty(),
                        kind = cp.string("kind") ?: "reply",
                        tree = if (byReply) cp.string("tree").orEmpty() else id,
                        since = cp.bool("since") ?: false,
                        undo = byReply && (cp.bool("undo") ?: false),
                        rewind = if (byReply) cp.bool("rewind") ?: false else true,
                    )
                },
            )
        }
    }
}

/** What an Undo of one reply did: `ok` false when files changed since don't merge (`conflicts`), with nothing touched. */
data class UndoResult(val ok: Boolean, val undone: List<String>, val conflicts: List<String>) {
    companion object {
        fun from(o: JsonObject) = UndoResult(o.bool("ok") ?: true, o.strings("undone"), o.strings("conflicts"))
    }
}
