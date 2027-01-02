package com.vision.remote.widget

import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Context
import androidx.core.content.edit
import androidx.glance.appwidget.updateAll
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.vision.remote.cards.Notices
import com.vision.remote.cards.Reminders
import com.vision.remote.cards.ThreadsCard
import com.vision.remote.core.Overview
import com.vision.remote.core.Problem
import com.vision.remote.core.Seen
import com.vision.remote.core.WidgetData
import com.vision.remote.core.parseObject
import com.vision.remote.net.Http
import com.vision.remote.net.HttpError
import com.vision.remote.net.Pairing
import com.vision.remote.net.Pairings
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.serialization.json.JsonObject
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/** What the widgets have to go on: each paired computer's last answer, the one in use first, and when they were last asked. */
data class Glimpse(val machines: List<Seen>, val asked: Long, val pressed: Set<String> = emptySet()) {
    val data: WidgetData? get() = machines.firstOrNull()?.data
    val problem: Problem? get() = if (machines.isEmpty()) Problem.NotPaired else machines.first().problem

    /** Without what was just answered: that is on its way to the computer. */
    val overview: Overview by lazy { Overview(machines).without(pressed) }
}

/** The computers' last answers to GET /widgets, kept for when one can't be asked. All the widgets draw from them. */
object WidgetStore {
    private const val ANSWER = "answer "  // …and the pairing it came from
    private const val PROBLEM = "problem "

    private val http by lazy { Http() }
    private var flow: MutableStateFlow<Glimpse>? = null

    @Synchronized
    private fun kept(context: Context) = flow ?: MutableStateFlow(read(context, emptySet())).also { flow = it }
    fun glimpse(context: Context): StateFlow<Glimpse> = kept(context)

    private fun prefs(context: Context) = context.getSharedPreferences("widgets", Context.MODE_PRIVATE)

    private fun read(context: Context, pressed: Set<String>): Glimpse {
        val prefs = prefs(context)
        val pairings = Pairings(context)
        val machines = pairings.all.sortedWith(compareBy({ it.id != pairings.current?.id }, { it.name.lowercase() })).map { pairing ->
            val data = prefs.getString(ANSWER + pairing.id, null)?.let(::parseObject)?.let(WidgetData::from)
            Seen(pairing.id, pairing.name, data, Problem.entries.firstOrNull { it.name == prefs.getString(PROBLEM + pairing.id, null) } ?: if (data == null) Problem.Offline else null)
        }
        return Glimpse(machines, System.currentTimeMillis(), pressed)
    }

    private suspend fun draw(context: Context) { for (widget in WIDGETS) widget.updateAll(context) }

    /** Something's button was pressed: it makes way at once, for as long as the computer is being told. */
    suspend fun press(context: Context, item: String, on: Boolean) {
        kept(context).update { it.copy(pressed = if (on) it.pressed + item else it.pressed - item) }
        draw(context)
    }

    /** Ask the computers, and draw the widgets and the chats' card with what they say. `quiet`: what is new needs no telling, you have just been in the app. */
    suspend fun refresh(context: Context, quiet: Boolean = false) {
        val pairings = Pairings(context).all
        val answers = coroutineScope { pairings.map { async { it.id to ask(it) } }.awaitAll() }
        val prefs = prefs(context)
        prefs.edit {
            for (key in prefs.all.keys) if (pairings.none { key == ANSWER + it.id || key == PROBLEM + it.id }) remove(key)
            for ((id, answer) in answers) {
                val (said, problem) = answer
                if (said != null) putString(ANSWER + id, said) else if (problem != Problem.Offline) remove(ANSWER + id)
                putString(PROBLEM + id, problem?.name)
            }
        }
        val now = read(context, kept(context).value.pressed)
        kept(context).value = now
        draw(context)
        val data = now.data
        if (now.problem == null && data != null) ThreadsCard.follow(context, data.card ?: data.threads)
        if (now.problem == Problem.NotPaired) ThreadsCard.show(context, null)
        Notices.tell(context, now.overview, quiet)
        Reminders.set(context, now.overview)
    }

