package com.vision.remote.phone

import android.app.ActivityManager
import android.app.DownloadManager
import android.content.Context
import android.os.Build
import androidx.core.content.edit
import androidx.core.net.toUri
import com.vision.remote.BuildConfig
import com.vision.remote.core.ModelCatalogue
import com.vision.remote.core.ModelCheck
import com.vision.remote.core.PhoneModel
import com.vision.remote.core.fileSize
import com.vision.remote.core.parseArray
import com.vision.remote.core.toJson
import java.io.File
import java.io.IOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import okhttp3.HttpUrl.Companion.toHttpUrl

/**
 * The models the phone has and could have. The phone's own download manager fetches them, so one carries on with the app
 * shut and picks up after a lost connection. `scope` is the main thread's.
 */
class Models(private val context: Context, private val scope: CoroutineScope) {
    /** `got`: how much of it is here while it downloads, else null. `note`: what that waits for, or why it failed. */
    data class Entry(val model: PhoneModel, val added: Boolean, val ready: Boolean, val got: Float? = null, val note: String = "", val failed: Boolean = false)

    private val prefs = context.getSharedPreferences("phone-models", Context.MODE_PRIVATE)
    private val downloads = context.getSystemService(DownloadManager::class.java)
    private val failures = mutableMapOf<String, String>()
    private var watch: Job? = null

    private val _all = MutableStateFlow(emptyList<Entry>())
    val all: StateFlow<List<Entry>> = _all.asStateFlow()
    private val _usual = MutableStateFlow<String?>(null)
    /** The one a new chat on the phone starts on; null while there is none. */
    val usual: StateFlow<String?> = _usual.asStateFlow()

    /** The app is used without a computer: it no longer opens on the pairing screen. */
    var alone: Boolean
        get() = prefs.getBoolean("alone", false)
        set(on) = prefs.edit { putBoolean("alone", on) }

    /** The app asked to play music, by its package; null is whichever the phone picks. */
    var musicApp: String?
        get() = prefs.getString("music", null)
        set(app) = prefs.edit { putString("music", app) }

    private var added: List<PhoneModel>
        get() = prefs.getString("added", null)?.let(::parseArray).orEmpty().filterIsInstance<JsonObject>().mapNotNull(PhoneModel::from)
        set(list) = prefs.edit { putString("added", list.map(PhoneModel::toFields).toJson().toString()) }

    init { refresh() }

    /** The ready ones, the usual one first. */
    val ready: List<ModelCatalogue.Entry>
        get() = _all.value.filter(Entry::ready).sortedByDescending { it.model.id == _usual.value }.map { ModelCatalogue.Entry(it.model.id, it.model.label, it.model.blurb) }

    fun model(id: String): PhoneModel? = _all.value.firstOrNull { it.model.id == id && it.ready }?.model
    fun file(model: PhoneModel) = File(folder, model.id.replace('/', '-'))

    /** The app's own on the shared storage: the download manager can't write anywhere more private. */
    private val folder: File get() = context.getExternalFilesDir("models") ?: File(context.filesDir, "models")
    /** What running one leaves behind, about as big again, for a quicker start: under its file's name with more after it. */
    val cache = File(context.cacheDir, "models")
    private fun part(model: PhoneModel) = File(file(model).path + ".part")
    private fun ticket(model: PhoneModel) = "get ${model.id}"  // its download's number, kept while there is one

    fun refresh() {
        val own = added
        _all.value = (PhoneModel.SUGGESTED + own).map { look(it, it in own) }
        val ready = _all.value.filter(Entry::ready).map { it.model.id }
        _usual.value = prefs.getString("usual", null)?.takeIf { it in ready } ?: ready.firstOrNull()
        if (_all.value.any { it.got != null } && watch == null) watch = scope.launch {
            delay(1000)
            watch = null
            refresh()
        }
    }

    private fun look(model: PhoneModel, added: Boolean): Entry {
        if (file(model).exists()) return Entry(model, added, ready = true)
        val number = prefs.getLong(ticket(model), -1)
        if (number >= 0) downloads.query(DownloadManager.Query().setFilterById(number)).use { row ->
            if (!row.moveToFirst()) return@use prefs.edit { remove(ticket(model)) }  // taken out of the phone's own list of downloads
            fun number(column: String) = row.getLong(row.getColumnIndexOrThrow(column))
            val reason = number(DownloadManager.COLUMN_REASON).toInt()
            when (number(DownloadManager.COLUMN_STATUS).toInt()) {
                DownloadManager.STATUS_SUCCESSFUL -> {
                    prefs.edit { remove(ticket(model)) }
                    if (part(model).renameTo(file(model))) return Entry(model, added, ready = true)
                    failures[model.id] = "The phone couldn't keep the file."
                }
                DownloadManager.STATUS_FAILED -> {
                    stop(model)
                    failures[model.id] = when (reason) {
                        DownloadManager.ERROR_INSUFFICIENT_SPACE -> "There isn't enough room on the phone."
                        401, 403, 404 -> "Hugging Face no longer has it open to everyone."
                        else -> "The download broke off. Try again."
                    }
                }
                else -> {
                    val total = number(DownloadManager.COLUMN_TOTAL_SIZE_BYTES).takeIf { it > 0 } ?: model.bytes.coerceAtLeast(1)
                    val waits = when (reason) {
                        DownloadManager.PAUSED_QUEUED_FOR_WIFI -> "Waiting for Wi-Fi"
                        DownloadManager.PAUSED_WAITING_FOR_NETWORK, DownloadManager.PAUSED_WAITING_TO_RETRY -> "Waiting for a connection"
                        else -> ""
                    }
                    return Entry(model, added, ready = false, (number(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR).toFloat() / total).coerceIn(0f, 1f), waits)
                }
            }
        }
        val failure = failures[model.id]
        return Entry(model, added, ready = false, note = failure.orEmpty(), failed = failure != null)
    }

