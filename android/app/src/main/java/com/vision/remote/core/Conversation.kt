package com.vision.remote.core

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlin.math.ceil

/** A message as the composer holds it: its words, and the uploads' paths on the computer. `spoken`: said in a call. */
data class Outgoing(val text: String, val attachments: List<String> = emptyList(), val spoken: Boolean = false)

/** One of your messages being reworded, and the chat it is in: the next one sent takes its place, in a new chat. */
data class Rewrite(val chat: String, val message: Message)

/** Everything the chat screens draw. */
data class ChatsState(
    val chats: List<ChatInfo> = emptyList(),                     // oldest first, each running on its own
    val projects: List<Project> = emptyList(),                   // latest activity first
    val threads: Map<String, List<ProjectThread>> = emptyMap(),  // a project's threads, by its id, oldest first
    val listed: Set<String> = emptySet(),                        // …and the projects whose whole list that is
    val transcripts: Map<String, List<Message>> = emptyMap(),
    val questions: Map<String, List<Question>> = emptyMap(),     // forms waiting on an answer, by chat
    val activeId: String? = null,
    /** "New chat": the empty screen, with nothing opened on the computer until its first message is sent. */
    val drafting: Boolean = false,
    /** The model and effort picked with no chat open: for the chat the next message opens, alone. */
    val nextModel: String? = null,
    val nextEffort: String? = null,
    val nextFolder: Place? = null,   // …and the folder; null is the computer's usual one
    /** What this computer's Vision can do that an older one can't. */
    val canShell: Boolean = false,
    val canGoal: Boolean = false,
    val canCompact: Boolean = false,
    val canReadAloud: Boolean = false,
    val canTranscribe: Boolean = false,
    /** The computer's voice is switched on; `canSwitchVoice`: and there is a switch. */
    val voiceOn: Boolean = true,
    val canSwitchVoice: Boolean = false,
    /** Keep voice loaded on the computer ([voice] keep_warm); null where its Vision has no such switch. */
    val voiceWarm: Boolean? = null,
    /** The models on the phone itself that are ready, the one new chats there start on first. */
    val phoneModels: List<ModelCatalogue.Entry> = emptyList(),
    /** The chat opened from another computer's row, until its transcript is here: the screen says it is opening. */
    val landing: String? = null,
    val rewriting: Rewrite? = null,
    /** The message a search led to, until the screen has gone to it. */
    val found: Long? = null,
    /** What the computer is loading for a call; null when it has it all. */
    val voiceLoading: String? = null,
    /** The account picked for the next chat, by provider; one not here starts on its default. */
    val nextAccounts: Map<String, String> = emptyMap(),
    /** The account new chats start on, by provider, for the ones that can have several, and which do have several. */
    val startAccounts: Map<String, String> = emptyMap(),
    val severalAccounts: Set<String> = emptySet(),
    val modelProviders: Map<String, String> = emptyMap(),  // model id → whose it is
    val startModel: String = "",                           // the model new chats start on
    /**
     * The running turn's agents by chat, whichever bubble their rows are drawn in: a message sent mid-reply splits the
     * reply and leaves them up the page. Gone when the turn ends.
     */
    val liveAgents: Map<String, List<AgentRow>> = emptyMap(),
    /** The chats' own agents, which outlive a reply. */
    val crew: Map<String, List<CrewAgent>> = emptyMap(),
    /** Conductor's chat; null when the computer has no Conductor (an older Vision, or turned off). */
    val conductorChat: String? = null,
    /** A question of Conductor's the composer is taking the answer to. */
    val answering: ConductorItem? = null,
) {
    val active: ChatInfo? get() = if (drafting) null else chats.firstOrNull { it.id == activeId } ?: latest

    /**
     * The chat to show when none was picked. One on the phone is only up when it was: it isn't what the computer was last at.
     * Nor is Conductor's, which is always open, so it would come up each time the last other chat was closed.
     */
    val latest: ChatInfo? get() = chats.lastOrNull { !it.onPhone && !isConductor(it) }

    fun isConductor(chat: ChatInfo): Boolean = chat.conductor || chat.id == conductorChat

    /** Conductor's chat is the one on screen. */
    val onConductor: Boolean get() = active?.let(::isConductor) ?: false

    /** The model itself is at work on a reply here. A turn whose reply is finished stays busy while its agents run. */
    val replying: Boolean get() = active?.let { it.busy && it.background.isEmpty() } ?: false

    /** Whose brain the chat on screen has, or the one the next message opens will. */
    val provider: String get() = active?.provider ?: modelProviders[nextModel ?: startModel].orEmpty()

    /** The account a provider runs on for the chat on screen; null when it isn't known, or there is none to name. */
    fun account(provider: String): String? {
        val chat = active ?: return nextAccounts[provider] ?: startAccounts[provider]
        return if (chat.provider == provider) chat.account?.id else startAccounts[provider]
    }

    /** The same for a provider's tab in the model sheet, as it is shown there. */
    fun account(tab: ModelCatalogue.Tab): Account? {
        val chat = active ?: return tab.accounts?.firstOrNull { it.id == nextAccounts[tab.provider] } ?: tab.account
        return if (tab.provider != null && chat.provider == tab.provider) chat.account ?: tab.account else tab.account
    }

    /** A chat picks among its own provider's accounts, a new one among any; a chat in a terminal switches there. */
    fun canPickAccount(tab: ModelCatalogue.Tab): Boolean =
        tab.accounts != null && (active?.let { it.provider == tab.provider && it.source == "server" } ?: true)

    /** The chat on screen is with a model on the phone, or the one the next message opens will be. */
    val onPhone: Boolean get() = active?.onPhone ?: phoneModels.any { it.id == nextModel }
    val messages: List<Message> get() = active?.let { transcripts[it.id] }.orEmpty()
    val form: List<Question> get() = active?.let { questions[it.id] }.orEmpty()

    /** The project whose chat is on screen. */
    val project: Project? get() = active?.project?.let { id -> projects.firstOrNull { it.id == id } }

    /** A project's threads by state: counted here once they are all here, which frames keep up to date. */
    fun counts(project: Project): Map<String, Int> =
        if (project.id in listed) threads[project.id].orEmpty().groupingBy(ProjectThread::state).eachCount() else project.counts

    /** Whether Run now has something to do: the scout is neither working (its chat or a thread) nor paused. */
    fun canRun(project: Project): Boolean {
        val counts = counts(project)
        return !project.paused && !project.running && (counts["working"] ?: 0) + (counts["landing"] ?: 0) == 0 &&
            chats.none { it.id == project.chat && it.busy }
    }

    /** The scouts as they are listed: the ones with work to review first, then by task. */
    val scouts: List<Project>
        get() = projects.sortedWith(compareByDescending<Project> { reviews(counts(it)) }.thenBy(String.CASE_INSENSITIVE_ORDER, Project::task))

    /** The scouts' finished work to look at, all of it. */
    val toReview: Int get() = projects.sumOf { reviews(counts(it)) }

    /** The plan waiting for a go-ahead in the chat on screen: a form of one question, with a bar of its own. */
    val plan: Question? get() = form.singleOrNull()?.takeIf { it.header == "Plan" }

    /** Your messages in this chat can be reworded: not a scout's, nor with a model on the phone, nor Conductor's, of which there is only one. */
    val canRewrite: Boolean get() = active?.let { !it.onPhone && it.project.isEmpty() && !isConductor(it) } ?: false

    /** What you said that a reply on screen answers; null for one that came by itself, as a scheduled run's does. */
    fun asked(reply: Message): Message? = messages.takeWhile { it.id != reply.id }.lastOrNull { it.role != Role.Note && !it.queued }?.takeIf { it.role == Role.User }

    /** What a chat is listed by: its title, a scout's task. */
    fun name(chat: ChatInfo): String =
        projects.firstOrNull { it.id == chat.project }?.task ?: chat.title.ifEmpty { "New chat" }
}

/** A computer's conversations as they were when another came into use, and what a new chat there was set to. */
data class Shelf(
    val transcripts: Map<String, List<Message>>, val nextModel: String?, val nextEffort: String?, val nextFolder: Place?,
    val nextAccounts: Map<String, String> = emptyMap(),
    val conductor: Pair<ConductorState, ChatInfo>? = null,
)

