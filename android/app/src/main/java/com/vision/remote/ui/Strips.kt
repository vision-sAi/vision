package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.AgentRow
import com.vision.remote.core.ChatGoal
import com.vision.remote.core.ChatInfo
import com.vision.remote.core.ChatsState
import com.vision.remote.core.CrewAgent
import com.vision.remote.net.VisionClient

// The one-line strips over the composer: a goal under way, and work that goes on behind the chat.

@Composable
private fun Strip(icon: ImageVector, tint: Color, title: String, note: String, edge: Color = LocalPanes.current.glassEdge, onClick: (() -> Unit)? = null, end: @Composable RowScope.() -> Unit) = Row(
    Modifier.fillMaxWidth().then(if (onClick == null) Modifier else Modifier.press(label = "Show what each one is doing", sink = 0.98f, onClick = onClick))
        .clip(CircleShape).background(LocalPanes.current.group).border(0.75.dp, edge, CircleShape).heightIn(min = 38.dp).padding(start = 16.dp, end = 6.dp),
    Arrangement.spacedBy(8.dp), Alignment.CenterVertically,
) {
    Icon(icon, null, Modifier.size(15.dp), tint = tint)
    Text(title, maxLines = 1, style = MaterialTheme.typography.labelLarge)
    Text(note, Modifier.weight(1f), MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
    end()
}

/** While a `/goal` runs: which turn it is on, what must be true, and the way out. */
@Composable
fun GoalStrip(goal: ChatGoal, onClear: () -> Unit) {
    val teal = LocalPanes.current.goal
    Strip(Icons.Target, teal, "Turn ${goal.turn} of ${goal.max}", goal.condition, teal.copy(alpha = 0.35f)) {
        Box(Modifier.press(label = "Clear goal", onClick = onClear).heightIn(min = 38.dp).padding(horizontal = 10.dp), Alignment.Center) {
            Text("Clear", color = teal, style = MaterialTheme.typography.labelLarge)
        }
    }
}

@Composable
private fun RowScope.Opens() = Icon(Icons.ChevronUp, null, Modifier.padding(end = 10.dp).size(13.dp), tint = LocalPanes.current.faint)

/** While a turn has agents at work, wherever in the chat their rows are; also a finished reply's other background work. */
@Composable
fun AgentsStrip(chat: ChatInfo, rows: List<AgentRow>, client: VisionClient) {
    val running = rows.filter { !it.done }
    val ended = rows.size - running.size
    var open by remember(chat.id) { mutableStateOf(false) }
    var last by remember(chat.id) { mutableStateOf(rows) }  // as it opened: what it shows once the turn has ended
    if (chat.busy && (chat.background.isNotEmpty() || running.isNotEmpty())) {
        val title = when {
            running.isNotEmpty() -> "${running.size} agent${if (running.size == 1) "" else "s"} running"
            rows.isNotEmpty() && "agent" in chat.background -> "Agents finished"
            else -> chat.background.replace("…", "").replaceFirstChar(Char::uppercase)
        }
        val note = if (running.size == 1 && ended == 0) running[0].label else if (running.isNotEmpty() && ended > 0) "$ended done" else ""
        Strip(Icons.Sparkles, Tint.Teal.colour, title, note, onClick = {
            last = rows
            open = true
        }) { Opens() }
    }
    if (open) AgentsSheet(chat, rows.ifEmpty { last }, client) { open = false }
}

@Composable
private fun AgentsSheet(chat: ChatInfo, opened: List<AgentRow>, client: VisionClient, onClose: () -> Unit) {
    val state by client.talk.state.collectAsStateWithLifecycle()
    // The turn over, its live rows are gone: as its bubbles have them now.
    val rows = state.liveAgents[chat.id] ?: opened.map { row ->
        state.transcripts[chat.id].orEmpty().asReversed().firstNotNullOfOrNull { m -> m.agents.firstOrNull { it.id == row.id } } ?: row
    }
    var looking by remember { mutableStateOf<AgentRow?>(null) }
    var stopping by remember { mutableStateOf(emptySet<String>()) }
    var confirming by remember { mutableStateOf(false) }
    Sheet("Agents", onClose) { close ->
        PageBody {
            for ((title, part) in listOf("Running" to rows.filter { !it.done }, "Finished" to rows.filter(AgentRow::done))) if (part.isNotEmpty()) Column {
                Heading(title)
                Group {
                    part.forEachIndexed { i, row ->
                        if (i > 0) Between(inset = false)
                        Row(Modifier.padding(horizontal = 16.dp, vertical = 5.dp), Arrangement.spacedBy(8.dp), Alignment.CenterVertically) {
                            Box(Modifier.weight(1f)) { AgentLine(row) { looking = row } }
                            if (!row.done && row.canStop) Box(
                                Modifier.press(row.id !in stopping) {
                                    stopping = stopping + row.id
                                    client.talk.stopAgent(chat.id, row.id)
                                }.size(40.dp), Alignment.Center,
                            ) {
                                if (row.id in stopping) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                                else Icon(Icons.Stop, "Stop ${row.label}", Modifier.size(26.dp), tint = LocalPanes.current.red)
                            }
                        }
                    }
                }
            }
            if (rows.isEmpty()) Nothing(chat.background.ifEmpty { "Nothing running." })
            if (chat.busy && chat.background.isNotEmpty()) Group { ActionRow("Stop everything", Icons.Stop, danger = true) { confirming = true } }
        }
        if (confirming) Confirm("Stop everything still running?", "Work they haven't finished stays as it is.", "Stop everything", onClose = { confirming = false }) {
            client.talk.stopAll(chat.id)
            close()
        }
    }
    looking?.let { AgentSheet(it, client) { looking = null } }
}

/** The chat's own agents, which go on after the reply that started them. */
@Composable
fun CrewStrip(state: ChatsState) {
    val chat = state.active ?: return
    val crew = state.crew[chat.id].orEmpty()
    var open by remember(chat.id) { mutableStateOf(false) }
    val running = crew.filter(CrewAgent::working)
    if (crew.any(CrewAgent::needsAttention)) Strip(
        Icons.Sparkles, Tint.Teal.colour, if (running.isEmpty()) "Background agents" else "${running.size} background agent${if (running.size == 1) "" else "s"}",
        running.firstOrNull()?.title.orEmpty(), onClick = { open = true },
    ) { Opens() }
    if (open) Sheet("Background agents", { open = false }) {
        PageBody {
            Group {
                crew.forEachIndexed { i, agent ->
                    if (i > 0) Between(inset = false)
                    Column(Modifier.fillMaxWidth().padding(16.dp, 11.dp), Arrangement.spacedBy(3.dp)) {
                        val quiet = MaterialTheme.colorScheme.onSurfaceVariant
                        Text(agent.title, style = MaterialTheme.typography.bodyLarge)
                        ScanText(agent.status, agent.state == "working" && !agent.queued, MaterialTheme.typography.bodyMedium, if (agent.state == "failed") LocalPanes.current.red else quiet)
                        if (agent.model.isNotEmpty()) Text(agent.model, color = LocalPanes.current.faint, style = MaterialTheme.typography.bodySmall)
                        if (agent.summary.isNotEmpty()) Text(agent.summary, style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
        }
    }
}
