package com.vision.remote.net

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.Base64
import android.util.LruCache
import com.vision.remote.core.Address
import com.vision.remote.core.Review
import com.vision.remote.core.Rewrite
import com.vision.remote.core.Account
import com.vision.remote.core.Conversation
import com.vision.remote.core.FolderListing
import com.vision.remote.core.LibraryItem
import com.vision.remote.core.MemoryFact
import com.vision.remote.core.MemoryPage
import com.vision.remote.core.Message
import com.vision.remote.core.ModelCatalogue
import com.vision.remote.core.Outgoing
import com.vision.remote.core.PairingCode
import com.vision.remote.core.Permissions
import com.vision.remote.core.Project
import com.vision.remote.core.ProjectThread
import com.vision.remote.core.ProviderAccounts
import com.vision.remote.core.ChatInfo
import com.vision.remote.core.Shelf
import com.vision.remote.core.SavedChat
import com.vision.remote.core.ScheduledTask
import com.vision.remote.core.ScoutDraft
import com.vision.remote.core.SearchHit
import com.vision.remote.core.SpeechStatus
import com.vision.remote.core.Staleness
import com.vision.remote.core.ThreadDiff
import com.vision.remote.core.ThreadSummary
import com.vision.remote.core.UsageCard
import com.vision.remote.core.with
import com.vision.remote.core.VoiceSetup
import com.vision.remote.core.Voices
import com.vision.remote.core.bool
import com.vision.remote.core.double
import com.vision.remote.core.isPhoneChat
import com.vision.remote.core.int
import com.vision.remote.core.lastExchanges
import com.vision.remote.core.obj
import com.vision.remote.core.objects
import com.vision.remote.core.parseArray
import com.vision.remote.core.parseObject
import com.vision.remote.core.string
import com.vision.remote.core.strings
import com.vision.remote.core.toJson
import com.vision.remote.phone.Phone
import com.vision.remote.phone.Remote
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.supervisorScope
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonObject
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener

/**
 * The phone's end of `vision serve`: one WebSocket for the conversation, plain requests for pictures, lists and uploads.
 * `scope` runs on the main thread, and so does everything here but the requests themselves. What is for a chat with a model
 * on the phone itself goes to `phone` instead.
 */
class VisionClient(private val scope: CoroutineScope, private val pairings: Pairings, val phone: Phone) : Conversation.Machine {
    sealed interface Link {
        data object Offline : Link
        data object Connecting : Link
        data object Online : Link
        data object Rejected : Link  // the access key wasn't accepted: only pairing again helps
    }

    data class Status(
        val link: Link = Link.Offline,
        /** Why Vision can't be reached, worked out while the app keeps trying: null while it connects normally. */
        val trouble: String? = null,
        val staleness: Staleness? = null,
        val paired: List<Pairing> = emptyList(),
        val current: Pairing? = null,
        /** The computer in use takes a chat carried on from another (hello's `continue`): Continue on is offered only then. */
        val canContinue: Boolean = false,
    ) {
        /** The paired computers besides the one in use. */
        val others: List<Pairing> get() = paired.filter { it.id != current?.id }
    }

    /**
     * Every other paired computer, kept in view lightly while the app is open: their open chats as rows for the drawer
     * (ChatInfo.elsewhere), the ones that didn't answer the last look (their rows stay, dimmed).
     */
    data class Links(
        val chats: List<ChatInfo> = emptyList(),
        val away: Set<String> = emptySet(),
    )

    val talk = Conversation(this)
    val conductor = ConductorDesk(this, scope, pairings)
    private val _links = MutableStateFlow(Links())
    val links: StateFlow<Links> = _links.asStateFlow()
    private var looking: Job? = null
    /** Each other computer's conversations as they were when it was left, by its pairing's id. */
    private val shelves = mutableMapOf<String, Shelf>()
    private val _status = MutableStateFlow(Status(paired = pairings.all, current = pairings.current))
    val status: StateFlow<Status> = _status.asStateFlow()

    /** Lines to show over the chat for a moment, and messages that go back to the composer. */
    val toasts = Channel<String>(Channel.BUFFERED)
    val returned = Channel<Outgoing>(Channel.BUFFERED)

    /** Counts up when what is scheduled, or what a new chat starts on, has changed: whoever shows it asks again. */
    private val _scheduleChanges = MutableStateFlow(0)
    val scheduleChanges: StateFlow<Int> = _scheduleChanges.asStateFlow()
    private val _defaultChanges = MutableStateFlow(0)
    val defaultChanges: StateFlow<Int> = _defaultChanges.asStateFlow()

    private val _threads = MutableStateFlow<ThreadSummary?>(null)
    /** Where the projects' threads stand, for the card that follows them; null before the computer has said. */
    val threads: StateFlow<ThreadSummary?> = _threads.asStateFlow()

    /** Sentences of a reply spoken aloud, for the call that asked for them. */
    var onSpeech: ((ByteArray) -> Unit)? = null

    /** A message is on its way. */
    var onMessage: () -> Unit = {}

    private val _voiceSetup = MutableStateFlow<VoiceSetup?>(null)
    /** Whether the computer has its voice or could have it; null until asked, or from a Vision that can't say. */
    val voiceSetup: StateFlow<VoiceSetup?> = _voiceSetup.asStateFlow()
    private val _voiceIsNew = MutableStateFlow(false)
    /** It went in while this app was watching, and hasn't been tried out yet. */
    val voiceIsNew: StateFlow<Boolean> = _voiceIsNew.asStateFlow()
    private var canSetUpVoice = false

    internal val http = Http()
    private val sockets = http.client.newBuilder()
        .pingInterval(20, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.SECONDS)
        .build()
    private var socket: WebSocket? = null
    private var wanted = false  // the app is in front and paired: a lost connection is made again
    private var attempts = 0
    private var retry: Job? = null
    private var diagnosis: Job? = null
    private var leaving: Job? = null
    private var dripping: Job? = null
    private var serverProtocol: Int? = null

    /** The address in use when it isn't the main one: the Wi-Fi address that answered when the main one didn't. */
    private var route: String? = null
    private val base: String? get() = route ?: pairings.current?.addresses?.firstOrNull()

    init {
        phone.onFrame = ::draw
        talk.phoneModels(phone.models.ready)
        phone.chats.open()
        scope.launch { combine(phone.models.all, phone.models.usual) { _, _ -> phone.models.ready }.collect(talk::phoneModels) }
    }

    // -- pairing

