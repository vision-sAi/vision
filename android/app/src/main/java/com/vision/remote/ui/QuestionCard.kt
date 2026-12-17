package com.vision.remote.ui

import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Question

private val CARD = RoundedCornerShape(30.dp)

/**
 * The form a reply is waiting on, in the composer's place: one question at a time, "Something else" for an answer of
 * one's own. `onAnswer` gets null when it is skipped.
 */
@Composable
fun QuestionCard(form: List<Question>, onAnswer: (Map<String, String>?) -> Unit) {
    var page by remember(form) { mutableIntStateOf(0) }
    val picks = remember(form) { mutableStateMapOf<Int, Set<String>>() }
    val other = remember(form) { mutableStateMapOf<Int, String>() }
    val question = form[page]
    val panes = LocalPanes.current
    val touch = LocalHapticFeedback.current

    fun answer(i: Int): String {
        // In the form's order, one's own words last, as the terminal's form gives them.
        val picked = form[i].options.map(Question.Option::label).filter { it in picks[i].orEmpty() }
        return (picked + listOfNotNull(other[i]?.trim()?.ifEmpty { null })).joinToString(", ")
    }

    // Enough of the chat stays in sight to answer from.
    val room = with(LocalDensity.current) { LocalWindowInfo.current.containerSize.height.toDp() } * 0.5f
    Column(
        Modifier.fillMaxWidth().dropShadow(CARD, Shadow(26.dp, Color.Black, offset = DpOffset(0.dp, 8.dp), alpha = 0.22f))
            .clip(CARD).background(panes.group).border(0.75.dp, panes.glassEdge, CARD).padding(16.dp),
        Arrangement.spacedBy(14.dp),
    ) {
        Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp), Alignment.CenterVertically) {
            val accent = MaterialTheme.colorScheme.primary
            Text(
                question.header.ifEmpty { "Vision asks" }, Modifier.clip(CircleShape).background(accent.copy(alpha = 0.16f)).padding(horizontal = 11.dp, vertical = 5.dp),
                style = MaterialTheme.typography.labelMedium, color = accent,
            )
            Row(
                Modifier.weight(1f).clearAndSetSemantics { contentDescription = "Question ${page + 1} of ${form.size}" }, Arrangement.spacedBy(5.dp),
            ) {
                if (form.size > 1) for (i in form.indices) Box(
                    Modifier.size(if (i == page) 16.dp else 6.dp, 6.dp).clip(CircleShape)
                        .background(if (i == page) MaterialTheme.colorScheme.onSurface else panes.faint)
                )
            }
            Box(Modifier.press { onAnswer(null) }.size(34.dp).clip(CircleShape).background(panes.fill), Alignment.Center) {
                Icon(Icons.Close, "Skip", Modifier.size(17.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        Column(
            Modifier.weight(1f, fill = false).heightIn(max = room).verticalScroll(remember(page) { ScrollState(0) }), Arrangement.spacedBy(8.dp),
        ) {
            Text(question.title, Modifier.padding(bottom = 4.dp), style = MaterialTheme.typography.titleMedium)
            if (question.multiSelect) Text(
                "Pick any that apply", Modifier.padding(bottom = 2.dp), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            if (question.detail.isNotEmpty()) Markdown(question.detail, Modifier.padding(bottom = 6.dp))
            question.options.forEachIndexed { i, option ->
                Option(option, i + 1, option.label in picks[page].orEmpty(), question.multiSelect) {
                    touch.performHapticFeedback(HapticFeedbackType.SegmentTick)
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
            }
            SomethingElse(other[page].orEmpty()) { text ->
                other[page] = text
                if (!question.multiSelect && text.isNotBlank()) picks.remove(page)
            }
        }
        Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp)) {
            if (page > 0) Box(Modifier.press { page -= 1 }.size(50.dp).clip(CircleShape).background(panes.fill), Alignment.Center) {
                Icon(Icons.Back, "Back", Modifier.size(20.dp))
            }
            val ready = answer(page).isNotEmpty()
            val ink = MaterialTheme.colorScheme.onSurface
            Box(
                Modifier.weight(1f).press(ready, sink = 0.98f) {
                    val gap = form.indices.firstOrNull { answer(it).isEmpty() }
                    when {
                        page < form.lastIndex -> page += 1
                        gap != null -> page = gap  // back to one passed over on the way
                        else -> onAnswer(form.indices.associate { form[it].question to answer(it) })
                    }
                }.height(50.dp).clip(CircleShape).background(if (ready) ink else panes.fill),
                Alignment.Center,
            ) {
                Text(
                    if (page < form.lastIndex) "Next" else "Send", style = MaterialTheme.typography.titleSmall,
                    color = if (ready) panes.group else MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

/** A plan waiting for a go-ahead, over the composer: what should change can be typed there instead. The plan itself is in the chat. */
@Composable
fun PlanBar(onChange: () -> Unit, onStart: () -> Unit) {
    val panes = LocalPanes.current
    val ink = MaterialTheme.colorScheme.onSurface
    Row(
        Modifier.fillMaxWidth().dropShadow(CircleShape, Shadow(14.dp, Color.Black, offset = DpOffset(0.dp, 4.dp), alpha = 0.16f))
            .clip(CircleShape).background(panes.group).border(0.75.dp, panes.glassEdge, CircleShape).padding(start = 16.dp, end = 6.dp, top = 6.dp, bottom = 6.dp),
        Arrangement.spacedBy(8.dp), Alignment.CenterVertically,
    ) {
        Text("Go ahead with this plan?", Modifier.weight(1f), maxLines = 2, style = MaterialTheme.typography.labelLarge)
        Box(Modifier.press(onClick = onChange).height(36.dp).clip(CircleShape).background(panes.fill).padding(horizontal = 14.dp), Alignment.Center) {
            Text("Change it", style = MaterialTheme.typography.labelLarge)
        }
        Box(Modifier.press(onClick = onStart).height(36.dp).clip(CircleShape).background(ink).padding(horizontal = 18.dp), Alignment.Center) {
            Text("Start", color = panes.group, style = MaterialTheme.typography.labelLarge)
        }
    }
}

private val ROW = RoundedCornerShape(18.dp)

@Composable
private fun Modifier.row(picked: Boolean): Modifier {
    val colours = MaterialTheme.colorScheme
    return fillMaxWidth().clip(ROW).background(if (picked) colours.primary.copy(alpha = 0.14f) else colours.onSurface.copy(alpha = 0.06f))
        .then(if (picked) Modifier.border(1.5.dp, colours.primary, ROW) else Modifier)
}

@Composable
private fun Option(option: Question.Option, number: Int, picked: Boolean, multi: Boolean, onPick: () -> Unit) = Row(
    Modifier.row(picked).then(
        if (multi) Modifier.toggleable(picked, role = Role.Checkbox) { onPick() } else Modifier.selectable(picked, role = Role.RadioButton) { onPick() }
    ).padding(horizontal = 14.dp, vertical = 13.dp),
    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    Lead(picked, if (multi) RoundedCornerShape(8.dp) else CircleShape) { ink ->
        if (picked) Icon(Icons.Check, null, Modifier.size(15.dp), tint = ink)
        else if (!multi) Text("$number", color = ink, style = MaterialTheme.typography.labelMedium)
    }
    Column(Modifier.weight(1f)) {
        Text(option.label, style = MaterialTheme.typography.bodyLarge)
        if (option.description.isNotEmpty()) Text(option.description, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun Lead(picked: Boolean, shape: Shape, content: @Composable (Color) -> Unit) = Box(
    Modifier.size(28.dp).clip(shape).background(if (picked) MaterialTheme.colorScheme.primary else LocalPanes.current.fill), Alignment.Center,
) { content(if (picked) Color.White else MaterialTheme.colorScheme.onSurfaceVariant) }

@Composable
private fun SomethingElse(words: String, onWords: (String) -> Unit) {
    val picked = words.isNotBlank()
    val ink = MaterialTheme.colorScheme
    BasicTextField(
        words, onWords, Modifier.fillMaxWidth(), textStyle = MaterialTheme.typography.bodyLarge.copy(color = ink.onSurface), maxLines = 4,
        cursorBrush = SolidColor(ink.primary), keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
        decorationBox = { field ->
            Row(Modifier.row(picked).padding(horizontal = 14.dp, vertical = 13.dp), verticalAlignment = Alignment.CenterVertically) {
                Lead(picked, CircleShape) { Icon(Icons.Edit, null, Modifier.size(14.dp), tint = it) }
                Box(Modifier.width(12.dp))
                Box(Modifier.weight(1f)) {
                    if (words.isEmpty()) Text("Something else", color = ink.onSurfaceVariant)
                    field()
                }
            }
        },
    )
}
