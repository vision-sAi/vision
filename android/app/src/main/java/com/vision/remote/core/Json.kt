package com.vision.remote.core

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull

// Reading the computer's frames by hand rather than into declared classes: the app and the computer are updated
// separately, so a field that is missing, new or of another type must never cost the whole frame.

fun parseObject(text: String): JsonObject? = runCatching { Json.parseToJsonElement(text) as? JsonObject }.getOrNull()
fun parseArray(text: String): JsonArray? = runCatching { Json.parseToJsonElement(text) as? JsonArray }.getOrNull()

private fun JsonObject.primitive(key: String): JsonPrimitive? = this[key] as? JsonPrimitive

fun JsonObject.string(key: String): String? = primitive(key)?.takeIf { it.isString }?.content
fun JsonObject.bool(key: String): Boolean? = primitive(key)?.takeIf { !it.isString }?.booleanOrNull
fun JsonObject.double(key: String): Double? = primitive(key)?.takeIf { !it.isString }?.doubleOrNull
fun JsonObject.int(key: String): Int? = double(key)?.toInt()
fun JsonObject.obj(key: String): JsonObject? = this[key] as? JsonObject
fun JsonObject.array(key: String): JsonArray? = this[key] as? JsonArray
fun JsonObject.objects(key: String): List<JsonObject> = array(key)?.filterIsInstance<JsonObject>().orEmpty()
fun JsonObject.strings(key: String): List<String> = array(key)?.strings().orEmpty()
fun JsonArray.strings(): List<String> = mapNotNull { (it as? JsonPrimitive)?.takeIf(JsonPrimitive::isString)?.content }

/** A frame for the computer, from plain Kotlin values; a null is left out. */
fun frame(type: String, vararg fields: Pair<String, Any?>): JsonObject =
    JsonObject(buildMap {
        put("type", JsonPrimitive(type))
        for ((key, value) in fields) if (value != null) put(key, value.toJson())
    })

fun Any.toJson(): JsonElement = when (this) {
    is JsonElement -> this
    is String -> JsonPrimitive(this)
    is Boolean -> JsonPrimitive(this)
    is Number -> JsonPrimitive(this)
    is List<*> -> JsonArray(mapNotNull { it?.toJson() })
    is Map<*, *> -> JsonObject(entries.mapNotNull { (k, v) -> v?.let { k.toString() to it.toJson() } }.toMap())
    else -> error("no JSON for ${this::class}")
}
