package com.vision.remote.phone

import com.vision.remote.net.await
import java.io.IOException
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.HttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request

/** The open web, for what a model on the phone looks up. It keeps no cookies. */
object Web {
    private val client by lazy { OkHttpClient.Builder().callTimeout(20, TimeUnit.SECONDS).build() }

    /** An ordinary phone browser's: some sites turn away anything that looks like a script. */
    private const val BROWSER = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36"
    private const val MOST = 2_000_000L

    class Page(val code: Int, val type: String, val text: String)

    /** Whatever the site answers, as far as anyone would read. */
    suspend fun get(url: HttpUrl): Page = withContext(Dispatchers.IO) {
        val request = Request.Builder().url(url).header("User-Agent", BROWSER).header("Accept-Language", "${Locale.getDefault().toLanguageTag()},en;q=0.8").build()
        try {
            client.newCall(request).await().use { Page(it.code, it.header("Content-Type").orEmpty().lowercase(), it.peekBody(MOST).string()) }
        } catch (e: IOException) {
            throw IOException("${url.host} couldn't be reached.", e)
        }
    }

    /** …or why there is nothing to read. */
    suspend fun read(url: HttpUrl): Page = get(url).also { if (it.code !in 200..299) throw IOException("${url.host} answered ${it.code}.") }
}
