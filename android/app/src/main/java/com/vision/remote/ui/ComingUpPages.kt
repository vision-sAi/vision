package com.vision.remote.ui

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDefaults
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.ChatInfo
import com.vision.remote.core.ScheduledTask
import com.vision.remote.core.relative
import com.vision.remote.net.VisionClient
import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneOffset
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.time.format.TextStyle
import java.util.Locale

/** Reminders and prompts set from a chat to come back to it later. The switch pauses one; a tap opens it. */
@Composable
fun ComingUpPage(client: VisionClient, onOpen: (ScheduledTask) -> Unit) {
    val load = rememberLoad(client) { client.scheduled() }
    val changes by client.scheduleChanges.collectAsStateWithLifecycle()
    LaunchedEffect(changes) { if (load.value != null) load.run() }
    val doer = rememberDoer(client)
    Loaded(load) { tasks ->
        PageBody {
            if (tasks.isEmpty()) Nothing("Nothing coming up", "Ask in a chat (“remind me at six”, “in an hour, check the deploy”) and it shows here.")
            else Group(Modifier.padding(top = 8.dp)) {
                tasks.forEachIndexed { i, task ->
                    if (i > 0) Between(inset = false)
                    TaskRow(task, !doer.busy, { onOpen(task) }) { on ->
                        doer.run {
                            client.setScheduled(task.id, on)
                            load.run()
                        }
                    }
                }
            }
            if (tasks.isNotEmpty()) Note("These run while vision serve is on, by the clock of the computer it runs on.")
            BigButton("New reminder", Icons.Add) { onOpen(ScheduledTask.fresh(ZonedDateTime.now())) }
        }
    }
}

@Composable
private fun TaskRow(task: ScheduledTask, enabled: Boolean, onOpen: () -> Unit, onSwitch: (Boolean) -> Unit) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val name = task.title.ifEmpty { task.prompt }
    Row(
        Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onOpen).padding(16.dp, 10.dp), Arrangement.spacedBy(14.dp), Alignment.CenterVertically,
    ) {
        Icon(
            if (task.isReminder) Icons.Bell else Icons.Clock, if (task.isReminder) "Reminder" else null, Modifier.size(22.dp),
            tint = if (task.enabled) MaterialTheme.colorScheme.primary else quiet,
        )
        Column(Modifier.weight(1f), Arrangement.spacedBy(1.dp)) {
            Text(name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
            Text(task.summary(), color = quiet, style = MaterialTheme.typography.bodySmall)
            if (task.enabled && task.nextRun != null) Text(
                "Next: ${relative(task.nextRun, ZonedDateTime.now())}", color = LocalPanes.current.faint, style = MaterialTheme.typography.bodySmall,
            )
        }
        Switch(task.enabled, onSwitch, Modifier.semantics { contentDescription = name }, enabled = enabled)
    }
}

private val REPEATS = listOf("once" to "Once", "daily" to "Every day", "weekdays" to "Weekdays", "weekly" to "Every week")