    /** Try a code's address and key before keeping them: null once paired, else why not. */
    suspend fun pair(code: PairingCode): String? {
        val addresses = Pairing("", code.url, "", code.local, "").addresses
        var failure: IOException? = null
        for (address in addresses) {
            val error = http.reach(address, code.token)
            if (error == null) {
                val first = pairings.all.none { !Address.same(it.url, code.url) }
                disconnect()
                talk.clear()
                pairings.add(code)
                conductor.added(!first)
                begin(address)
                return null
            }
            failure = failure ?: error
        }
        return explain(failure ?: IOException(), addresses.firstOrNull())
    }

    /** An address and key typed by hand join the others; only the first one, or the one in use, is connected to. Null once kept, else why not. */
    suspend fun keep(code: PairingCode): String? {
        Address.problem(code.url)?.let { return it }
        val now = pairings.current
        if (now == null || Address.same(now.url, code.url)) return pair(code)
        pairings.add(code, kept = true)
        conductor.added(true)
        publishPairings()
        scope.launch { refreshLinks() }  // its chats join the list
        return null
    }

    fun rename(id: String, name: String) {
        pairings.rename(id, name)
        publishPairings()
    }

    fun switchTo(id: String) {
        resuming = null
        if (id == pairings.current?.id || pairings.all.none { it.id == id }) return
        // The computer left keeps its chats listed, as another computer's, until the next look at it; what was on
        // screen there is put by for coming back.
        // One Conductor for both computers: its chat is there too, so it stays as it is, as over a dropped connection.
        val shared = pairings.all.first { it.id == id }.let(conductor::isShared)
        pairings.current?.let { left ->
            val now = talk.state.value
            val kept = now.chats.filter { !it.onPhone && it.project.isEmpty() && !now.isConductor(it) }.map { it.elsewhere(left.id, left.name) }
            _links.value = _links.value.copy(chats = _links.value.chats.filter { it.machine != left.id } + kept)
            shelves[left.id] = talk.shelf()
        }
        disconnect()
        talk.clear(shared)
        pairings.use(id)
        talk.editBoard { it.move(pairings.current?.machine) }
        // Its chats as last seen stand in until it says hello.
        val standIns = _links.value.chats.filter { it.machine == id }.map(ChatInfo::landed)
        _links.value = _links.value.copy(chats = _links.value.chats.filter { it.machine != id })
        talk.restore(shelves.remove(id), standIns)
        begin()
        scope.launch { refreshLinks() }
    }

    fun unpair(id: String) {
        val inUse = id == pairings.current?.id
        if (inUse) {
            disconnect()
            talk.clear()
        }
        pairings.remove(id)
        shelves.remove(id)
        _links.value = _links.value.run { copy(chats = chats.filter { it.machine != id }, away = away - id) }
        if (inUse) begin() else publishPairings()
    }

    private fun begin(address: String? = null) {
        route = address?.takeIf { it != pairings.current?.addresses?.firstOrNull() }
        pictures.evictAll()
        serverProtocol = null
        canSetUpVoice = false
        _voiceSetup.value = null
        _voiceIsNew.value = false
        _threads.value = null
        _status.value = _status.value.copy(staleness = null, canContinue = false)
        _usage.value = null
        usageAt = 0L
        usageSeenAt = 0L
        publishPairings()
        connect()
    }

    private fun publishPairings() {
        _status.value = _status.value.copy(paired = pairings.all, current = pairings.current)
    }

    // -- connection

    /** The app came to the front. */
    fun resume() {
        leaving?.cancel()
        connect()
    }

    /**
     * The app went behind another. A moment's grace, so picking a photo or a look at another app doesn't drop the
     * connection; after it the phone would only break it later and less cleanly.
     */
    fun pause() {
        stopLinks()
        leaving?.cancel()
        leaving = scope.launch {
            delay(30_000)
            disconnect()
        }
    }

    private fun connect() {
        if (pairings.current == null) return
        startLinks()
        wanted = true
        attempts = 0
        if (socket == null) open()
    }

    private fun disconnect() {
        wanted = false
        retry?.cancel()
        val open = socket
        socket = null
        open?.close(1001, null)
        if (open != null) talk.connectionLost()
        link(Link.Offline)
    }

    private fun link(link: Link) {
        _status.value = _status.value.copy(link = link, trouble = _status.value.trouble.takeIf { link == Link.Connecting })
        if (link == Link.Connecting) {
            if (diagnosis?.isActive != true) diagnosis = scope.launch { diagnose() }
        } else {
            diagnosis?.cancel()
        }
    }

