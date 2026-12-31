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
    /** What the computer is loading for a call; null when it has it all. */
    val voiceLoading: String? = null,
    /** The account picked for the next chat, by provider; one not here starts on its default. */
    val nextAccounts: Map<String, String> = emptyMap(),
    /** The account new chats start on, by provider, for the ones that can have several, and which do have several. */
    val startAccounts: Map<String, String> = emptyMap(),
    val severalAccounts: Set<String> = emptySet(),
    val modelProviders: Map<String, String> = emptyMap(),  // model id → whose it is
    val startModel: String = "",                           // the model new chats start on
) {
    // A chat on the phone is only up when it was picked: it isn't what the computer was last at.
    val active: ChatInfo? get() = if (drafting) null else chats.firstOrNull { it.id == activeId } ?: chats.lastOrNull { !it.onPhone }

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

    /** The scouts as they are listed: the ones with work to review first, then those with something to look at, then by task. */
    val scouts: List<Project>
        get() = projects.sortedWith(compareByDescending<Project> { reviews(counts(it)) }.thenByDescending { it.toLookAt > 0 }.thenBy(String.CASE_INSENSITIVE_ORDER, Project::task))

    /** The scouts' finished work to look at, all of it. */
    val toReview: Int get() = projects.sumOf { reviews(counts(it)) }

    /** The plan waiting for a go-ahead in the chat on screen: a form of one question, with a bar of its own. */
    val plan: Question? get() = form.singleOrNull()?.takeIf { it.header == "Plan" }

    /** Your messages in this chat can be reworded: not a scout's, and not one with a model on the phone. */
    val canRewrite: Boolean get() = active?.let { !it.onPhone && it.project.isEmpty() } ?: false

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

        fun toast(text: String)

        /** The computer can't be reached now. */
        val away: Boolean

        /** A message that never reached a chat: back into the composer. */
        fun giveBack(message: Outgoing)
    }

    private val _state = MutableStateFlow(ChatsState())
    val state: StateFlow<ChatsState> = _state.asStateFlow()
    private var s by _state::value

    /** Chats closed while the app ran: a late frame about one can't bring it back. */
    private val closed = mutableSetOf<String>()
    private val loadedHistory = mutableMapOf<String, String>()     // chat → the history_id its transcript came from
    private val leftQueue = mutableMapOf<String, List<Message>>()  // queued messages taken out here since the last turn began
    private val streamed = mutableMapOf<String, Int>()             // characters of the running reply so far
    private val splitAt = mutableMapOf<String, Int>()              // …and where the last message sent into it split it
    private val pendingDeltas = linkedMapOf<String, String>()      // streamed text not drawn yet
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
        if (chat.busy) return machine.toast("Vision is still replying.")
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
    fun resume(saved: SavedChat) {
        if (wantsNewChat) return
        wantsNewChat = machine.send(frame("resume", "session_id" to saved.id, "provider" to saved.provider.ifEmpty { null }))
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
        s = s.copy(drafting = false, activeId = id, landing = null, rewriting = s.rewriting?.takeIf { it.chat == id })
        if (s.transcripts[id] == null) askHistory(id)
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
    }

    /** Its history was asked for, whatever came back: the chat opening has had its look. */
    fun landed(id: String) {
        if (s.landing == id && !machine.away) s = s.copy(landing = null)
    }

    /** Another computer's chat, opened from its row: it is the one on screen, opening, until its history is here. */
    fun expect(id: String) {
        s = s.copy(drafting = false, activeId = id, landing = id, rewriting = null)
    }

    /** Another Vision, or none: everything here was the last one's, but for the chats on the phone. */
    fun clear() {
        val own = s.chats.filter { it.onPhone }
        s = ChatsState(
            own, transcripts = s.transcripts.filterKeys(::isPhoneChat), activeId = s.activeId?.takeIf(::isPhoneChat), drafting = s.drafting && s.onPhone,
            nextModel = s.nextModel.takeIf { s.drafting && s.onPhone }, phoneModels = s.phoneModels,
        )
        for (kept in listOf(loadedHistory, leftQueue, streamed, splitAt, pendingDeltas)) kept.keys.retainAll(::isPhoneChat)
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
        if (kind != "delta") flushDeltas()  // text still dripping lands before anything that follows it
        when (kind) {
            "hello" -> return applyHello(ev)
            "chat" -> return applyChat(ev)
            "chat_closed" -> {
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
            "agent" -> applyAgent(chat, ev)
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
                val card = ScoutEvent.from(ev.obj("event"))
                if (card == null) ev.string("text")?.let { text -> edit(chat) { it + Message(Role.Note, text) } }
                else if (!redraw(chat, card, ev.string("text"))) edit(chat) { it + eventRow(card, ev.string("text")) }  // else history had it first
            }
            "event" -> ScoutEvent.from(ev.obj("event"))?.let { redraw(chat, it, ev.string("text")) }
            "shell" -> shell(chat, ev)
            "shell_output" -> edit(chat) { list ->
                list.replaceLast({ it.role == Role.Shell && it.shellRunning && it.text == ev.string("text") }) {
                    it.copy(shellOutput = ev.string("output").orEmpty())
                }
            }
        }
    }

    private fun eventRow(card: ScoutEvent, text: String?) = Message(Role.Note, text ?: card.headline, event = card)

    /** An event's card as it is now, in place of the row that shows it; false when none does. */
    private fun redraw(chat: String, card: ScoutEvent, text: String?): Boolean {
        val shows = { m: Message -> m.event?.id == card.id }
        if (s.transcripts[chat]?.any(shows) != true) return false
        edit(chat) { list -> list.replaceLast(shows) { eventRow(card, text).copy(id = it.id) } }
        return true
    }

    private fun start(chat: String, ev: JsonObject) {
        editChat(chat) { it.copy(busy = true) }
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
            streaming = false, status = "", pausedAt = null, durationMs = live.startedAt?.let { ended - it },
        )
        val user = list.firstOrNull { it.queued && it.sameTurn(sent) }
        val (waiting, said) = list.filter { it !== user }.map { if (it === live) above else it }.partition(Message::queued)
        edit(chat) { said + (user ?: sent).copy(queued = false) + liveReply(since = now()) + waiting }
        splitAt[chat] = streamed[chat] ?: 0
    }

    private fun done(chat: String, ev: JsonObject) {
        // After a split the last bubble holds only what came after the message sent in.
        val text = ev.string("text")?.dropCodePoints(splitAt[chat] ?: 0)
        splitAt[chat] = 0
        finishStreaming(chat, text, ev.string("error").orEmpty(), ev.double("duration_ms")?.toLong())
        val stillBusy = ev.bool("busy") ?: false
        editChat(chat) { it.copy(busy = stillBusy, waiting = false, historyId = ev.string("history_id") ?: it.historyId) }
        s = s.copy(questions = s.questions - chat)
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

    private fun applyHello(ev: JsonObject) {
        val snapshots = ev.objects("chats")
        val chats = s.chats.filter { it.onPhone } + snapshots.mapNotNull(ChatInfo::from)
        val ids = chats.map { it.id }.toSet()
        s = s.copy(
            chats = chats,
            projects = ev.objects("projects").mapNotNull(Project::from),
            listed = emptySet(),  // they may have moved on while the connection was down
            transcripts = s.transcripts.filterKeys { it in ids },
            // A form answered elsewhere while we were away is gone.
            questions = s.questions.filterKeys { id -> chats.any { it.id == id && it.waiting } },
            activeId = s.activeId.takeIf { it in ids } ?: chats.lastOrNull { !it.onPhone }?.id,
            landing = s.landing.takeIf { it in ids },  // closed over there since it was listed
            canShell = ev.bool("shell") ?: false,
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
        // A scout's cards may have come or changed while the connection was down, which moves no history_id: read it again.
        val woken = s.projects.filter { it.triggers > 0 || it.toLookAt > 0 }.map { it.id }.toSet()
        for (chat in chats) if (chat.project in woken || s.transcripts[chat.id].orEmpty().any { it.event != null }) loadedHistory.remove(chat.id)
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
        if (info.id in closed) return
        s = s.copy(
            chats = if (s.chats.any { it.id == info.id }) s.chats.map { if (it.id == info.id) info else it } else s.chats + info
        )
        // Nothing was open and a chat appeared (a terminal, a scheduled run): it is the one on screen. Not while one of
        // our own is on its way.
        if (s.activeId == null && !wantsNewChat && !s.drafting && !info.onPhone) s = s.copy(activeId = info.id)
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
    }

    private fun takeSnapshot(ev: JsonObject) {
        val chat = ChatInfo.from(ev) ?: return
        val form = Question.list(ev.array("questions"))
        if (!chat.waiting) s = s.copy(questions = s.questions - chat.id)
        else if (form.isNotEmpty() && s.questions[chat.id] != form) s = s.copy(questions = s.questions + (chat.id to form))
        reconcile(chat)
        if (chat.busy) {
            ev.objects("agents").forEach { applyAgent(chat.id, it) }
            ev.objects("tools").forEach { applyTool(chat.id, it) }
            withStreaming(chat.id) { m -> m.copy(agents = m.agents.sortedBy(AgentRow::at), tools = m.tools.sortedBy(ToolRow::at)) }
        }
    }

    /** Bring the transcript in line with the computer's view of a chat, after connecting or a change. */
    private fun reconcile(chat: ChatInfo) {
        val list = s.transcripts[chat.id].orEmpty()
        if (!chat.busy) {
            // The turn ended while we were away, so its `done` never landed: the bubble would spin for ever.
            val stale = list.any(Message::streaming)
            if (stale) finishStreaming(chat.id, chat.partial.ifEmpty { null }, "", null)
            syncQueued(chat)
            if (stale || list.isEmpty() || chat.historyId != loadedHistory[chat.id]) askHistory(chat.id)
            return
        }
        val turn = Message.fromServer(Role.User, chat.userText)
        val began = now() - chat.elapsedMs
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
                    status = if (text.isEmpty()) "working…" else "",
                    // The computer's elapsed time leaves out time spent waiting on a question, and holds still during one.
                    startedAt = if (m.startedAt == null || chat.waiting != (m.pausedAt != null)) began else m.startedAt,
                    pausedAt = if (chat.waiting) m.pausedAt ?: now() else null,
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
            val live = liveReply(chat.partial, began).let { if (chat.waiting) it.copy(pausedAt = now()) else it }
            edit(chat.id) { said + live + waiting }
        }
        syncQueued(chat)
        streamed[chat.id] = maxOf(streamed[chat.id] ?: 0, chat.partial.codePointLength())
        // Opened mid-reply there is only the turn in flight: pull the earlier ones in above it.
        if (chat.historyId != loadedHistory[chat.id]) askHistory(chat.id)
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
        var fresh = rows.map(::historyRow)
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
        // An event's card is one row wherever it is: the computer's, as it is now, under the id it has here.
        val cards = fresh.mapNotNull { it.event?.id }.toSet()
        val here = current.mapNotNull { m -> m.event?.let { it.id to m.id } }.toMap()
        for ((at, m) in merged.withIndex()) here[m.event?.id]?.let { merged[at] = m.copy(id = it) }
        loadedHistory[id] = wanted
        if (s.landing == id) s = s.copy(landing = null)
        // The computer agrees with the screen: swapping in its trimmed copy would only shift what is above.
        if (!chat.busy && matched.size >= 2) edit(id) { list -> withCards(list.map { matched[it.id] ?: it }, merged) }
        else edit(id) { merged + current.drop(tailStart).filter { it.event?.id !in cards } }
    }

    /** The screen's own rows with the computer's event cards: those here as they are now, those missed after the row they follow. */
    private fun withCards(list: List<Message>, theirs: List<Message>): List<Message> {
        val out = list.toMutableList()
        for ((i, row) in theirs.withIndex()) {
            if (row.event == null) continue
            val at = out.indexOfFirst { it.id == row.id }
            if (at >= 0) {
                out[at] = row
                continue
            }
            // With nothing here to follow, it is from before what is on screen.
            val after = theirs.take(i).asReversed().firstNotNullOfOrNull { before -> out.indexOfFirst { it.id == before.id }.takeIf { it >= 0 } } ?: continue
            out.add(after + 1, row)
        }
        return out
    }

    /** GET /history's rows as messages, for a look at a chat that isn't kept. */
    fun read(rows: List<JsonObject>): List<Message> = rows.map(::historyRow)

    private fun historyRow(row: JsonObject): Message {
        val text = row.string("text").orEmpty()
        val role = when (row.string("role")) {
            "user" -> Role.User
            "note" -> ScoutEvent.from(row.obj("event"))?.let { return eventRow(it, row.string("text")) } ?: Role.Note
            "shell" -> return Message(
                Role.Shell, text, shellOutput = row.string("output").orEmpty(), shellCode = row.int("code"),
                shellRunning = row.bool("running") ?: false,
            )
            else -> Role.Assistant  // also an older computer's "checkin": what a scout's scheduled run said
        }
        val base = Message.fromServer(role, text)
        val error = row.string("error").orEmpty()
        return base.copy(
            text = if (error.isEmpty()) base.text else withError(base.text, error),
            isError = error.isNotEmpty(),
            agents = row.objects("agents").mapNotNull { a -> a.string("id")?.let { AgentRow(it, a.int("at") ?: 0).apply(a) } },
            tools = row.objects("tools").mapNotNull { t -> t.string("id")?.let { ToolRow(it, t.int("at") ?: 0).apply(t) } },
            durationMs = row.double("duration_ms")?.toLong(),
        )
    }

    private fun remove(id: String, movedTo: String?) {
        closed += id
        loadedHistory.remove(id)
        s = s.copy(rewriting = s.rewriting?.takeIf { it.chat != id }, chats = s.chats.filterNot { it.id == id }, transcripts = s.transcripts - id, questions = s.questions - id)
        if (s.activeId != id) return
        val next = s.chats.firstOrNull { it.id == movedTo } ?: s.chats.lastOrNull { !it.onPhone }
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
                status = "", streaming = false, pausedAt = null,
                durationMs = durationMs ?: m.startedAt?.let { now() - it },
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

    private fun applyAgent(chat: String, ev: JsonObject) {
        val id = ev.string("id") ?: return
        // A row that began before a message was sent into the reply lives in the bubble above it.
        val holds = { m: Message -> m.role == Role.Assistant && m.agents.any { it.id == id } }
        if (s.transcripts[chat]?.any(holds) == true) {
            edit(chat) { list -> list.replaceLast(holds) { m -> m.copy(agents = m.agents.map { if (it.id == id) it.apply(ev) else it }) } }
        } else {
            withStreaming(chat) { m -> m.copy(agents = m.agents + AgentRow(id, place(chat, m, ev.int("at"))).apply(ev)) }
        }
    }

    private fun applyTool(chat: String, ev: JsonObject) {
        val id = ev.string("id") ?: return
        val holds = { m: Message -> m.role == Role.Assistant && m.tools.any { it.id == id } }
        if (s.transcripts[chat]?.any(holds) == true) {
            edit(chat) { list -> list.replaceLast(holds) { m -> m.copy(tools = m.tools.map { if (it.id == id) it.apply(ev) else it }) } }
        } else {
            withStreaming(chat) { m -> m.copy(tools = m.tools + ToolRow(id, place(chat, m, ev.int("at"))).apply(ev)) }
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