/**
 * The chats and their transcripts, kept in step with the computer's frames (the protocol is written out at the top of
 * vision/server.py). It knows nothing of Android or the network, so the tests drive it with frames alone; the iPhone
 * app's VisionClient.swift is its twin, and a fix to one usually belongs in the other.
 *
 * Everything here runs on one thread (the app's main one).
 */
class Conversation(private val machine: Machine, private val now: () -> Long = System::currentTimeMillis) {
    interface Machine {
        /** False when there is no connection to send on. */
        fun send(frame: JsonObject): Boolean

        /** Get GET /history for a chat and hand it to [applyHistory], with the `historyId` it had when asked. */
        fun fetchHistory(chat: String, historyId: String)

        /** Get the chat's history for the message being reworded, and hand it to [branch]; null when it can't be had. */
        fun findRow(rewrite: Rewrite, message: Outgoing)

        /** Get GET /chats and hand over what it lists. */
        fun fetchChats(then: (List<JsonObject>) -> Unit) = Unit

        fun toast(text: String)

        /** The computer can't be reached now. */
        val away: Boolean

        /** A message that never reached a chat: back into the composer. */
        fun giveBack(message: Outgoing)
    }

    private val _state = MutableStateFlow(ChatsState())
    val state: StateFlow<ChatsState> = _state.asStateFlow()
    private var s by _state::value

    private val _board = MutableStateFlow(ConductorBoard())
    /** What Conductor says is going on, and what a tap is doing about it: apart from the rest, as it changes as often as once a second. */
    val board: StateFlow<ConductorBoard> = _board.asStateFlow()

    fun editBoard(change: (ConductorBoard) -> ConductorBoard) {
        _board.value = change(_board.value)
    }

    /** Chats closed while the app ran: a late frame about one can't bring it back. */
    private val closed = mutableSetOf<String>()
    private val loadedHistory = mutableMapOf<String, String>()     // chat → the history_id its transcript came from
    private val leftQueue = mutableMapOf<String, List<Message>>()  // queued messages taken out here since the last turn began
    private val streamed = mutableMapOf<String, Int>()             // characters of the running reply so far
    private val splitAt = mutableMapOf<String, Int>()              // …and where the last message sent into it split it
    private val pendingDeltas = linkedMapOf<String, String>()      // streamed text not drawn yet
    /** Messages from further back than the history shown, put there by a search: each with its place in the whole conversation. */
    private val older = mutableMapOf<String, Pair<String, List<Pair<Int, Message>>>>()
    private var arriving: ((String) -> Unit)? = null               // told the id of the chat on its way
    private var wantsNewChat = false
    private var pendingSend: Outgoing? = null                      // typed with no chat open: for the one on its way
    private var branching: Pair<Rewrite, Outgoing>? = null         // a message reworded: what the chat on its way starts from

    /** A call is running: what is sent is answered aloud. */
    var inCall = false
        set(value) { field = value; syncVoiceMode() }

    private var canSayVoiceMode = false  // hello's "voice_mode": the computer takes `voice_mode` frames
    private var voiceModeSent = false    // what this connection last told it

    /** Tell the computer whether voice mode is open here, so it keeps the voice loaded between the call's turns. */
    private fun syncVoiceMode() {
        if (!canSayVoiceMode || inCall == voiceModeSent) return
        if (machine.send(frame("voice_mode", "on" to inCall))) voiceModeSent = inCall  // not sent: hello says it again
    }

    /** The chat opened here for the last message sent with none open. */
    var opened: String? = null
        private set

    /** The chat on screen has had words of its running reply. Before that, all it can have said aloud is "Hmm." */
    val replyStarted: Boolean get() = s.active?.let { (streamed[it.id] ?: 0) > 0 } ?: false

    // -- what the user does

    /** True once it is on its way; false leaves it with the composer. */
    fun send(message: Outgoing): Boolean {
        val text = message.text.trim()
        if (text.isEmpty() && message.attachments.isEmpty()) return false
        if (s.onPhone && message.attachments.isNotEmpty()) {
            machine.toast("A model on the phone reads text only. Take the attachment off first.")
            return false
        }
        s.rewriting?.let { rewrite ->
            if (wantsNewChat) return false
            if (machine.away) return false.also { machine.toast("Not connected to Vision") }
            s = s.copy(rewriting = null)
            wantsNewChat = true
            branching = rewrite to Outgoing(text, message.attachments)
            machine.findRow(rewrite, Outgoing(text, message.attachments))
            return true
        }
        if (branching != null) return false  // what is typed next belongs in the chat on its way
        // Not a message: the computer restarts Vision once every reply has finished (a toast says so).
        if (!s.onPhone && text.lowercase() == "/restart" && message.attachments.isEmpty()) return machine.send(frame("restart"))
        s.active?.let { return sendTo(it, text, message) }
        if (wantsNewChat) return false  // one is already on its way
        val account = s.nextAccounts[s.provider]
        if (!machine.send(frame("new", "model" to s.nextModel, "effort" to s.nextEffort, "workdir" to s.nextFolder?.path, "account" to account))) return false
        wantsNewChat = true
        pendingSend = message
        return true
    }

    private fun said(text: String, attachments: List<String>, queued: Boolean = false) = Message(
        Role.User, text, imagePaths = attachments.filter(Message::isMedia), files = attachments.filterNot(Message::isMedia),
        attached = attachments, queued = queued,
    )

    private fun sendTo(chat: ChatInfo, text: String, message: Outgoing): Boolean {
        val attachments = message.attachments
        val sent = machine.send(
            frame(
                "message", "chat" to chat.id, "text" to text,
                "speak" to (message.spoken || (inCall && !chat.busy)), "voice" to message.spoken, "talk" to inCall,
                "images" to attachments.ifEmpty { null },
            )
        )
        if (!sent) return false
        // With a plan waiting, the computer takes words for the answer to it: they show there, not as a message.
        if (s.plan != null && chat.id == s.active?.id && attachments.isEmpty() && text.isNotEmpty()) {
            s = s.copy(questions = s.questions - chat.id)
            return true
        }
        edit(chat.id) { it + said(text, attachments, queued = chat.busy) }
        return true
    }

    /** One of your messages back into the composer: what is sent next takes its place, in a new chat. */
    fun rewrite(message: Message) {
        val chat = s.active ?: return
        if (!s.canRewrite || message.role != Role.User || message.queued) return
        s = s.copy(rewriting = Rewrite(chat.id, message))
    }

    fun keepAsItWas() {
        s = s.copy(rewriting = null)
    }

    /**
     * The reworded message on its way: the computer opens a chat with what came before it, and asks it there. It finds the
     * message by its row in its own history and its exact words, so `rows` are those; null when they couldn't be had.
     */
    fun branch(rewrite: Rewrite, message: Outgoing, rows: List<JsonObject>?) {
        if (branching?.first != rewrite) return  // another computer since
        val list = s.transcripts[rewrite.chat].orEmpty().filterNot { it.queued }
        val place = list.indexOfFirst { it.id == rewrite.message.id }
        // The same words may have been sent twice: how many of them come after this one.
        val after = if (place < 0) 0 else list.drop(place + 1).count { it.sameTurn(rewrite.message) }
        val same = rows.orEmpty().indices.filter { at ->
            rows!![at].string("role") == "user" && Message.fromServer(Role.User, rows[at].string("text").orEmpty()).sameTurn(rewrite.message)
        }
        val at = same.getOrNull(same.size - 1 - minOf(after, same.size - 1))
        val sent = at != null && machine.send(
            frame(
                "branch", "chat" to rewrite.chat, "at" to at, "was" to rows!![at].string("text"), "text" to message.text,
                "images" to message.attachments.ifEmpty { null },
            )
        )
        if (sent) return
        if (rows != null && at == null) machine.toast("That message is no longer in this chat.")
        giveUpNewChat()
    }

    /** The message a reply answered, asked again. */
    fun retry(reply: Message) {
        val chat = s.active ?: return
        if (chat.busy) return machine.toast(if (s.replying) "Vision is still replying." else "Its agents are still working.")
        val asked = s.asked(reply) ?: return
        sendTo(chat, asked.text, Outgoing(asked.text, asked.attachments))
    }

    /** Your own title for a chat, the same on every app. */
    fun rename(id: String, title: String) {
        val words = title.trim().replace(Regex("\\s+"), " ")
        if (words.isEmpty() || s.chats.none { it.id == id && it.title != words }) return
        if (machine.send(frame("rename", "chat" to id, "title" to words))) editChat(id) { it.copy(title = words) }
    }

