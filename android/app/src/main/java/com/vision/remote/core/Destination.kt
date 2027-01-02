package com.vision.remote.core

/** Where a tap on a widget or a card lands in the app, as a link: the iPhone app's own `vision://` ones. */
sealed class Destination(val link: String) {
    data object Compose : Destination("vision://compose")
    data object Usage : Destination("vision://usage")
    data object Scheduled : Destination("vision://scheduled")
    data object Chats : Destination("vision://chats")
    data object Talk : Destination("vision://talk")
    data object Conductor : Destination("vision://conductor")
    /** `on`: the computer it is on (its own id, or its pairing's), which comes into use when it isn't; "" for the one that is. */
    data class Chat(val id: String, val on: String = "") : Destination("vision://chat/$id" + if (on.isEmpty()) "" else "?machine=$on")

    companion object {
        fun parse(link: String): Destination? {
            if (!link.startsWith("vision://")) return null
            if (!link.startsWith("vision://chat/")) return listOf(Compose, Usage, Scheduled, Chats, Talk, Conductor).firstOrNull { it.link == link }
            val parts = link.removePrefix("vision://chat/").split("?machine=", limit = 2)
            return if (parts[0].isEmpty()) Chats else Chat(parts[0], parts.getOrNull(1).orEmpty())
        }
    }
}
