package com.vision.remote.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts.OpenMultipleDocuments
import androidx.activity.result.contract.ActivityResultContracts.PickMultipleVisualMedia
import androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import com.vision.remote.core.ChatsState
import com.vision.remote.net.Attachment
import com.vision.remote.net.Composer
import com.vision.remote.net.VisionClient

@Composable
fun ComposerBar(composer: Composer, client: VisionClient, state: ChatsState) {
    val colours = MaterialTheme.colorScheme
    val shape = RoundedCornerShape(26.dp)
    val busy = state.active?.busy == true
    Column(
        Modifier.fillMaxWidth().clip(shape).background(colours.surfaceContainerHigh).border(1.dp, colours.primary.copy(alpha = 0.4f), shape),
    ) {
        if (composer.attachments.isNotEmpty()) {
            Row(
                Modifier.horizontalScroll(rememberScrollState()).padding(start = 12.dp, end = 12.dp, top = 12.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically,
            ) { composer.attachments.forEach { Waiting(it) { composer.remove(it) } } }
        }
        Row(Modifier.padding(4.dp), verticalAlignment = Alignment.Bottom) {
            AttachButton(composer)
            BasicTextField(
                composer.text, Modifier.weight(1f).padding(vertical = 13.dp),
                textStyle = MaterialTheme.typography.bodyLarge.copy(color = colours.onSurface),
                cursorBrush = SolidColor(colours.primary), lineLimits = TextFieldLineLimits.MultiLine(maxHeightInLines = 7),
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences),
                decorator = { field ->
                    if (composer.text.text.isEmpty()) Text(
                        if (busy) "Send a follow-up" else "Message Vision",
                        style = MaterialTheme.typography.bodyLarge, color = colours.onSurfaceVariant,
                    )
                    field()
                },
            )
            // Mid-reply the button stops it, until there is something to send after it.
            if (busy && !composer.canSend) FilledIconButton(
                client.talk::cancel, colors = IconButtonDefaults.filledIconButtonColors(colours.onSurface, colours.surface),
            ) { Icon(Icons.Stop, "Stop") }
            else FilledIconButton(composer::send, enabled = composer.canSend) { Icon(Icons.Send, "Send") }
        }
    }
}

@Composable
private fun AttachButton(composer: Composer) {
    var menu by remember { mutableStateOf(false) }
    val photos = rememberLauncherForActivityResult(PickMultipleVisualMedia(10), composer::attach)
    val files = rememberLauncherForActivityResult(OpenMultipleDocuments(), composer::attach)
    Box {
        IconButton({ menu = true }) { Icon(Icons.Add, "Attach") }
        DropdownMenu(menu, { menu = false }) {
            DropdownMenuItem({ Text("Photos and videos") }, {
                menu = false
                photos.launch(PickVisualMediaRequest(PickVisualMedia.ImageAndVideo))
            }, leadingIcon = { Icon(Icons.Photo, null) })
            DropdownMenuItem({ Text("Files") }, {
                menu = false
                files.launch(arrayOf("*/*"))
            }, leadingIcon = { Icon(Icons.File, null) })
        }
    }
}

/** One attachment in the composer: going up, or up and ready. */
@Composable
private fun Waiting(attachment: Attachment, onRemove: () -> Unit) = Box {
    val picture = attachment.picture
    if (attachment.isMedia) Box(
        Modifier.size(64.dp).clip(RoundedCornerShape(14.dp)).background(MaterialTheme.colorScheme.surfaceContainerHighest), Alignment.Center,
    ) {
        if (picture != null) {
            Image(remember(picture) { picture.asImageBitmap() }, attachment.name, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
        } else Icon(Icons.Photo, attachment.name)
    } else FileChip(attachment.name, Modifier.padding(end = 12.dp))
    if (attachment.path == null) CircularProgressIndicator(Modifier.align(Alignment.Center).size(22.dp), strokeWidth = 2.5.dp)
    Icon(
        Icons.Close, "Remove ${attachment.name}",
        Modifier.align(Alignment.TopEnd).size(24.dp).clip(CircleShape).background(Color(0xB3000000)).clickable(onClick = onRemove).padding(5.dp),
        tint = Color.White,
    )
}
