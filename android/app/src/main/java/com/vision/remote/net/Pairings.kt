package com.vision.remote.net

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.core.content.edit
import com.vision.remote.core.Address
import com.vision.remote.core.PairingCode
import com.vision.remote.core.parseArray
import com.vision.remote.core.string
import com.vision.remote.core.toJson
import kotlinx.serialization.json.JsonObject
import java.security.KeyStore
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** A Vision this phone has paired with. */
data class Pairing(
    val id: String,
    val url: String,
    val name: String,
    /** Its address on the computer's Wi-Fi, when `url` is another: tried when `url` doesn't answer. */
    val local: String?,
    val token: String,
    /** The computer's own id (hello's and the pairing code's `machine`); null until it is reached, or from an older Vision. */
    val machine: String? = null,
) {
    /** The main address first, then the Wi-Fi one if the pairing code had it. */
    val addresses: List<String> get() = listOfNotNull(Address.normalize(url), local?.let(Address::normalize)).distinct()

    override fun toString() = "Pairing($name)"  // never the token, wherever this gets printed
}

/** Every Vision paired so far and which is in use, kept across launches with the access keys sealed. */
class Pairings(context: Context) {
    private val prefs = context.getSharedPreferences("pairings", Context.MODE_PRIVATE)

    init {
        // Which computers have proved themselves before (Proven), kept across launches: only a tag of each key, never the key.
        val seen = context.getSharedPreferences("proved", Context.MODE_PRIVATE)
        Proven.proved = { seen.getBoolean(it, false) }
        Proven.remember = { seen.edit { putBoolean(it, true) } }
    }

    var all: List<Pairing> = load()
        private set
    var current: Pairing? = all.firstOrNull { it.id == prefs.getString("current", null) } ?: all.firstOrNull()
        private set

    /** Pair with what a code (or the form) gave: a known address takes the new key. It becomes the one in use, unless it is only `kept`. */
    fun add(code: PairingCode, kept: Boolean = false) {
        val known = all.firstOrNull { Address.same(it.url, code.url) }
        val pairing = Pairing(
            id = known?.id ?: UUID.randomUUID().toString(),
            url = code.url,
            name = code.name ?: known?.name ?: Address.host(code.url) ?: code.url,
            local = code.local ?: known?.local,
            token = code.token,
            machine = code.machine ?: known?.machine,
        )
        all = if (known == null) all + pairing else all.map { if (it.id == known.id) pairing else it }
        if (!kept) current = pairing
        save()
    }

    fun use(id: String) {
        current = all.firstOrNull { it.id == id } ?: return
        save()
    }

    /** The offer to have one Conductor for all of them: put away for good, and looked into. */
    var offerDone: Boolean
        get() = prefs.getBoolean("offer done", false)
        set(value) = prefs.edit { putBoolean("offer done", value) }
    var offerSeen: Boolean
        get() = prefs.getBoolean("offer seen", false)
        set(value) = prefs.edit { putBoolean("offer seen", value) }

    /** With no name left it goes by its address. */
    fun rename(id: String, name: String) {
        all = all.map { if (it.id == id) it.copy(name = name.trim().ifEmpty { Address.host(it.url) ?: it.url }) else it }
        current = all.firstOrNull { it.id == current?.id }
        save()
    }

    /** A key of this phone's own, in place of the pairing key it was paired with (VisionClient.takeOwnKey). */
    fun rekey(id: String, key: String) {
        all = all.map { if (it.id == id) it.copy(token = key) else it }
        current = all.firstOrNull { it.id == current?.id }
        save()
    }

    /** The computer's own id, once it has said it. */
    fun identify(id: String, machine: String) {
        if (all.none { it.id == id && it.machine != machine }) return
        all = all.map { if (it.id == id) it.copy(machine = machine) else it }
        current = all.firstOrNull { it.id == current?.id }
        save()
    }

    fun remove(id: String) {
        all = all.filterNot { it.id == id }
        if (current?.id == id) current = all.firstOrNull()
        save()
    }

    private fun save() = prefs.edit {
        putString("all", all.map { p ->
            mapOf("id" to p.id, "url" to p.url, "name" to p.name, "local" to p.local, "token" to Seal.close(p.token), "machine" to p.machine)
        }.toJson().toString())
        putString("current", current?.id)
    }

    private fun load(): List<Pairing> = parseArray(prefs.getString("all", null) ?: "[]").orEmpty().mapNotNull { row ->
        val o = row as? JsonObject ?: return@mapNotNull null
        // A key that no longer opens (the phone's keystore was reset) is a pairing to make again.
        val token = o.string("token")?.let(Seal::open) ?: return@mapNotNull null
        Pairing(o.string("id") ?: return@mapNotNull null, o.string("url").orEmpty(), o.string("name").orEmpty(), o.string("local"), token, o.string("machine"))
    }
}

/** Seals small secrets with a key held by the phone's keystore, which never hands it out. */
private object Seal {
    private const val ALIAS = "vision-pairings"
    private const val CIPHER = "AES/GCM/NoPadding"
    private const val IV_BYTES = 12

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(
                KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256)
                    .build()
            )
            generateKey()
        }
    }

    fun close(text: String): String {
        val cipher = Cipher.getInstance(CIPHER).apply { init(Cipher.ENCRYPT_MODE, key()) }
        return Base64.encodeToString(cipher.iv + cipher.doFinal(text.toByteArray()), Base64.NO_WRAP)
    }

    fun open(sealed: String): String? = runCatching {
        val bytes = Base64.decode(sealed, Base64.NO_WRAP)
        val cipher = Cipher.getInstance(CIPHER)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, IV_BYTES))
        String(cipher.doFinal(bytes, IV_BYTES, bytes.size - IV_BYTES))
    }.getOrNull()
}
