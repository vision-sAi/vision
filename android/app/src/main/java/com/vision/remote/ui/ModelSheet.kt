package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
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
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.vision.remote.core.ChatsState
import com.vision.remote.core.ModelCatalogue
import com.vision.remote.net.VisionClient
import com.vision.remote.net.explain
import java.io.IOException

/** The model and effort for the chat on screen, or for the one the next message opens. A tap switches straight away. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ModelSheet(client: VisionClient, state: ChatsState, onClose: () -> Unit) = ModalBottomSheet(onClose) {
    var list by remember { mutableStateOf<ModelCatalogue?>(null) }
    var failed by remember { mutableStateOf<String?>(null) }
    var model by remember { mutableStateOf<String?>(null) }   // tapped here; null until then
    var effort by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(model) {
        try {
            list = client.models(model)
            failed = null
        } catch (e: IOException) {
            failed = explain(e)
        }
    }
    Column(
        Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 16.dp).navigationBarsPadding(),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(
            if (state.active == null) "Model for the new chat" else "Model", Modifier.padding(horizontal = 8.dp),
            style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold,
        )
        val shown = list
        if (shown == null) {
            if (failed == null) CircularProgressIndicator(Modifier.padding(24.dp).align(Alignment.CenterHorizontally))
            else Text(failed.orEmpty().replace("`", ""), Modifier.padding(8.dp))
            return@Column
        }
        val current = model ?: shown.current
        if (shown.efforts.isNotEmpty()) Row(
            Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            for (level in shown.efforts) FilterChip(
                selected = level.id == (effort ?: shown.effort),
                onClick = {
                    effort = level.id
                    client.talk.switchModel(current, level.id)
                },
                label = { Text(level.label) },
            )
        }
        for (tab in shown.tabs) {
            Text(
                tab.name, Modifier.padding(start = 8.dp, top = 12.dp), style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            for (entry in tab.models) Entry(entry, picked = entry.id == current) {
                model = entry.id
                effort = null  // its own level: the computer fits the old one to it
                client.talk.switchModel(entry.id, null)
            }
        }
    }
}

@Composable
private fun Entry(entry: ModelCatalogue.Entry, picked: Boolean, onPick: () -> Unit) {
    val accent = MaterialTheme.colorScheme.primary
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(if (picked) accent.copy(alpha = 0.12f) else Color.Transparent)
            .selectable(picked, role = Role.RadioButton) { if (!picked) onPick() }.padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(entry.label, fontWeight = FontWeight.Medium)
            if (entry.description.isNotEmpty()) Text(
                entry.description, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        if (picked) Icon(Icons.Check, null, Modifier.size(20.dp), tint = accent)
    }
}
