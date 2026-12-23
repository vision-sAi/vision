package com.vision.remote.ui

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Permissions
import com.vision.remote.core.Permissions.Kind
import com.vision.remote.core.toJson
import com.vision.remote.net.VisionClient
import kotlinx.serialization.json.JsonObject

private class Said(val title: String, val verb: String, val icon: ImageVector, val about: String)

private val KINDS = mapOf(
    Kind.Ask to Said("Asks first", "Ask first", Icons.Alert, "Waits for your yes, here or on the computer, before it runs."),
    Kind.Allow to Said(
        "Always allowed", "Always allow", Icons.Done, "Runs without asking even when an ask-first rule covers it. Never allowed still wins.",
    ),
    Kind.Deny to Said("Never allowed", "Never allow", Icons.Failed, "Refused every time, in every mode."),
)

/** What Vision's models may do on the computer without asking: three lists of rules, and Claude Code's own to read. */
@Composable
fun PermissionsPage(client: VisionClient) {
    val load = rememberLoad(client) { client.permissions() }
    val doer = rememberDoer(client)
    val typed = rememberTextFieldState()
    var adding by remember { mutableStateOf(Kind.Ask) }
    Loaded(load) { held ->
        PageBody(8.dp) {
            Note("In Auto mode anything no rule names just runs. Plan mode changes nothing until you approve the plan.")
            for ((kind, said) in KINDS) {
                Heading(said.title)
                Group {
                    val rules = held.rules[kind].orEmpty()
                    if (rules.isEmpty()) Text(
                        "None", Modifier.padding(16.dp, 13.dp), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium,
                    )
                    rules.forEachIndexed { i, rule ->
                        if (i > 0) Between(inset = false)
                        RuleRow(rule, kind, rule in held.builtin, !doer.busy) { to ->
                            doer.run { load.value = client.savePermissions(held.moving(rule, to)) }
                        }
                    }
                }
                Note(said.about)
            }
            if (held.scouts.isNotEmpty()) {
                Heading("Scouts")
                Group {
                    held.scouts.forEachIndexed { i, rule ->
                        if (i > 0) Between(inset = false)
                        DropRow(
                            rule.label, listOf("" to "Default") + RULES, rule.rule, usual(rule), !doer.busy,
                        ) { to -> doer.run { load.value = client.savePermissions(mapOf("scouts" to mapOf(rule.action to to.ifEmpty { "default" })).toJson() as JsonObject) } }
                    }
                }
                Note("What every scout does on its own. The exceptions above don't apply to them.")
            }
            Heading("Add a rule")
            val rule = Permissions.rule(typed.text.toString())
            Group {
                WordsField(typed, "git push, or a rule like Edit(.env)", plain = true)
                if (rule.isNotEmpty()) {
                    Between(inset = false)
                    RuleWords(rule, Modifier.padding(16.dp, 11.dp))
                }
            }
            Row(Modifier.horizontalScroll(rememberScrollState()).padding(vertical = 6.dp), Arrangement.spacedBy(8.dp)) {
                for ((kind, said) in KINDS) Chip(said.verb, adding == kind) { adding = kind }
            }
            BigButton("Add", enabled = rule.isNotEmpty() && !doer.busy) {
                doer.run {
                    load.value = client.savePermissions(held.moving(rule, adding))
                    typed.clearText()
                }
            }
            Note("Open chats take a change from their next step. One running in a terminal takes it when it starts again.")
            val claude = KINDS.flatMap { (kind, said) -> held.claude[kind].orEmpty().map { it to said.title } }
            if (claude.isNotEmpty()) {
                Heading("Claude Code's own rules")
                Group {
                    claude.forEachIndexed { i, (rule, title) ->
                        if (i > 0) Between(inset = false)
                        RuleWords(rule, Modifier.padding(16.dp, 11.dp), title)
                    }
                }
                Note("Claude Code applies these to Claude chats as well. They are changed on the computer, in ${held.claudePath}.")
            }
        }
    }
}

private val RULES = listOf("does" to "Does it", "asks" to "Leaves it to me", "never" to "Never")

/** What comes of it being left to each scout's Wait for review. */
private fun usual(rule: Permissions.ScoutDefault): String {
    fun said(id: String) = when (id) { "does" -> "does this"; "never" -> "never does this"; else -> "leaves this to you" }
    val (waits, merges) = said(rule.asking) to said(rule.alone)
    return if (waits == merges) "By default it $waits." else "By default it $waits when it waits for review, and $merges when it doesn't."
}

/** A tap offers to move the rule to another list, or take it out. */
@Composable
private fun RuleRow(rule: String, kind: Kind, builtin: Boolean, enabled: Boolean, onPut: (Kind?) -> Unit) {
    var menu by remember { mutableStateOf(false) }
    Box {
        RuleWords(rule, Modifier.press(enabled, "Change this rule", 0.98f) { menu = true }.padding(16.dp, 11.dp), if (builtin) "Vision's default" else "")
        Choices(menu, { menu = false }) {
            for ((other, said) in KINDS) if (other != kind) Choice(said.verb, said.icon) {
                menu = false
                onPut(other)
            }
            Choice("Remove", Icons.Trash, danger = true) {
                menu = false
                onPut(null)
            }
        }
    }
}

@Composable
private fun RuleWords(rule: String, modifier: Modifier, note: String = "") = Column(modifier.fillMaxWidth(), Arrangement.spacedBy(2.dp)) {
    Text(Permissions.describe(rule), style = MaterialTheme.typography.bodyMedium)
    Text(rule, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace))
    if (note.isNotEmpty()) Text(note, color = LocalPanes.current.faint, style = MaterialTheme.typography.labelSmall)
}
