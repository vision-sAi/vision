package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.vision.remote.core.Account
import com.vision.remote.core.ProviderAccounts
import com.vision.remote.core.UsageCard
import com.vision.remote.net.VisionClient
import java.io.IOException
import java.time.ZonedDateTime
import kotlin.math.roundToInt

/** Whose key a pasted one is, by its prefix, as the computer will file it (vision/accounts.py KEY_SHAPES). */
private val SHAPES = listOf("sk-ant-api" to "Claude", "sk-ant-" to "", "sk-or-" to "OpenRouter", "gsk_" to "Groq", "xai-" to "xAI", "sk-" to "OpenAI")
private fun owner(key: String) = SHAPES.firstOrNull { key.startsWith(it.first) }?.second.orEmpty()

/**
 * The logins and API keys each provider runs on: which one new chats start on, taking one away, and adding a key.
 * Signing in to another login opens a browser on the computer, so that is done there.
 */
@Composable
fun AccountsPage(client: VisionClient) {
    val changes by client.defaultChanges.collectAsStateWithLifecycle()
    val load = rememberLoad(client) { client.accounts() }
    LaunchedEffect(changes) { load.run() }
    val doer = rememberDoer(client)
    val typed = rememberTextFieldState()
    var removing by remember { mutableStateOf<Pair<ProviderAccounts, Account>?>(null) }
    Loaded(load) { providers ->
        PageBody(8.dp) {
            for (provider in providers) {
                Heading(provider.label)
                Group {
                    provider.accounts.forEachIndexed { i, account ->
                        if (i > 0) Between(inset = false)
                        AccountLine(client, provider.provider, account, !doer.busy, {
                            doer.run { load.value = client.setDefaultAccount(provider.provider, account.id) }
                        }) { removing = provider to account }
                    }
                }
            }
            if (providers.any { it.accounts.size > 1 }) Note("New chats start on the ticked one. A chat's own is picked in its model sheet.")
            if (providers.any { it.canSignIn }) Note("To sign in to another account, open Settings › Accounts in Vision on the computer.")
            Heading("Add an API key")
            val key = typed.text.toString().trim()
            Group { WordsField(typed, "Paste an API key", plain = true) }
            BigButton("Add", enabled = key.isNotEmpty() && !doer.busy) {
                doer.run {
                    client.toast(client.addKey(key))
                    typed.clearText()
                    load.run()
                }
            }
            Note(owner(key).let { if (it.isEmpty()) "Paste any key. Vision works out whose it is and checks it works." else "That's a key for $it." })
        }
    }
    removing?.let { (provider, account) ->
        Confirm("Remove ${account.name}?", "Chats on it carry on with another ${provider.label} account.", "Remove", onClose = { removing = null }) {
            doer.run { load.value = client.removeAccount(provider.provider, account.id) }
        }
    }
}

/** A tap offers to start new chats on it, or take it away. */
@Composable
private fun AccountLine(client: VisionClient, provider: String, account: Account, enabled: Boolean, onUse: () -> Unit, onRemove: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    var read by remember(account.id) { mutableStateOf<UsageCard.Window?>(null) }
    // Read when the computer has no figure for it, or only an old one.
    LaunchedEffect(provider, account.id) {
        if (account.kind == "login" && System.currentTimeMillis() / 1000 - account.usedAt > 600) read = try {
            client.accountSession(provider, account.id)
        } catch (_: IOException) { null }
    }
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val usable = !account.default && !account.isNobody
    val removable = account.id != "main"
    Box {
        Row(
            Modifier.fillMaxWidth().press(enabled && (usable || removable), "Change this account", 0.98f) { menu = true }.semantics { selected = account.default }
                .heightIn(min = 56.dp).padding(16.dp, 10.dp),
            Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f), Arrangement.spacedBy(2.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(account.name, Modifier.weight(1f, fill = false), maxLines = 1, overflow = TextOverflow.MiddleEllipsis, style = MaterialTheme.typography.bodyLarge)
                    if (account.plan.isNotEmpty() && !account.isKey) Text(
                        account.plan, Modifier.clip(CircleShape).background(LocalPanes.current.fill).padding(horizontal = 8.dp, vertical = 2.dp), color = quiet,
                        maxLines = 1, style = MaterialTheme.typography.labelSmall,
                    )
                }
                val about = about(account, read)
                if (about.isNotEmpty()) Text(about, color = quiet, style = MaterialTheme.typography.bodySmall)
            }
            if (account.default) Icon(Icons.Check, "New chats start on it", Modifier.size(20.dp), tint = MaterialTheme.colorScheme.primary)
        }
        Choices(menu, { menu = false }) {
            if (usable) Choice("Start new chats on it", Icons.Check) {
                menu = false
                onUse()
            }
            if (removable) Choice("Remove", Icons.Trash, danger = true) {
                menu = false
                onRemove()
            }
        }
    }
}

/** How much of its plan's session is used, or how a key is billed. */
private fun about(account: Account, read: UsageCard.Window?): String {
    if (account.isKey) return "Billed by the token, no plan limits"
    if (account.isNobody) return "Sign in on the computer to use it"
    val session = read ?: UsageCard.Window("", account.used, account.resetsAt, "")
    val used = session.used ?: return ""
    val resets = if (session.resetsAt == null) "" else session.reset(ZonedDateTime.now()).replaceFirstChar(Char::lowercase)
    return listOf("Session ${used.roundToInt()}% used", resets).filter(String::isNotEmpty).joinToString(" · ")
}
