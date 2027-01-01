package com.vision.remote.widget

import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Context
import androidx.core.content.edit
import androidx.glance.appwidget.updateAll
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.vision.remote.cards.ThreadsCard
import com.vision.remote.core.WidgetData
import com.vision.remote.core.parseObject
import com.vision.remote.net.Http
import com.vision.remote.net.HttpError
import com.vision.remote.net.Pairing
import com.vision.remote.net.Pairings
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/** What a widget says instead of its numbers, or why they are old. */
enum class Problem(val text: String) {
    NotPaired("Open Vision and pair it with your computer."),
    Outdated("Update Vision on your computer: run vision upgrade."),
    Offline("Can't reach your computer."),
}

/** What the widgets have to go on: the last answer, what went wrong since, and when they last asked. */
data class Glimpse(val data: WidgetData?, val problem: Problem?, val asked: Long)

/** The computer's last answer to GET /widgets, kept for when it can't be asked. All the widgets draw from it. */
object WidgetStore {
    private const val ANSWER = "answer"
    private const val FROM = "from"  // the pairing it came from: another computer's is never shown for this one's
    private const val PROBLEM = "problem"

    private val http by lazy { Http() }
    private var flow: MutableStateFlow<Glimpse>? = null

    @Synchronized
    private fun kept(context: Context) = flow ?: MutableStateFlow(read(context)).also { flow = it }
    fun glimpse(context: Context): StateFlow<Glimpse> = kept(context)

    private fun prefs(context: Context) = context.getSharedPreferences("widgets", Context.MODE_PRIVATE)

    private fun read(context: Context): Glimpse {
        val prefs = prefs(context)
        val data = prefs.getString(ANSWER, null)?.let(::parseObject)?.let(WidgetData::from)
        val problem = Problem.entries.firstOrNull { it.name == prefs.getString(PROBLEM, null) }
        return Glimpse(data, problem ?: if (data == null) Problem.Offline else null, System.currentTimeMillis())
    }

    /** Ask the computer, and draw the widgets and the chats' card with what it says. */
    suspend fun refresh(context: Context) {
        val pairing = Pairings(context).current
        val prefs = prefs(context)
        var problem: Problem? = null
        var answer: String? = null
        if (pairing == null) problem = Problem.NotPaired
        else try { answer = ask(pairing) } catch (e: IOException) {
            problem = when ((e as? HttpError)?.code) {
                401 -> Problem.NotPaired
                404 -> Problem.Outdated
                else -> Problem.Offline
            }
        }
        val stale = problem == Problem.Offline && prefs.getString(FROM, null) == pairing?.id
        prefs.edit {
            if (answer != null) putString(ANSWER, answer) else if (!stale) remove(ANSWER)
            putString(FROM, pairing?.id)
            putString(PROBLEM, problem?.name)
        }
        val now = read(context)
        kept(context).value = now
        for (widget in WIDGETS) widget.updateAll(context)
        if (problem == null && now.data != null) ThreadsCard.follow(context, now.data.card ?: now.data.threads)
        if (problem == Problem.NotPaired) ThreadsCard.show(context, null)
    }

    /** Its main address first, the Wi-Fi one when that doesn't answer. */
    private suspend fun ask(pairing: Pairing): String {
        var failure: IOException? = null
        for (address in pairing.addresses) try {
            val answer = http.bytes(http.request(address, pairing.token, "widgets").build(), seconds = 15).decodeToString()
            if (parseObject(answer) != null) return answer
        } catch (e: HttpError) {
            if (e.code == 401 || e.code == 404) throw e
            failure = e
        } catch (e: IOException) {
            failure = e
        }
        throw failure ?: IOException("no answer")
    }
}

/** Asks about every quarter of an hour, the most often Android runs anything, for as long as something shows the answer. */
class Refresh(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        WidgetStore.refresh(applicationContext)
        if (!needed(applicationContext)) WorkManager.getInstance(applicationContext).cancelUniqueWork(REGULAR)
        return Result.success()
    }

    companion object {
        private const val REGULAR = "widgets"
        private const val ONCE = "widgets now"

        private fun needed(context: Context): Boolean {
            val widgets = AppWidgetManager.getInstance(context)
            return RECEIVERS.any { widgets.getAppWidgetIds(ComponentName(context, it)).isNotEmpty() } || ThreadsCard.follows(context)
        }

        /** From here on, and `now` as well. */
        fun start(context: Context, now: Boolean = true) {
            if (!needed(context)) return
            WorkManager.getInstance(context).run {
                enqueueUniquePeriodicWork(
                    REGULAR, ExistingPeriodicWorkPolicy.KEEP,
                    PeriodicWorkRequestBuilder<Refresh>(15, TimeUnit.MINUTES).setInitialDelay(15, TimeUnit.MINUTES).build(),
                )
                if (now) enqueueUniqueWork(ONCE, ExistingWorkPolicy.REPLACE, OneTimeWorkRequestBuilder<Refresh>().build())
            }
        }
    }
}