    /** A queued message out of the queue, here and on the computer; `edit` puts it back into the composer. */
    fun unqueue(message: Message, edit: Boolean = true) {
        val chat = s.active ?: return
        if (!message.queued) return
        // `keep`: its uploads come back with it, so the computer doesn't delete them.
        val sent = machine.send(
            frame(
                "unqueue", "chat" to chat.id, "text" to message.text,
                "images" to message.attachments.ifEmpty { null }, "keep" to if (edit) true else null,
            )
        )
        if (!sent) return
        leftQueue[chat.id] = leftQueue[chat.id].orEmpty() + message
        edit(chat.id) { list -> list.filterNot { it.id == message.id } }
        if (edit) machine.giveBack(Outgoing(message.text, message.attachments))
    }

    /** A queued message into the running reply now. A model that can't take one leaves it queued (the computer says so). */
    fun sendNow(message: Message) {
        val chat = s.active ?: return
        if (!message.queued) return
        val sent = machine.send(
            frame("steer", "chat" to chat.id, "text" to message.text, "images" to message.attachments.ifEmpty { null })
        )
        if (sent) leftQueue[chat.id] = leftQueue[chat.id].orEmpty() + message
    }

    fun cancel() {
        s.active?.let { machine.send(frame("cancel", "chat" to it.id)) }
    }

    /** One running agent; the reply and the others go on. */
    fun stopAgent(chat: String, id: String) {
        machine.send(frame("stop_agent", "chat" to chat, "id" to id))
    }

    /** A chat's turn: the reply if it is still being written, and every agent under it. */
    fun stopAll(chat: String) {
        machine.send(frame("cancel", "chat" to chat))
    }

    /** The end of the chat's `/goal`; the reply under way finishes. */
    fun clearGoal() {
        s.active?.let { machine.send(frame("message", "chat" to it.id, "text" to "/goal clear")) }
    }

    /** A call in this chat is over: its reply carries on in words alone. */
    fun hush(chat: String) {
        machine.send(frame("hush", "chat" to chat))
    }

    /** The chat on screen in a terminal window on the computer. */
    fun openOnComputer() {
        s.active?.takeIf { it.source != "terminal" }?.let { machine.send(frame("open_terminal", "chat" to it.id)) }
    }

    /**
     * Away from the computer it is one on the phone, if a model is there; `computer`: never, as for one just switched to.
     * A model picked for a new chat that was never sent goes with it: a fresh one starts on the default. Only a folder
     * picked for the new chat already on screen keeps its pick.
     */
    fun startNewChat(folder: Place? = null, computer: Boolean = false) {
        val phone = s.phoneModels.firstOrNull()?.id.takeIf { machine.away && folder == null && !computer }
        val same = folder != null && !computer && s.active == null
        s = s.copy(
            drafting = true, landing = null, rewriting = null, nextFolder = folder,
            nextModel = phone ?: s.nextModel.takeIf { next -> same && s.phoneModels.none { it.id == next } },
            nextEffort = s.nextEffort.takeIf { same },
            nextAccounts = if (same) s.nextAccounts else emptyMap(),
        )
    }

    /** …or wherever the computer is. */
    fun startOnPhone() {
        s = s.copy(drafting = true, rewriting = null, nextModel = s.phoneModels.firstOrNull()?.id ?: return)
    }

    /** The models on the phone as they are now. */
    fun phoneModels(ready: List<ModelCatalogue.Entry>) {
        val wasNext = s.phoneModels.any { it.id == s.nextModel }
        s = s.copy(phoneModels = ready)
        if (wasNext && !s.onPhone && s.active == null) s = s.copy(nextModel = null)
        // The first one there is, for a new chat that was waiting for it.
        if (s.drafting && s.nextModel == null && machine.away) s = s.copy(nextModel = ready.firstOrNull()?.id)
    }

    /**
     * A folder picked on the empty screen. A chat's folder is fixed when it opens, so a fresh one starts there, and the
     * untouched chat it replaces is closed. Not one in a terminal: closing it would quit that terminal.
     */
    fun moveTo(folder: Place) {
        val old = s.active
        val untouched = s.messages.isEmpty()
        startNewChat(folder)
        if (old != null && untouched && !old.busy && old.source != "terminal") close(old.id)
    }

    /** A project's chat: the one open already, or the computer opens it in the project's folder. */
    fun openProject(project: Project) {
        if (s.chats.any { it.id == project.chat }) return select(project.chat)
        if (wantsNewChat) return
        wantsNewChat = machine.send(frame("new", "project" to project.id))
    }

    /** A project as the computer has it now. */
    fun keep(project: Project) {
        val known = s.projects.any { it.id == project.id }
        s = s.copy(projects = if (known) s.projects.map { if (it.id == project.id) project else it } else listOf(project) + s.projects)
    }

    /** Retired: it leaves the list, and its chat carries on as an ordinary one. */
    fun drop(project: String) {
        s = s.copy(projects = s.projects.filterNot { it.id == project })
    }

    fun keep(thread: ProjectThread) {
        val list = s.threads[thread.project].orEmpty()
        val old = list.firstOrNull { it.id == thread.id }
        val fresh = if (thread.runs == null) thread.copy(runs = old?.runs) else thread  // a frame carries none
        s = s.copy(threads = s.threads + (thread.project to if (old == null) list + fresh else list.map { if (it.id == fresh.id) fresh else it }))
    }

    /** All of a project's threads. */
    fun keepAll(project: String, threads: List<ProjectThread>) {
        s = s.copy(threads = s.threads + (project to threads), listed = s.listed + project)
    }

    private fun editProject(id: String?, change: (Project) -> Project) {
        s = s.copy(projects = s.projects.map { if (it.id == id) change(it) else it })
    }

    /** An earlier conversation as a chat of its own, or the chat that already has it. */
    fun resume(id: String, provider: String, then: ((String) -> Unit)? = null) {
        if (wantsNewChat) return
        wantsNewChat = machine.send(frame("resume", "session_id" to id, "provider" to provider.ifEmpty { null }))
        arriving = then.takeIf { wantsNewChat }
    }

    /**
     * The messages around one a search found (POST /search/context): `rows` of the conversation from its `start`th on, the
     * one meant at `target`. What isn't on screen joins it above, and the screen goes to that one.
     */
    fun show(id: String, rows: List<JsonObject>, target: Int, start: Int) {
        val chat = s.chats.firstOrNull { it.id == id } ?: return
        if (s.active?.id != id || target !in rows.indices) return
        val around = rows.map(::historyRow)
        val shown = s.transcripts[id].orEmpty()
        val before = older[id]?.takeIf { it.first == chat.historyId }?.second.orEmpty()
        val new = around.withIndex().filter { (_, row) -> shown.none { it.sameTurn(row) } }.map { (i, row) -> start + i to row }
        if (new.isNotEmpty()) {
            val all = (before + new).sortedBy { it.first }
            older[id] = chat.historyId to all
            val had = before.mapTo(HashSet()) { it.second.id }
            edit(id) { list -> all.map { it.second } + list.filter { it.id !in had } }
        }
        s = s.copy(found = shown.lastOrNull { it.sameTurn(around[target]) }?.id ?: around[target].id)
    }

    fun foundSeen() {
        s = s.copy(found = null)
    }

    /** "auto", or "plan". The computer's next word on the chat confirms it. */
    fun setMode(mode: String) {
        s.active?.let { machine.send(frame("mode", "chat" to it.id, "mode" to mode)) }
    }

    /** Run a command in the chat's folder on the computer; its row comes back as `shell` frames. */
    fun runShell(command: String): Boolean {
        val chat = s.active ?: return false
        return machine.send(frame("shell", "chat" to chat.id, "text" to command.trim()))
    }

    fun stopShell() {
        s.active?.let { machine.send(frame("shell_stop", "chat" to it.id)) }
    }

    /** The conversation carries on from a summary of itself, and its context empties. */
    fun compact() {
        s.active?.let { machine.send(frame("compact", "chat" to it.id)) }
    }

    fun voicePower(on: Boolean) {
        s = s.copy(voiceOn = on)
    }

    fun voiceWarm(on: Boolean) {
        s = s.copy(voiceWarm = on)
    }

    fun select(id: String) {
        s = s.copy(
            drafting = false, activeId = id, landing = null, found = null, rewriting = s.rewriting?.takeIf { it.chat == id },
            answering = s.answering?.takeIf { id == s.conductorChat },
        )
        if (s.transcripts[id] == null) askHistory(id)
    }

