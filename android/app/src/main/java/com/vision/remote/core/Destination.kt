package com.vision.remote.core

/** Where a tap on a widget or a card lands in the app, as a link: the iPhone app's own `vision://` ones. */
sealed class Destination(val link: String) {
    data object Compose : Destination("vision://compose")
    data object Usage : Destination("vision://usage")
    data object Scheduled : Destination("vision://scheduled")
    data object Projects : Destination("vision://projects")
    data object Chats : Destination("vision://chats")
    data class Project(val id: String) : Destination("vision://project/$id")
    data class Chat(val id: String) : Destination("vision://chat/$id")

    companion object {
        fun parse(link: String): Destination? {
            if (!link.startsWith("vision://")) return null
            val parts = link.removePrefix("vision://").split('/', limit = 2)
            val id = parts.getOrNull(1).orEmpty()
            return when (parts[0]) {
                "project" -> if (id.isEmpty()) Projects else Project(id)
                "chat" -> if (id.isEmpty()) Chats else Chat(id)
                else -> listOf(Compose, Usage, Scheduled, Projects, Chats).firstOrNull { it.link == link }
            }
        }
    }
}
