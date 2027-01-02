package com.vision.remote.net

import com.vision.remote.core.Address
import com.vision.remote.core.ConductorBoard
import com.vision.remote.core.ConductorItem
import com.vision.remote.core.ConductorJob
import com.vision.remote.core.ConductorState
import com.vision.remote.core.ConductorWords
import com.vision.remote.core.JobRef
import com.vision.remote.core.Linking
import com.vision.remote.core.Outgoing
import com.vision.remote.core.UpdatesLevel
import com.vision.remote.core.WorkDiff
import com.vision.remote.core.WorkLog
import com.vision.remote.core.obj
import com.vision.remote.core.parseObject
import com.vision.remote.core.string
import java.io.IOException
import java.io.InterruptedIOException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject

/**
 * What Conductor's views ask of it. It can be one for several computers: everything is asked of the one in use all the same,
 * which passes it on. What a button is doing and why it couldn't land on the thing it is about (ConductorBoard), so a card in
 * the chat and the same thing in Activity say the same.
 */
class ConductorDesk internal constructor(private val client: VisionClient, private val scope: CoroutineScope, private val pairings: Pairings) {
    val board: StateFlow<ConductorBoard> = client.talk.board
    private val state: ConductorState? get() = board.value.state
    private fun edit(change: (ConductorBoard) -> ConductorBoard) = client.talk.editBoard(change)
    private fun json(vararg fields: Pair<String, Any?>) = client.json(*fields)

    /** The offer to link the other computers. `done`: put away, or taken up and undone; `seen`: looked into, so the drawer's line goes. */
    data class Offer(val done: Boolean, val seen: Boolean)

    private val _offer = MutableStateFlow(Offer(pairings.offerDone, pairings.offerSeen))
    val offer: StateFlow<Offer> = _offer.asStateFlow()

    fun offerDone() {
        pairings.offerDone = true
        _offer.value = _offer.value.copy(done = true)
    }

    fun offerSeen() {
        pairings.offerSeen = true
        _offer.value = _offer.value.copy(seen = true)
    }

    private val _added = MutableStateFlow(false)
    /** A computer was added beside another just now: Addresses asks whether one Conductor should work on them all. */
    val added: StateFlow<Boolean> = _added.asStateFlow()
    internal fun added(on: Boolean) { _added.value = on }
    fun askedAboutAdded() { _added.value = false }

    /** What a tap asks, seen through though the card it was on goes. */
    fun go(what: suspend ConductorDesk.() -> Unit) { scope.launch { what() } }

    /** The chat something of another chat's is about, on screen; false, and why in a toast, when it can't be. One of another computer's brings that computer into use first. */
    fun openChat(item: ConductorItem): Boolean {
        val now = client.talk.state.value
        if (item.machine.isNotEmpty() && item.chat != now.conductorChat && item.machine != pairings.current?.machine) {
            val name = item.computer.ifEmpty { "another computer" }
            val saved = paired(item.machine, item.computer) 
            if (saved == null) client.toast("That chat is on $name. Add $name in Settings to open it here.") else client.openChat(saved.id, item.chat)
            return saved != null
        }
        val open = now.chats.any { it.id == item.chat }
        if (open) client.talk.select(item.chat) else client.toast("That chat is closed.")
        return open
    }

    /** The paired computer with this machine id. (One this phone hasn't reached since computers had ids goes by its name.) */
    fun paired(machine: String, name: String): Pairing? =
        pairings.all.firstOrNull { it.machine == machine } ?: pairings.all.firstOrNull { it.machine == null && it.name == name }

    // -- buttons

    /** One of its buttons: `doing` stands in for the buttons meanwhile, `settled` for the card once it's done. */
    private suspend fun act(id: String, doing: String, settled: String?, path: String, body: JsonObject? = json(), patience: Long = 60): Boolean {
        if (id in board.value.doing) return false
        edit { it.begin(id, doing) }
        try {
            client.ask(if (body == null) client.authorized(path).delete().build() else client.post(path, body), patience)
            edit { it.finish(id, settled) }
            return true
        } catch (e: IOException) {
            // It is at it, whatever became of its answer: the list says how it ends.
            if (e !is HttpError && state?.item(id)?.isMerging == true) edit { it.finish(id, null) }
            else edit { it.refuse(id, why(e)) }
            return false
        }
    }

