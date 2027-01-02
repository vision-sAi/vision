package com.vision.remote.core

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject

/** A login or API key a provider runs on (vision/accounts.py): the CLI's own is "main". */
data class Account(
    val id: String, val kind: String = "", val label: String = "", val plan: String = "",
    val default: Boolean = false,     // new chats start on it
    val used: Double? = null,         // how full its session was when the computer last heard, when that was, and when it resets
    val usedAt: Double = 0.0,
    val resetsAt: Double? = null,
) {
    val name: String get() = label.ifEmpty { "Account" }
    val isKey: Boolean get() = kind == "key"
    val isNobody: Boolean get() = kind == "none"

    companion object {
        fun from(o: JsonObject?): Account? = o?.string("id")?.let { id ->
            val usage = o.obj("usage")
            Account(
                id, o.string("kind").orEmpty(), o.string("label").orEmpty(), o.string("plan").orEmpty(), o.bool("default") ?: false,
                usage?.double("used_percent"), usage?.double("at") ?: 0.0, usage?.double("resets_at"),
            )
        }
    }
}

/** GET /accounts: a provider's logins and keys. */
data class ProviderAccounts(val provider: String, val label: String, val accounts: List<Account>, val canSignIn: Boolean) {
    companion object {
        fun list(o: JsonObject) = o.objects("providers").mapNotNull { p ->
            p.string("provider")?.let {
                ProviderAccounts(it, p.string("label") ?: it, p.objects("accounts").mapNotNull(Account::from), p.obj("can_add")?.bool("login") ?: false)
            }
        }
    }
}

/** A `/goal` a chat is working toward (vision/goal.py): what must be true, and which reply it is on. */
data class ChatGoal(val condition: String, val turn: Int, val max: Int) {
    companion object {
        private val TYPED = Regex("""^\s*/goal(\s|$)""", RegexOption.IGNORE_CASE)

        fun from(o: JsonObject?): ChatGoal? {
            return ChatGoal(o?.string("condition") ?: return null, o.int("turn") ?: return null, o.int("max") ?: return null)
        }

        /** Whether what is typed is a `/goal` message (not `/goals …`). */
        fun typed(text: String): Boolean = TYPED.containsMatchIn(text)
    }
}

/** A message the running reply has taken in: where in it (`at`, in characters), after how many of its agent and tool rows, and how long the part above it took. */
data class Steer(val text: String, val at: Int, val agents: Int, val tools: Int, val ms: Long?) {
    companion object {
        fun from(o: JsonObject): Steer? = o.string("text")?.let {
            Steer(it, o.int("at") ?: 0, o.int("agents") ?: 0, o.int("tools") ?: 0, o.double("ms")?.toLong())
        }
    }
}

/** An agent of the chat's own (vision/crew.py): it can keep working after the reply that started it has ended. */
data class CrewAgent(
    val id: String, val title: String, val state: String, val model: String, val activity: String, val summary: String, val error: String, val queued: Boolean,
    val steps: List<String> = emptyList(),                 // what it did, the last twenty, oldest first
    val beganAt: Double = 0.0, val retryAt: Double = 0.0,  // out of usage: when it goes on
    val merging: Boolean = false,                          // its work is on its way in ("working" meanwhile)
    val merged: Boolean = false, val question: String = "",
) {
    val working: Boolean get() = state == "working" || queued
    val needsAttention: Boolean get() = working || state == "review" || state == "failed"
    val status: String
        get() = if (queued) "Waiting" else when (state) {
            "working" -> activity.ifEmpty { "Working" }
            "review" -> "Ready for review"
            "failed" -> error.ifEmpty { "Failed" }
            "stopped" -> "Stopped"
            else -> "Finished"
        }

    companion object {
        /** Null for one that is gone, too. */
        fun from(o: JsonObject): CrewAgent? = o.string("id")?.takeIf { it.isNotEmpty() && o.bool("gone") != true }?.let {
            CrewAgent(
                it, o.string("title") ?: "Agent", o.string("state") ?: "working", o.string("model").orEmpty(), o.string("activity").orEmpty(),
                o.string("summary").orEmpty(), o.string("error").orEmpty(), o.bool("queued") ?: false,
                o.strings("steps"), o.double("began_at") ?: 0.0, o.double("retry_at") ?: 0.0, o.bool("merging") ?: false, o.bool("merged") ?: false,
                o.string("question").orEmpty(),
            )
        }
    }
}

