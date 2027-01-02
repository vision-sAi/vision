package com.vision.remote.net

import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.Request
import okio.Buffer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ProvenTest {
    private val wifi = "http://192.168.1.20:8765/chats?x=1".toHttpUrl()
    private val pin = "ab".repeat(32)
    private val secure = "https://192.168.1.20:8764/chats?x=1".toHttpUrl()

    private fun nonce(request: Request, key: String): String {
        assertEquals("http://192.168.1.20:8765/prove", request.url.toString())
        assertEquals(null, request.header("Authorization"))  // asking for proof never carries the key
        val body = Buffer().also { request.body!!.writeTo(it) }.readUtf8()
        assertEquals(Proven.tag(key), body.substringAfter("\"key\":\"").substringBefore("\""))  // which key, not the key
        return body.substringAfter("\"nonce\":\"").substringBefore("\"")
    }

    /** What a computer holding `holds` answers, with its HTTPS port (`port` 0: it has none). */
    private fun computer(holds: String, key: String, port: Int = 8764, says: Int = port) = { r: Request ->
        val n = nonce(r, key)
        val tls = if (says == 0) "" else ""","tls":{"port":$says,"pin":"$pin"}"""
        200 to """{"proof":"${Proven.answer(holds, n)}"$tls,"tls_proof":"${Proven.vouched(holds, n, Proven.Secure(port, if (port == 0) "" else pin))}"}"""
    }

    @Test fun bothEndsSignAlike() {
        // the figures tests/test_scrub.py and tests/test_device_keys.py check of the server
        assertEquals("2f280f1e1e691b0575f2b0c72a0fa0667c853ea16c0144e2b36e1166575781db",
            Proven.answer("tok", "bm9uY2Utb2YtdGhpcnR5LXR3by1ieXRlcy1sb25nIQ=="))
        assertEquals("bac5ebea71645ce1fe4a567cb7eb746f1a222e3cd2b6be997d2eb0ab876a1c66",
            Proven.vouched("tok", "bm9uY2Utb2YtdGhpcnR5LXR3by1ieXRlcy1sb25nIQ==", Proven.Secure(8764, pin)))
    }

    @Test fun httpsNeedsNoProof() {
        val url = "https://pc.tailnet.ts.net/ws".toHttpUrl()
        assertEquals(url, Proven.route(url, "k1") { error("not asked") })
    }

    @Test fun aProvenComputerIsUsedOverItsOwnHttps() {
        var asked = 0
        val right = { r: Request -> asked++; computer("k2", "k2")(r) }
        assertEquals(secure, Proven.route(wifi, "k2", now = 1_000, ask = right))
        assertEquals(secure, Proven.route(wifi, "k2", now = 60_000) { error("still good: not asked again") })
        assertEquals(secure, Proven.route(wifi, "k2", now = 200_000, ask = right))  // and asked again once that has run out
        assertEquals(2, asked)
        assertEquals(true, Proven.pinned("192.168.1.20", null).let { it == false })  // its HTTPS port must present that fingerprint
        assertNull(Proven.pinned("example.com", null))                               // any other host is checked by its name
    }

    @Test fun oneWithoutHttpsKeepsItsAddress() {
        assertEquals(wifi, Proven.route(wifi, "k5", ask = computer("k5", "k5", port = 0)))
    }

    @Test fun anotherMachineAtTheSameAddressIsNotSentTheKey() {
        assertNull(Proven.route(wifi, "k3", ask = computer("someone-elses", "k3")))
        assertNull(Proven.route(wifi, "k3") { 200 to """{"ok":true}""" })
        assertNull(Proven.route(wifi, "k3") { 500 to "" })
        // nothing there at all: that is said as it is, not as a failed proof
        assertEquals("refused", runCatching { Proven.route(wifi, "k3") { throw java.net.ConnectException("refused") } }.exceptionOrNull()?.message)
    }

    @Test fun whereItsHttpsIsCantBeChangedOnTheWay() {
        assertNull(Proven.route(wifi, "k6", ask = computer("k6", "k6", port = 8764, says = 9999)))  // another port than it signed
        assertNull(Proven.route(wifi, "k6", ask = computer("k6", "k6", port = 8764, says = 0)))     // "no HTTPS" it didn't say
        assertNull(Proven.route(wifi, "k6") { r ->  // an HTTPS port with no word for it
            200 to """{"proof":"${Proven.answer("k6", nonce(r, "k6"))}","tls":{"port":8764,"pin":"$pin"}}"""
        })
    }

    @Test fun anOlderVisionIsTrustedOnlyUntilTheComputerHasProvedItself() {
        assertEquals(wifi, Proven.route(wifi, "k4", now = 1_000) { 404 to """{"detail":"not found"}""" })
        assertEquals(wifi, Proven.route(wifi, "k4", now = 2_000) { error("not asked with every request") })
        assertEquals(secure, Proven.route(wifi, "k4", now = 300_000, ask = computer("k4", "k4")))
        assertNull(Proven.route(wifi, "k4", now = 900_000) { 404 to """{"detail":"not found"}""" })
        Proven.proves("k7")  // it said so over HTTPS: the same goes without a proof yet
        assertNull(Proven.route(wifi, "k7") { 404 to """{"detail":"not found"}""" })
    }
}
