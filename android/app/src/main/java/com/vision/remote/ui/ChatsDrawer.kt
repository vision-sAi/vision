package com.vision.remote.ui

import android.text.format.DateUtils
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.ChatInfo
import com.vision.remote.core.ChatsState
import com.vision.remote.core.Message
import com.vision.remote.core.Project
import com.vision.remote.core.Role
import com.vision.remote.core.SearchHit
import com.vision.remote.core.folderName
import com.vision.remote.core.SentenceCutter
import com.vision.remote.core.toReview
import com.vision.remote.core.holds
import com.vision.remote.net.Pairing
import com.vision.remote.net.VisionClient
import com.vision.remote.net.VisionClient.Link
import java.io.IOException
import kotlinx.coroutines.delay

/** Every chat open on the computer: pinned ones first, then those at work, then the latest spoken in. */
@Composable
fun ChatsDrawer(
    client: VisionClient, state: ChatsState, status: VisionClient.Status, onPage: (Page) -> Unit, onSaved: () -> Unit, onScouts: () -> Unit,
    onFind: (String) -> Unit, onComputers: () -> Unit,
    onContinue: (ChatInfo, Pairing) -> Unit,
    onPicked: () -> Unit,
) {
    val links by client.links.collectAsStateWithLifecycle()
    val search = rememberTextFieldState()
    val onClose = {
        search.clearText()  // next time the drawer starts with every chat again
        onPicked()
    }
    val words = search.text.trim()
    // A project's chat is found under its scout.
    val theirs = state.projects.mapTo(HashSet(), Project::id)
    // The other paired computers' chats join in, each labelled with its computer.
    var model by remember(status.current?.id) { mutableStateOf("") }  // while searching: only chats with this one
    if (words.isEmpty() && model.isNotEmpty()) model = ""
    val chats = (state.chats.filter { it.project !in theirs && !state.isConductor(it) } + links.chats).filter { model.isEmpty() || it.model == model }.sortedWith(compareByDescending(ChatInfo::busy).thenByDescending(ChatInfo::updated))
        .filter { words.isEmpty() || state.name(it).contains(words, ignoreCase = true) || it.folder.contains(words, ignoreCase = true) }
    val scouts = state.scouts.filter { it.holds(words) }
    val (pinned, rest) = chats.partition(ChatInfo::pinned)
    // What was said inside them is the computer's to search: asked once the typing pauses.
    var hits by remember { mutableStateOf<List<SearchHit>?>(emptyList()) }  // null: it couldn't be asked
    var searching by remember { mutableStateOf(false) }
    LaunchedEffect(words.toString(), model, status.current?.id) {
        hits = emptyList()
        searching = words.length >= 2 && status.current != null
        if (!searching) return@LaunchedEffect
        delay(250)
        hits = client.search(words.toString(), model)
        searching = false
    }
    // A message that holds the words shows even when its chat's title does too; a title only once.
    val inside = hits.orEmpty().filter { hit -> !hit.inTitle || chats.none { it.id == hit.chat } }.filter { hit -> hit.chat.isEmpty() || state.chats.any { it.id == hit.chat } }
    Box(Modifier.fillMaxSize().systemBarsPadding()) {
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(12.dp, 10.dp, 12.dp, 76.dp)) {
            item("name") {
                Text("Vision", Modifier.padding(horizontal = 12.dp).semantics { heading() }, style = MaterialTheme.typography.headlineMedium)
            }
            item("search") { SearchField(search, "Search chats") }
            if (words.isEmpty() && state.conductorChat != null) item("conductor") {
                Column {
                    ConductorRow(client, status.current?.name.takeIf { status.others.isNotEmpty() }) {
                        client.talk.openConductor()
                        onClose()
                    }
                    ConductorOffer(client, status, onComputers)
                }
            }
            if (words.isNotEmpty() && status.current != null) item("filters") {
                val models = (state.chats.map(ChatInfo::model) + hits.orEmpty().map(SearchHit::model) + model).filter(String::isNotEmpty).distinct().sortedWith(String.CASE_INSENSITIVE_ORDER)
                Row(Modifier.padding(start = 4.dp, end = 4.dp, top = 10.dp), Arrangement.spacedBy(8.dp)) {
                    if (status.others.isNotEmpty()) Filter(Icons.Computer, status.current?.name.orEmpty(), status.paired.map { it.id to it.name }, status.current?.id.orEmpty(), client::switchTo)
                    Filter(Icons.Sparkles, model.ifEmpty { "All models" }, listOf("" to "All models") + models.map { it to it }, model) { model = it }
                }
            }
            // Scouts are chats now: only a computer that hasn't been updated still has some.
            if (scouts.isNotEmpty()) item("scouts") { ScoutsRow(state.toReview, onScouts) }
            items(if (words.isEmpty()) scouts.take(FEW) else scouts, key = { "scout ${it.id}" }) { scout ->
                ScoutRow(scout, state, Modifier.animateItem()) {
                    client.talk.openProject(scout)
                    onClose()
                }
            }
            if (words.isEmpty() && scouts.size > FEW) item("more scouts") {
                Text(
                    "and ${scouts.size - FEW} more", Modifier.fillMaxWidth().press(onClick = onScouts).padding(62.dp, 8.dp),
                    color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall,
                )
            }
            if (words.isEmpty() && status.current != null) {
                val online = status.link == Link.Online
                item("library") { PlaceRow(Icons.Photo, "Library", online) { onPage(Page.Library) } }
                item("usage") { PlaceRow(Icons.Dial, "Usage", online) { onPage(Page.Usage) } }
            }
            fun rows(of: List<ChatInfo>) = items(of, key = ChatInfo::id) { chat ->
                val away = chat.machine != null && chat.machine in links.away
                ChatRow(chat, state, client, status, links.away, { onContinue(chat, it) }, Modifier.animateItem().alpha(if (away) 0.5f else 1f)) {
                    // Another computer's: it comes into use, with this chat open once it has said hello.
                    if (chat.isElsewhere) client.openElsewhere(chat) else client.talk.select(chat.id)
                    onClose()
                }
            }
            if (pinned.isNotEmpty()) {
                title("Pinned")
                rows(pinned)
            }
            if (words.isEmpty() && status.current != null) item("title Chats") { ChatsTitle(status.link == Link.Online, onSaved) }
            else if (rest.isNotEmpty() || (pinned.isEmpty() && inside.isEmpty())) title("Chats")
            if (chats.isEmpty() && inside.isEmpty()) item("none") {
                Text(
                    if (words.isEmpty()) "No chats open" else if (searching) "Searching this computer…" else if (hits == null) "Search isn't available right now" else "Nothing matches", Modifier.padding(12.dp, 10.dp),
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            rows(rest)
            if (inside.isNotEmpty()) {
                title("In the conversation")
                items(inside, key = { "in ${it.key}" }) { hit ->
                    val name = state.chats.firstOrNull { it.id == hit.chat }?.let(state::name) ?: hit.title.ifEmpty { "Untitled" }
                    HitRow(name, if (hit.inTitle) hit.who else "${hit.who}: ${hit.snippet}") {
                        val said = words.toString()
                        client.open(hit) { onFind(said) }
                        onClose()
                    }
                }
            }
        }
        Row(Modifier.align(Alignment.BottomCenter).fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            NewChat(status.link == Link.Online || state.phoneModels.isNotEmpty()) {
                client.talk.startNewChat()
                onClose()
            }
            Spacer(Modifier.weight(1f))
            GlassButton(Icons.Settings, "Settings", size = 48.dp) { onPage(Page.Settings) }
        }
    }
}

/** How many scouts the drawer shows before leaving the rest to their own page. */
private const val FEW = 6

@Composable
private fun ScoutsRow(reviews: Int, onClick: () -> Unit) = Box(Modifier.padding(top = 14.dp)) { PlaceRow(Icons.Stars, "Scouts", badge = reviews, onClick = onClick) }

/** A way to one of the computer's pages. */
@Composable
private fun PlaceRow(icon: ImageVector, name: String, enabled: Boolean = true, badge: Int = 0, onClick: () -> Unit) = Row(
    Modifier.alpha(if (enabled) 1f else 0.5f).fillMaxWidth().press(enabled, sink = 0.98f, onClick = onClick).padding(horizontal = 12.dp).height(46.dp),
    Arrangement.spacedBy(16.dp), Alignment.CenterVertically,
) {
    Icon(icon, null, Modifier.size(22.dp))
    Text(name, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall)
    if (badge > 0) Badge(badge)
}

/** The chats' heading, with the earlier conversations at its end. */
@Composable
private fun ChatsTitle(online: Boolean, onSaved: () -> Unit) = Row(Modifier.padding(top = 10.dp).fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
    Text("Chats", Modifier.weight(1f).padding(horizontal = 12.dp).semantics { heading() }, style = MaterialTheme.typography.titleSmall)
    Box(Modifier.alpha(if (online) 1f else 0.5f).press(online, onClick = onSaved).size(44.dp), Alignment.Center) {
        Icon(Icons.History, "Earlier conversations", Modifier.size(19.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** What a search is held to, as a small button whose choices drop down from it. */
@Composable
private fun Filter(icon: ImageVector, words: String, values: List<Pair<String, String>>, now: String, onPick: (String) -> Unit) = Box {
    var open by remember { mutableStateOf(false) }
    Row(
        Modifier.press(label = "Change") { open = true }.height(34.dp).clip(CircleShape).background(LocalPanes.current.fill).padding(horizontal = 12.dp),
        Arrangement.spacedBy(6.dp), Alignment.CenterVertically,
    ) {
        Icon(icon, null, Modifier.size(15.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(words, Modifier.widthIn(max = 130.dp), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelMedium)
    }
    Choices(open, { open = false }) {
        for ((id, name) in values) Choice(name, if (id == now) Icons.Check else null, room = true) {
            open = false
            if (id != now) onPick(id)
        }
    }
}

/** How much finished work waits to be looked at. */
@Composable
fun Badge(count: Int) = Text(
    "$count", Modifier.clip(CircleShape).background(LocalPanes.current.green).padding(horizontal = 8.dp, vertical = 1.dp).semantics { contentDescription = toReview(count) },
    Color.White, style = MaterialTheme.typography.labelSmall,
)

private fun LazyListScope.title(words: String) = item("title $words") {
    Text(words, Modifier.padding(12.dp, 22.dp, 12.dp, 6.dp).semantics { heading() }, style = MaterialTheme.typography.titleSmall)
}

@Composable
fun SearchField(words: TextFieldState, hint: String) {
    val ink = MaterialTheme.colorScheme.onSurface
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    BasicTextField(
        words, Modifier.padding(horizontal = 4.dp).padding(top = 12.dp).fillMaxWidth(),
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = ink), cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
        lineLimits = TextFieldLineLimits.SingleLine,
        decorator = { field ->
            Row(
                Modifier.height(40.dp).clip(RoundedCornerShape(12.dp)).background(ink.copy(alpha = 0.07f)).padding(horizontal = 12.dp),
                Arrangement.spacedBy(9.dp), Alignment.CenterVertically,
            ) {
                Icon(Icons.Search, null, Modifier.size(18.dp), tint = quiet)
                Box(Modifier.weight(1f)) {
                    if (words.text.isEmpty()) Text(hint, color = quiet)
                    field()
                }
                if (words.text.isNotEmpty()) Icon(
                    Icons.Close, "Clear search", Modifier.press { words.clearText() }.size(24.dp).padding(5.dp), tint = quiet,
                )
            }
        },
    )
}

@Composable
private fun NewChat(enabled: Boolean, onClick: () -> Unit) {
    val colours = LocalPanes.current.pill
    Row(
        Modifier.alpha(if (enabled) 1f else 0.5f).press(enabled, "New chat", onClick = onClick)
            .dropShadow(CircleShape, Shadow(14.dp, colours[0], offset = DpOffset(0.dp, 4.dp), alpha = 0.38f))
            .height(48.dp).clip(CircleShape).background(Brush.linearGradient(colours)).padding(horizontal = 20.dp),
        Arrangement.spacedBy(9.dp), Alignment.CenterVertically,
    ) {
        Icon(Icons.Compose, null, Modifier.size(19.dp), tint = Color.White)
        Text("Chat", color = Color.White, style = MaterialTheme.typography.titleSmall)
    }
}

@Composable
private fun ChatRow(
    chat: ChatInfo, state: ChatsState, client: VisionClient, status: VisionClient.Status, away: Set<String>, onContinue: (Pairing) -> Unit,
    modifier: Modifier, onOpen: () -> Unit,
) {
    var menu by remember { mutableStateOf(false) }
    var renaming by remember { mutableStateOf(false) }
    if (renaming) WordsDialog("Rename chat", "", chat.title, "Its name", "Save", lines = 1..3, onClose = { renaming = false }) { client.talk.rename(chat.id, it) }
    val here = state.active?.id == chat.id
    val accent = MaterialTheme.colorScheme.primary
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val shape = RoundedCornerShape(14.dp)
    val several = status.others.isNotEmpty()
    Box(modifier.padding(vertical = 1.dp)) {
        Row(
            Modifier.fillMaxWidth().clip(shape)
                .then(if (here) Modifier.background(accent.copy(alpha = 0.16f)).border(1.dp, accent.copy(alpha = 0.35f), shape) else Modifier)
                .combinedClickable(onLongClickLabel = "Look at it, rename, pin or close", onLongClick = { menu = true }, onClick = onOpen)
                .semantics {
                    selected = here
                    if (chat.isElsewhere) stateDescription = if (chat.machine in away) "${chat.machineName} isn't answering" else "on ${chat.machineName}"
                }
                .padding(horizontal = 12.dp).height(54.dp),
            Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
        ) {
            if (chat.waiting) Dot(LocalPanes.current.waiting, "Needs you") else if (chat.busy) Dot(LocalPanes.current.working, "Working")
            Column(Modifier.weight(1f), Arrangement.spacedBy(1.dp)) {
                // The time sits up beside the title, as in Messages: the line under it has room for the computer and the model.
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(state.name(chat), Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
                    Text(
                        said(chat), Modifier.padding(start = 8.dp), if (chat.waiting) LocalPanes.current.waiting else quiet.copy(alpha = 0.75f),
                        maxLines = 1, style = MaterialTheme.typography.labelSmall,
                    )
                }
                Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(5.dp), Alignment.CenterVertically) {
                    if (chat.onPhone) Icon(Icons.Phone, "On this phone", Modifier.size(14.dp), tint = quiet)
                    else if (chat.source == "terminal") Icon(Icons.Terminal, "In a terminal", Modifier.size(14.dp), tint = quiet)
                    else if (several) Icon(Icons.Computer, null, Modifier.size(14.dp), tint = quiet)
                    // With more than one computer paired, every row says which one it is on first; the model follows,
                    // then the folder it works in, which gives way first when the line runs short.
                    val computer = when {
                        !several -> ""
                        chat.onPhone -> "Phone"
                        chat.isElsewhere -> chat.machineName
                        else -> status.current?.name.orEmpty()
                    }
                    val model = listOf(chat.model, if (chat.waiting || chat.effort.isEmpty()) "" else Picker.title(chat.effort)).filter(String::isNotEmpty).joinToString(" ")
                    Text(
                        listOf(computer, model, folderName(chat.folder).orEmpty()).filter(String::isNotEmpty).joinToString(" · "), color = quiet, maxLines = 1,
                        overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        }
        Choices(menu, { menu = false }) {
            Glance(chat, client)
            if (!chat.isElsewhere) Choice("Rename", Icons.Edit) {
                menu = false
                renaming = true
            }
            // Carried on on another computer: offered when this one can send it and there is somewhere to go.
            if (!chat.isElsewhere && !chat.onPhone && status.canContinue) for (target in status.others.filter { it.id !in away }) {
                Choice("Continue on ${target.name}", Icons.Computer) {
                    menu = false
                    onContinue(target)
                }
            }
            Choice(if (chat.pinned) "Unpin" else "Pin", Icons.Pin) {
                menu = false
                if (chat.isElsewhere) client.pinElsewhere(chat, !chat.pinned) else client.talk.setPinned(chat.id, !chat.pinned)
            }
            Choice(if (chat.source == "terminal") "Quit" else "Close", Icons.Close, danger = true) {
                menu = false
                if (chat.isElsewhere) client.closeElsewhere(chat) else client.talk.close(chat.id)
            }
        }
    }
}

/** The end of a chat, over its menu: the last two things you said and what came back. */
@Composable
private fun Glance(chat: ChatInfo, client: VisionClient) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    var failed by remember { mutableStateOf(false) }
    val said by produceState<List<Message>?>(null, chat.id) {
        try { value = client.glance(chat) } catch (_: IOException) { failed = true }
    }
    Column(Modifier.width(272.dp).padding(horizontal = 14.dp, vertical = 8.dp).heightIn(max = 300.dp).clipToBounds(), Arrangement.spacedBy(8.dp)) {
        val turns = said
        if (turns.isNullOrEmpty()) Text(
            if (failed) "Its messages can't be read right now." else if (turns == null) "Reading…" else "No messages yet", color = quiet, style = MaterialTheme.typography.bodySmall,
        ) else for (turn in turns) if (turn.role == Role.User) Text(
            turn.text.trim(), Modifier.align(Alignment.End).padding(start = 32.dp).clip(RoundedCornerShape(14.dp)).background(LocalPanes.current.fill).padding(11.dp, 7.dp),
            maxLines = 3, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall,
        ) else Text(SentenceCutter.plain(turn.text).replace(Regex("\\n{2,}"), "\n"), maxLines = 5, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
    }
    HorizontalDivider(Modifier.padding(vertical = 4.dp), 0.75.dp, LocalPanes.current.line)
}

@Composable
private fun HitRow(name: String, snippet: String, onOpen: () -> Unit) = Column(
    Modifier.fillMaxWidth().press(sink = 0.98f, onClick = onOpen).padding(horizontal = 12.dp, vertical = 7.dp), Arrangement.spacedBy(1.dp),
) {
    Text(name, maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyLarge)
    Text(snippet, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
}

private fun said(chat: ChatInfo): String = when {
    chat.waiting -> "needs you"
    chat.busy -> "working…"
    chat.updated <= 0 -> ""
    System.currentTimeMillis() - chat.updated * 1000 < DateUtils.MINUTE_IN_MILLIS -> "just now"
    else -> DateUtils.getRelativeTimeSpanString(
        (chat.updated * 1000).toLong(), System.currentTimeMillis(), DateUtils.MINUTE_IN_MILLIS, DateUtils.FORMAT_ABBREV_RELATIVE,
    ).toString()
}

@Composable
fun Dot(colour: Color, says: String) =
    Box(Modifier.size(8.dp).clip(CircleShape).background(colour).semantics { contentDescription = says })
