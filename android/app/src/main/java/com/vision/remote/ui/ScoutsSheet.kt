package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import com.vision.remote.core.ChatsState
import com.vision.remote.core.Project
import com.vision.remote.core.Review
import com.vision.remote.core.holds
import com.vision.remote.core.line
import com.vision.remote.core.relative
import com.vision.remote.core.reviews
import com.vision.remote.core.toReview
import com.vision.remote.net.VisionClient
import java.time.ZonedDateTime

private enum class Scouting(val title: String, val from: Scouting? = null) {
    All("Scouts"), Reviews("To review", All), Retired("Retired", All), New("New scout", All), Folder("Choose a folder", New);

    val depth: Int get() = 1 + (from?.depth ?: 0)
}

/** Every scout, their finished work, the retired ones, and sending off a new one. */
@Composable
fun ScoutsSheet(client: VisionClient, state: ChatsState, onOpen: () -> Unit, onThread: (String, String?) -> Unit, onClose: () -> Unit) {
    var page by remember { mutableStateOf(Scouting.All) }
    val form = remember { NewScoutForm() }  // here, so it is still as it was on the way back from the folders
    // One retired or brought back, here or elsewhere, changes both lists.
    val retired = rememberLoad(client, state.projects.map(Project::id).toSet()) { client.retired() }
    Sheet(page.title, onClose, onBack = page.from?.let { { page = it } }) { close ->
        val go: (Project) -> Unit = {
            client.talk.openProject(it)
            onOpen()
            close()
        }
        Slides(page, Scouting::depth, Scouting::title) { at ->
            when (at) {
                Scouting.All -> AllScouts(state, retired.value?.size ?: 0, go) { page = it }
                Scouting.Reviews -> ReviewsPage(client, state) { review ->
                    state.projects.firstOrNull { it.id == review.project }?.let(go)
                    onThread(review.project, review.id)
                }
                Scouting.Retired -> RetiredPage(client, retired, go)
                Scouting.New -> NewScout(client, form, { page = Scouting.Folder }) {
                    onOpen()
                    close()
                }
                Scouting.Folder -> Column(Modifier.fillMaxSize()) {
                    FolderPicker(client, "Work here") {
                        form.folder = it
                        page = Scouting.New
                    }
                }
            }
        }
    }
}

@Composable
private fun AllScouts(state: ChatsState, retired: Int, onOpen: (Project) -> Unit, onGo: (Scouting) -> Unit) = PageBody {
    val search = rememberTextFieldState()
    val words = search.text.trim()
    val scouts = state.scouts.filter { it.holds(words) }
    if (state.projects.isEmpty()) Nothing("Send your first scout", "Say what it should do. Run it now or on a schedule; it works in the background.")
    else {
        SearchField(search, "Search scouts")
        if (state.toReview > 0 && words.isEmpty()) Group { PageRow(Icons.Done, LocalPanes.current.green, toReview(state.toReview)) { onGo(Scouting.Reviews) } }
        if (scouts.isEmpty()) Nothing("No scouts match") else Group { for (scout in scouts) ScoutRow(scout, state) { onOpen(scout) } }
    }
    BigButton("New scout", Icons.Add) { onGo(Scouting.New) }
    if (retired > 0 && words.isEmpty()) Group { PageRow(Icons.History, Tint.Gray.colour, "Retired", "$retired") { onGo(Scouting.Retired) } }
}

