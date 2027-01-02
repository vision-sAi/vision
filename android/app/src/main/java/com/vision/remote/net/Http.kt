package com.vision.remote.net

import com.vision.remote.core.Address
import com.vision.remote.core.parseObject
import com.vision.remote.core.string
import java.io.File
import java.io.IOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLException
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response

/** The computer answered, but not with what was asked for; `detail` is its own words when it gave any. */
class HttpError(val code: Int, val detail: String) : IOException("HTTP $code${if (detail.isEmpty()) "" else ": $detail"}")

/** Plain requests to a Vision, each with its access key. */
class Http {
    val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .followSslRedirects(false)  // an https address never turns into an http one on the way
        .addInterceptor(Proven)     // …and the key goes to an http one only once it has proved it is the paired computer,
        .sslSocketFactory(Proven.sockets, Proven.trust)  // and then to that computer's own HTTPS port, whose self-made
        .hostnameVerifier(Proven.names)                  // certificate is taken by the fingerprint it signed
        .build()

    /** A video is digested before the computer answers, so an upload waits longer. */
    private val patient = client.newBuilder().readTimeout(5, TimeUnit.MINUTES).build()
    private val quick = client.newBuilder().callTimeout(6, TimeUnit.SECONDS).build()

    fun request(base: String, token: String, path: String, query: Map<String, String?> = emptyMap()): Request.Builder {
        val url: HttpUrl = base.toHttpUrlOrNull()?.newBuilder()?.addPathSegments(path)?.apply {
            for ((key, value) in query) if (value != null) addQueryParameter(key, value)
        }?.build() ?: throw IOException("not an address: $base")
        return Request.Builder().url(url).header("Authorization", "Bearer $token")
    }

    suspend fun bytes(request: Request, upload: Boolean = false): ByteArray = perform(if (upload) patient else client, request)

    /** …or not at all, once `seconds` have gone by. */
    suspend fun bytes(request: Request, seconds: Long): ByteArray =
        perform(patient.newBuilder().callTimeout(seconds, TimeUnit.SECONDS).build(), request)
    suspend fun text(request: Request, upload: Boolean = false): String = bytes(request, upload).decodeToString()

    /** An answer put straight into a file, however large; one cut short leaves nothing behind. */
    suspend fun save(request: Request, to: File) = withContext(Dispatchers.IO) {
        val part = File(to.path + ".part")
        try {
            patient.newCall(request).await().use { response ->
                if (!response.isSuccessful) throw refusal(response)
                part.outputStream().use { response.body.byteStream().copyTo(it) }
            }
            if (!part.renameTo(to)) throw IOException("The phone couldn't keep that file.")
        } finally {
            part.delete()
        }
    }

    private fun refusal(response: Response) =
        HttpError(response.code, parseObject(response.body.string())?.string("detail").orEmpty())

    /** Whether a Vision answers at `base` right now: null, or what went wrong. */
    suspend fun reach(base: String, token: String): IOException? = try {
        perform(quick, request(base, token, "health").build())
        null
    } catch (e: IOException) {
        e
    }

    private suspend fun perform(client: OkHttpClient, request: Request): ByteArray = withContext(Dispatchers.IO) {
        client.newCall(request).await().use { response ->
            if (!response.isSuccessful) throw refusal(response)
            response.body.bytes()
        }
    }
}

suspend fun Call.await(): Response = suspendCancellableCoroutine { waiting ->
    waiting.invokeOnCancellation { cancel() }
    enqueue(object : Callback {
        override fun onResponse(call: Call, response: Response) = waiting.resume(response) { _, unused, _ -> unused.close() }
        override fun onFailure(call: Call, e: IOException) = waiting.resumeWithException(e)
    })
}

/** Turns a failed request into what to actually do about it. */
fun explain(error: Throwable, address: String? = null): String {
    val host = address?.let(Address::host)
    val unanswered = "Nothing answered there. Make sure the computer is awake, `vision serve` is running, and the phone can reach it."
    val why = when (error) {
        is HttpError -> when (error.code) {
            401 -> "The access key wasn't accepted. Run `vision pair` on the computer and scan the code again."
            // A route it has says what wasn't found; one it lacks says only this.
            404 -> if (error.detail !in listOf("", "Not Found")) error.detail else "That Vision is older than this app. Update it, then restart `vision serve`."
            502, 503, 504 -> error.detail.ifEmpty { "The address answers, but Vision behind it doesn't. Make sure `vision serve` is running." }
            else -> error.detail.ifEmpty { "The computer answered with an error (${error.code})." }
        }
        is UnknownHostException ->
            "Couldn't find that address. Check the phone is online, that the address is typed right, and if it's a Tailscale name, that Tailscale is on here too."
        is SSLException -> "The secure connection failed. Use the exact address `vision serve` prints."
        is ConnectException, is SocketTimeoutException, is NoRouteToHostException, is SocketException -> unanswered
        // OkHttp's call timeout is a plain InterruptedIOException.
        is java.io.InterruptedIOException -> unanswered
        else -> error.message ?: "Something went wrong."
    }
    if (why != unanswered || host == null || !Address.isHomeNetwork(host)) return why
    return "$why $host is a home-network address, so the phone has to be on the same Wi-Fi as that computer." +
        " To reach Vision from anywhere, set up Tailscale on both (see Remote in Vision's README)."
}