    /** Conductor's chat on screen: the row on top of the drawer. */
    fun openConductor() {
        s.conductorChat?.let(::select)
    }

    /** Answer a question of Conductor's in words: the composer's next send is the answer. Null: after all not. */
    fun answerInWords(question: ConductorItem?) {
        if (question != null) openConductor()
        s = s.copy(answering = question?.takeIf { s.onConductor })
    }

    fun close(id: String) {
        machine.send(frame("close", "chat" to id))
    }

    fun setPinned(id: String, on: Boolean) {
        if (machine.send(frame("pin", "chat" to id, "pinned" to on))) editChat(id) { it.copy(pinned = on) }
    }

    fun switchModel(model: String, effort: String?) {
        val chat = s.active
        if (chat == null) s = s.copy(nextModel = model, nextEffort = effort ?: s.nextEffort)
        else machine.send(frame("model", "chat" to chat.id, "model" to model, "effort" to effort))
    }

    /** Another account for the chat on screen, or the next one. The chat's own shows once the computer has moved it. */
    fun pickAccount(provider: String, id: String) {
        val chat = s.active
        if (chat == null) s = s.copy(nextAccounts = s.nextAccounts + (provider to id))
        else machine.send(frame("account", "chat" to chat.id, "account" to id))
    }

    /** What a catalogue says of the accounts and of whose each model is; `defaults`: it is what new chats start on. */
    fun note(list: ModelCatalogue, defaults: Boolean = false) {
        val tabs = list.tabs.filter { it.provider != null }
        s = s.copy(
            startAccounts = tabs.mapNotNull { tab -> tab.accounts?.firstOrNull { it.default }?.let { tab.provider!! to it.id } }.toMap(),
            severalAccounts = tabs.filter { (it.accounts?.size ?: 0) > 1 }.map { it.provider!! }.toSet(),
            modelProviders = s.modelProviders + tabs.flatMap { tab -> tab.models.map { it.id to tab.provider!! } },
            startModel = if (defaults) list.current else s.startModel,
        )
    }

    /** null declines the form. */
    fun answer(answers: Map<String, String>?) {
        val chat = s.active ?: return
        if (machine.send(frame("answer", "chat" to chat.id, "answers" to (answers ?: JsonNull)))) {
            s = s.copy(questions = s.questions - chat.id)
        }
    }

    // -- the connection

    /** What to keep of this computer's while another is in use: its finished turns, and the new chat's picks. */
    fun shelf() = Shelf(
        s.transcripts.filterKeys { !isPhoneChat(it) }.filterValues { it.isNotEmpty() }
            .mapValues { (_, list) -> list.takeLast(80).filter { !it.streaming && !it.queued } },
        s.nextModel.takeUnless { next -> s.phoneModels.any { it.id == next } }, s.nextEffort, s.nextFolder, s.nextAccounts,
        board.value.state?.let { state -> s.chats.firstOrNull { it.id == state.chat }?.let { state to it } },
    )

    /**
     * Just switched to a computer: what was kept of it, and its chats as last seen, stand in at once until it says hello,
     * so the drawer keeps its rows and a chat opened from one is on screen straight away.
     */
    fun restore(shelf: Shelf?, standIns: List<ChatInfo>) {
        val known = s.chats.map { it.id }.toSet()
        s = s.copy(
            chats = s.chats + standIns.filter { it.id !in known },
            transcripts = (shelf?.transcripts.orEmpty() + s.transcripts),
            nextModel = if (shelf != null && !s.onPhone) shelf.nextModel else s.nextModel,
            nextEffort = shelf?.nextEffort ?: s.nextEffort,
            nextFolder = shelf?.nextFolder ?: s.nextFolder,
            nextAccounts = shelf?.nextAccounts ?: s.nextAccounts,
        )
        shelf?.conductor?.takeIf { s.conductorChat == null }?.let { (state, chat) ->
            s = s.copy(chats = s.chats + chat)
            takeConductor(state)
        }
    }

    /** Its history was asked for, whatever came back: the chat opening has had its look. */
    fun landed(id: String) {
        if (s.landing == id && !machine.away) s = s.copy(landing = null)
    }

    /** Another computer's chat, opened from its row: it is the one on screen, opening, until its history is here. */
    fun expect(id: String) {
        s = s.copy(drafting = false, activeId = id, landing = id, rewriting = null)
    }

    /**
     * Another Vision, or none: everything here was the last one's, but for the chats on the phone. `shared`: the next
     * computer has the same Conductor, so its chat stays, and stays on screen.
     */
    fun clear(shared: Boolean = false) {
        val kept = s.conductorChat.takeIf { shared }
        fun stays(id: String) = id == kept || isPhoneChat(id)
        s = ChatsState(
            s.chats.filter { stays(it.id) }, transcripts = s.transcripts.filterKeys(::stays), activeId = s.activeId?.takeIf(::stays), drafting = s.drafting && s.onPhone,
            nextModel = s.nextModel.takeIf { s.drafting && s.onPhone }, phoneModels = s.phoneModels, questions = s.questions.filterKeys { it == kept },
            liveAgents = s.liveAgents.filterKeys { it == kept }, crew = s.crew.filterKeys { it == kept }, conductorChat = kept, answering = s.answering.takeIf { shared },
        )
        if (!shared) _board.value = ConductorBoard()
        for (kept in listOf(loadedHistory, leftQueue, streamed, splitAt, pendingDeltas)) kept.keys.retainAll(::isPhoneChat)
        older.clear()
        arriving = null
        closed.clear()
        wantsNewChat = false
        pendingSend = null
        branching = null
    }

    fun connectionLost() {
        flushDeltas()
        for (chat in s.chats) if (chat.busy && !chat.onPhone) {
            withStreaming(chat.id) { it.copy(status = "connection lost; Vision carries on, reconnecting…") }
        }
        giveUpNewChat()
    }

    /** The chat that was on its way isn't coming: its first message goes back to the composer. */
    private fun giveUpNewChat() {
        wantsNewChat = false
        arriving = null
        branching?.let { (rewrite, message) ->
            branching = null
            if (s.active?.id == rewrite.chat) s = s.copy(rewriting = rewrite)
            machine.giveBack(message)
        }
        pendingSend?.let(machine::giveBack)
        pendingSend = null
    }

    // -- what the computer says

