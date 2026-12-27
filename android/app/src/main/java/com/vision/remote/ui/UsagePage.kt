package com.vision.remote.ui

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.UsageCard
import com.vision.remote.core.of
import com.vision.remote.core.relative
import com.vision.remote.net.VisionClient
import java.time.ZonedDateTime
import kotlin.math.roundToInt

/** How much of each subscription is used, when it resets, and the resets saved up. */
@Composable
fun UsagePage(client: VisionClient) {
    val load = rememberLoad(client) { client.readUsage(); client.usageSeen.value.orEmpty() }
    val seen by client.usageSeen.collectAsStateWithLifecycle()
    val state by client.talk.state.collectAsStateWithLifecycle()
    LaunchedEffect(seen) { seen?.let { load.value = it } }  // what's known shows at once, and each provider as it answers
    val doer = rememberDoer(client)
    var said by remember { mutableStateOf(emptyMap<String, Pair<Boolean, String>>()) }  // what came of a reset, by provider
    Loaded(load) { read ->
        val cards = read.of(state::account)
        if (cards.isEmpty()) return@Loaded Nothing("Nothing to show", "No provider on this computer reports its usage.")
        val now = remember(cards) { ZonedDateTime.now() }
        PageBody(14.dp) {
            for (card in cards) Card(card, card.account?.label.orEmpty().takeIf { card.provider in state.severalAccounts }, now, said[card.provider], doer.busy) { reset ->
                doer.run {
                    val outcome = client.useReset(card.provider, reset.id)
                    said = said + (card.provider to outcome)
                    load.run()
                }
            }
            Row(Modifier.align(Alignment.CenterHorizontally).height(48.dp), verticalAlignment = Alignment.CenterVertically) {
                if (doer.busy) CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                else TextButton({ doer.run { load.run() } }) { Text("Refresh") }
            }
        }
    }
}

private fun tint(provider: String, otherwise: Color) = when (provider) {
    "claude" -> Color(0xFFD97757)
    "codex" -> Color(0xFF10A37F)
    "grok" -> Color(0xFF8E8E93)
    else -> otherwise
}

@Composable
private fun Card(card: UsageCard, whose: String?, now: ZonedDateTime, said: Pair<Boolean, String>?, busy: Boolean, onReset: (UsageCard.Reset) -> Unit) = Group {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val panes = LocalPanes.current
    val colour = tint(card.provider, MaterialTheme.colorScheme.primary)
    var asking by remember { mutableStateOf<UsageCard.Reset?>(null) }
    Column(Modifier.padding(16.dp), Arrangement.spacedBy(14.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(9.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(10.dp).clip(CircleShape).background(colour))
            Text(card.label, style = MaterialTheme.typography.titleSmall)
            if (card.plan.isNotEmpty()) Text(
                card.plan, Modifier.clip(CircleShape).background(panes.fill).padding(horizontal = 8.dp, vertical = 3.dp), color = quiet,
                style = MaterialTheme.typography.labelSmall,
            )
            if (card.asOf != null) Text("as of ${relative(card.asOf, now)}", color = panes.faint, style = MaterialTheme.typography.labelSmall)
        }
        if (!whose.isNullOrEmpty()) Text(whose, color = quiet, maxLines = 1, style = MaterialTheme.typography.bodySmall)
        if (card.error != null) Text(card.error.replace("`", ""), color = quiet, style = MaterialTheme.typography.bodySmall)
        else if (card.windows.isEmpty()) Text("Nothing to show yet.", color = quiet, style = MaterialTheme.typography.bodySmall)
        else for (window in card.windows) Bar(window, colour, now)
        for (reset in card.banked) Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Retry, null, Modifier.size(20.dp), tint = colour)
            Column(Modifier.weight(1f)) {
                Text(reset.title, style = MaterialTheme.typography.labelLarge)
                val soon = (reset.daysLeft(now) ?: 99) <= 3
                Text(reset.expiry(now), color = if (soon) panes.working else quiet, style = MaterialTheme.typography.labelSmall)
            }
            TextButton({ asking = reset }, enabled = !busy) { Text("Use") }
        }
        if (said != null) Text(said.second, color = if (said.first) panes.green else quiet, style = MaterialTheme.typography.bodySmall)
        if (card.notes.isNotEmpty()) Text(card.notes.joinToString(" · "), color = panes.faint, style = MaterialTheme.typography.labelSmall)
    }
    asking?.let { reset ->
        Confirm(
            "Use ${reset.title} now?", "This clears ${reset.clears(card.label)} straight away. It can't be undone.", "Use reset", danger = false,
            onClose = { asking = null },
        ) { onReset(reset) }
    }
}

/** One limit: how full it is, in the provider's colour until it runs short. */
@Composable
private fun Bar(window: UsageCard.Window, colour: Color, now: ZonedDateTime) {
    val panes = LocalPanes.current
    val used = window.used?.coerceIn(0.0, 100.0)
    val level = if (used == null || used < 75) colour else if (used < 90) panes.working else panes.red
    var target by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(used) { target = ((used ?: 0.0) / 100).toFloat() }
    val full by animateFloatAsState(target, tween(700), label = "used")
    val percent = used?.let { "${it.roundToInt()}%" } ?: "–"
    val resets = window.reset(now)
    val says = listOf(window.title, if (used == null) "" else "$percent used", resets).filter(String::isNotEmpty).joinToString(", ")
    Column(Modifier.clearAndSetSemantics { contentDescription = says }, Arrangement.spacedBy(6.dp)) {
        Row(Modifier.fillMaxWidth(), Arrangement.SpaceBetween) {
            Text(window.title, style = MaterialTheme.typography.labelLarge)
            Text(percent, color = if (used != null && used >= 75) level else MaterialTheme.colorScheme.onSurface, style = MaterialTheme.typography.labelLarge)
        }
        Box(Modifier.fillMaxWidth().height(8.dp).clip(CircleShape).background(panes.fill)) {
            if (used != null) Box(Modifier.fillMaxWidth(full.coerceAtLeast(0.02f)).fillMaxHeight().clip(CircleShape).background(level))
        }
        if (resets.isNotEmpty()) Text(resets, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.labelSmall)
    }
}
