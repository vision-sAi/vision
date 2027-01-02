package com.vision.remote.core

import java.net.URI

/** Where a Vision answers, and what to make of it. */
object Address {
    /** An address as typed or scanned, made whole: https unless it says otherwise, no trailing slash. */
    fun normalize(address: String): String? {
        val s = address.trim().ifEmpty { return null }
        return (if ("://" in s) s else "https://$s").trimEnd('/')
    }

    fun same(a: String, b: String): Boolean {
        val one = normalize(a) ?: return false
        return one.equals(normalize(b), ignoreCase = true)
    }

    fun host(address: String): String? =
        runCatching { URI(normalize(address) ?: return null).host }.getOrNull()?.trim('[', ']')

    /** What is wrong with an address, or null when it can be used. */
    fun problem(address: String): String? {
        val whole = normalize(address) ?: return "Type the address `vision serve` prints."
        val host = host(whole)
        val scheme = whole.substringBefore("://").lowercase()
        if (host.isNullOrEmpty() || scheme !in setOf("http", "https")) {
            return "That doesn't look like a web address. It should look like https://vision.example.com."
        }
        // The access key goes with every request, so in the clear it stays on the user's own network.
        if (scheme == "http" && !isPrivate(host)) return "That address needs to start with https://."
        return null
    }

    /** On the computer's own Wi-Fi: a private address, a .local name or a bare host name. */
    fun isHomeNetwork(host: String): Boolean {
        val h = host.lowercase()
        if (h.endsWith(".local")) return true
        if (':' in h) return h.startsWith("fd") || Regex("^fe[89ab]").containsMatchIn(h)
        val parts = ipv4(h) ?: return '.' !in h && h != "localhost"
        return when (parts[0]) {
            10 -> true
            192 -> parts[1] == 168
            169 -> parts[1] == 254
            172 -> parts[1] in 16..31
            else -> false
        }
    }

    /** It only ever means the computer it is used on. */
    fun isLoopback(url: String): Boolean = host(url)?.lowercase().let { it == null || it in setOf("localhost", "::1", "0.0.0.0") || it.startsWith("127.") }

    /** …or on the user's tailnet (100.64.0.0/10, encrypted by Tailscale), or this very device. */
    private fun isPrivate(host: String): Boolean {
        val parts = ipv4(host)
        return isHomeNetwork(host) || host == "localhost" || host == "::1" ||
            (parts != null && (parts[0] == 127 || (parts[0] == 100 && parts[1] in 64..127)))
    }

    private fun ipv4(host: String): List<Int>? =
        host.split(".").map { it.toIntOrNull() ?: return null }.takeIf { p -> p.size == 4 && p.all { it in 0..255 } }
}

/** What the pairing code carries: {"url", "token", "name"?, "local"?, "machine"?}, as `vision serve` prints it. */
data class PairingCode(val url: String, val token: String, val name: String?, val local: String?, val machine: String? = null) {
    companion object {
        fun parse(payload: String): PairingCode? {
            val o = parseObject(payload) ?: return null
            val url = o.string("url")?.trim().orEmpty()
            val token = o.string("token")?.trim().orEmpty()
            if (url.isEmpty() || token.isEmpty()) return null
            return PairingCode(
                url, token, o.string("name")?.trim()?.ifEmpty { null },
                // The Wi-Fi address it also answers on, when the main one is Tailscale's or a tunnel's.
                o.string("local")?.takeIf { it.isNotBlank() && !Address.same(it, url) && Address.problem(it) == null },
                // The computer's own id: names and addresses can change or clash, this can't.
                o.string("machine")?.trim()?.ifEmpty { null },
            )
        }
    }
}