    fun handle(ev: JsonObject) {
        val kind = ev.string("type").orEmpty()
        // Text still dripping lands before anything that follows it. (Conductor's list comes at any moment, about other work.)
        if (kind != "delta" && kind != "conductor") flushDeltas()
        when (kind) {
            "hello" -> return applyHello(ev)
            "chat" -> return applyChat(ev)
            "conductor" -> {
                val old = s.conductorChat
                takeConductor(ConductorState.from(ev))
                if (old != null && old != s.conductorChat) followConductor(old)
                return
            }
            "chat_closed" -> {
                // Conductor's own is never closed, only put aside for another computer's: its list says which comes instead.
                if (ev.string("chat") == s.conductorChat) return
                // `moved_to`: the computer closed a duplicate of a conversation a terminal has open; follow it there.
                ev.string("chat")?.let { remove(it, ev.string("moved_to")) }
                return
            }
            "error" -> {
                machine.toast(ev.string("text") ?: "Something went wrong")
                if (wantsNewChat) giveUpNewChat()
                return
            }
            "voice_power" -> {  // switched here, on another phone or in a terminal
                voicePower(ev.bool("on") ?: true)
                return
            }
            "voice_warm" -> {
                voiceWarm(ev.bool("on") ?: true)
                return
            }
            "toast" -> {
                ev.string("text")?.let(machine::toast)
                return
            }
            "project" -> {
                ev.obj("project")?.let(Project::from)?.let(::keep)
                return
            }
            "project_removed" -> {
                ev.string("project")?.let(::drop)
                return
            }
            "checkin" -> {  // a scout's scheduled run began or ended; what it says comes with the chat's history
                editProject(ev.string("project")) { it.copy(running = ev.string("state") == "started") }
                return
            }
            "voice_loading" -> {
                val loading = VoiceLoading.from(ev)
                s = s.copy(voiceLoading = loading?.line)
                if (inCall) loading?.problem?.let(machine::toast)
                return
            }
            "thread" -> {
                ev.obj("thread")?.let { ProjectThread.from(it, ev.string("project").orEmpty()) }?.let(::keep)
                return
            }
        }
        val chat = ev.string("chat") ?: return
        if (chat in closed) return
        when (kind) {
            "start" -> start(chat, ev)
            "delta" -> ev.string("text")?.let { text ->
                streamed[chat] = (streamed[chat] ?: 0) + text.codePointLength()
                pendingDeltas[chat] = pendingDeltas[chat].orEmpty() + text
            }
            "steered" -> steered(chat, ev)
            "status" -> {
                val tool = ev.string("tool").orEmpty()
                val label = ev.string("label") ?: if (tool.isEmpty()) "working…" else "using $tool…"
                withStreaming(chat) { it.copy(status = label) }
            }
            "background" -> setBackground(chat, ev.string("label").orEmpty())
            "crew" -> ev.obj("agent")?.let { raw ->
                val id = raw.string("id") ?: return
                val others = s.crew[chat].orEmpty()
                val agent = CrewAgent.from(raw)
                val next = if (agent != null && others.any { it.id == id }) others.map { if (it.id == id) agent else it }
                else others.filterNot { it.id == id } + listOfNotNull(agent)
                s = s.copy(crew = s.crew + (chat to next))
            }
            "agent" -> {
                noteAgent(chat, ev)
                applyAgent(chat, ev)
            }
            "tool" -> applyTool(chat, ev)
            "question" -> {
                val form = Question.list(ev.array("questions"))
                if (form.isEmpty()) return
                s = s.copy(questions = s.questions + (chat to form))
                editChat(chat) { it.copy(waiting = true) }
                withStreaming(chat) { it.copy(pausedAt = it.pausedAt ?: now()) }
            }
            "answered" -> {
                s = s.copy(questions = s.questions - chat)
                editChat(chat) { it.copy(waiting = false) }
                withStreaming(chat) { m ->
                    val waited = m.pausedAt?.let { now() - it } ?: 0  // the wait doesn't count towards the reply
                    m.copy(
                        startedAt = m.startedAt?.plus(waited), pausedAt = null, status = "working…",
                        answered = m.answered + listOfNotNull(AnsweredForm.from(ev, m.text.codePointLength())),
                    )
                }
            }
            "done" -> done(chat, ev)
            "note" -> {
                val update = JobUpdate.from(ev.obj("update"))  // how a job of Conductor's goes: quiet lines at the end of its chat
                if (update != null) edit(chat) { it.withNews(listOf(update)) } else ev.string("text")?.let { text -> edit(chat) { it + Message(Role.Note, text) } }
            }
            "shell" -> shell(chat, ev)
            "shell_output" -> edit(chat) { list ->
                list.replaceLast({ it.role == Role.Shell && it.shellRunning && it.text == ev.string("text") }) {
                    it.copy(shellOutput = ev.string("output").orEmpty())
                }
            }
        }
    }

    private fun start(chat: String, ev: JsonObject) {
        editChat(chat) { it.copy(busy = true, background = "", steers = emptyList()) }
        s = s.copy(liveAgents = s.liveAgents - chat)
        leftQueue.remove(chat)
        streamed[chat] = 0
        splitAt[chat] = 0
        val turn = Message.fromServer(Role.User, ev.string("text").orEmpty())
        val note = ev.string("note")
        edit(chat) { list ->
            val queued = list.firstOrNull { it.queued && it.sameTurn(turn) }
            val last = list.lastOrNull { it.role != Role.Note }
            val said = when {
                note != null -> list + Message(Role.Note, note)  // a project's threads stopping, or a scheduled run: not the user's words
                // Its turn has come: it sits right above its reply.
                queued != null -> list - queued + queued.copy(queued = false)
                // Sent from here. A model switch is noted just before the turn starts; the bubble moves under that note.
                last != null && last.sameTurn(turn) -> list - last + last
                else -> list + turn  // started from another client
            }
            val (waiting, rest) = said.partition(Message::queued)  // still queued: they stay at the bottom
            rest + liveReply(since = now()) + waiting
        }
    }

    /** A message went into the running reply: it sits where it went in, and the rest of the reply follows it. */
    private fun steered(chat: String, ev: JsonObject) {
        val sent = Message.fromServer(Role.User, ev.string("text").orEmpty())
        val list = s.transcripts[chat] ?: return
        val live = list.lastOrNull { it.streaming } ?: return
        val ended = live.pausedAt ?: now()
        val above = live.copy(
            streaming = false, held = false, status = "", pausedAt = null, durationMs = live.startedAt?.let { ended - it },
        )
        val user = list.firstOrNull { it.queued && it.sameTurn(sent) }
        val (waiting, said) = list.filter { it !== user }.map { if (it === live) above else it }.partition(Message::queued)
        // What jobs said meanwhile stands after the reply, all of it: as the computer has it once it is over.
        val (news, before) = said.partition { m -> m.updates.isNotEmpty() && list.indexOf(m) > list.indexOf(live) }
        edit(chat) { before + (user ?: sent).copy(queued = false) + liveReply(since = now()) + news + waiting }
        splitAt[chat] = streamed[chat] ?: 0
    }

    private fun done(chat: String, ev: JsonObject) {
        // After a split the last bubble holds only what came after the message sent in.
        val text = ev.string("text")?.dropCodePoints(splitAt[chat] ?: 0)
        splitAt[chat] = 0
        finishStreaming(chat, text, ev.string("error").orEmpty(), ev.double("duration_ms")?.toLong())
        val cards = ConductorItem.list(ev, "cards")  // what Conductor's reply started, reported on or asked
        if (cards.isNotEmpty()) edit(chat) { list -> list.replaceLast({ it.role == Role.Assistant }) { it.copy(cards = cards) }.oneCardEach() }
        val stillBusy = ev.bool("busy") ?: false
        editChat(chat) { it.copy(busy = stillBusy, waiting = false, background = "", steers = emptyList(), historyId = ev.string("history_id") ?: it.historyId) }
        s = s.copy(questions = s.questions - chat, liveAgents = s.liveAgents - chat)
        if (!stillBusy) askHistory(chat)
    }

    private fun shell(chat: String, ev: JsonObject) {
        val command = ev.string("text").orEmpty()
        editChat(chat) { it.copy(shellRunning = ev.bool("running") == true) }
        val isOpen = { m: Message -> m.role == Role.Shell && m.shellRunning && m.text == command }
        edit(chat) { list ->
            val ended = Message(Role.Shell, command, shellOutput = ev.string("output").orEmpty(), shellCode = ev.int("code"))
            when {
                ev.bool("running") == true -> list + Message(Role.Shell, command, shellRunning = true)
                list.any(isOpen) -> list.replaceLast(isOpen) { ended.copy(id = it.id) }
                else -> list + ended
            }
        }
    }

    /** The computer's list, from its hello or its `conductor` frame; null where there is none. */
    private fun takeConductor(new: ConductorState?) {
        if (s.conductorChat != new?.chat) s = s.copy(conductorChat = new?.chat)
        if (new == null) {
            _board.value = ConductorBoard()
            s = s.copy(answering = null)
            return
        }
        val old = _board.value
        if (new == old.state) return
        _board.value = old.take(new)
        if (s.answering?.let { new.item(it.id)?.state != ConductorItem.Stand.Question } == true) s = s.copy(answering = null)  // answered elsewhere
        // Settled, closed or stopped, here or on another device: its card's last words come with the history. All of it may
        // have had to wait for the computer Conductor lives on.
        val back = old.state?.unreachable != null && new.unreachable == null
        if (back || s.transcripts[new.chat].orEmpty().any { m -> m.cards.any { old.ends(it, new) } }) askHistory(new.chat)
    }

    /**
     * Conductor's chat is another one from now on: the computer in use was linked to another's, or let go. Whoever was
     * reading it goes on reading it there.
     */
    private fun followConductor(old: String) {
        val now = s.conductorChat ?: return
        fun move() {
            if (s.conductorChat != now || s.chats.none { it.id == now }) return
            val reading = s.activeId == old
            if (reading) s = s.copy(activeId = now)
            remove(old, null)
            if (s.transcripts[now] == null) askHistory(now)
        }
        if (s.chats.any { it.id == now }) move()
        else machine.fetchChats { rows ->
            rows.firstOrNull { it.string("chat") == now }?.let(::applyChat)
            move()
        }
    }

