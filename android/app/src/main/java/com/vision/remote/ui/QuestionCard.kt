package com.vision.remote.ui

import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Question

/**
 * The form a reply is waiting on, in the composer's place: one question at a time, "Something else" for an answer of
 * one's own. `onAnswer` gets null when it is skipped.
 */
@Composable
fun QuestionCard(form: List<Question>, maxHeight: Dp, onAnswer: (Map<String, String>?) -> Unit, modifier: Modifier = Modifier) {
    var page by remember(form) { mutableIntStateOf(0) }
    val picks = remember(form) { mutableStateMapOf<Int, Set<String>>() }
    val other = remember(form) { mutableStateMapOf<Int, String>() }
    val question = form[page]

    fun answer(i: Int): String {
        // In the form's order, one's own words last, as the terminal's form gives them.
        val picked = form[i].options.map(Question.Option::label).filter { it in picks[i].orEmpty() }
        return (picked + listOfNotNull(other[i]?.trim()?.ifEmpty { null })).joinToString(", ")
    }

    Column(
        modifier.fillMaxWidth().clip(RoundedCornerShape(26.dp)).background(MaterialTheme.colorScheme.surfaceContainerHigh)
            .border(1.dp, MaterialTheme.colorScheme.primary.copy(alpha = 0.4f), RoundedCornerShape(26.dp)).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                question.header.ifEmpty { "Vision asks" } + if (form.size > 1) "  ·  ${page + 1} of ${form.size}" else "",
                Modifier.weight(1f), style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary,
            )
            IconButton({ onAnswer(null) }, Modifier.size(32.dp)) { Icon(Icons.Close, "Skip", Modifier.size(18.dp)) }
        }
        Column(
            Modifier.heightIn(max = maxHeight).verticalScroll(remember(page) { ScrollState(0) }),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text(question.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            if (question.multiSelect) Text(
                "Pick any that apply", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            if (question.detail.isNotEmpty()) Markdown(question.detail, Modifier.padding(vertical = 6.dp))
            for (option in question.options) Option(option, option.label in picks[page].orEmpty(), question.multiSelect) {
                val now = picks[page].orEmpty()
                picks[page] = when {
                    question.multiSelect -> if (option.label in now) now - option.label else now + option.label
                    else -> setOf(option.label)
                }
                if (!question.multiSelect) {
                    other.remove(page)  // a pick replaces one's own words, and moves on
                    if (page < form.lastIndex) page += 1
                }
            }
            OutlinedTextField(
                other[page].orEmpty(),
                { text ->
                    other[page] = text
                    if (!question.multiSelect && text.isNotBlank()) picks.remove(page)
                },
                Modifier.fillMaxWidth(), placeholder = { Text("Something else") }, shape = RoundedCornerShape(16.dp), maxLines = 4,
            )
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (page > 0) IconButton({ page -= 1 }) { Icon(Icons.Back, "Back") }
            Spacer(Modifier.weight(1f))
            Button(
                {
                    val gap = form.indices.firstOrNull { answer(it).isEmpty() }
                    when {
                        page < form.lastIndex -> page += 1
                        gap != null -> page = gap  // back to one passed over on the way
                        else -> onAnswer(form.indices.associate { form[it].question to answer(it) })
                    }
                },
                enabled = answer(page).isNotEmpty(),
            ) { Text(if (page < form.lastIndex) "Next" else "Send") }
        }
    }
}

@Composable
private fun Option(option: Question.Option, picked: Boolean, multi: Boolean, onPick: () -> Unit) {
    val shape = RoundedCornerShape(16.dp)
    val colours = MaterialTheme.colorScheme
    Row(
        Modifier.fillMaxWidth().clip(shape).background(if (picked) colours.primary.copy(alpha = 0.14f) else colours.surface)
            .border(1.dp, if (picked) colours.primary else colours.outlineVariant, shape)
            .then(
                if (multi) Modifier.toggleable(picked, role = Role.Checkbox) { onPick() }
                else Modifier.selectable(picked, role = Role.RadioButton) { onPick() }
            )
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        val box = if (multi) RoundedCornerShape(6.dp) else CircleShape
        Box(
            Modifier.size(22.dp).clip(box).background(if (picked) colours.primary else colours.surfaceContainerHighest), Alignment.Center,
        ) { if (picked) Icon(Icons.Check, null, Modifier.size(14.dp), tint = colours.onPrimary) }
        Column(Modifier.weight(1f)) {
            Text(option.label, style = MaterialTheme.typography.bodyLarge, fontWeight = FontWeight.Medium)
            if (option.description.isNotEmpty()) {
                Text(option.description, style = MaterialTheme.typography.bodySmall, color = colours.onSurfaceVariant)
            }
        }
    }
}