    private fun open() {
        val pairing = pairings.current ?: return
        link(Link.Connecting)
        val request = try {
            http.request(base ?: return, pairing.token, "ws").build()
        } catch (e: IOException) {
            _status.value = _status.value.copy(trouble = explain(e))
            return
        }
        socket = sockets.newWebSocket(request, object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                val frame = parseObject(text) ?: return
                scope.launch { if (socket === webSocket) hear(frame) }
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
                scope.launch { dropped(webSocket, rejected = code == 4401 || reason == "bad token") }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                val refused = response?.code == 401
                scope.launch { dropped(webSocket, rejected = refused) }
            }
        })
    }

    private fun dropped(which: WebSocket, rejected: Boolean) {
        if (socket !== which) return
        socket = null
        talk.connectionLost()
        if (rejected) {
            wanted = false
            link(Link.Rejected)
            return
        }
        if (!wanted) return link(Link.Offline)
        link(Link.Connecting)
        val wait = minOf(15, 1 shl minOf(attempts, 4))
        attempts += 1
        retry?.cancel()
        retry = scope.launch {
            delay(wait * 1000L)
            if (wanted && socket == null) open()
        }
    }

    /** Still connecting after a few seconds: ask the computer directly, and say why it isn't answering. */
    private suspend fun diagnose() {
        delay(8_000)
        while (scope.isActive) {
            val pairing = pairings.current ?: return
            val tried = base ?: return
            val error = http.reach(tried, pairing.token)
            // At home with Tailscale off, say: the main address is silent and the Wi-Fi one answers.
            val other = if (error == null) null else pairing.addresses.firstOrNull { it != tried && http.reach(it, pairing.token) == null }
            if (_status.value.link != Link.Connecting) return
            if (other != null) {
                route = other.takeIf { it != pairing.addresses.first() }
                retry?.cancel()
                socket.also { socket = null }?.cancel()
                open()
            }
            _status.value = _status.value.copy(trouble = if (error == null || other != null) null else explain(error, tried))
            delay(15_000)
        }
    }

    private fun hear(frame: JsonObject) {
        when (frame.string("type")) {
            "hello" -> {
                attempts = 0
                serverProtocol = frame.int("protocol")
                _status.value = _status.value.copy(staleness = Staleness.of(serverProtocol, frame.string("update")))
                link(Link.Online)
                canSetUpVoice = frame.bool("voice_setup") ?: false
                _status.value = _status.value.copy(canContinue = frame.bool("continue") ?: false)
                pairings.current?.let { now ->
                    frame.string("machine")?.takeIf(String::isNotEmpty)?.let { pairings.identify(now.id, it) }
                    // One listed by its bare address takes the computer's own name.
                    val name = frame.string("name")?.trim().orEmpty()
                    if (name.isNotEmpty() && now.name == (Address.host(now.url) ?: now.url)) pairings.rename(now.id, name)
                    publishPairings()
                }
                // Said over HTTPS (or by a computer that proved itself), so it is the computer's own word: from now on no
                // address of its is trusted that can't prove it, and this phone asks for a key of its own.
                if (frame.bool("prove") == true) pairings.current?.let { Proven.proves(it.token) }
                if (frame.bool("devices") == true) takeOwnKey()
                if (frame.bool("phone_actions") == true) send(json("type" to "phone_can", "can" to Remote.CAN))
                _threads.value = frame.obj("threads_live")?.let(ThreadSummary::from)
                // One being followed may have ended, and the computer restarted, while we were away.
                if (_voiceSetup.value != null) scope.launch { refreshVoiceSetup() }
            }
            "threads_live" -> _threads.value = frame.obj("state")?.let(ThreadSummary::from)
            "scheduled" -> _scheduleChanges.value += 1
            "accounts" -> {  // one was added, removed or made the default, here or from another app
                _defaultChanges.value += 1
                frame.string("text")?.takeIf(String::isNotEmpty)?.let(::toast)
            }
            "done" -> frame.obj("usage")?.let(::takeUsage)
            "phone_action" -> doAsAsked(frame)
            "audio" -> if (frame.string("chat") == talk.state.value.active?.id) onSpeech?.let { say ->
                runCatching { Base64.decode(frame.string("wav"), Base64.DEFAULT) }.getOrNull()?.let(say)
            }
            "voice_setup" -> {  // being set up, from here or elsewhere; one that ended says too little
                val setup = VoiceSetup.from(frame)
                if (setup?.underway == true) keep(setup) else scope.launch { refreshVoiceSetup() }
            }
            "update" -> _status.value = _status.value.copy(staleness = Staleness.of(serverProtocol, frame.string("update")))
        }
        draw(frame)
        if (frame.string("type") == "hello") resuming.also { resuming = null }?.let { if (it.machine == pairings.current?.id) talk.resume(it.id, it.provider) }
    }

    /** The computer asked something of the phone. Opening another app puts this one behind it, so the answer goes by a request of its own. */
    private fun doAsAsked(ask: JsonObject) {
        val id = ask.string("id") ?: return
        val (ok, said) = try {
            true to phone.remote.run(ask.string("action").orEmpty(), ask.obj("args") ?: json())
        } catch (e: IOException) {
            false to e.message.orEmpty()
        }
        scope.launch { try { http.text(post("phone/result", json("id" to id, "ok" to ok, "text" to said))) } catch (_: IOException) { /* it gives up by itself */ } }
    }

    private fun draw(frame: JsonObject) {
        talk.handle(frame)
        if (talk.dripping && dripping?.isActive != true) dripping = scope.launch {
            var last = System.nanoTime()
            while (talk.dripping) {
                delay(16)
                val now = System.nanoTime()
                talk.drip((now - last) / 1e9)
                last = now
            }
        }
    }

    // -- what the conversation asks for

    override val away: Boolean get() = _status.value.link != Link.Online

    override fun send(frame: JsonObject): Boolean {
        val kind = frame.string("type")
        if (isPhoneChat(frame.string("chat")) || (kind == "new" && talk.state.value.onPhone)) {
            // Answered a moment later, as the computer does: what was sent is on the screen by then.
            scope.launch(Dispatchers.Main) { phone.chats.take(frame) }
            if (kind == "message") onMessage()
            return true
        }
        val sent = _status.value.link == Link.Online && socket?.send(frame.toString()) == true
        if (!sent) toast("Not connected to Vision") else if (frame.string("type") == "message") onMessage()
        return sent
    }

    override fun toast(text: String) {
        toasts.trySend(text)
    }

    override fun giveBack(message: Outgoing) {
        returned.trySend(message)
    }

    override fun findRow(rewrite: Rewrite, message: Outgoing) {
        scope.launch {
            val rows = try {
                rows(get("history", mapOf("limit" to "200", "chat" to rewrite.chat)))
            } catch (e: IOException) {
                toast("Couldn't send it. ${explain(e)}")
                null
            }
            talk.branch(rewrite, message, rows)
        }
    }

    override fun fetchChats(then: (List<JsonObject>) -> Unit) {
        val from = pairings.current?.id
        scope.launch {
            val rows = try { rows(get("chats")) } catch (_: IOException) { return@launch }
            if (pairings.current?.id == from) then(rows)
        }
    }

    private val fetching = mutableSetOf<String>()
    private val fetchAgain = mutableSetOf<String>()

    /** One request at a time per chat; asked again meanwhile, it runs once more after, since the first may be out of date. */
    override fun fetchHistory(chat: String, historyId: String) {
        if (isPhoneChat(chat)) {
            scope.launch(Dispatchers.Main) { talk.applyHistory(chat, historyId, phone.chats.history(chat)) }
            return
        }
        if (!fetching.add(chat)) {
            fetchAgain += chat
            return
        }
        val from = pairings.current?.id
        scope.launch {
            try {
                val rows = parseArray(http.text(get("history", mapOf("limit" to "60", "chat" to chat)))).orEmpty()
                if (pairings.current?.id == from) talk.applyHistory(chat, historyId, rows.filterIsInstance<JsonObject>())
            } catch (_: IOException) {
                // Asked for again when the connection is back, or the chat next changes.
            } finally {
                fetching -= chat
                if (pairings.current?.id == from) talk.landed(chat)
            }
            if (fetchAgain.remove(chat)) {
                talk.state.value.chats.firstOrNull { it.id == chat }?.let { fetchHistory(chat, it.historyId) }
            }
        }
    }

    internal fun get(path: String, query: Map<String, String?> = emptyMap()) = authorized(path, query).build()

    /** A key of this phone's own in place of the pairing key (POST /devices), asked for once: one phone's key can then
     *  be taken away without the others pairing again, and the pairing key changed without this phone noticing. */
    private fun takeOwnKey() {
        val now = pairings.current ?: return
        if (now.token.startsWith("vd_") || takingOwnKey) return
        takingOwnKey = true
        scope.launch {
            try {
                val name = android.os.Build.MODEL?.takeIf { it.isNotBlank() } ?: "Android phone"
                val key = answer(post("devices", json("name" to name, "kind" to "android"))).string("key")
                if (key != null && key.startsWith("vd_") && pairings.current?.id == now.id && pairings.current?.token == now.token) {
                    Proven.proves(key)  // the same computer: what it proved under the pairing key holds for this one
                    pairings.rekey(now.id, key)
                    publishPairings()
                }
            } catch (_: IOException) {
                // asked again at the next hello
            } finally {
                takingOwnKey = false
            }
        }
    }

    private var takingOwnKey = false

    internal fun authorized(path: String, query: Map<String, String?> = emptyMap()) =
        http.request(base ?: throw IOException("not paired"), pairings.current?.token.orEmpty(), path, query)

    // -- lists and files

    /** The models for the chat on screen; with none open, for the one the next message opens. `looking`: one tapped
     *  in the picker, so its own effort levels show before the switch is made. */
    suspend fun models(looking: String? = null): ModelCatalogue {
        val s = talk.state.value
        val chat = s.active
        val own = ModelCatalogue.Tab("This phone", s.phoneModels)
        val there = chat?.onPhone == true || (chat == null && away)
        if (there) return ModelCatalogue(listOf(own), emptyList(), chat?.modelId ?: s.nextModel.orEmpty(), "")
        // A chat is the computer's or the phone's for good, so only a new one has both to pick from.
        if (chat == null && s.onPhone) return ModelCatalogue.from(answer(get("models"))).let { it.copy(tabs = it.tabs + own, efforts = emptyList(), current = s.nextModel.orEmpty(), effort = "") }
        // Asked about no chat and no pick, "models" answers for the latest chat, not for a new one.
        if (chat == null && looking == null && s.nextModel == null && s.nextEffort == null) return defaults().let { it.copy(tabs = it.tabs + own) }
        val query = if (chat != null) mapOf("chat" to chat.id, "model" to looking)
        else mapOf("model" to (looking ?: s.nextModel), "effort" to s.nextEffort)
        val list = ModelCatalogue.from(parseObject(http.text(get("models", query))) ?: throw IOException("no list of models")).also { talk.note(it) }
        return if (chat == null) list.copy(tabs = list.tabs + own) else list
    }

    /** Every model there is, with the effort levels of one of them ("" is the computer's usual one). */
    suspend fun catalogue(model: String): ModelCatalogue = ModelCatalogue.from(answer(get("models", mapOf("model" to model.ifEmpty { null }))))

    /** A folder and its subfolders; null is where the picker starts. */
    suspend fun folders(path: String?): FolderListing =
        parseObject(http.text(get("folders", mapOf("path" to path))))?.let(FolderListing::from) ?: throw IOException("no such folder")

    suspend fun savedChats(): List<SavedChat> =
        parseArray(http.text(get("sessions"))).orEmpty().filterIsInstance<JsonObject>().mapNotNull(SavedChat::from)

    /** …on any paired computer, over each of its addresses until one answers. */
    suspend fun savedChats(on: Pairing): List<SavedChat> = parseArray(askOn(on, "sessions", seconds = 15).first).orEmpty()
        .filterIsInstance<JsonObject>().mapNotNull(SavedChat::from).map { it.copy(machine = on.id, machineName = on.name) }

    private var resuming: SavedChat? = null  // another computer's, until it has said hello

    /** An earlier conversation as a chat again, on its own computer, which comes into use. */
    fun resume(saved: SavedChat) {
        if (saved.machine == null || saved.machine == pairings.current?.id) return talk.resume(saved.id, saved.provider)
        switchTo(saved.machine)
        resuming = saved
    }

    /** What was said in the computer's chats, open and saved, with one model or any; null when it couldn't be asked. */
    suspend fun search(words: String, model: String = ""): List<SearchHit>? = try {
        parseArray(http.text(get("search", mapOf("q" to words, "model" to model.ifEmpty { null })))).orEmpty().filterIsInstance<JsonObject>().mapNotNull(SearchHit::from)
    } catch (_: IOException) {
        null
    }

    /** Open what a search found at the message meant. An older Vision can't say which: `find` then looks for the words. */
    fun open(hit: SearchHit, find: () -> Unit) {
        val to = { chat: String -> if (hit.ref == null) find() else { scope.launch { goTo(chat, hit) }; Unit } }
        if (hit.chat.isEmpty()) return talk.resume(hit.session, hit.provider, to)
        talk.select(hit.chat)
        to(hit.chat)
    }

    private suspend fun goTo(chat: String, hit: SearchHit) {
        val saved = hit.chat.isEmpty()
        val from = pairings.current?.id
        try {
            val around = answer(post("search/context", json(
                "chat" to chat, "ref" to hit.ref, "session_id" to if (saved) hit.session else null, "provider" to if (saved) hit.provider else null,
            )))
            // The chat's own history first: landing after, it would take the place of what this puts there.
            withTimeoutOrNull(6_000) { talk.state.first { it.transcripts[chat] != null } }
            if (pairings.current?.id == from) talk.show(chat, around.objects("rows"), around.int("target") ?: return, around.int("start") ?: 0)
        } catch (_: IOException) {
            if (talk.state.value.active?.id == chat) toast("That message couldn't be opened.")
        }
    }

    internal fun body(json: JsonObject): RequestBody = json.toString().toRequestBody(JSON)

    internal fun post(path: String, body: JsonObject, query: Map<String, String?> = emptyMap()) = authorized(path, query).post(body(body)).build()

    private suspend fun answer(request: Request): JsonObject = parseObject(http.text(request)) ?: throw IOException("The computer's answer made no sense.")

    /** …waited for no longer than this; an empty one where the answer is only that it is done. */
    internal suspend fun ask(request: Request, seconds: Long = 60): JsonObject = parseObject(http.bytes(request, seconds).decodeToString()) ?: json()

    /** Any paired computer asked, over each of its addresses until one answers; its answer, and the address that gave it. */
    internal suspend fun askOn(on: Pairing, path: String, query: Map<String, String?> = emptyMap(), delete: Boolean = false, seconds: Long = 8): Pair<String, String> {
        var last: IOException = IOException("not paired")
        for (address in on.addresses) try {
            val request = http.request(address, on.token, path, query).apply { if (delete) delete() }.build()
            return http.bytes(request, seconds).decodeToString() to address
        } catch (e: HttpError) {
            throw e  // it answered: the next address would say the same
        } catch (e: IOException) {
            last = e
        }
        throw last
    }

    internal suspend fun rows(request: Request): List<JsonObject> = parseArray(http.text(request)).orEmpty().filterIsInstance<JsonObject>()

    // -- the pages behind Settings

    /** The computer's Vision version. */
    suspend fun version(): String = answer(get("health")).string("version").orEmpty()

    /** What a new chat starts on: model, effort, folder and mode. */
    suspend fun defaults(): ModelCatalogue = ModelCatalogue.from(answer(get("defaults"))).also { talk.note(it, defaults = true) }

    /** Every provider's logins and keys. */
    suspend fun accounts(): List<ProviderAccounts> = ProviderAccounts.list(answer(get("accounts")))

    /** New chats on `provider` start on this account; open chats keep their own. */
    suspend fun setDefaultAccount(provider: String, id: String): List<ProviderAccounts> =
        ProviderAccounts.list(answer(post("accounts/default", mapOf("provider" to provider, "account" to id).toJson() as JsonObject)))

    suspend fun removeAccount(provider: String, id: String): List<ProviderAccounts> =
        ProviderAccounts.list(answer(post("accounts/remove", mapOf("provider" to provider, "account" to id).toJson() as JsonObject)))

    /** Save a pasted API key where its prefix says it belongs; what to say of it. */
    suspend fun addKey(key: String): String = answer(post("accounts/key", mapOf("key" to key).toJson() as JsonObject)).let {
        val name = it.string("label") ?: "API"
        if (it.bool("endpoint") == true) "$name added: its models are in the model sheet." else "$name key added."
    }

    /** One account's session, read now: for a row of the Accounts page with no figure, or an old one. */
    suspend fun accountSession(provider: String, id: String): UsageCard.Window? =
        answer(get("usage", mapOf("provider" to provider, "account" to id, "wait" to "true"))).objects("providers").firstNotNullOfOrNull(UsageCard::from)?.windows?.firstOrNull()

    suspend fun saveDefaults(changes: Map<String, String>): ModelCatalogue =
        ModelCatalogue.from(answer(post("defaults", changes.toJson() as JsonObject))).also { talk.note(it, defaults = true); _defaultChanges.value += 1 }

    suspend fun library(project: String? = null): List<LibraryItem> = rows(get("library", mapOf("project" to project))).mapNotNull(LibraryItem::from)

    /**
     * Delete these from the computer; the ones that went. Out of a project's Library, which takes them one by one, a
     * thread's file only leaves the list: it belongs to the project's folder.
     */
    suspend fun deleteFromLibrary(paths: List<String>, project: String? = null): Set<String> {
        if (project == null) return answer(post("library/delete", mapOf("paths" to paths).toJson() as JsonObject)).strings("deleted").toSet()
        for (path in paths) http.text(authorized("library", mapOf("path" to path, "project" to project)).delete().build())
        return paths.toSet()
    }

    /** Where a video plays from as it comes, and the headers it is asked for with: one sent from a phone (`sent`), or a Library item. */
    fun video(path: String, sent: Boolean, project: String? = null): Pair<String, Map<String, String>> {
        val request = if (sent) get("videos/${Message.baseName(path)}") else get("library/file", mapOf("path" to path, "project" to project))
        return request.url.toString() to request.headers.toMap()
    }

    /** A picture or video of a chat's, put at `to` whole. */
    suspend fun save(path: String, sent: Boolean, to: File) {
        val name = Message.baseName(path)
        http.save(if (!sent) get("image", mapOf("path" to path)) else if (Message.isVideo(path)) get("videos/$name") else get("uploads/$name"), to)
    }

    /** The end of a chat, for a look at it without opening it; another computer's is read from there each time. */
    suspend fun glance(chat: ChatInfo): List<Message> {
        talk.state.value.transcripts[chat.id]?.let { return it.lastExchanges() }
        val query = mapOf("limit" to "20", "chat" to if (chat.isElsewhere) chat.machineChat else chat.id)
        val found = if (chat.isElsewhere) parseArray(askElsewhere(chat, "history", query) ?: throw IOException("${chat.machineName} can't be reached."))
            .orEmpty().filterIsInstance<JsonObject>() else rows(get("history", query))
        return talk.read(found).lastExchanges()
    }

    /** A Library item's file, put at `to`. */
    suspend fun download(path: String, to: File, project: String? = null) = http.save(get("library/file", mapOf("path" to path, "project" to project)), to)

    suspend fun memory(file: String): MemoryPage = MemoryPage.from(answer(get("memory", mapOf("topic" to file))))

    /** The facts holding every word of `words`, in any file. */
    suspend fun searchMemory(words: String): List<MemoryFact> = MemoryPage.from(answer(get("memory", mapOf("q" to words)))).facts
    suspend fun remember(fact: String, file: String) { answer(post("memory", mapOf("fact" to fact, "topic" to file).toJson() as JsonObject)) }
    suspend fun reword(fact: MemoryFact, text: String, file: String) {
        answer(post("memory/edit", mapOf("line" to fact.line, "text" to text, "topic" to file).toJson() as JsonObject))
    }
    suspend fun forget(fact: MemoryFact, file: String) { answer(post("memory/forget", mapOf("line" to fact.line, "topic" to file).toJson() as JsonObject)) }

    suspend fun scheduled(): List<ScheduledTask> = rows(get("scheduled")).mapNotNull(ScheduledTask::from)
    suspend fun saveScheduled(task: ScheduledTask) { answer(post("scheduled", task.body())) }

    /** Paused, or running again; the rest of it stays as the computer has it. */
    suspend fun setScheduled(id: String, on: Boolean) { answer(post("scheduled", mapOf("id" to id, "enabled" to on).toJson() as JsonObject)) }
    suspend fun deleteScheduled(id: String) { http.text(authorized("scheduled/$id").delete().build()) }
    suspend fun runScheduled(id: String) { http.text(post("scheduled/$id/run", JsonObject(emptyMap()))) }

    private val _usage = MutableStateFlow<List<UsageCard>?>(null)
    /** The computer's usage as last read, for the top bar's ring; null until read. */
    val usageSeen: StateFlow<List<UsageCard>?> = _usage.asStateFlow()
    private var usageAt = 0L
    private var usageSeenAt = 0L  // when a reply last said its own limits, so the ring needn't have them read

    /** What a reply said of its own provider's limits as it ended: the ring and the page move at once. */
    private fun takeUsage(row: JsonObject) {
        val provider = row.string("provider")
        val account = row.string("account")?.ifEmpty { null }
        fun its(card: UsageCard) = card.provider == provider && (account == null || card.account?.id == account)
        if (_usage.value.orEmpty().none(::its) || row.objects("windows").isEmpty()) return
        usageSeenAt = System.currentTimeMillis()
        _usage.update { cards -> cards?.map { if (its(it)) it.seen(row) else it } }
    }

    /**
     * Read again for the ring, at most once a minute, unless the reply that just ended said its limits itself. Asked for
     * sooner, it waits for the minute to end; the caller's next ask cancels the wait.
     */
    suspend fun refreshUsage(provider: String = "") {
        val account = talk.state.value.account(provider)
        // A chat on an account not read yet: that one alone, at once.
        if (account != null && _usage.value?.none { it.provider == provider && it.account?.id == account } == true) {
            scope.launch { try { readOne(provider) } catch (_: IOException) { /* it stays a dash */ } }.join()
            return
        }
        if (_usage.value != null) {
            val now = System.currentTimeMillis()
            if (now - usageSeenAt < 5_000) return
            delay(usageAt + 60_000 - now)
        }
        scope.launch { try { readUsage() } catch (_: IOException) { /* the last figure stays */ } }.join()  // a reply starting doesn't cut it off
    }

    /** Read it all now. Once the providers are known each is asked on its own and shown as it answers, so a slow one holds up nobody. */
    suspend fun readUsage() {
        val from = pairings.current?.id  // another computer's answers don't land here
        usageAt = System.currentTimeMillis()
        val known = _usage.value.orEmpty().map { it.provider }.distinct()
        if (known.isEmpty()) {
            val cards = usage("all")
            if (pairings.current?.id == from) _usage.value = cards
            return
        }
        val trouble = supervisorScope {
            known.map { provider ->
                async {
                    try {
                        readOne(provider)
                        null
                    } catch (e: IOException) { e }
                }
            }.awaitAll()
        }
        trouble.firstNotNullOfOrNull { it }?.let { throw it }
    }

    /** One provider, for the account it runs on in the chat on screen. */
    private suspend fun readOne(provider: String) {
        val from = pairings.current?.id
        val account = talk.state.value.account(provider)
        val card = usage(provider, account).firstOrNull() ?: return
        val named = if (card.account == null && account != null) card.copy(account = Account(account)) else card
        if (pairings.current?.id == from) _usage.update { it?.with(named) }
    }

    private suspend fun usage(provider: String, account: String? = null): List<UsageCard> =
        answer(get("usage", mapOf("provider" to provider, "account" to account, "chat" to talk.state.value.active?.id))).objects("providers").mapNotNull(UsageCard::from)

    /** Spend a saved reset, for good; whether it worked, and the computer's words for it. */
    suspend fun useReset(provider: String, id: String?): Pair<Boolean, String> {
        val now = talk.state.value
        val body = mapOf("provider" to provider, "id" to id, "chat" to now.active?.id, "account" to now.account(provider)).filterValues { it != null }.toJson() as JsonObject
        return answer(post("usage/reset", body)).let { (it.bool("ok") ?: false) to it.string("message").orEmpty() }
    }

    suspend fun permissions(): Permissions = Permissions.from(answer(get("permissions")))
    suspend fun savePermissions(change: JsonObject): Permissions = Permissions.from(answer(post("permissions", change)))

    // -- the voice

    private fun keep(setup: VoiceSetup) {
        if (setup.state == "ready" && _voiceSetup.value?.underway == true) _voiceIsNew.value = true
        _voiceSetup.value = setup
    }

    /** Nothing from a Vision that can't be asked; asked again when the connection is back. */
    suspend fun refreshVoiceSetup() {
        val from = pairings.current?.id
        if (!canSetUpVoice) return
        val setup = try { VoiceSetup.from(answer(get("voice/setup"))) } catch (_: IOException) { null }
        if (setup != null && pairings.current?.id == from) keep(setup)
    }

    /** What `vision voice setup` does there. */
    suspend fun startVoiceSetup() {
        _voiceIsNew.value = false
        VoiceSetup.from(answer(post("voice/setup", json())))?.let(::keep)
    }

    /** Word of it comes once it has stopped. */
    suspend fun stopVoiceSetup() { http.text(post("voice/setup/stop", json())) }
    fun voiceSeen() { _voiceIsNew.value = false }

    /** Off unloads the voice and speech recognition from the computer's GPU; on loads them again. */
    suspend fun setVoicePower(on: Boolean) = talk.voicePower(answer(post("voice/power", json("on" to on))).bool("on") ?: on)

    /** On keeps the voice and speech recognition in the computer's GPU memory; off loads them on use and frees them when idle. */
    suspend fun setVoiceWarm(on: Boolean) = talk.voiceWarm(answer(post("voice/warm", json("on" to on))).bool("on") ?: on)

    suspend fun speechStatus(): SpeechStatus = SpeechStatus.from(answer(get("health")))
    suspend fun voices(): Voices = Voices.from(answer(get("voice")))
    suspend fun saveVoice(id: String): Voices = Voices.from(answer(post("voice", json("voice" to id))))
    suspend fun voiceSample(id: String): ByteArray = http.bytes(get("voice/sample", mapOf("voice" to id)))
    suspend fun voiceRate(): Double = answer(get("voice/rate")).double("rate") ?: 1.0
    suspend fun saveVoiceRate(rate: Double): Double = answer(post("voice/rate", json("rate" to rate))).double("rate") ?: rate

    /** A reply as the sentences to read it aloud in, without its code and markdown. */
    suspend fun speakable(text: String): List<String> = answer(post("speak/pieces", json("text" to text))).strings("pieces")

    /** One of them in Vision's voice, as a WAV. The first may have to wait for the voice to load. */
    suspend fun speak(piece: String, seconds: Long = 30): ByteArray = http.bytes(post("speak", json("text" to piece, "spoken" to true)), seconds)

    /** The words in a recording. `preview`: while it is still being spoken, which the computer can refuse. */
    suspend fun transcribe(wav: ByteArray, preview: Boolean = false): String {
        val form = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("file", "speech.wav", wav.toRequestBody("audio/wav".toMediaType())).build()
        val request = authorized("transcribe", mapOf("preview" to if (preview) "1" else null)).post(form).build()
        return parseObject(http.bytes(request, if (preview) 8L else 60L).decodeToString())?.string("text").orEmpty().trim()
    }

    /** …or the phone makes it out by itself, where the chat is with a model on the phone. It has no previews. */
    suspend fun writeDown(wav: ByteArray, preview: Boolean = false, here: Boolean = talk.state.value.onPhone): String {
        if (!here) return transcribe(wav, preview)
        if (preview) throw IOException("not while it is being said")
        return phone.listening.words(wav)
    }

    /** Dictation, by whichever is picked in Settings: never quietly by the computer where the phone is. */
    suspend fun dictated(wav: ByteArray, preview: Boolean = false): String = writeDown(wav, preview, talk.state.value.onPhone || phone.listening.dictation)

    // -- projects: every one is a scout, with threads working for it

    private suspend fun kept(request: Request): Project =
        (Project.from(answer(request)) ?: throw IOException("The computer's answer made no sense.")).also(talk::keep)

    private suspend fun keptThread(request: Request, project: String): ProjectThread =
        (ProjectThread.from(answer(request), project) ?: throw IOException("The computer's answer made no sense.")).also(talk::keep)

    internal fun json(vararg fields: Pair<String, Any?>) = fields.toMap().toJson() as JsonObject

    /** What one sentence would make. Nothing is saved. */
    suspend fun draftScout(text: String): ScoutDraft = ScoutDraft.from(answer(post("scouts/draft", json("text" to text))))

    /** The scouts' finished work to look at, newest first. */
    suspend fun reviews(): List<Review> = rows(get("needs")).mapNotNull(Review::from)

    /** The retired scouts; none from a Vision that doesn't list them. */
    suspend fun retired(): List<Project> = rows(get("projects", mapOf("all" to "true"))).filter { it.string("status") == "archived" }.mapNotNull(Project::from)
    suspend fun bringBack(id: String): Project = kept(post("projects/$id/resume", json()))

    /** A retired one gone for good; the branches it left that still hold work, in words. */
    suspend fun deleteForGood(id: String): List<String> = answer(post("projects/$id/delete", json())).strings("kept")

    /** Change some of a project: `title`, `goal`, `instructions`, `scout` or `settings`. */
    suspend fun saveProject(id: String, vararg changes: Pair<String, Any?>): Project = kept(post("projects", json("id" to id, *changes)))
    suspend fun pauseProject(id: String, paused: Boolean) { kept(post("projects/$id/${if (paused) "pause" else "resume"}", json())) }
    /** Set an idle scout to work on its goal now; what it does shows in its chat. */
    suspend fun runScout(id: String) { answer(post("projects/$id/checkin", json())) }

    suspend fun retire(id: String) {
        http.text(authorized("projects/$id").delete().build())
        talk.drop(id)
    }

    suspend fun projectMemory(id: String): List<String> = answer(get("projects/$id/memory")).strings("facts")
    suspend fun rememberIn(id: String, fact: String): List<String> = answer(post("projects/$id/memory", json("fact" to fact))).strings("facts")
    suspend fun forgetIn(id: String, at: Int): List<String> = answer(authorized("projects/$id/memory/${at + 1}").delete().build()).strings("facts")

    suspend fun threads(project: String) = talk.keepAll(project, rows(get("projects/$project/threads")).mapNotNull { ProjectThread.from(it, project) })
    suspend fun thread(project: String, id: String) = keptThread(get("projects/$project/threads/$id"), project)
    suspend fun startThread(project: String, objective: String, title: String, edits: Boolean): ProjectThread =
        keptThread(post("projects/$project/threads", json("objective" to objective, "title" to title.ifEmpty { null }, "edits" to edits)), project)

    /** Steer it, answer it or give it more to do. A closed one stays closed: what comes back is a new thread carrying it on. */
    suspend fun tell(thread: ProjectThread, text: String): ProjectThread = act(thread.project, thread.id, "message", "text" to text)

    /** `what`: stop, resolve (close it) or land (merge its branch into the project's folder, and close it). */
    suspend fun act(project: String, thread: String, what: String, vararg fields: Pair<String, Any?>): ProjectThread =
        keptThread(post("projects/$project/threads/$thread/$what", json(*fields)), project)

    suspend fun threadDiff(thread: ProjectThread, path: String? = null): ThreadDiff =
        ThreadDiff.from(answer(get("projects/${thread.project}/threads/${thread.id}/diff", mapOf("path" to path))))

    /** What was said in it: who said it ("user" is Vision) and the words. */
    suspend fun threadTalk(thread: ProjectThread): List<Pair<String, String>> =
        answer(get("projects/${thread.project}/threads/${thread.id}/history")).objects("messages").map { it.string("role").orEmpty() to it.string("text").orEmpty() }

    /** Put a file on the computer; its path there is what a message names it by. */
    suspend fun upload(name: String, body: RequestBody): String {
        val form = MultipartBody.Builder().setType(MultipartBody.FORM).addFormDataPart("file", name, body).build()
        return parseObject(http.text(authorized("upload").post(form).build(), upload = true))?.string("path")
            ?: throw IOException("The computer didn't keep that file.")
    }

    private val pictures = object : LruCache<String, Bitmap>((Runtime.getRuntime().maxMemory() / 6).toInt()) {
        override fun sizeOf(key: String, value: Bitmap) = value.allocationByteCount
    }

    fun cachedPicture(path: String): Bitmap? = pictures[path]
    fun keepPicture(path: String, picture: Bitmap) { pictures.put(path, picture) }

    /** A picture on the computer: one sent from a phone (`sent`), or one a reply shows. Null when it can't be had. */
    suspend fun picture(path: String, sent: Boolean): Bitmap? {
        pictures[path]?.let { return it }
        return try {
            val request = if (sent) get("uploads/${Message.baseName(path)}") else get("image", mapOf("path" to path))
            val bytes = http.bytes(request)
            withContext(Dispatchers.Default) { decode(bytes) }?.also { pictures.put(path, it) }
        } catch (_: IOException) {
            null
        }
    }

    /** A small one for the Library's grid; a video's is its first frame. */
    suspend fun thumbnail(path: String, size: Int = 360): Bitmap? {
        val key = "$size $path"
        pictures[key]?.let { return it }
        return try {
            val bytes = http.bytes(get("thumb", mapOf("path" to path, "size" to "$size")))
            withContext(Dispatchers.Default) { decode(bytes) }?.also { pictures.put(key, it) }
        } catch (_: IOException) {
            null
        }
    }

    /** Decoded at about screen size: a reply may show a picture far larger than a phone can hold. */
    private fun decode(bytes: ByteArray): Bitmap? {
        val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)
        var sample = 1
        while (maxOf(options.outWidth, options.outHeight) / sample > 3000) sample *= 2
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample })
    }

    // -- the other paired computers (light links)

    /** Look now and every 20 s while the app is on screen. Already looking: nothing changes. */
    private fun startLinks() {
        if (looking?.isActive == true) return
        looking = scope.launch {
            while (isActive) {
                refreshLinks()
                delay(20_000)
            }
        }
    }

    private fun stopLinks() {
        looking?.cancel()
        looking = null
    }

    /** One look at each other computer: its rows replace the last ones; one that doesn't answer keeps them, dimmed. */
    suspend fun refreshLinks() {
        val others = pairings.all.filter { it.id != pairings.current?.id }
        val known = others.map { it.id }.toSet()
        _links.value = _links.value.run { copy(chats = chats.filter { it.machine in known }, away = away intersect known) }
        for (pairing in others) {
            val found = lookAt(pairing)
            if (found == null) {
                _links.value = _links.value.run { copy(away = away + pairing.id) }
                continue
            }
            // Switched to it while looking: its chats are the main list's now.
            if (pairing.id == pairings.current?.id) continue
            val named = pairings.all.firstOrNull { it.id == pairing.id } ?: continue
            found.second?.let { pairings.identify(named.id, it) }
            val rows = found.first.filter { !it.onPhone && it.project.isEmpty() && !it.conductor }.map { it.elsewhere(named.id, named.name) }
            _links.value = _links.value.run { copy(chats = chats.filter { it.machine != named.id } + rows, away = away - named.id) }
        }
        publishPairings()
    }

    /** A computer's open chats, and its machine id when the phone doesn't know it yet; null when it can't be reached. */
    private suspend fun lookAt(pairing: Pairing): Pair<List<ChatInfo>, String?>? {
        for (address in pairing.addresses) {
            val list = try {
                parseArray(http.bytes(http.request(address, pairing.token, "chats").build(), 8L).decodeToString()) ?: continue
            } catch (_: IOException) {
                continue
            }
            val machine = pairing.machine ?: try {
                parseObject(http.bytes(http.request(address, pairing.token, "health").build(), 8L).decodeToString())?.string("machine")
            } catch (_: IOException) {
                null
            }
            return list.filterIsInstance<JsonObject>().mapNotNull(ChatInfo::from) to machine
        }
        return null
    }

    /** Ask a row's own computer, over each of its addresses until one answers. Null when none does, or it said no. */
    private suspend fun askElsewhere(row: ChatInfo, path: String, query: Map<String, String?> = emptyMap(), body: JsonObject? = null): String? {
        val pairing = pairings.all.firstOrNull { it.id == row.machine } ?: return null
        for (address in pairing.addresses) {
            val request = http.request(address, pairing.token, path, query).apply { if (body != null) post(body.toString().toRequestBody(JSON)) }.build()
            try {
                return http.bytes(request, 8L).decodeToString()
            } catch (_: HttpError) {
                return null
            } catch (_: IOException) {
                continue
            }
        }
        return null
    }

    /** Pin or unpin another computer's chat there: the row moves at once, the next look confirms it. */
    fun pinElsewhere(row: ChatInfo, on: Boolean) {
        _links.value = _links.value.run { copy(chats = chats.map { if (it.id == row.id) it.copy(pinned = on) else it }) }
        scope.launch { askElsewhere(row, "chats/${row.machineChat}/pin", body = json("pinned" to on)) }
    }

    /** Close another computer's chat there (a terminal one quits). A Vision too old for it keeps it, and the next look brings it back. */
    fun closeElsewhere(row: ChatInfo) {
        _links.value = _links.value.run { copy(chats = chats.filter { it.id != row.id }) }
        scope.launch { askElsewhere(row, "chats/${row.machineChat}/close", body = json()) }
    }

    /** Open another computer's row: that computer comes into use, then the chat once it has said hello. */
    fun openElsewhere(row: ChatInfo) {
        openChat(row.machine ?: return, row.machineChat)
    }

    fun openChat(on: String, chat: String) {
        switchTo(on)
        talk.expect(chat)
    }

    /** A fresh chat on another paired computer, in `folder` there (null: its usual one). */
    fun startNewChat(on: String, folder: com.vision.remote.core.Place? = null) {
        switchTo(on)
        // It is still saying hello, which reads as away: this chat is for that computer, not the phone.
        talk.startNewChat(folder, computer = true)
    }

    /** A folder and its subfolders on another paired computer (Continue on, a new chat there). */
    suspend fun folders(path: String?, on: Pairing): FolderListing =
        parseObject(askOn(on, "folders", mapOf("path" to path), seconds = 30).first)?.let(FolderListing::from) ?: throw IOException("no such folder")

    /**
     * Carry a chat of the computer in use on on `target`, working in `folder` there: its conversation goes over as rows
     * (POST /chats/continue there), the chat here gets a note saying where it went, and `target` comes into use with the
     * new chat on screen. Null when done, else what went wrong.
     */
    suspend fun continueChat(chat: ChatInfo, target: Pairing, folder: String): String? {
        val from = pairings.current
        val history = try {
            rows(get("history", mapOf("limit" to "200", "chat" to chat.id)))
        } catch (_: IOException) {
            return "Couldn't read this chat from ${from?.name ?: "this computer"}"
        }
        val said = history.mapNotNull { r ->
            val role = r.string("role")
            val text = r.string("text").orEmpty()
            if (role in listOf("user", "assistant", "note") && text.isNotEmpty()) mapOf("role" to role, "text" to text) else null
        }
        val body = json(
            "title" to chat.title, "rows" to said, "from" to from?.name.orEmpty(), "from_folder" to chat.folder, "workdir" to folder,
            "model" to chat.modelId.ifEmpty { null }, "effort" to chat.effort.ifEmpty { null },
        )
        var made: String? = null
        var why = "${target.name} can't be reached"
        for (address in target.addresses) {
            try {
                val request = http.request(address, target.token, "chats/continue").post(body.toString().toRequestBody(JSON)).build()
                made = parseObject(http.bytes(request, 30L).decodeToString())?.string("chat")
                break
            } catch (e: HttpError) {
                why = if (e.code == 404) "Update Vision on ${target.name} first" else e.detail.ifEmpty { "${target.name} refused it" }
                break
            } catch (_: IOException) {
                continue  // the next address
            }
        }
        made ?: return why
        try {
            http.text(post("chats/${chat.id}/note", json("text" to "Continued on ${target.name}")))
        } catch (_: IOException) {
            // The chat here only misses its note.
        }
        switchTo(target.id)
        talk.expect(made)
        return null
    }
}

private val JSON = "application/json".toMediaType()
