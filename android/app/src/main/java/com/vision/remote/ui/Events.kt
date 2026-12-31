package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Project
import com.vision.remote.core.ScoutEvent
import com.vision.remote.core.Trigger
import com.vision.remote.net.VisionClient
import java.time.ZonedDateTime

// Strangers can write what these show (core/Events.kt): every string of theirs goes into a Text as the String it is.
// Never Markdown, coded(), an AnnotatedString, a picture, or a SelectionContainer, whose menu offers to open links.

/** Something that woke the scout: what it found, what it needs from you, and what to do about it. `scout` null: it was retired since. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun EventCard(event: ScoutEvent, client: VisionClient, scout: Project?) {
    val doer = rememberDoer(client)
    var looking by remember(event.id) { mutableStateOf(false) }
    val panes = LocalPanes.current
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val (icon, colour) = when (event.state) {
        "needs" -> Icons.Alert to if (event.alarm) panes.red else panes.waiting
        "looking" -> Icons.Search to panes.working
        "working" -> Icons.Sparkles to panes.working
        "back" -> Icons.Done to panes.green
        else -> Icons.Bell to panes.faint
    }
    val shape = RoundedCornerShape(16.dp)
    val now = ZonedDateTime.now()
    Column(
        Modifier.fillMaxWidth().alpha(if (event.state == "dismissed") 0.55f else 1f).clip(shape).background(colour.copy(alpha = 0.07f))
            .border(1.dp, colour.copy(alpha = colour.alpha * 0.35f), shape).padding(14.dp),
        Arrangement.spacedBy(8.dp),
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(7.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, null, Modifier.size(16.dp), tint = colour)
            Text(event.title, Modifier.weight(1f), quiet, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
            Text(event.about(now), color = panes.faint, maxLines = 1, style = MaterialTheme.typography.labelSmall)
        }
        if (event.headline.isNotEmpty()) Text(event.headline, style = MaterialTheme.typography.titleSmall)
        for (line in event.found) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("•", color = quiet, style = MaterialTheme.typography.bodyMedium)
            Text(line, style = MaterialTheme.typography.bodyMedium)
        }
        if (event.needsUser.isNotEmpty()) Column {
            Text("Needs you", color = if (event.waits) panes.waiting else quiet, style = MaterialTheme.typography.labelMedium)
            Text(event.needsUser, style = MaterialTheme.typography.bodyMedium)
        }
        if (event.suggest.isNotEmpty()) Text(event.suggest, color = quiet, style = MaterialTheme.typography.bodyMedium)
        if (event.why.isNotEmpty()) Text(event.why.replaceFirstChar(Char::uppercase), color = quiet, style = MaterialTheme.typography.labelSmall)
        val standing = event.standing(scout?.name ?: "Your scout", now)
        if (standing.isNotEmpty()) Text(standing, color = if (event.state == "back") panes.green else quiet, style = MaterialTheme.typography.labelMedium)
        if (scout != null && event.state != "looking") FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (event.waits) {
                Chip("Have ${scout.name} work on it", true, !doer.busy) { doer.run { client.workOnEvent(scout.id, event.id) } }
                Chip("Dismiss", false, !doer.busy) { doer.run { client.dismissEvent(scout.id, event.id) } }
                if (event.trigger.isNotEmpty()) Chip("Pause this trigger", false, !doer.busy) {
                    doer.run {
                        client.setTrigger(scout.id, event.trigger, false)
                        client.toast("Paused. It's under Wakes up when on ${scout.name}'s page.")
                    }
                }
            }
            Chip("Details", false) { looking = true }
        }
    }
    if (looking && scout != null) EventDetails(client, scout.id, event) { looking = false }
}

/** What came in, as it came. */
@Composable
private fun EventDetails(client: VisionClient, project: String, event: ScoutEvent, onClose: () -> Unit) = Sheet("Details", onClose) {
    val load = rememberLoad(client, project, event.id) { client.eventDetails(project, event.id) }
    Loaded(load) { events ->
        if (events.isEmpty()) return@Loaded Nothing("No details", "Nothing more was kept about this one.")
        PageBody {
            Note("What came in, word for word. Others may have written it.")
            for (one in events) Group {
                Column(Modifier.padding(16.dp, 13.dp), Arrangement.spacedBy(8.dp)) {
                    if (one.text.isNotEmpty()) Text(one.text.replaceFirstChar(Char::uppercase), style = MaterialTheme.typography.bodyMedium)
                    val about = one.about(ZonedDateTime.now())
                    if (about.isNotEmpty()) Text(about, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.labelSmall)
                    if (one.data.isNotEmpty()) Text(one.data, style = mono)
                }
            }
        }
    }
}

/** On a scout's page: what wakes it, and a switch to pause each. */
@Composable
fun WakesUpWhen(client: VisionClient, project: Project) {
    val load = rememberLoad(client, project.id) { client.triggers(project.id) }
    val doer = rememberDoer(client)
    // Its frames say when one was added, paused or had something to tell, not what.
    LaunchedEffect(project) { if (load.value != null) load.run() }
    val triggers = load.value
    if (triggers?.isEmpty() == true) return
    Column {
        Heading("Wakes up when")
        if (triggers == null) return@Column load.failed?.let { Note(it.replace("`", "")) } ?: Unit
        Group {
            triggers.forEachIndexed { i, trigger ->
                if (i > 0) Between(inset = false)
                TriggerRow(trigger, !doer.busy) { on ->
                    doer.run {
                        client.setTrigger(project.id, trigger.id, on)
                        load.run()
                    }
                }
            }
        }
        Column(Modifier.padding(top = 6.dp)) { Note("Add or edit these in the desktop app, or in a terminal with vision trigger.") }
    }
}

@Composable
private fun TriggerRow(trigger: Trigger, enabled: Boolean, onSwitch: (Boolean) -> Unit) = Row(
    Modifier.fillMaxWidth().toggleable(trigger.enabled, enabled = enabled, role = Role.Switch, onValueChange = onSwitch).heightIn(min = 51.dp).padding(16.dp, 8.dp),
    Arrangement.spacedBy(14.dp), Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f)) {
        Text(trigger.title, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
        Text(
            trigger.about(ZonedDateTime.now()), color = if (trigger.bad) LocalPanes.current.red else MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall,
        )
    }
    Toggle(trigger.enabled, enabled)
}