/** One chat as the computer reports it (the `chat` frame, or an entry of `hello.chats`). */
data class ChatInfo(
    val id: String,
    val source: String = "server",  // "server": runs inside `vision serve`; "terminal": a `vision` chat open in a terminal
    val title: String = "",
    val model: String = "",
    val modelId: String = "",
    val provider: String = "",       // whose brain it is ("claude", "codex"…): the top bar's usage ring reads that one
    val effort: String = "",
    val folder: String = "",        // where it works on the computer, home written as ~
    val historyId: String = "",
    val busy: Boolean = false,
    val waiting: Boolean = false,   // a question form is open
    val partial: String = "",
    val elapsedMs: Long = 0,        // how long the running reply has taken so far
    val userText: String = "",
    val queued: List<String> = emptyList(),
    val project: String = "",
    val pinned: Boolean = false,
    val updated: Double = 0.0,
    val contextTokens: Int = 0,     // what the model read on its last call, and its window: the composer's gauge
    val contextWindow: Int = 0,     // 0 until the computer has said
    val mode: String = "",          // "auto", or "plan": it proposes and waits for a yes
    val shellRunning: Boolean = false,
    /** The reply is finished and only agents or jobs keep the turn open: what to say of them. `busy` stays true. */
    val background: String = "",
    val steers: List<Steer> = emptyList(),  // what the running reply has taken in, oldest first
    val goal: ChatGoal? = null,
    val conductor: Boolean = false,  // the one chat that runs the rest (core/Conductor.kt)
    /**
     * Listed from another paired computer than the one in use (the drawer's light links): which one (its pairing's id),
     * its name, and the chat's id there. `id` is then made unique across computers; null for the one in use and the phone.
     */
    val machine: String? = null,
    val machineName: String = "",
    val machineChat: String = "",
    val account: Account? = null,   // the login or key it runs on; null where there is none to name
) {
    /** With a model on the phone itself: the computer has no part in it. */
    val onPhone: Boolean get() = isPhoneChat(id)

    val isElsewhere: Boolean get() = machine != null

    /** This chat as a row from another computer: an id no other computer's chat can share. */
    fun elsewhere(pairing: String, name: String) = copy(id = "$pairing/$id", machine = pairing, machineName = name, machineChat = id)

    /** Such a row as that computer's own chat again, once it comes into use: it stands in until the computer says hello. */
    fun landed() = copy(id = machineChat, machine = null, machineName = "", machineChat = "")

    companion object {
        fun from(ev: JsonObject): ChatInfo? = ev.string("chat")?.let { id ->
            ChatInfo(
                id = id,
                source = ev.string("source") ?: "server",
                title = ev.string("title").orEmpty(),
                model = ev.string("model").orEmpty(),
                modelId = ev.string("model_id").orEmpty(),
                provider = ev.string("provider").orEmpty(),
                effort = ev.string("effort").orEmpty(),
                folder = ev.string("folder").orEmpty(),
                historyId = ev.string("history_id").orEmpty(),
                busy = ev.bool("busy") ?: false,
                waiting = ev.bool("waiting") ?: false,
                partial = ev.string("partial").orEmpty(),
                elapsedMs = ev.double("elapsed_ms")?.toLong() ?: 0,
                userText = ev.string("user_text").orEmpty(),
                queued = ev.strings("queued"),
                project = ev.string("project").orEmpty(),
                pinned = ev.bool("pinned") ?: false,
                updated = ev.double("updated") ?: 0.0,
                contextTokens = ev.obj("context")?.int("tokens") ?: 0,
                contextWindow = ev.obj("context")?.int("window") ?: 0,
                mode = ev.string("mode").orEmpty(),
                shellRunning = ev.bool("shell_running") ?: false,
                background = ev.string("background").orEmpty(),
                steers = ev.objects("steers").mapNotNull(Steer::from),
                goal = ChatGoal.from(ev.obj("goal")),
                conductor = ev.bool("conductor") ?: false,
                account = Account.from(ev.obj("account")),
            )
        }
    }
}