    private fun applyHello(ev: JsonObject) {
        val snapshots = ev.objects("chats")
        val onConductor = s.onConductor
        takeConductor(ConductorState.from(ev.obj("conductor")))
        val chats = s.chats.filter { it.onPhone } + snapshots.mapNotNull(ChatInfo::from)
        val ids = chats.map { it.id }.toSet()
        s = s.copy(
            chats = chats,
            projects = ev.objects("projects").mapNotNull(Project::from),
            listed = emptySet(),  // they may have moved on while the connection was down
            transcripts = s.transcripts.filterKeys { it in ids },
            // A form answered elsewhere while we were away is gone.
            questions = s.questions.filterKeys { id -> chats.any { it.id == id && it.waiting } },
            // This computer may have been linked to another's Conductor meanwhile, or let go: it is read on there.
            activeId = s.activeId.takeIf { it in ids } ?: s.conductorChat.takeIf { onConductor && it in ids } ?: s.copy(chats = chats).latest?.id,
            landing = s.landing.takeIf { it in ids },  // closed over there since it was listed
            canShell = ev.bool("shell") ?: false,
            canGoal = ev.bool("goal") ?: false,
            liveAgents = s.liveAgents.filterKeys { it in ids },
            crew = s.crew.filterKeys { it in ids },
            canCompact = ev.bool("compact") ?: false,
            canReadAloud = ev.bool("read_aloud") ?: false,
            canTranscribe = ev.bool("transcribe") ?: false,
            voiceOn = ev.bool("voice_on") ?: true,
            canSwitchVoice = ev.bool("voice_on") != null,
            voiceWarm = ev.bool("voice_warm"),
            voiceLoading = VoiceLoading.from(ev.obj("voice_loading"))?.line,
            rewriting = s.rewriting?.takeIf { it.chat in ids },
        )
        closed.removeAll(ids)
        snapshots.forEach(::takeSnapshot)
        canSayVoiceMode = ev.bool("voice_mode") ?: false
        voiceModeSent = false  // a new connection: a call still open says so again
        syncVoiceMode()
    }

    /** A chat's snapshot: new, changed, or the reply to our own `new`. */
    private fun applyChat(ev: JsonObject) {
        val info = ChatInfo.from(ev) ?: return
        val ours = wantsNewChat && ev.bool("opened") == true
        if (ours) closed -= info.id  // an earlier conversation can come back as the chat it was
        if (info.id in closed && !info.conductor) return
        s = s.copy(
            chats = if (s.chats.any { it.id == info.id }) s.chats.map { if (it.id == info.id) info else it } else s.chats + info
        )
        // Nothing was open and a chat appeared (a terminal, a scheduled run): it is the one on screen. Not while one of
        // our own is on its way.
        if (s.activeId == null && !wantsNewChat && !s.drafting && !info.onPhone && !s.isConductor(info)) s = s.copy(activeId = info.id)
        if (ours) {
            wantsNewChat = false
            if (pendingSend != null) opened = info.id  // before the screen has it: whoever sees it come asks
            s = s.copy(drafting = false, activeId = info.id, rewriting = null, nextModel = null, nextEffort = null, nextFolder = null, nextAccounts = emptyMap())
            pendingSend?.let { if (!sendTo(info, it.text.trim(), it)) machine.giveBack(it) }
            pendingSend = null
            // A message reworded: what came before it and its new words are on screen at once, and history follows.
            branching?.let { (rewrite, message) ->
                val list = s.transcripts[rewrite.chat].orEmpty()
                val place = list.indexOfFirst { it.id == rewrite.message.id }
                if (place >= 0) edit(info.id) { list.take(place) + said(message.text, message.attachments) }
            }
            branching = null
        }
        takeSnapshot(ev)
        if (ours) arriving.also { arriving = null }?.invoke(info.id)
    }

    private fun takeSnapshot(ev: JsonObject) {
        val chat = ChatInfo.from(ev) ?: return
        val form = Question.list(ev.array("questions"))
        if (!chat.waiting) s = s.copy(questions = s.questions - chat.id)
        else if (form.isNotEmpty() && s.questions[chat.id] != form) s = s.copy(questions = s.questions + (chat.id to form))
        if (ev.array("crew") != null) s = s.copy(crew = s.crew + (chat.id to ev.objects("crew").mapNotNull(CrewAgent::from)))
        reconcile(chat)
        if (chat.busy) {
            ev.objects("agents").forEachIndexed { n, row ->
                noteAgent(chat.id, row)
                applyAgent(chat.id, row, spot(chat, row.int("at"), chat.steers.count { it.agents <= n }))
            }
            ev.objects("tools").forEachIndexed { n, row -> applyTool(chat.id, row, spot(chat, row.int("at"), chat.steers.count { it.tools <= n })) }
        }
    }

    /** Bring the transcript in line with the computer's view of a chat, after connecting or a change. */
    private fun reconcile(chat: ChatInfo) {
        val list = s.transcripts[chat.id].orEmpty()
        if (!chat.busy) {
            s = s.copy(liveAgents = s.liveAgents - chat.id)
            // The turn ended while we were away, so its `done` never landed: the bubble would spin for ever.
            val stale = list.any(Message::streaming)
            if (stale) finishStreaming(chat.id, chat.partial.ifEmpty { null }, "", null)
            syncQueued(chat)
            if (stale || list.isEmpty() || chat.historyId != loadedHistory[chat.id]) askHistory(chat.id)
            return
        }
        val turn = Message.fromServer(Role.User, chat.userText)
        val began = now() - chat.elapsedMs
        val still = chat.waiting || chat.background.isNotEmpty()  // the computer's count holds: on a question, or with the reply finished
        val liveAt = list.indexOfLast(Message::streaming)
        // A live bubble whose turn is not the one running: that reply ended and another began while we were away.
        val stale = liveAt >= 0 && chat.userText.isNotEmpty() &&
            list.take(liveAt).none { it.role == Role.User && !it.queued && it.sameTurn(turn) }
        if (liveAt >= 0 && !stale) {
            withStreaming(chat.id) { m ->
                // partial is the whole reply; this bubble holds only what came after the last message sent into it.
                val text = if (chat.partial.isEmpty()) m.text else chat.partial.dropCodePoints(splitAt[chat.id] ?: 0)
                m.copy(
                    text = text,
                    status = if (text.isEmpty() && chat.background.isEmpty()) "working…" else "",
                    held = chat.background.isNotEmpty(),
                    // The computer's elapsed time leaves out time spent waiting on a question, and holds still during one.
                    startedAt = if (m.startedAt == null || still != (m.pausedAt != null)) began else m.startedAt,
                    pausedAt = if (still) m.pausedAt ?: now() else null,
                )
            }
        } else {
            var rest = list
            if (stale) {
                rest = rest.map { if (it.streaming) it.copy(streaming = false, status = "") else it }
                streamed[chat.id] = 0
                splitAt[chat.id] = 0
                loadedHistory.remove(chat.id)
            }
            val queued = rest.firstOrNull { it.queued && it.sameTurn(turn) }
            val lastUser = rest.lastOrNull { it.role == Role.User && !it.queued }
            if (queued != null) rest = rest - queued + queued.copy(queued = false)
            else if (chat.userText.isNotEmpty() && lastUser?.sameTurn(turn) != true) rest = rest + turn
            val (waiting, said) = rest.partition(Message::queued)
            val live = liveReply(chat.partial, began).let { if (still) it.copy(pausedAt = now()) else it }
                .let { if (chat.background.isNotEmpty()) it.copy(held = true, status = "") else it }
            edit(chat.id) { said + live + waiting }
        }
        weave(s.transcripts[chat.id].orEmpty(), chat, began)?.let { laid ->
            edit(chat.id) { laid }
            splitAt[chat.id] = chat.steers.last().at
        }
        syncQueued(chat)
        streamed[chat.id] = maxOf(streamed[chat.id] ?: 0, chat.partial.codePointLength())
        // Opened mid-reply there is only the turn in flight: pull the earlier ones in above it.
        if (chat.historyId != loadedHistory[chat.id]) askHistory(chat.id)
    }