/** One of them: what it says, and when. A new one is a reminder, or a prompt for `chat`, the one on screen, when there is one. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TaskPage(client: VisionClient, task: ScheduledTask, chat: ChatInfo?, chatName: String, onDone: () -> Unit) {
    val title = rememberTextFieldState(task.title)
    val prompt = rememberTextFieldState(task.prompt)
    var repeat by remember { mutableStateOf(task.repeat) }
    var time by remember { mutableStateOf(task.clock) }
    var day by remember { mutableStateOf(task.day ?: LocalDate.now()) }
    var weekday by remember { mutableStateOf(task.weekday ?: 0) }
    var reminds by remember { mutableStateOf(task.isReminder) }
    var asking by remember { mutableStateOf("") }  // "time", "day", "delete" or nothing
    val doer = rememberDoer(client)
    PageBody(16.dp) {
        if (task.isNew && chat != null) Row(Modifier.padding(top = 8.dp), Arrangement.spacedBy(8.dp)) {
            Chip("Remind me", reminds) { reminds = true }
            Chip("Ask Vision", !reminds) { reminds = false }
        }
        Group(if (task.isNew && chat != null) Modifier else Modifier.padding(top = 8.dp)) {
            if (!task.isNew) {
                WordsField(title, "Name")
                Between(inset = false)
            }
            WordsField(prompt, if (reminds) "Remind me to…" else "What should Vision do?", lines = 3..10)
        }
        Note(
            // No notification reaches this phone with the app shut, so one with no chat to land in says where it will show.
            if (task.isNew && reminds && chat == null) "It shows here if the app is open, and as a notification on the computer and any iPhone."
            else if (task.isNew) if (reminds) "Sent back to you as it is, in “$chatName”." else "Sent as a message in “$chatName”."
            else if (reminds) "Sent back to you as it is, in the chat it was set from." else "Sent as a message in the chat it was set from.",
        )
        // Every so many minutes is only set by asking in a chat, but one that does keeps it here.
        val repeats = if (task.repeat == "every") listOf("every" to task.summary()) + REPEATS else REPEATS
        Row(Modifier.horizontalScroll(rememberScrollState()), Arrangement.spacedBy(8.dp)) {
            for ((id, name) in repeats) Chip(name, repeat == id) { repeat = id }
        }
        if (repeat == "weekly") Row(Modifier.horizontalScroll(rememberScrollState()), Arrangement.spacedBy(8.dp)) {
            for (d in DayOfWeek.entries) Chip(d.getDisplayName(TextStyle.SHORT, LocalLocale.current.platformLocale), weekday == d.ordinal) { weekday = d.ordinal }
        }
        if (repeat != "every") Group {
            if (repeat == "once") {
                PickRow("Day", day.format(DateTimeFormatter.ofLocalizedDate(FormatStyle.MEDIUM))) { asking = "day" }
                Between(inset = false)
            }
            PickRow("Time", time.format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT))) { asking = "time" }
        }
        val set = task.copy(
            title = title.text.trim().toString(), prompt = prompt.text.trim().toString(), repeat = repeat,
            time = time.format(DateTimeFormatter.ofPattern("HH:mm", Locale.ROOT)), date = day.toString(), weekday = weekday, enabled = true,
            kind = if (reminds) "reminder" else "task", chat = if (task.isNew) chat?.id.orEmpty() else task.chat,
        )
        val past = set.isPast(ZonedDateTime.now())
        if (past) Note("That time has gone. Pick a later one.")
        BigButton("Save", enabled = prompt.text.isNotBlank() && !past && !doer.busy) {
            doer.run {
                client.saveScheduled(set)
                onDone()
            }
        }
        if (!task.isNew) Group {
            ActionRow("Run now", Icons.Play, enabled = !doer.busy) {
                doer.run {
                    client.runScheduled(task.id)
                    client.toast(if (task.isReminder) "Sent" else "Started in its chat")
                }
            }
            Between(inset = false)
            ActionRow("Delete", Icons.Trash, danger = true, enabled = !doer.busy) { asking = "delete" }
        }
    }
    when (asking) {
        "delete" -> Confirm("Delete “${task.title.ifEmpty { "this" }}”?", "It won't run again.", "Delete", onClose = { asking = "" }) {
            doer.run {
                client.deleteScheduled(task.id)
                onDone()
            }
        }
        "time" -> TimeDialog(time, { asking = "" }) { time = it }
        "day" -> {
            // The picker speaks in UTC midnights whatever the phone's zone.
            val state = rememberDatePickerState(day.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli())
            val colours = DatePickerDefaults.colors(containerColor = LocalPanes.current.group)
            DatePickerDialog(
                { asking = "" },
                confirmButton = {
                    TextButton({
                        state.selectedDateMillis?.let { day = Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate() }
                        asking = ""
                    }) { Text("Set") }
                },
                dismissButton = { TextButton({ asking = "" }) { Text("Cancel") } }, colors = colours,
            ) { DatePicker(state, colors = colours) }
        }
    }
}
