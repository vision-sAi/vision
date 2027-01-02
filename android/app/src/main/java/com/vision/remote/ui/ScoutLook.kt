package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.vision.remote.core.Look
import com.vision.remote.core.ScoutDraft
import com.vision.remote.core.waitHint
import com.vision.remote.net.VisionClient
import java.io.IOException
import kotlinx.coroutines.delay

/** What the computer makes of a scout's words, schedule and all, asked for a moment after each change; null for none yet. */
@Composable
fun rememberDraft(client: VisionClient, words: String): ScoutDraft? {
    var draft by remember { mutableStateOf<ScoutDraft?>(null) }
    LaunchedEffect(words) {
        if (words.isEmpty()) draft = null
        else {
            delay(250)
            // It only shows what would come of it: without it the words can still be sent.
            try { draft = client.draftScout(words) } catch (_: IOException) {}
        }
    }
    return draft
}

/** Whether a scout stops with its work ready for you, and what that means as it is set. */
@Composable
fun WaitRow(on: Boolean, enabled: Boolean = true, onSwitch: (Boolean) -> Unit) = SwitchRow("Wait for review", waitHint(on), on, enabled, onSwitch)

/** A buddy, and the colours and tops it can have. */
@Composable
fun LookPicker(look: Look, mood: Mood, enabled: Boolean, modifier: Modifier = Modifier, onPick: (Look) -> Unit) = Column(
    modifier.fillMaxWidth(), Arrangement.spacedBy(10.dp), Alignment.CenterHorizontally,
) {
    Buddy(look, mood, 116.dp)
    Row(Modifier.horizontalScroll(rememberScrollState()), Arrangement.spacedBy(10.dp)) {
        for (hue in Look.HUES) Box(
            Modifier.press(enabled) { onPick(look.copy(hue = hue)) }.size(36.dp)
                .then(if (hue == look.hue) Modifier.border(2.dp, MaterialTheme.colorScheme.onSurface, CircleShape) else Modifier).padding(5.dp)
                .clip(CircleShape).background(Color.hsl(hue.toFloat(), 0.56f, 0.62f)).semantics {
                    contentDescription = "Colour $hue"
                    selected = hue == look.hue
                },
        )
    }
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        for (trait in Look.TRAITS) Box(
            Modifier.press(enabled) { onPick(look.copy(trait = trait)) }.clip(CircleShape)
                .background(if (trait == look.trait) MaterialTheme.colorScheme.primary.copy(alpha = 0.3f) else LocalPanes.current.fill).padding(8.dp)
                .semantics {
                    contentDescription = trait
                    selected = trait == look.trait
                },
        ) { Buddy(look.copy(trait = trait), Mood.Curious, 40.dp, moving = false) }
    }
}
