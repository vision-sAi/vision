package com.vision.remote.net

import com.vision.remote.core.parseObject
import com.vision.remote.core.string
import java.io.IOException
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.Certificate
import java.security.cert.X509Certificate
import java.util.Base64
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.HttpUrl
import okhttp3.Interceptor
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.internal.tls.OkHostnameVerifier

/** What answers at an address that isn't HTTPS didn't prove it is the paired computer, so the access key wasn't sent. */
class NotProven(host: String) : IOException("$host didn't prove it is the paired computer, so the access key wasn't sent to it.")

/**
 * Where a request that carries the access key may really go.
 *
 * HTTPS says who answers, so such an address is used as it is. Plain http (the computer's Wi-Fi address, tried when
 * the main one doesn't answer) says nothing: on somebody else's Wi-Fi the same address is another machine, and on the
 * home one anything between the phone and the computer reads what crosses. So before the key goes anywhere, whatever
 * answers proves it holds the key without being told it: a random nonce goes to POST /prove and must come back signed
 * with the key. With the proof comes, signed the same way, where that computer answers over HTTPS and the fingerprint
 * of its certificate (vision/tls.py). The request then goes there, to what presents exactly that certificate (`trust`,
 * `names`), and neither the key nor anything else crosses in the clear. A proof is good for a short while.
 *
 * A Vision from before /prove can't answer (404). It is taken on trust, over plain http as before, only until the
 * computer has proved itself once or has said over HTTPS that it can (`proves`): after that, "I can't prove it" from
 * its address is a no. (As `Proven` in the iPhone app.)
 *
 * Every request with a key goes through here, the socket's too: it is an interceptor on the one client (Http).
 */
object Proven : Interceptor {
    private const val GOOD_FOR_MS = 120_000L

    /** Where a computer answers over HTTPS; port 0: nowhere, its address stays as it is. */
    data class Secure(val port: Int, val pin: String)
    private class Kept(val until: Long, val secure: Secure)

    private val good = ConcurrentHashMap<String, Kept>()     // origin + key → what it proved
    private val pins = ConcurrentHashMap<String, String>()   // host → the fingerprint its HTTPS port must present
    private val asking = OkHttpClient.Builder().callTimeout(6, TimeUnit.SECONDS).build()  // its own: it carries no key

    /** Whether a computer (by its key's tag) has proved itself before, and the note that it has: kept across launches by Pairings. */
    @Volatile var proved: (String) -> Boolean = { it in once }
    @Volatile var remember: (String) -> Unit = { once.add(it) }
    private val once: MutableSet<String> = ConcurrentHashMap.newKeySet()

    override fun intercept(chain: Interceptor.Chain): Response {
        val request = chain.request()
        val key = request.header("Authorization")?.removePrefix("Bearer ")?.takeIf { it.isNotEmpty() } ?: return chain.proceed(request)
        val way = route(request.url, key) ?: throw NotProven(request.url.host)
        return chain.proceed(if (way == request.url) request else request.newBuilder().url(way).build())
    }

    private fun trusted(url: HttpUrl) = url.isHttps || url.host == "localhost" || url.host == "127.0.0.1" || url.host == "::1"

    private fun origin(url: HttpUrl) = "${url.scheme}://${url.host}:${url.port}"