    private fun agent(job: JobRef, what: String = "") = "chats/${job.chat}/agents/${job.agent}" + if (what.isEmpty()) "" else "/$what"

    /** Bring a worker's branch into the folder it came from. (A pull request's checks can take their time.) */
    suspend fun merge(job: JobRef) = act(job.item, "Merging…", "Merged", agent(job, "merge"), patience = 180)

    /** Set a worker that got stuck going again. */
    suspend fun tryAgain(job: JobRef) = act(job.item, "Starting again…", "Trying again", agent(job, "tell"), json("text" to "Try that again."))

    /** Conductor passes on what it asked itself. A question that is a worker's own (its item is the job) goes to that worker. */
    suspend fun answer(question: ConductorItem, text: String): Boolean {
        val path = if (question.kind == ConductorItem.Kind.Job) "chats/${question.chat}/agents/${question.agent}/tell" else "conductor/questions/${question.ownId}/answer"
        return act(question.id, "Sending your answer…", "Answered: $text", path, json("text" to text))
    }

    /** The question no longer matters, or for a worker's own the job doesn't: what it had done stays on its branch. */
    suspend fun dismiss(question: ConductorItem) =
        if (question.kind == ConductorItem.Kind.Job) act(question.id, "Closing…", "Closed", "chats/${question.chat}/agents/${question.agent}/close")
        else act(question.id, "Closing…", "Put aside", "conductor/questions/${question.ownId}/dismiss")

    /** Not yet (or back again): it moves at once, and goes back with the reason when the computer won't have it. */
    suspend fun putOff(item: ConductorItem, on: Boolean) {
        edit { it.putOff(item.id, on) }
        try {
            client.ask(client.post("conductor/later", json("id" to item.id, "on" to on)))
        } catch (e: IOException) {
            edit { it.putOff(item.id, !on).refuse(item.id, why(e)) }
        }
    }

    /** Stop a watch, or take a reminder or a scheduled prompt off the list. */
    suspend fun cancel(item: ConductorItem) {
        val watch = item.kind == ConductorItem.Kind.Watch
        act(item.id, if (watch) "Stopping…" else "Cancelling…", null, (if (watch) "watches/" else "scheduled/") + item.ownId, body = null)
    }

    /** Run a scheduled prompt now, whatever its time. */
    suspend fun runNow(item: ConductorItem) { act(item.id, "Starting…", null, "scheduled/${item.ownId}/run") }

    /** How much its jobs say in the chat on the way: shown at once, and back when the computer won't have it. */
    suspend fun setUpdates(level: UpdatesLevel) {
        val was = state?.updates ?: return
        fun show(now: UpdatesLevel) = edit { it.copy(state = it.state?.copy(updates = now)) }
        show(level)
        try {
            client.ask(client.post("conductor/updates", json("level" to level.id)))
        } catch (e: IOException) {
            show(was)
            throw e
        }
    }

    /**
     * What was typed as the answer to the question the composer is on. The words come back to it when they couldn't be sent.
     * An answer with attachments goes as a message saying what it answers, as the answer itself takes only words.
     */
    fun sendAnswer(said: Outgoing): Boolean {
        val question = client.talk.state.value.answering ?: return false
        if (said.attachments.isNotEmpty()) {
            val sent = client.talk.send(said.copy(text = "About “${question.text.ifEmpty { question.headline }}”\n\n${said.text}"))
            if (sent) client.talk.answerInWords(null)
            return sent
        }
        client.talk.answerInWords(null)
        scope.launch {
            if (answer(question, said.text.trim())) return@launch
            client.toast(board.value.refused[question.id] ?: "Couldn't send your answer.")
            val still = client.talk.state.value.onConductor && state?.item(question.id)?.state == ConductorItem.Stand.Question
            if (still) client.talk.answerInWords(question)
            client.giveBack(said)
        }
        return true
    }

