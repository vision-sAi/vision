package com.vision.remote.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.AgentRow
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link

/** The agents a reply sent off, more than a few of them in one row until it is opened. A tap on one opens what it did. */
@Composable
fun Agents(rows: List<AgentRow>, client: VisionClient) = Column {
    var open by rememberSaveable { mutableStateOf(false) }
    var looking by remember { mutableStateOf<AgentRow?>(null) }
    if (rows.size > AgentRow.FOLD) {
        val going = rows.any { !it.done }
        Row(Modifier.press(sink = 0.98f) { open = !open }.heightIn(min = 40.dp), Arrangement.spacedBy(10.dp), Alignment.CenterVertically) {
            AgentMark(failed = !going && rows.any(AgentRow::failed), done = !going)
            ScanText(AgentRow.summary(rows), going, MaterialTheme.typography.bodyMedium, MaterialTheme.colorScheme.onSurface)
            Icon(if (open) Icons.ChevronUp else Icons.Down, if (open) "Show less" else "Show them", Modifier.size(13.dp), tint = LocalPanes.current.faint)
        }
    }
    if (open || rows.size <= AgentRow.FOLD) for (row in rows) AgentLine(row) { looking = row }
    looking?.let { AgentSheet(it, client) { looking = null } }
}

@Composable
private fun AgentMark(failed: Boolean, done: Boolean) = Icon(
    if (failed) Icons.Failed else if (done) Icons.Done else Icons.Sparkles, if (failed) "Failed" else if (done) "Done" else "Working",
    Modifier.size(18.dp), tint = if (failed) LocalPanes.current.red else if (done) LocalPanes.current.green else MaterialTheme.colorScheme.onSurfaceVariant,
)

/** What one was asked, and who is on it, what it is doing or what it took. */
@Composable
private fun AgentLine(row: AgentRow, onOpen: (() -> Unit)? = null) = Row(
    Modifier.fillMaxWidth().then(if (onOpen == null) Modifier else Modifier.press(label = "Open its task and result", sink = 0.98f, onClick = onOpen)).padding(vertical = 5.dp),
    Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
) {
    AgentMark(row.failed, row.done)
    Column(Modifier.weight(1f)) {
        ScanText(row.label.ifEmpty { row.kind }, !row.done, MaterialTheme.typography.bodyMedium, MaterialTheme.colorScheme.onSurface)
        val under = if (row.done || row.step.isEmpty()) row.about else listOf(row.model, row.step).filter(String::isNotEmpty).joinToString(" · ")
        if (under.isNotEmpty()) Text(
            under, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis, color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
    if (onOpen != null) Icon(Icons.Right, null, Modifier.size(14.dp), tint = LocalPanes.current.faint)
}

/** One agent's task, every step it took and what came of it, followed while it works. */
@Composable
private fun AgentSheet(opened: AgentRow, client: VisionClient, onClose: () -> Unit) {
    val state by client.talk.state.collectAsStateWithLifecycle()
    val status by client.status.collectAsStateWithLifecycle()
    val row = state.messages.asReversed().firstNotNullOfOrNull { message -> message.agents.firstOrNull { it.id == opened.id } } ?: opened
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Sheet("Agent", onClose) {
        PageBody {
            Group(Modifier.padding(top = 4.dp)) { Column(Modifier.padding(16.dp, 8.dp)) { AgentLine(row) } }
            if (!row.done && status.link != Link.Online) Note("Reconnecting. Its steps go on here once connected.")
            Part("Task") { Text(row.prompt.ifEmpty { row.label }, style = MaterialTheme.typography.bodyMedium) }
            Part("Activity") {
                if (row.steps.isEmpty()) Text(if (row.done) "No activity was recorded for this agent." else "Waiting for activity…", color = quiet, style = MaterialTheme.typography.bodyMedium)
                else Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    row.steps.forEachIndexed { i, step ->
                        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            Text("${i + 1}", Modifier.widthIn(min = 20.dp), LocalPanes.current.faint, textAlign = TextAlign.End, style = MaterialTheme.typography.bodySmall)
                            Column {
                                Text(step.tool, style = MaterialTheme.typography.labelLarge)
                                if (step.detail.isNotEmpty()) Text(step.detail, color = quiet, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                }
            }
            val result = (listOf(row.summary) + row.details).filter(String::isNotEmpty)
            if (row.done || result.isNotEmpty()) Part("Result") {
                if (result.isEmpty()) Text("No result was recorded for this agent.", color = quiet, style = MaterialTheme.typography.bodyMedium)
                else Column(verticalArrangement = Arrangement.spacedBy(8.dp)) { for (text in result) Markdown(text) }
            }
        }
    }
}

@Composable
private fun Part(title: String, content: @Composable () -> Unit) = Column {
    Heading(title)
    Group { SelectionContainer(Modifier.fillMaxWidth().padding(16.dp, 13.dp)) { content() } }
}