    /** What a computer says now, or what is wrong. */
    private suspend fun ask(pairing: Pairing): Pair<String?, Problem?> = try {
        val answer = reach(pairing, "widgets", 15) { this }
        if (parseObject(answer) == null) null to Problem.Offline else answer to null
    } catch (e: IOException) {
        null to when ((e as? HttpError)?.code) {
            401 -> Problem.NotPaired
            404 -> Problem.Outdated
            else -> Problem.Offline
        }
    }

    /** Carry a button out on its computer. */
    suspend fun post(pairing: Pairing, path: String, body: JsonObject) {
        reach(pairing, path, 20) { post(body.toString().toRequestBody("application/json".toMediaType())) }
    }

    /** Its main address first, the Wi-Fi one when that doesn't answer. */
    private suspend fun reach(pairing: Pairing, path: String, seconds: Long, make: Request.Builder.() -> Request.Builder): String {
        var failure: IOException? = null
        for (address in pairing.addresses) try {
            return http.bytes(http.request(address, pairing.token, path).make().build(), seconds).decodeToString()
        } catch (e: HttpError) {
            if (e.code < 500) throw e  // it is the computer, and it has answered
            failure = e
        } catch (e: IOException) {
            failure = e
        }
        throw failure ?: IOException("no answer")
    }
}

/** From Android 15 on, work behind other apps gets through to the network only when it has said that it needs it. */
internal val ONLINE = Constraints(requiredNetworkType = NetworkType.CONNECTED)

/**
 * Asks about every quarter of an hour, the most often Android runs anything for good, for as long as something shows the
 * answer or you are to be told of it; and every other minute while something is at work, when its end is what you wait for.
 */
class Refresh(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val context = applicationContext
        WidgetStore.refresh(context, inputData.getBoolean(QUIET, false))
        val manager = WorkManager.getInstance(context)
        if (!needed(context)) {
            manager.cancelUniqueWork(REGULAR)
            return Result.success()
        }
        val now = WidgetStore.glimpse(context).value.overview
        if (now.workingCount > 0 && (Notices.on(context) || ThreadsCard.follows(context))) manager.enqueueUniqueWork(
            SOON, if (inputData.getBoolean(SOON, false)) ExistingWorkPolicy.APPEND_OR_REPLACE else ExistingWorkPolicy.KEEP,  // (its own next one waits for this to end)
            OneTimeWorkRequestBuilder<Refresh>().setConstraints(ONLINE).setInitialDelay(2, TimeUnit.MINUTES).setInputData(workDataOf(SOON to true)).build(),
        )
        return Result.success()
    }

    companion object {
        private const val REGULAR = "widgets"
        private const val ONCE = "widgets now"
        private const val SOON = "widgets soon"
        private const val QUIET = "quiet"

        private fun needed(context: Context): Boolean {
            val widgets = AppWidgetManager.getInstance(context)
            return RECEIVERS.any { widgets.getAppWidgetIds(ComponentName(context, it)).isNotEmpty() } || ThreadsCard.follows(context) || Notices.on(context)
        }

        /** From here on, and `now` as well. */
        fun start(context: Context, now: Boolean = true, quiet: Boolean = false) {
            if (!needed(context)) return
            WorkManager.getInstance(context).run {
                enqueueUniquePeriodicWork(
                    REGULAR, ExistingPeriodicWorkPolicy.UPDATE,
                    PeriodicWorkRequestBuilder<Refresh>(15, TimeUnit.MINUTES).setConstraints(ONLINE).setInitialDelay(15, TimeUnit.MINUTES).build(),
                )
                if (now) enqueueUniqueWork(ONCE, ExistingWorkPolicy.REPLACE, OneTimeWorkRequestBuilder<Refresh>().setConstraints(ONLINE).setInputData(workDataOf(QUIET to quiet)).build())
            }
        }
    }
}