    private fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }

    /** Which key is held, said in place of the key: the start of its SHA-256 (devices.tag in the server). */
    fun tag(key: String) = hex(MessageDigest.getInstance("SHA-256").digest(key.toByteArray()).copyOf(8))

    private fun signed(key: String, text: String) =
        hex(Mac.getInstance("HmacSHA256").apply { init(SecretKeySpec(key.toByteArray(), "HmacSHA256")) }.doFinal(text.toByteArray()))

    /** What a computer holding `key` answers to `nonce` (prove_answer in server.py). */
    fun answer(key: String, nonce: String) = signed(key, "vision prove\n$nonce")

    /** What it says of its HTTPS port, signed (tls.signed): port 0 and no fingerprint when it has none. */
    fun vouched(key: String, nonce: String, secure: Secure) = signed(key, "vision tls\n$nonce\n${secure.port}\n${secure.pin}")

    private fun same(a: String, b: String) = MessageDigest.isEqual(a.toByteArray(), b.toByteArray())

    /** The computer with this key has proved itself, or said over HTTPS that it can: no address of its is trusted unproved again. */
    fun proves(key: String) {
        if (key.isNotEmpty()) remember(tag(key))
    }

    private fun moved(url: HttpUrl, secure: Secure): HttpUrl {
        if (secure.port == 0) return url
        pins[url.host] = secure.pin
        return url.newBuilder().scheme("https").port(secure.port).build()
    }

    /** Where a request for `url` carrying `key` goes, asking for proof when it is due. Null: nowhere, the key stays here.
     *  Blocks. When nothing answers at all, that is what is thrown (`ask`'s IOException), so "can't be reached" is said as ever. */
    fun route(url: HttpUrl, key: String, now: Long = System.currentTimeMillis(), ask: (Request) -> Pair<Int, String> = ::send): HttpUrl? {
        if (trusted(url)) return url
        val slot = "${origin(url)} ${tag(key)}"
        good[slot]?.takeIf { it.until > now }?.let { return moved(url, it.secure) }
        val nonce = Base64.getEncoder().encodeToString(ByteArray(32).also { SecureRandom().nextBytes(it) })
        val body = """{"nonce":"$nonce","key":"${tag(key)}"}""".toRequestBody("application/json".toMediaType())
        val (code, text) = ask(Request.Builder().url(url.newBuilder().encodedPath("/prove").query(null).build()).post(body).build())
        if (code == 404 || code == 405) {
            // Taken on trust for as long as a proof is, so that it isn't asked again with every request.
            if (proved(tag(key))) return null
            good[slot] = Kept(now + GOOD_FOR_MS, Secure(0, ""))
            return url
        }
        val said = parseObject(text) ?: return null
        val proof = said.string("proof") ?: return null
        if (code != 200 || !same(proof, answer(key, nonce))) return null
        // Where it answers over HTTPS, which only the computer can say: signed with the key, "nowhere" included.
        val tls = said["tls"] as? JsonObject
        val secure = Secure(tls?.get("port")?.jsonPrimitive?.intOrNull ?: 0, tls?.string("pin").orEmpty().lowercase())
        val word = said.string("tls_proof")
        if (word != null && !same(word, vouched(key, nonce, secure))) return null
        if (word == null && secure.port != 0) return null
        proves(key)
        good[slot] = Kept(now + GOOD_FOR_MS, secure)
        return moved(url, secure)
    }

    private fun send(request: Request): Pair<Int, String> = asking.newCall(request).execute().use { it.code to it.body.string() }

    // -- a computer's own certificate, taken by its fingerprint

    /** SHA-256 of a certificate as it is presented, in hex (tls.fingerprint). */
    fun fingerprint(certificate: Certificate) = hex(MessageDigest.getInstance("SHA-256").digest(certificate.encoded))

    /** Whether `host`, presenting `certificate`, is who it should be: null when it isn't one of the computers' own HTTPS ports. */
    fun pinned(host: String, certificate: Certificate?): Boolean? {
        val pin = pins[host.lowercase()] ?: return null
        return certificate != null && same(fingerprint(certificate), pin)
    }

    private val system: X509TrustManager = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        .apply { init(null as KeyStore?) }.trustManagers.filterIsInstance<X509TrustManager>().first()

    /** Certificates as the phone checks them, and a computer's self-made one where its fingerprint is one it signed. Which
     *  host presents it is `names`' to say. */
    val trust: X509TrustManager = object : X509TrustManager {
        private fun own(chain: Array<out X509Certificate>) = chain.isNotEmpty() && fingerprint(chain[0]).let { print -> pins.values.any { same(it, print) } }

        override fun checkClientTrusted(chain: Array<out X509Certificate>, authType: String) = system.checkClientTrusted(chain, authType)
        override fun checkServerTrusted(chain: Array<out X509Certificate>, authType: String) {
            if (!own(chain)) system.checkServerTrusted(chain, authType)
        }

        /** What Android looks for on a trust manager (X509TrustManagerExtensions): the same check, knowing the host. */
        @Suppress("unused")
        fun checkServerTrusted(chain: Array<out X509Certificate>, authType: String, host: String): List<X509Certificate> {
            if (own(chain)) return chain.toList()
            return android.net.http.X509TrustManagerExtensions(system).checkServerTrusted(chain, authType, host)
        }

        override fun getAcceptedIssuers(): Array<X509Certificate> = system.acceptedIssuers
    }

    val sockets: SSLSocketFactory = SSLContext.getInstance("TLS").apply { init(null, arrayOf(trust), null) }.socketFactory

    /** A computer's own HTTPS port is who it says only by its fingerprint; every other host by its name, as usual. */
    val names = HostnameVerifier { host, session ->
        pinned(host, runCatching { session.peerCertificates.firstOrNull() }.getOrNull()) ?: OkHostnameVerifier.verify(host, session)
    }
}