/** One question of an AskUserQuestion form (the shape Claude Code sends). */
data class Question(val question: String, val header: String, val multiSelect: Boolean, val options: List<Option>) {
    data class Option(val label: String, val description: String)

    /** A question can carry a body after a blank line (a plan to approve): the first part is the title. */
    val title: String get() = question.substringBefore("\n\n")
    val detail: String get() = question.substringAfter("\n\n", "").trim()

    companion object {
        fun list(raw: JsonArray?): List<Question> = raw?.filterIsInstance<JsonObject>()?.mapNotNull { q ->
            q.string("question")?.let { text ->
                Question(
                    text, q.string("header").orEmpty(), q.bool("multiSelect") ?: false,
                    q.objects("options").mapNotNull { o -> o.string("label")?.let { Option(it, o.string("description").orEmpty()) } },
                )
            }
        }.orEmpty()
    }
}

/** The models there are to pick from, with the current one's effort levels (GET /models). */
data class ModelCatalogue(
    val tabs: List<Tab>, val efforts: List<Entry>, val current: String, val effort: String,
    val folder: String = "",  // where a new chat would work; only told when no chat is asked about
    val mode: String = "",    // and in which mode: auto or plan
) {
    data class Entry(val id: String, val label: String, val description: String)
    data class Tab(
        val name: String, val models: List<Entry>,
        val provider: String? = null,           // whose tab it is; null from a Vision before accounts
        val account: Account? = null,           // the one it runs on…
        val accounts: List<Account>? = null,    // …and those to pick from, for a provider that can have several
    )

    fun label(id: String): String? = tabs.firstNotNullOfOrNull { tab -> tab.models.firstOrNull { it.id == id }?.label }

    companion object {
        private fun entries(from: List<JsonObject>) = from.mapNotNull { e ->
            e.string("id")?.let { Entry(it, e.string("label") ?: it, e.string("description").orEmpty()) }
        }

        fun from(o: JsonObject) = ModelCatalogue(
            o.objects("tabs").map { Tab(
                it.string("tab").orEmpty(), entries(it.objects("models")), it.string("provider"), Account.from(it.obj("account")),
                if (it.array("accounts") == null) null else it.objects("accounts").mapNotNull(Account::from),
            ) },
            entries(o.objects("efforts")), o.string("current").orEmpty(), o.string("effort").orEmpty(), o.string("folder").orEmpty(),
            o.string("mode").orEmpty(),
        )
    }
}

/**
 * What this app needs from the server and the server from it, as one number: the server's PROTOCOL
 * (vision/server.py). CONTRIBUTING.md says when to raise it, and where else.
 */
const val PROTOCOL_VERSION = 1

/** The app and the Vision it is connected to have drifted apart, or an update waits on the computer. */
sealed interface Staleness {
    data class Server(val how: String?) : Staleness   // the computer's Vision is older than this app needs
    data object App : Staleness
    data class Update(val how: String) : Staleness    // they fit, and a newer Vision is out for the computer

    val title: String
        get() = when (this) {
            is Server -> "Vision on your computer is out of date"
            App -> "This app is out of date"
            is Update -> "An update is ready for your computer"
        }

    val detail: String
        get() = when (this) {
            is Server -> "This app is newer than it, so some things here won't work. " +
                if (how != null) "On the computer, run `$how`."
                else "On the computer, run Vision's installer again (or `git pull` where it lives), then `vision restart`."
            App -> "The Vision on your computer is newer than this app. Update the app."
            is Update -> "On the computer, run `$how`."
        }

    companion object {
        /** A Vision from before the number says nothing: it is protocol 1. */
        fun of(theirs: Int?, how: String?, ours: Int = PROTOCOL_VERSION): Staleness? = when {
            (theirs ?: 1) < ours -> Server(how)
            (theirs ?: 1) > ours -> App
            how != null -> Update(how)
            else -> null
        }
    }
}
