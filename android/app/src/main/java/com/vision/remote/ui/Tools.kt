package com.vision.remote.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.vision.remote.core.DiffHunk
import com.vision.remote.core.ToolRow

/** The reply's own calls: each edit with its diff, and what ran between them folded to a line. */
@Composable
fun Tools(rows: List<ToolRow>) = Column(Modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp)) {
    for (group in remember(rows) { ToolRow.groups(rows) }) if (group[0].isEdit) Edit(group[0]) else Calls(group)
}

fun icon(row: ToolRow): ImageVector = when (row.name) {
    "Read" -> Icons.File
    "Edit", "MultiEdit", "NotebookEdit" -> Icons.Edit
    "Write" -> Icons.NewFile
    "Bash" -> Icons.Terminal
    "Grep", "Glob", "ToolSearch" -> Icons.Search
    "WebSearch" -> Icons.Globe
    "WebFetch" -> Icons.Compass
    "Agent", "Task" -> Icons.People
    else -> Icons.Wrench
}

/** A run of calls in one line. A tap opens them; a single call opens on what it did. */
@Composable
private fun Calls(rows: List<ToolRow>) {
    var open by remember { mutableStateOf(false) }
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val running = rows.lastOrNull { !it.done }
    Row(
        Modifier.press(label = "Show what it did", sink = 0.98f) { open = true }.padding(vertical = 4.dp), Arrangement.spacedBy(9.dp), Alignment.CenterVertically,
    ) {
        val failed = rows.any { it.isError } && running == null
        Icon(if (failed) Icons.Alert else icon(running ?: rows.last()), null, Modifier.size(17.dp), tint = if (failed) LocalPanes.current.red else quiet)
        ScanText(
            running?.line ?: rows.singleOrNull()?.line ?: ToolRow.summary(rows), running != null && !running.waitsOnUser,
            MaterialTheme.typography.bodyMedium, quiet, Modifier.weight(1f, fill = false),
        )
        Icon(Icons.Right, null, Modifier.size(14.dp), tint = LocalPanes.current.faint)
    }
    if (open) CallsSheet(rows) { open = false }
}

@Composable
private fun Edit(row: ToolRow) {
    var open by remember { mutableStateOf(false) }
    val panes = LocalPanes.current
    Column(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp)) {
        Row(
            Modifier.press(label = "Show the edit", sink = 0.98f) { open = true }.padding(vertical = 4.dp), Arrangement.spacedBy(9.dp), Alignment.CenterVertically,
        ) {
            val quiet = MaterialTheme.colorScheme.onSurfaceVariant
            Icon(if (row.isError) Icons.Alert else icon(row), null, Modifier.size(17.dp), tint = if (row.isError) panes.red else quiet)
            ScanText(row.line, !row.done, MaterialTheme.typography.bodyMedium, quiet, Modifier.weight(1f, fill = false))
            if (row.diff.isNotEmpty()) {
                val lines = row.diff.flatMap(DiffHunk::lines)
                Text("+${lines.count { it.startsWith("+") }}", color = panes.green, style = MaterialTheme.typography.bodySmall)
                Text("−${lines.count { it.startsWith("-") }}", color = panes.red, style = MaterialTheme.typography.bodySmall)
            }
        }
        if (row.diff.isNotEmpty()) Diff(row.diff, short = true)
    }
    if (open) CallsSheet(listOf(row)) { open = false }
}

