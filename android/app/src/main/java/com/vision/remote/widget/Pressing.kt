package com.vision.remote.widget

import android.app.KeyguardManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.net.toUri
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.OutOfQuotaPolicy
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.vision.remote.cards.Notices
import com.vision.remote.core.Press
import com.vision.remote.core.parseObject
import com.vision.remote.net.HttpError
import com.vision.remote.net.Pairings
import com.vision.remote.net.explain
import java.io.IOException
import kotlinx.serialization.json.JsonObject

private const val BY = "by"
private const val PATH = "path"
private const val BODY = "body"
private const val ITEM = "item"

/** What a button on a widget or a notification sends: `press`, for the computer paired as `by`, about `item`. */
fun pressing(context: Context, press: Press, by: String, item: String): Intent = Intent(context, Pressed::class.java)
    .setData("vision-press:$by/${press.path}#${press.body.hashCode()}".toUri())  // the phone tells two intents apart by this, not by what they carry
    .putExtra(BY, by).putExtra(PATH, press.path).putExtra(BODY, press.body.toString()).putExtra(ITEM, item)

/** One was pressed: done on the computer without the app coming up. */
class Pressed : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        // From Android 12 a notification's button asks for the phone to be unlocked itself.
        if (context.getSystemService(KeyguardManager::class.java).isDeviceLocked) return Notices.complain(context, "Unlock the phone to answer.")
        val given = arrayOf(BY, PATH, BODY, ITEM).map { it to intent.getStringExtra(it).orEmpty() }
        Notices.drop(context, intent.getStringExtra(ITEM).orEmpty())
        val work = OneTimeWorkRequestBuilder<Pressing>().setConstraints(ONLINE).setInputData(workDataOf(*given.toTypedArray()))
        if (Build.VERSION.SDK_INT >= 31) work.setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)  // before that it would need a card of its own
        // By what it does: pressed twice, it is done once.
        WorkManager.getInstance(context).enqueueUniqueWork("press ${intent.data}", ExistingWorkPolicy.KEEP, work.build())
    }
}

/** Tells the computer, then asks how things stand. What goes wrong is said in a notification, as there is no app on screen to say it in. */
class Pressing(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val context = applicationContext
        fun given(key: String) = inputData.getString(key).orEmpty()
        val item = given(ITEM)
        WidgetStore.press(context, item, on = true)
        try {
            val pairing = Pairings(context).all.firstOrNull { it.id == given(BY) } ?: throw IOException("This phone isn't paired with that computer any more.")
            WidgetStore.post(pairing, given(PATH), parseObject(given(BODY)) ?: JsonObject(emptyMap()))
        } catch (e: IOException) {
            // 409: answered here or elsewhere meanwhile, or asked anew.
            Notices.complain(context, if (e is HttpError && e.code == 404) "That isn't open any more." else explain(e))
        } finally {
            WidgetStore.press(context, item, on = false)
        }
        WidgetStore.refresh(context)
        return Result.success()
    }
}