    /**
     * Messages the running reply took in while this phone wasn't listening: no `steered` frame came for them, and they have
     * left the queue. The turn laid out again from the computer's account of it, each message where it went in; null when
     * nothing was missing. Its agent and tool rows follow from the same snapshot.
     */
    private fun weave(list: List<Message>, chat: ChatInfo, began: Long): List<Message>? {
        val live = list.indexOfLast(Message::streaming)
        if (chat.steers.isEmpty() || live < 0) return null
        val sent = chat.steers.map { Message.fromServer(Role.User, it.text) }
        val turn = Message.fromServer(Role.User, chat.userText)
        val mine = (0 until live).filter { list[it].role == Role.User && !list[it].queued }
        // Where the turn begins: its own message, with nothing of the user's after it but messages it took in.
        val start = mine.indices.firstOrNull { i ->
            var from = 0
            list[mine[i]].sameTurn(turn) && mine.drop(i + 1).all { j ->
                val k = (from until sent.size).firstOrNull { sent[it].sameTurn(list[j]) }
                if (k != null) from = k + 1
                k != null
            }
        } ?: return null
        if (mine.size - start - 1 >= sent.size) return null
        val begin = mine[start] + 1
        val old = list.subList(begin, live + 1)
        val bubbles = old.filter { it.role == Role.Assistant }
        // Question forms settled so far, by where in the whole reply they sit.
        var said = 0
        val forms = bubbles.flatMap { bubble ->
            bubble.answered.map { it.copy(at = said + it.at) }.also { said += bubble.text.codePointLength() }
        }
        val starts = listOf(0) + chat.steers.map(Steer::at)
        val taken = mutableSetOf<Long>()
        val laid = mutableListOf<Message>()
        for ((k, from) in starts.withIndex()) {
            val to = starts.getOrNull(k + 1)
            val words = chat.partial.dropCodePoints(from).let { if (to == null) it else it.takeCodePoints(maxOf(0, to - from)) }
            val settled = forms.filter { it.at >= from && (to == null || it.at < to) }.map { it.copy(at = it.at - from) }
            if (to == null) {
                laid += old.filter { it.role != Role.User && it.role != Role.Assistant }  // notes and commands in between
                laid += bubbles.last().copy(text = words, agents = emptyList(), tools = emptyList(), answered = settled, startedAt = began)
                break
            }
            laid += Message(
                Role.Assistant, words, id = bubbles.dropLast(1).getOrNull(k)?.id ?: Message.nextId(), answered = settled, durationMs = chat.steers[k].ms,
            )
            // The bubble sent from here if it is still about, with its photos; else as the computer has it.
            val own = (old + list.drop(live + 1).filter(Message::queued)).firstOrNull { it.id !in taken && it.role == Role.User && it.sameTurn(sent[k]) }
            own?.let { taken += it.id }
            laid += (own ?: sent[k]).copy(queued = false)
        }
        return list.take(begin) + laid + list.drop(live + 1).filter { it.id !in taken }
    }

    /**
     * Which bubble of the running turn a row in a snapshot belongs in (`after`: how many messages had been taken in before
     * it), and how far into it; null when the turn isn't split here as the computer has it, and the live bubble it is.
     */
    private fun spot(chat: ChatInfo, at: Int?, after: Int): Pair<Long, Int>? {
        val list = s.transcripts[chat.id].orEmpty()
        val bubbles = list.take(list.indexOfLast(Message::streaming) + 1).filter { it.role == Role.Assistant }.takeLast(chat.steers.size + 1)
        if (at == null || chat.steers.isEmpty() || bubbles.size != chat.steers.size + 1) return null
        val bubble = bubbles[after]
        return bubble.id to (at - (if (after == 0) 0 else chat.steers[after - 1].at)).coerceIn(0, bubble.text.codePointLength())
    }

    /**
     * The computer's queue is the one that counts: a message queued elsewhere shows up, and one taken out elsewhere goes.
     * One sent from here that the computer hasn't listed yet is still on its way, so it stays.
     */
    private fun syncQueued(chat: ChatInfo) {
        val list = s.transcripts[chat.id] ?: return
        val theirs = chat.queued.map { Message.fromServer(Role.User, it).copy(queued = true, queueSeen = true) }
        val kept = list.mapNotNull { m ->
            when {
                !m.queued -> m
                theirs.any { it.sameTurn(m) } -> if (m.queueSeen) m else m.copy(queueSeen = true)
                m.queueSeen -> null
                else -> m
            }
        }
        val left = leftQueue[chat.id].orEmpty()
        val added = theirs.filter { m -> kept.none { it.queued && it.sameTurn(m) } && left.none { it.sameTurn(m) } }
        if (added.isNotEmpty() || kept != list) edit(chat.id) { kept + added }
    }

    private fun askHistory(chat: String) {
        s.chats.firstOrNull { it.id == chat }?.let { machine.fetchHistory(chat, it.historyId) }
    }

    /** GET /history's rows for a chat, asked for while its history was `wanted`. */
    fun applyHistory(id: String, wanted: String, rows: List<JsonObject>) {
        val chat = s.chats.firstOrNull { it.id == id } ?: return
        if (chat.historyId != wanted) return
        val current = s.transcripts[id].orEmpty()
        val inFlight = Message.fromServer(Role.User, chat.userText)
        // What history must not touch: the turn in flight while busy, otherwise the trailing notes and queued messages.
        val tailStart = if (chat.busy) {
            val turn = if (chat.userText.isEmpty()) -1 else current.indexOfLast { !it.queued && it.sameTurn(inFlight) }
            listOf(turn, current.indexOfLast(Message::streaming)).firstOrNull { it >= 0 } ?: current.size
        } else {
            current.indexOfLast { it.role != Role.Note && !it.queued } + 1
        }
        // What jobs said during the reply under way stands after that reply, which isn't among the rows yet.
        val (waiting, past) = rows.partition { it.bool("late") == true }
        val late = waiting.flatMap(::updates)
        var fresh = past.map(::historyRow).oneCardEach()
        if (chat.busy && chat.userText.isNotEmpty()) {
            // The session log may already hold the turn in flight; the streaming bubble owns it until it is done.
            val at = fresh.indexOfLast { it.sameTurn(inFlight) }
            if (at >= 0) fresh = fresh.take(at)
        }
        // Bubbles already on screen keep their ids, so the view doesn't jump. Matched from the newest back, past the
        // notes on both sides: the computer keeps some, but not the screen's own.
        val shown = current.take(tailStart).filter { it.role != Role.Note }.asReversed()
        val matched = mutableMapOf<Long, Message>()
        val spoken = fresh.indices.filter { fresh[it].role != Role.Note }.asReversed()
        val merged = fresh.toMutableList()
        for ((at, twin) in spoken.zip(shown)) {
            val m = fresh[at]
            if (!m.sameTurn(twin)) break
            merged[at] = m.copy(
                id = twin.id, answered = twin.answered, agents = m.agents.ifEmpty { twin.agents }, tools = m.tools.ifEmpty { twin.tools },
                durationMs = m.durationMs ?: twin.durationMs,  // the computer forgets it on a restart; the screen keeps it
            )
            matched[twin.id] = merged[at]
        }
        loadedHistory[id] = wanted
        if (s.landing == id) s = s.copy(landing = null)
        // The computer agrees with the screen: swapping in its trimmed copy would only shift what is above.
        if (!chat.busy && matched.size >= 2) edit(id) { list ->
            val next = list.map { matched[it.id] ?: it }.withNewsOf(merged)
            val heard = next.flatMap(Message::updates).mapTo(HashSet(), JobUpdate::key)  // (the reply it came during may have ended just now)
            next.withNews(late.filter { it.key !in heard }).oneCardEach()
        }
        else {
            // Of what jobs said, the computer's rows hold all but what came since they were read. A message keeps its id, and
            // so its place on screen.
            val told = merged.flatMap(Message::updates).mapTo(HashSet(), JobUpdate::key)
            val taken = mutableSetOf<Long>()
            merged.replaceAll { row ->
                val here = if (row.updates.isEmpty()) null else current.firstOrNull { it.id !in taken && it.shares(row.updates) }
                if (here == null) row else row.copy(id = here.id.also(taken::add))
            }
            val tail = current.drop(tailStart).mapNotNull { row ->
                if (row.updates.isEmpty()) return@mapNotNull row
                val since = row.updates.filter { it.key !in told }
                if (since.isEmpty()) null else news(since).let { if (row.id in taken) it else it.copy(id = row.id) }
            }.withNews(late)
            val kept = older[id]?.takeIf { it.first == wanted }?.second.orEmpty().map { it.second }
            edit(id) { (kept.filter { row -> merged.none { it.id == row.id || it.sameTurn(row) } && tail.none { it.sameTurn(row) } } + merged + tail).newsJoined() }
        }
    }