/** A scout's task, its name and what it is doing; a tap opens its chat. */
@Composable
fun ScoutRow(scout: Project, state: ChatsState, modifier: Modifier = Modifier, onOpen: () -> Unit) {
    val here = state.active?.project == scout.id
    val accent = MaterialTheme.colorScheme.primary
    val shape = RoundedCornerShape(14.dp)
    Row(
        modifier.padding(vertical = 1.dp).fillMaxWidth().press(sink = 0.98f, onClick = onOpen).clip(shape)
            .then(if (here) Modifier.background(accent.copy(alpha = 0.16f)).border(1.dp, accent.copy(alpha = 0.35f), shape) else Modifier)
            .semantics { selected = here }.padding(horizontal = 12.dp).heightIn(min = 58.dp),
        Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
    ) {
        val mood = Mood.of(scout.mood)
        Buddy(scout.look, mood, 38.dp, moving = mood.stirring)
        Column(Modifier.weight(1f), Arrangement.spacedBy(1.dp)) {
            Text(scout.task, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
            ScoutState(scout, state, MaterialTheme.typography.bodySmall)
        }
    }
}

/** Beneath a scout's task: its name, and what it is up to. */
@Composable
fun ScoutState(scout: Project, state: ChatsState, style: TextStyle) = Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
    val counts = state.counts(scout)
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    if (scout.look.name.isNotEmpty()) {
        Text(scout.look.name, color = quiet, maxLines = 1, style = style)
        Text("·", color = LocalPanes.current.faint, style = style)
    }
    Text(
        scout.line(counts, ZonedDateTime.now()), Modifier.weight(1f, fill = false),
        if (reviews(counts) > 0) LocalPanes.current.green else if (scout.toLookAt > 0) LocalPanes.current.waiting else quiet,
        maxLines = 1, overflow = TextOverflow.Ellipsis, style = style,
    )
}

/** Over a scout's chat: its task, who it is and what it is up to. A tap opens its page. */
@Composable
fun ScoutPill(scout: Project, state: ChatsState, onClick: () -> Unit) {
    val panes = LocalPanes.current
    Row(
        Modifier.padding(horizontal = 10.dp).press(label = "Open its page", sink = 0.97f, onClick = onClick)
            .dropShadow(CircleShape, Shadow(10.dp, Color.Black, offset = DpOffset(0.dp, 3.dp), alpha = 0.12f))
            .height(46.dp).clip(CircleShape).background(panes.glass).border(0.75.dp, panes.glassEdge, CircleShape).padding(start = 9.dp, end = 15.dp),
        Arrangement.spacedBy(8.dp), Alignment.CenterVertically,
    ) {
        val mood = Mood.of(scout.mood)
        Buddy(scout.look, mood, 32.dp, moving = mood.stirring)
        Column(Modifier.widthIn(max = 170.dp)) {
            Text(scout.task, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelLarge)
            ScoutState(scout, state, MaterialTheme.typography.labelSmall)
        }
    }
}

/** Every scout's finished work, newest first. */
@Composable
private fun ReviewsPage(client: VisionClient, state: ChatsState, onOpen: (Review) -> Unit) {
    val load = rememberLoad(client) { client.reviews() }
    // It changes with the scouts and their threads.
    LaunchedEffect(state.projects, state.threads) { if (load.value != null) load.run() }
    Loaded(load) { reviews ->
        if (reviews.isEmpty()) return@Loaded Nothing("Nothing to review", "Your scouts are getting on with it. Finished work lands here.")
        PageBody { for (review in reviews) key(review.project, review.id) { ReviewCard(client, review, load::run) { onOpen(review) } } }
    }
}

@Composable
private fun ReviewCard(client: VisionClient, review: Review, onDone: suspend () -> Unit, onOpen: () -> Unit) = Group {
    val doer = rememberDoer(client)
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.padding(16.dp, 13.dp), Arrangement.spacedBy(10.dp)) {
        Row(Modifier.fillMaxWidth().press(label = "Open ${review.look.name}", sink = 0.98f, onClick = onOpen), Arrangement.spacedBy(11.dp), Alignment.CenterVertically) {
            Buddy(review.look, Mood.Proud, 38.dp, moving = false)
            Column(Modifier.weight(1f)) {
                Text(review.title, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleSmall)
                Text(review.whose, color = quiet, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
            }
            if (review.at > 0) Text(relative(review.at, ZonedDateTime.now()), color = LocalPanes.current.faint, maxLines = 1, style = MaterialTheme.typography.labelSmall)
            Icon(Icons.Right, null, Modifier.size(16.dp), tint = LocalPanes.current.faint)
        }
        if (review.text.isNotEmpty()) Markdown(review.text)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (review.canApply) Chip("Apply", true, !doer.busy) {
                doer.run {
                    client.act(review.project, review.id, "land")
                    onDone()
                }
            }
            Chip("Look at it", false, onClick = onOpen)
        }
    }
}
