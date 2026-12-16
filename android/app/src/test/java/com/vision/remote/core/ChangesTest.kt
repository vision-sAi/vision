package com.vision.remote.core

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The Changes sheet's data as `vision serve` sends it: by reply, and from a computer from before that. */
class ChangesTest {
    private fun parse(text: String): JsonObject = Json.parseToJsonElement(text).jsonObject

    @Test
    fun byReplyRowsKeepTheirKindTreeAndUndos() {
        val changes = Changes.from(parse("""
            {"folder": "/code", "enabled": true, "busy": false, "by": "reply", "checkpoints": [
              {"id": "t2-2", "tree": "t2", "kind": "reply", "at": 2, "text": "two", "undo": true, "rewind": true, "since": false,
               "files": [{"path": "/home/me/.config/x.toml", "outside": true, "added": 1, "removed": 1, "hunks": []}]},
              {"id": "between-t2-2", "tree": "", "kind": "between", "at": 1.5, "text": "Changed between replies", "undo": false, "rewind": false,
               "files": [{"path": "README.md", "added": 2, "removed": 0, "hunks": []}]},
              {"id": "edits-1", "tree": "", "kind": "reply", "at": 1, "text": "one", "undo": true, "rewind": false, "files": []}
            ]}
        """))
        assertTrue(changes.byReply)
        assertEquals(listOf("t2-2", "between-t2-2"), changes.changed.map { it.id })
        val (reply, between) = changes.changed
        assertEquals("t2", reply.tree)
        assertTrue(reply.undo && reply.rewind && reply.files.single().outside)
        assertTrue(between.between)
        assertFalse(between.undo || between.rewind)
    }

    @Test
    fun anOlderComputerGivesOnlyTheRewindByTheId() {
        val changes = Changes.from(parse("""
            {"folder": "/code", "enabled": true, "busy": false, "checkpoints": [
              {"id": "t1", "at": 1, "text": "one", "files": [{"path": "a.txt", "added": 1, "removed": 0, "hunks": []}]}
            ]}
        """))
        assertFalse(changes.byReply)
        val cp = changes.changed.single()
        assertEquals("t1", cp.tree)
        assertTrue(cp.rewind)
        assertFalse(cp.undo || cp.between)
    }

    @Test
    fun anUndoThatDidNotMerge() {
        val got = UndoResult.from(parse("""{"ok": false, "conflicts": ["a.txt"], "undone": [], "undo": ""}"""))
        assertFalse(got.ok)
        assertEquals(listOf("a.txt"), got.conflicts)
        assertTrue(UndoResult.from(parse("""{"ok": true, "undone": ["b.txt"], "conflicts": []}""")).ok)
    }
}