    // -- a worker's page

    private fun job(answer: JsonObject) = ConductorJob.from(answer) ?: throw IOException("The computer's answer made no sense.")

    suspend fun job(job: JobRef): ConductorJob = job(client.ask(client.get(agent(job))))

    /** What its worker said and did: the newest rows, those `before` one, or what is new `since` a state of it. `brief`: without what the calls gave back. */
    suspend fun session(job: JobRef, limit: Int, brief: Boolean, since: Int? = null, before: Int? = null): WorkLog.Page = WorkLog.Page.from(client.ask(client.get(
        agent(job, "session"), mapOf("limit" to "$limit", "since" to since?.toString(), "before" to before?.toString(), "brief" to if (brief) "1" else null),
    )))

    /**
     * Tell a worker something: one at work takes it in, one that has stopped goes on with it. Answers with the worker that
     * has it now, which is a new one when the old one's work was already merged.
     */
    suspend fun tell(job: JobRef, text: String): ConductorJob = job(client.ask(client.post(agent(job, "tell"), json("text" to text))))
    suspend fun stop(job: JobRef): ConductorJob = job(client.ask(client.post(agent(job, "stop"), json())))

    /** What merging it would bring in; with a path, that file's lines too. */
    suspend fun changes(job: JobRef, path: String? = null): WorkDiff = WorkDiff.from(client.ask(client.get(agent(job, "diff"), mapOf("path" to path))))

    /** The name of a folder it knows, for the empty chat's examples. */
    suspend fun place(): String? = try { client.rows(client.get("conductor/places")).firstNotNullOfOrNull { it.string("name") } } catch (_: IOException) { null }

    // -- one for several computers

    /**
     * The paired computers Conductor doesn't work on, each once: a second address of a computer isn't another one, so each has
     * to have said which it is. None with a Vision from before this, which can't be linked.
     */
    fun apart(status: VisionClient.Status, state: ConductorState?): List<Pairing> {
        val home = state?.home ?: return emptyList()
        return status.others.filter { it.machine != null && it.machine != home.machine && !state.worksOn(it.machine) }.distinctBy(Pairing::machine)
    }

    /** The Conductor on screen is that computer's too. */
    internal fun isShared(with: Pairing): Boolean = state?.let { s -> if (with.machine != null) s.worksOn(with.machine) else s.computers.any { it.name == with.name } } ?: false

    /**
     * Have the Conductor on `lives` work on `others` too. Each is asked first whether it can: what stands in the way is said
     * before anything has changed. The linking itself is the business of the computer Conductor is to live on, which need not
     * be the one in use, with the key this phone has for the other.
     */
    suspend fun link(lives: Pairing, others: List<Pairing>) {
        if (others.isEmpty() || board.value.linking is Linking.Working) return
        show(Linking.Working("Linking ${ConductorWords.and(others.map(Pairing::name))}…"))
        val joined = mutableListOf<String>()
        try {
            val base = ready(lives)
            for (other in others) {
                // One the phone can't reach may still be in reach of the other computer, which tries for itself.
                try { ready(other, helper = true) } catch (e: IOException) { if (e is HttpError || e is NotLinked) throw e }
                val said = try { parseObject(client.askOn(other, "pairing").first) } catch (_: IOException) { null }
                val known = other.addresses + listOfNotNull(said?.string("url"), said?.string("local")).mapNotNull(Address::normalize)
                // Named as it is here, unless that is only its bare address.
                val bare = other.name == Address.host(other.url) || other.name == other.url
                val body = json(
                    "token" to other.token, "urls" to known.filterNot(Address::isLoopback).distinct(), "name" to if (bare) said?.string("name") else other.name,
                )
                // The computer tries each address in turn, and then waits for the other to join.
                val reply = client.ask(client.http.request(base, lives.token, "conductor/computers").post(client.body(body)).build(), 75)
                joined += ConductorWords.added(reply.obj("added"), other.name)
                take(ConductorState.computers(reply))
            }
            show(Linking.Done(joined))
        } catch (e: IOException) {
            show(Linking.Failed(whyNotLinked(e, lives.name), again = true))
        }
    }