    private fun updates(row: JsonObject): List<JobUpdate> = row.objects("updates").mapNotNull(JobUpdate::from)

    /** GET /history's rows as messages, for a look at a chat that isn't kept. */
    fun read(rows: List<JsonObject>): List<Message> = rows.map(::historyRow)

    private fun historyRow(row: JsonObject): Message {
        val text = row.string("text").orEmpty()
        val role = when (row.string("role")) {
            "user" -> Role.User
            "note" -> Role.Note
            "shell" -> return Message(
                Role.Shell, text, shellOutput = row.string("output").orEmpty(), shellCode = row.int("code"),
                shellRunning = row.bool("running") ?: false,
            )
            else -> Role.Assistant  // also an older computer's "checkin": what a scout's scheduled run said
        }
        if (role == Role.Note) updates(row).let { if (it.isNotEmpty()) return news(it) }
        val base = Message.fromServer(role, text)
        val error = row.string("error").orEmpty()
        return base.copy(
            text = if (error.isEmpty()) base.text else withError(base.text, error),
            isError = error.isNotEmpty(),
            agents = row.objects("agents").mapNotNull { a -> a.string("id")?.let { AgentRow(it, a.int("at") ?: 0).apply(a) } },
            tools = row.objects("tools").mapNotNull { t -> t.string("id")?.let { ToolRow(it, t.int("at") ?: 0).apply(t) } },
            durationMs = row.double("duration_ms")?.toLong(),
            cards = ConductorItem.list(row, "cards"),
        )
    }

    private fun remove(id: String, movedTo: String?) {
        closed += id
        loadedHistory.remove(id)
        older.remove(id)
        s = s.copy(liveAgents = s.liveAgents - id, crew = s.crew - id)
        s = s.copy(rewriting = s.rewriting?.takeIf { it.chat != id }, chats = s.chats.filterNot { it.id == id }, transcripts = s.transcripts - id, questions = s.questions - id)
        if (s.activeId != id) return
        val next = s.chats.firstOrNull { it.id == movedTo } ?: s.latest
        s = s.copy(activeId = next?.id)
        if (next != null && s.transcripts[next.id] == null) askHistory(next.id)
    }

    // -- streamed text

    val dripping: Boolean get() = pendingDeltas.isNotEmpty()

    /**
     * Let out a share of the streamed text not drawn yet. The words arrive in bursts, so each is spread over the next
     * frames and the reply flows. `dt` is in seconds.
     */
    fun drip(dt: Double) {
        val share = minOf(1.0, dt / 0.2)  // the backlog drains with a fifth-of-a-second time constant
        for ((chat, text) in pendingDeltas.toMap()) {
            val out = text.takeCodePoints(maxOf(1, ceil(text.codePointLength() * share).toInt()))
            if (out.length < text.length) pendingDeltas[chat] = text.substring(out.length) else pendingDeltas.remove(chat)
            withStreaming(chat) { it.copy(text = it.text + out, status = "") }
        }
    }

    private fun flushDeltas() {
        val pending = pendingDeltas.toMap()
        pendingDeltas.clear()
        for ((chat, text) in pending) withStreaming(chat) { it.copy(text = it.text + text, status = "") }
    }

    private fun liveReply(text: String = "", since: Long) =
        Message(Role.Assistant, text, status = if (text.isEmpty()) "working…" else "", streaming = true, startedAt = since)

    private fun finishStreaming(chat: String, text: String?, error: String, durationMs: Long?) {
        if (s.transcripts[chat]?.any(Message::streaming) != true) {
            if (error.isNotEmpty()) edit(chat) { it + Message(Role.Note, error) }
            return
        }
        withStreaming(chat) { m ->
            val said = text?.ifEmpty { null } ?: m.text
            m.copy(
                text = when (error) {
                    "" -> said
                    "cancelled" -> listOf(said, "(cancelled)").filter(String::isNotEmpty).joinToString("\n\n")
                    else -> withError(said, error)
                },
                isError = error.isNotEmpty() && error != "cancelled",
                status = "", streaming = false, held = false, pausedAt = null,
                durationMs = durationMs ?: m.startedAt?.let { (m.pausedAt ?: now()) - it },
            )
        }
    }

    /** A failed reply's words with why it failed under them, unless they already say it. */
    private fun withError(text: String, error: String): String {
        val note = "Vision could not answer: $error"
        val body = text.trim()
        return if (body == error || body.endsWith(note)) text else listOf(text, note).filter(String::isNotEmpty).joinToString("\n\n")
    }

    // -- rows inside a reply

    /**
     * The reply is finished and only background work is left (`label`), or the model is at work again (""): the bubble's
     * timer holds still meanwhile, and it is drawn as the finished reply it is.
     */
    private fun setBackground(chat: String, label: String) {
        editChat(chat) { it.copy(background = label) }
        val on = label.isNotEmpty()
        withStreaming(chat) { m ->
            when {
                m.held == on -> m
                on -> m.copy(held = true, pausedAt = m.pausedAt ?: now(), status = "")
                else -> m.copy(held = false, startedAt = m.startedAt?.plus(m.pausedAt?.let { now() - it } ?: 0), pausedAt = null)
            }
        }
    }

    private fun noteAgent(chat: String, ev: JsonObject) {
        val id = ev.string("id") ?: return
        val rows = s.liveAgents[chat].orEmpty()
        val next = if (rows.any { it.id == id }) rows.map { if (it.id == id) it.apply(ev) else it } else rows + AgentRow(id, ev.int("at") ?: 0).apply(ev)
        s = s.copy(liveAgents = s.liveAgents + (chat to next))
    }

    private fun applyAgent(chat: String, ev: JsonObject, spot: Pair<Long, Int>? = null) {
        val id = ev.string("id") ?: return
        // A row that began before a message was sent into the reply lives in the bubble above it.
        val holds = { m: Message -> m.role == Role.Assistant && m.agents.any { it.id == id } }
        if (s.transcripts[chat]?.any(holds) == true) {
            edit(chat) { list -> list.replaceLast(holds) { m -> m.copy(agents = m.agents.map { if (it.id == id) it.apply(ev) else it }) } }
        } else {
            putRow(chat, spot, ev) { m, at -> m.copy(agents = (m.agents + AgentRow(id, at).apply(ev)).sortedBy(AgentRow::at)) }
        }
    }

    private fun putRow(chat: String, spot: Pair<Long, Int>?, ev: JsonObject, put: (Message, Int) -> Message) {
        if (spot == null) withStreaming(chat) { put(it, place(chat, it, ev.int("at"))) }
        else edit(chat) { list -> list.map { if (it.id == spot.first) put(it, spot.second) else it } }
    }

    private fun applyTool(chat: String, ev: JsonObject, spot: Pair<Long, Int>? = null) {
        val id = ev.string("id") ?: return
        val holds = { m: Message -> m.role == Role.Assistant && m.tools.any { it.id == id } }
        if (s.transcripts[chat]?.any(holds) == true) {
            edit(chat) { list -> list.replaceLast(holds) { m -> m.copy(tools = m.tools.map { if (it.id == id) it.apply(ev) else it }) } }
        } else {
            putRow(chat, spot, ev) { m, at -> m.copy(tools = (m.tools + ToolRow(id, at).apply(ev)).sortedBy(ToolRow::at)) }
        }
    }

    /** Where in this bubble a row goes: the computer counts from the start of the whole reply. */
    private fun place(chat: String, m: Message, at: Int?): Int {
        val end = m.text.codePointLength()
        return if (at == null) end else (at - (splitAt[chat] ?: 0)).coerceIn(0, end)
    }

    // -- edits

    private fun edit(chat: String, change: (List<Message>) -> List<Message>) {
        s = s.copy(transcripts = s.transcripts + (chat to change(s.transcripts[chat].orEmpty())))
    }

    private fun editChat(id: String, change: (ChatInfo) -> ChatInfo) {
        s = s.copy(chats = s.chats.map { if (it.id == id) change(it) else it })
    }

    private fun withStreaming(chat: String, change: (Message) -> Message) {
        if (s.transcripts[chat]?.any(Message::streaming) == true) edit(chat) { it.replaceLast(Message::streaming, change) }
    }
}

private fun List<Message>.replaceLast(match: (Message) -> Boolean, change: (Message) -> Message): List<Message> {
    val at = indexOfLast(match)
    return if (at < 0) this else mapIndexed { i, m -> if (i == at) change(m) else m }
}
