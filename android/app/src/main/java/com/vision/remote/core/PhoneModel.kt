package com.vision.remote.core

import java.util.Locale
import kotlin.math.ceil
import kotlinx.serialization.json.JsonObject

/** A model the phone can run itself: one `.litertlm` file on Hugging Face. */
data class PhoneModel(
    val id: String,         // the repo and the file, "litert-community/Qwen3.5-2B/Qwen3.5-2B_int8.litertlm"
    val label: String,
    val blurb: String,
    val bytes: Long,
    val ramGb: Int,         // the phone memory it wants to run well
) {
    val repo: String get() = id.split('/').take(2).joinToString("/")
    val file: String get() = id.split('/').drop(2).joinToString("/")
    val url: String get() = "https://huggingface.co/$repo/resolve/main/$file?download=true"
    val size: String get() = fileSize(bytes)

    fun toFields() = mapOf("id" to id, "label" to label, "blurb" to blurb, "bytes" to bytes, "ram" to ramGb)

    companion object {
        fun from(o: JsonObject): PhoneModel? {
            val id = o.string("id")?.takeIf { it.count { c -> c == '/' } >= 2 } ?: return null
            return PhoneModel(id, o.string("label") ?: id, o.string("blurb").orEmpty(), o.double("bytes")?.toLong() ?: 0, o.int("ram") ?: 0)
        }

        private const val HOME = "litert-community"

        /** The ones Vision suggests, the smallest first. All of them open to anyone, with no sign-in. */
        val SUGGESTED = listOf(
            PhoneModel("$HOME/Qwen3.5-0.8B/Qwen3.5-0.8B_mixed48_h1024.litertlm", "Qwen 3.5 0.8B", "Tiny and quick. Fine for short questions.", 486_539_264, 3),
            PhoneModel("$HOME/Qwen3.5-2B/Qwen3.5-2B_int8.litertlm", "Qwen 3.5 2B", "A quick all-rounder.", 2_119_843_840, 6),
            PhoneModel("$HOME/gemma-4-E2B-it-litert-lm/gemma-4-E2B-it.litertlm", "Gemma 4 E2B", "The one to start with, if the phone has the memory. Strong at languages.", 2_588_147_712, 6),
            PhoneModel("$HOME/Qwen3.5-4B/Qwen3.5-4B_mixed_int4.litertlm", "Qwen 3.5 4B", "Smarter and slower.", 2_754_166_784, 8),
            PhoneModel("$HOME/gemma-4-E4B-it-litert-lm/gemma-4-E4B-it.litertlm", "Gemma 4 E4B", "The smartest here. Slower, and wants a big phone.", 3_659_530_240, 8),
        )
    }
}

fun fileSize(bytes: Long): String = when {
    bytes >= 1_000_000_000 -> String.format(Locale.getDefault(), "%.1f GB", bytes / 1e9)
    else -> "${(bytes + 500_000) / 1_000_000} MB"
}

/** Whether something on Hugging Face is a model this app can run, and which of its files to fetch. */
object ModelCheck {
    class Refusal(message: String) : Exception(message)

    /** "org/name", and the file in it when the link leads to one. */
    fun repo(typed: String): Pair<String, String?> {
        val parts = typed.trim().substringAfter("://").substringBefore('?').substringBefore('#').split('/').filter(String::isNotEmpty).toMutableList()
        if (parts.firstOrNull()?.lowercase() in setOf("huggingface.co", "www.huggingface.co", "hf.co")) parts.removeAt(0)
        val named = Regex("[A-Za-z0-9._-]+")
        if (parts.size < 2 || !named.matches(parts[0]) || !named.matches(parts[1])) {
            throw Refusal("That isn't a Hugging Face model. Paste its name, like litert-community/Qwen3-0.6B, or its link.")
        }
        // …/blob/main/<file>, or …/resolve/main/<file>
        val file = if (parts.size > 4 && parts[2] in setOf("blob", "resolve")) parts.drop(4).joinToString("/") else null
        return "${parts[0]}/${parts[1]}" to file?.takeIf { it.endsWith(FORMAT) }
    }

    /** From a repo's files (GET /api/models/<repo>/tree/main): the model to download, or why there is none. */
    fun pick(repo: String, wanted: String?, files: List<JsonObject>): PhoneModel {
        val sizes = files.mapNotNull { f -> f.string("path")?.let { it to (f.double("size")?.toLong() ?: 0) } }.toMap()
        val name = repo.substringAfter('/')
        val ours = sizes.keys.filter { it.endsWith(FORMAT) }
        val path = when {
            wanted != null -> wanted.takeIf { it in sizes } ?: throw Refusal("$repo has no file called $wanted.")
            ours.isEmpty() -> throw Refusal(
                when {
                    sizes.keys.any { it.endsWith(".gguf", true) } -> "That's a GGUF model (for llama.cpp). Vision needs one in LiteRT-LM form: look for it from litert-community."
                    sizes.keys.any { it.endsWith(".task") || it.endsWith(".tflite") } -> "That model is in an older LiteRT form. Vision needs a $FORMAT file."
                    else -> "That isn't in LiteRT-LM form, which is what a phone runs. Look for it from litert-community."
                }
            )
            // A repo also holds files for one chip, for browsers or for pictures: the plain one has the shortest name.
            else -> ours.filterNot(SPECIAL::containsMatchIn).minByOrNull(String::length)
                ?: throw Refusal("Every file there is made for one kind of chip. Paste the link to the one for this phone to use it anyway.")
        }
        val bytes = sizes.getValue(path)
        val label = if (wanted == null) name else Message.baseName(path).removeSuffix(FORMAT)
        // Its weights with room to think in, and a couple of gigabytes for the phone itself.
        return PhoneModel("$repo/$path", label, "Added by you, from ${repo.substringBefore('/')}.", bytes, ceil(bytes * 1.3 / (1L shl 30) + 2).toInt())
    }

    private const val FORMAT = ".litertlm"
    private val SPECIAL = Regex("""[-_.](web|gpu|npu|vl|aot|google|tensor|qualcomm|mediatek|samsung|exynos|intel|qcs\d*|sm\d+|mt\d+)(?![a-z])""", RegexOption.IGNORE_CASE)
}

/** Told to leave thinking out, some models still open with a <think> block. */
object Thinking {
    /** What to show of a reply written so far, and whether it is still thinking. */
    fun visible(raw: String): Pair<String, Boolean> {
        val text = raw.replace(Regex("<think>.*?</think>", RegexOption.DOT_MATCHES_ALL), "")
        val open = text.indexOf("<think>")
        if (open >= 0) return text.substring(0, open).trim() to true
        // The tag itself may still be on its way.
        val tag = (minOf(text.length, 6) downTo 1).firstOrNull { text.endsWith("<think>".substring(0, it)) } ?: 0
        return text.dropLast(tag).trim() to false
    }
}