    /**
     * Let a computer go: it has its own Conductor back. The one in use sees to it, or when Conductor can't be reached from
     * there the computer itself.
     */
    suspend fun unlink(computer: ConductorState.Computer) {
        if (board.value.linking is Linking.Working) return
        show(Linking.Working("Unlinking ${computer.name}…"))
        val path = "conductor/computers/${computer.machine}"
        try {
            take(ConductorState.computers(client.ask(client.authorized(path).delete().build())))
        } catch (e: IOException) {
            // A refusal is an answer, and says why: only silence from Conductor's computer leaves it to the other one.
            val silent = e !is HttpError || e.code == 503
            val own = paired(computer.machine, computer.name)?.takeIf { silent && it.id != pairings.current?.id }
            val gone = own != null && try { client.askOn(own, path, delete = true, seconds = 20); true } catch (_: IOException) { false }
            if (!gone) return show(Linking.Failed(whyNotLinked(e, pairings.current?.name ?: "The computer"), again = false))
            take(state?.computers.orEmpty().filter { it.machine != computer.machine }.let { if (it.size > 1) it else emptyList() })
        }
        show(null)
        offerDone()  // nothing to offer someone who just undid it
    }

    /** How the last linking went has been read. */
    fun linkingRead() {
        if (board.value.linking !is Linking.Working) show(null)
    }

    private fun show(linking: Linking?) = edit { it.copy(linking = linking) }

    /** What linking left, where it is about the computer in use; its own list follows. */
    private fun take(computers: List<ConductorState.Computer>) {
        val machine = pairings.current?.machine
        if (computers.isEmpty() || computers.any { it.machine == machine }) edit { it.take(computers, machine) }
    }

    /** A sentence of the app's own about why a computer can't be linked. */
    private class NotLinked(why: String) : IOException(why)

    /** Whether a computer's Vision can share its Conductor, and the address it said so at. Throws why not. */
    private suspend fun ready(saved: Pairing, helper: Boolean = false): String {
        val (text, base) = try {
            client.askOn(saved, "conductor")
        } catch (e: HttpError) {
            throw when {
                e.code == 401 -> NotLinked("${saved.name} didn't take this phone's key. Pair with it again first.")
                e.code != 404 -> e
                "turned off" in e.detail.lowercase() -> NotLinked("Conductor is turned off on ${saved.name}. Turn it on there first.")
                e.detail.lowercase() in listOf("", "not found") -> NotLinked("Update Vision on ${saved.name} first.")
                else -> NotLinked(ConductorWords.sentence(e.detail))
            }
        }
        val home = ConductorState.from(parseObject(text))?.home ?: throw NotLinked("Update Vision on ${saved.name} first.")
        // Asked of it, the linking goes to the computer its Conductor lives on: not what was agreed to, unless that is the one on show.
        val known = state?.isShared == true && state?.home?.machine == home.machine
        if (!helper && !home.here && !known) throw NotLinked("${saved.name} shares the Conductor on ${home.name} already. Unlink it there first.")
        return base
    }

    private fun whyNotLinked(e: IOException, name: String): String = when (e) {
        is NotLinked -> e.message.orEmpty()
        is HttpError -> if (e.code == 409 && e.detail.isNotEmpty()) e.detail else why(e)
        is InterruptedIOException -> "$name didn't answer in time. Try again in a moment."
        else -> "$name can't be reached right now."
    }

    companion object {
        /** Why a tap didn't work, plainly: the computer's own sentence when it gave one. */
        fun why(e: IOException): String = when {
            e !is HttpError -> "Couldn't reach the computer. Try again in a moment."
            e.code == 404 -> "That's gone from the computer."
            e.code == 503 && e.detail.endsWith(".") -> e.detail  // a computer's name opens it, written as its user does
            e.code != 401 && e.detail.isNotEmpty() -> ConductorWords.sentence(e.detail)
            else -> explain(e).replace("`", "")
        }
    }
}
