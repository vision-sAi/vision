package com.vision.remote.net

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.LruCache
import com.vision.remote.core.Conversation
import com.vision.remote.core.FolderListing
import com.vision.remote.core.Message
import com.vision.remote.core.ModelCatalogue
import com.vision.remote.core.Outgoing
import com.vision.remote.core.PairingCode
import com.vision.remote.core.SavedChat
import com.vision.remote.core.SearchHit
import com.vision.remote.core.Staleness
import com.vision.remote.core.int
import com.vision.remote.core.parseArray
import com.vision.remote.core.parseObject
import com.vision.remote.core.string
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import okhttp3.MultipartBody
import okhttp3.RequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * The phone's end of `vision serve`: one WebSocket for the conversation, plain requests for pictures, lists and uploads.
 * `scope` runs on the main thread, and so does everything here but the requests themselves.
 */
class VisionClient(private val scope: CoroutineScope, private val pairings: Pairings) : Conversation.Machine {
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
    )

    val talk = Conversation(this)
    private val _status = MutableStateFlow(Status(paired = pairings.all, current = pairings.current))
    val status: StateFlow<Status> = _status.asStateFlow()

    /** Lines to show over the chat for a moment, and messages that go back to the composer. */
    val toasts = Channel<String>(Channel.BUFFERED)
    val returned = Channel<Outgoing>(Channel.BUFFERED)

    private val http = Http()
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

    // -- pairing

    /** Try a code's address and key before keeping them: null once paired, else why not. */
    suspend fun pair(code: PairingCode): String? {
        val addresses = Pairing("", code.url, "", code.local, "").addresses
        var failure: IOException? = null
        for (address in addresses) {
            val error = http.reach(address, code.token)
            if (error == null) {
                disconnect()
                talk.clear()
                pairings.add(code)
                begin(address)
                return null
            }
            failure = failure ?: error
        }
        return explain(failure ?: IOException(), addresses.firstOrNull())
    }

    fun switchTo(id: String) {
        if (id == pairings.current?.id) return
        disconnect()
        talk.clear()
        pairings.use(id)
        begin()
    }

    fun unpair(id: String) {
        val inUse = id == pairings.current?.id
        if (inUse) {
            disconnect()
            talk.clear()
        }
        pairings.remove(id)
        if (inUse) begin() else publishPairings()
    }

    private fun begin(address: String? = null) {
        route = address?.takeIf { it != pairings.current?.addresses?.firstOrNull() }
        pictures.evictAll()
        serverProtocol = null
        _status.value = _status.value.copy(staleness = null)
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
        leaving?.cancel()
        leaving = scope.launch {
            delay(30_000)
            disconnect()
        }
    }

    private fun connect() {
        if (pairings.current == null) return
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
            }
            "update" -> _status.value = _status.value.copy(staleness = Staleness.of(serverProtocol, frame.string("update")))
        }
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

    override fun send(frame: JsonObject): Boolean {
        val sent = _status.value.link == Link.Online && socket?.send(frame.toString()) == true
        if (!sent) toast("Not connected to Vision")
        return sent
    }

    override fun toast(text: String) {
        toasts.trySend(text)
    }

    override fun giveBack(message: Outgoing) {
        returned.trySend(message)
    }

    private val fetching = mutableSetOf<String>()
    private val fetchAgain = mutableSetOf<String>()

    /** One request at a time per chat; asked again meanwhile, it runs once more after, since the first may be out of date. */
    override fun fetchHistory(chat: String, historyId: String) {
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
            }
            if (fetchAgain.remove(chat)) {
                talk.state.value.chats.firstOrNull { it.id == chat }?.let { fetchHistory(chat, it.historyId) }
            }
        }
    }

    private fun get(path: String, query: Map<String, String?> = emptyMap()) = authorized(path, query).build()

    private fun authorized(path: String, query: Map<String, String?> = emptyMap()) =
        http.request(base ?: throw IOException("not paired"), pairings.current?.token.orEmpty(), path, query)

    // -- lists and files

    /** The models for the chat on screen; with none open, for the one the next message opens. `looking`: one tapped
     *  in the picker, so its own effort levels show before the switch is made. */
    suspend fun models(looking: String? = null): ModelCatalogue {
        val s = talk.state.value
        val chat = s.active
        val query = if (chat != null) mapOf("chat" to chat.id, "model" to looking)
        else mapOf("model" to (looking ?: s.nextModel), "effort" to s.nextEffort)
        return ModelCatalogue.from(parseObject(http.text(get("models", query))) ?: throw IOException("no list of models"))
    }

    /** A folder and its subfolders; null is where the picker starts. */
    suspend fun folders(path: String?): FolderListing =
        parseObject(http.text(get("folders", mapOf("path" to path))))?.let(FolderListing::from) ?: throw IOException("no such folder")

    suspend fun savedChats(): List<SavedChat> =
        parseArray(http.text(get("sessions"))).orEmpty().filterIsInstance<JsonObject>().mapNotNull(SavedChat::from)

    /** What was said in the open chats; nothing from a Vision too old to be asked. */
    suspend fun search(words: String): List<SearchHit> = try {
        parseArray(http.text(get("search", mapOf("q" to words)))).orEmpty().filterIsInstance<JsonObject>().mapNotNull(SearchHit::from)
    } catch (_: IOException) {
        emptyList()
    }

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

    /** Decoded at about screen size: a reply may show a picture far larger than a phone can hold. */
    private fun decode(bytes: ByteArray): Bitmap? {
        val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)
        var sample = 1
        while (maxOf(options.outWidth, options.outHeight) / sample > 3000) sample *= 2
        return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample })
    }
}