    fun download(model: PhoneModel) {
        failures -= model.id
        stop(model)
        folder.mkdirs()
        val need = model.bytes + SPARE
        if (folder.usableSpace < need) failures[model.id] = "It needs ${fileSize(need)} free, and the phone has ${fileSize(folder.usableSpace)}."
        else {
            // Gigabytes: not over a connection that counts them.
            val request = DownloadManager.Request(model.url.toUri()).setTitle(model.label).setDescription("A model for Vision")
                .setDestinationUri(part(model).toUri()).setAllowedOverMetered(false).setAllowedOverRoaming(false)
            val number = downloads.enqueue(request)
            prefs.edit { putLong(ticket(model), number) }
        }
        refresh()
    }

    /** Stopped, and what had come of it thrown away. */
    private fun stop(model: PhoneModel) {
        val number = prefs.getLong(ticket(model), -1)
        if (number >= 0) downloads.remove(number)
        prefs.edit { remove(ticket(model)) }
        part(model).delete()
    }

    fun cancel(model: PhoneModel) {
        stop(model)
        refresh()
    }

    fun prefer(model: PhoneModel) {
        prefs.edit { putString("usual", model.id) }
        refresh()
    }

    /** Off the phone; one that was added leaves the list too. */
    fun delete(model: PhoneModel) {
        stop(model)
        file(model).delete()
        cache.listFiles().orEmpty().filter { it.name.startsWith(file(model).name) }.forEach(File::delete)
        failures -= model.id
        added = added.filterNot { it.id == model.id }
        refresh()
    }

    /** One from Hugging Face by its name or link, downloaded once it has been looked at; [ModelCheck.Refusal] says what is wrong with it. */
    suspend fun add(typed: String) {
        val (repo, file) = ModelCheck.repo(typed)
        val about = Web.get("https://huggingface.co/api/models/$repo".toHttpUrl())
        val files = Web.get("https://huggingface.co/api/models/$repo/tree/main?recursive=true".toHttpUrl())
        val model = when (files.code) {
            200 -> ModelCheck.pick(repo, file, parseArray(files.text).orEmpty().filterIsInstance<JsonObject>())
            // It says 401 for a name it doesn't have as well, so as not to say which private ones there are.
            401, 403, 404 -> throw ModelCheck.Refusal("Hugging Face has no open model called $repo. Check the name; private ones can't be downloaded.")
            else -> throw IOException("Hugging Face didn't answer. Try again in a moment.")
        }
        // A gated one lists its files for anyone, and then refuses them.
        if (Regex(""""gated":\s*("auto"|"manual"|true)""").containsMatchIn(about.text)) {
            throw ModelCheck.Refusal("$repo wants a sign-in first, which Vision can't do. Look for a copy that is open.")
        }
        if (_all.value.none { it.model.id == model.id }) added = added + model
        refresh()
        val entry = _all.value.first { it.model.id == model.id }
        if (!entry.ready && entry.got == null) download(entry.model)
    }

    /** How much room they take. */
    suspend fun used(): Long = withContext(Dispatchers.IO) { listOf(folder, cache).flatMap { it.listFiles().orEmpty().toList() }.sumOf(File::length) }

    /** Whether the phone has the memory for it: what it reports is a little under what it was sold with. */
    fun fits(model: PhoneModel): Boolean = memory + 0.8 >= model.ramGb
    private val memory by lazy {
        ActivityManager.MemoryInfo().also(context.getSystemService(ActivityManager::class.java)::getMemoryInfo).totalMem / (1L shl 30).toDouble()
    }

    companion object {
        private const val SPARE = 300_000_000L

        /** The library that runs them comes for 64-bit phones alone, and for the emulator in a debug build. */
        val possible: Boolean get() = Build.SUPPORTED_64_BIT_ABIS.any { it == "arm64-v8a" || (it == "x86_64" && BuildConfig.DEBUG) }
    }
}