/** The calls of one line, then one of them at a time: what it was given and what came back. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun CallsSheet(rows: List<ToolRow>, onClose: () -> Unit) {
    var shown by rememberSaveable { mutableStateOf(rows.singleOrNull()?.id) }
    ModalBottomSheet(onClose, containerColor = LocalPanes.current.sheet) {
        val row = rows.firstOrNull { it.id == shown }
        BackHandler(row != null && rows.size > 1) { shown = null }
        Column(
            Modifier.fillMaxWidth().heightIn(min = 220.dp).verticalScroll(remember(shown) { ScrollState(0) })
                .padding(horizontal = 16.dp).padding(bottom = 20.dp).navigationBarsPadding(),
            Arrangement.spacedBy(14.dp),
        ) {
            if (row != null) {
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    if (rows.size > 1) Icon(Icons.Back, "All of them", Modifier.press { shown = null }.size(30.dp).padding(4.dp), tint = MaterialTheme.colorScheme.primary)
                    Text(row.name.ifEmpty { "Tool" }, style = MaterialTheme.typography.titleMedium)
                }
                Call(row)
            } else {
                Text(ToolRow.summary(rows), Modifier.padding(horizontal = 4.dp), style = MaterialTheme.typography.titleMedium)
                Column(Modifier.clip(RoundedCornerShape(22.dp)).background(LocalPanes.current.group)) {
                    for (call in rows) CallRow(call) { shown = call.id }
                }
            }
        }
    }
}

@Composable
private fun CallRow(row: ToolRow, onClick: () -> Unit) = Row(
    Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onClick).padding(horizontal = 16.dp, vertical = 11.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Icon(if (row.isError) Icons.Alert else icon(row), if (row.isError) "Failed" else null, Modifier.size(18.dp), tint = if (row.isError) LocalPanes.current.red else quiet)
    Column(Modifier.weight(1f)) {
        ScanText(row.verb, !row.done && !row.waitsOnUser, MaterialTheme.typography.bodyMedium, MaterialTheme.colorScheme.onSurface)
        if (row.subject.isNotEmpty()) Text(row.subject, color = quiet, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.MiddleEllipsis)
        // What it has printed so far, where the model's CLI tells.
        val latest = if (row.done) null else row.output.lineSequence().lastOrNull(String::isNotBlank)
        if (latest != null) Text(latest.trim(), color = quiet, style = mono.copy(fontSize = 12.sp), maxLines = 2, overflow = TextOverflow.Ellipsis)
    }
    Icon(Icons.Right, null, Modifier.size(14.dp), tint = LocalPanes.current.faint)
}

@Composable
private fun Call(row: ToolRow) {
    val fields = row.input.filterNot { row.diff.isNotEmpty() && it.key in setOf("old_string", "new_string", "content") }
    if (fields.isEmpty() && row.detail.isNotEmpty()) CodeBlock(row.detail)
    for (field in fields) Labelled(field.label) { CodeBlock(field.value) }
    if (row.diff.isNotEmpty()) Labelled("Changes") { Diff(row.diff, short = false) }
    if (row.output.isNotBlank()) Labelled(if (row.isError) "Failed with" else "Output") { CodeBlock(row.output.trimEnd()) }
    else if (!row.done) Text("Still running…", color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun Labelled(label: String, content: @Composable () -> Unit) = Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
    Text(label, Modifier.padding(horizontal = 4.dp), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    content()
}

private class DiffLine(val number: Int, val text: String) {
    val sign get() = text.firstOrNull() ?: ' '
}

/** Every line with its number in the file it is in now, or was; null between hunks. */
private fun numbered(hunks: List<DiffHunk>): List<DiffLine?> = buildList {
    hunks.forEachIndexed { i, hunk ->
        if (i > 0) add(null)
        var old = hunk.old
        var new = hunk.new
        for (line in hunk.lines) add(
            when (line.firstOrNull()) {
                '-' -> DiffLine(if (hunk.old > 0) old++ else 0, line)
                '+' -> DiffLine(if (hunk.new > 0) new++ else 0, line)
                else -> DiffLine(if (hunk.new > 0) new++ else 0, line).also { old++ }
            }
        )
    }
}

private const val FEW = 12

@Composable
fun Diff(hunks: List<DiffHunk>, short: Boolean) {
    val lines = remember(hunks) { numbered(hunks) }
    var all by rememberSaveable { mutableStateOf(false) }
    val shown = if (short && !all && lines.size > FEW + 2) lines.take(FEW) else lines
    val digits = lines.maxOf { it?.number ?: 0 }.let { if (it == 0) 0 else it.toString().length }
    val panes = LocalPanes.current
    val style = mono.copy(fontSize = 12.sp, lineHeight = 18.sp)
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(panes.fill)) {
        BoxWithConstraints {
            // Every line as wide as the widest, or the card: the colours run right across.
            val card = maxWidth
            Column(Modifier.horizontalScroll(rememberScrollState()).width(IntrinsicSize.Max).widthIn(min = card).padding(vertical = 8.dp)) {
                for (line in shown) {
                    if (line == null) {
                        Text("⋯", Modifier.padding(horizontal = 12.dp), color = panes.faint, style = style)
                        continue
                    }
                    val ink = when (line.sign) { '+' -> panes.green; '-' -> panes.red; else -> null }
                    Text(
                        buildAnnotatedString {
                            withStyle(SpanStyle(color = ink ?: panes.faint)) {
                                if (digits > 0) append("${line.number} ".padStart(digits + 1))
                                append("${line.sign}  ")
                            }
                            append(line.text.drop(1).replace("\t", "    "))
                        },
                        Modifier.fillMaxWidth().background(ink?.copy(alpha = 0.16f) ?: Color.Transparent).padding(horizontal = 12.dp),
                        softWrap = false, style = style,
                    )
                }
            }
        }
        if (shown.size < lines.size) Box(Modifier.fillMaxWidth().press { all = true }.padding(vertical = 9.dp), Alignment.Center) {
            Text("Show all ${lines.size} lines", color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.labelLarge)
        }
    }
}
