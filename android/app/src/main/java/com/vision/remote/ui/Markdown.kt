package com.vision.remote.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.DisableSelection
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.Layout
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withLink
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.commonmark.ext.autolink.AutolinkExtension
import org.commonmark.ext.gfm.strikethrough.Strikethrough
import org.commonmark.ext.gfm.strikethrough.StrikethroughExtension
import org.commonmark.ext.gfm.tables.TableBlock
import org.commonmark.ext.gfm.tables.TableCell
import org.commonmark.ext.gfm.tables.TableRow
import org.commonmark.ext.gfm.tables.TablesExtension
import org.commonmark.node.BlockQuote
import org.commonmark.node.BulletList
import org.commonmark.node.Code
import org.commonmark.node.Emphasis
import org.commonmark.node.FencedCodeBlock
import org.commonmark.node.HardLineBreak
import org.commonmark.node.Heading
import org.commonmark.node.HtmlBlock
import org.commonmark.node.HtmlInline
import org.commonmark.node.Image
import org.commonmark.node.IndentedCodeBlock
import org.commonmark.node.Link
import org.commonmark.node.ListItem
import org.commonmark.node.Node
import org.commonmark.node.OrderedList
import org.commonmark.node.Paragraph
import org.commonmark.node.SoftLineBreak
import org.commonmark.node.StrongEmphasis
import org.commonmark.node.ThematicBreak
import org.commonmark.parser.Parser
import org.commonmark.node.Text as Words

private val parser: Parser = Parser.builder()
    .extensions(listOf(TablesExtension.create(), StrikethroughExtension.create(), AutolinkExtension.create()))
    .build()

private fun Node.children(): List<Node> = generateSequence(firstChild, Node::getNext).toList()

/** A reply's words, drawn as the markdown they are written in. */
@Composable
fun Markdown(text: String, modifier: Modifier = Modifier) {
    val blocks = remember(text) { parser.parse(text).children() }
    SelectionContainer(modifier) { Blocks(blocks) }
}

@Composable
private fun Blocks(blocks: List<Node>, spacing: Int = 12) {
    Column(verticalArrangement = Arrangement.spacedBy(spacing.dp)) { blocks.forEach { Block(it) } }
}

@Composable
private fun Block(node: Node) {
    val body = MaterialTheme.typography.bodyLarge
    when (node) {
        is Paragraph -> Inline(node, body)
        is Heading -> Inline(
            node,
            if (node.level == 1) MaterialTheme.typography.titleMedium else MaterialTheme.typography.titleSmall,
            Modifier.padding(top = 6.dp).semantics { heading() },
        )
        is FencedCodeBlock -> CodeBlock(node.literal.trimEnd('\n'), node.info.orEmpty().substringBefore(' '))
        is IndentedCodeBlock -> CodeBlock(node.literal.trimEnd('\n'), "")
        is BulletList -> Items(node) { "•" }
        is OrderedList -> {
            val first = node.markerStartNumber ?: 1
            Items(node) { "${first + it}." }
        }
        is BlockQuote -> Row(Modifier.height(IntrinsicSize.Min)) {
            Box(Modifier.width(3.dp).fillMaxHeight().clip(RoundedCornerShape(2.dp)).background(LocalPanes.current.faint))
            CompositionLocalProvider(LocalContentColor provides MaterialTheme.colorScheme.onSurfaceVariant) {
                Box(Modifier.padding(start = 12.dp)) { Blocks(node.children()) }
            }
        }
        is ThematicBreak -> HorizontalDivider(color = LocalPanes.current.line)
        is TableBlock -> Table(node)
        is HtmlBlock -> Text(node.literal, style = body)
        else -> Blocks(node.children())
    }
}

@Composable
private fun Items(list: Node, marker: (Int) -> String) {
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        list.children().filterIsInstance<ListItem>().forEachIndexed { i, item ->
            Row {
                DisableSelection {
                    Text(
                        marker(i), style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.widthIn(min = 22.dp).padding(end = 6.dp),
                    )
                }
                Box(Modifier.weight(1f)) { Blocks(item.children(), spacing = 6) }
            }
        }
    }
}

@Composable
private fun Inline(node: Node, style: TextStyle, modifier: Modifier = Modifier) {
    val link = MaterialTheme.colorScheme.primary
    val code = LocalContentColor.current.copy(alpha = 0.08f)
    val words = remember(node, link, code) { buildAnnotatedString { inline(node, link, code) } }
    Text(words, modifier, style = style)
}

private fun AnnotatedString.Builder.inline(parent: Node, link: Color, code: Color) {
    for (node in parent.children()) when (node) {
        is Words -> append(node.literal)
        is Code -> withStyle(SpanStyle(fontFamily = FontFamily.Monospace, fontSize = 14.5.sp, background = code)) { append(node.literal) }
        is Emphasis -> withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { inline(node, link, code) }
        is StrongEmphasis -> withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) { inline(node, link, code) }
        is Strikethrough -> withStyle(SpanStyle(textDecoration = TextDecoration.LineThrough)) { inline(node, link, code) }
        is Link -> linked(node.destination, link) { inline(node, link, code) }
        // Off the web: a link to tap, never fetched by itself. (The computer's own pictures are drawn by replyParts.)
        is Image -> linked(node.destination, link) { if (node.firstChild == null) append(node.destination) else inline(node, link, code) }
        is SoftLineBreak, is HardLineBreak -> append("\n")
        is HtmlInline -> append(node.literal)
        else -> inline(node, link, code)
    }
}

/** Only what a browser or a mail app opens: a file on the computer, or any other scheme, is just words here. */
private fun AnnotatedString.Builder.linked(to: String, colour: Color, words: AnnotatedString.Builder.() -> Unit) {
    if (!Regex("^(https?://|mailto:)", RegexOption.IGNORE_CASE).containsMatchIn(to)) return words()
    withLink(LinkAnnotation.Url(to, TextLinkStyles(SpanStyle(color = colour)))) { words() }
}

/** Code as written, scrolling sideways when it is wider than the phone. `label` is its language, or how a command ended. */
@Composable
fun CodeBlock(code: String, label: String = "") {
    val words = @Composable { around: Modifier ->
        Text(code, around.horizontalScroll(rememberScrollState()), softWrap = false, style = mono)
    }
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(LocalPanes.current.fill)
            .padding(start = 12.dp, end = 4.dp, top = if (label.isEmpty()) 0.dp else 3.dp)
    ) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = if (label.isEmpty()) Alignment.Top else Alignment.CenterVertically) {
            // With nothing to say above it, the code itself sits beside the button.
            if (label.isEmpty()) words(Modifier.weight(1f).padding(vertical = 11.dp))
            else DisableSelection {
                Text(
                    label, Modifier.weight(1f), style = mono.copy(fontSize = 12.sp), color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            DisableSelection { CopyButton(code, "Copy code") }
        }
        if (label.isNotEmpty()) words(Modifier.padding(end = 8.dp, bottom = 11.dp))
    }
}

val mono = TextStyle(fontFamily = FontFamily.Monospace, fontSize = 13.sp, lineHeight = 19.sp)

/** Each column as wide as its widest cell, up to a limit; a table wider than the phone scrolls sideways. */
@Composable
private fun Table(table: TableBlock) {
    val rows = remember(table) {
        table.children().flatMap(Node::children).filterIsInstance<TableRow>().map { it.children().filterIsInstance<TableCell>() }
    }
    val columns = rows.maxOfOrNull { it.size } ?: return
    val line = LocalPanes.current.line
    Box(Modifier.horizontalScroll(rememberScrollState())) {
        Layout(
            content = {
                for (row in rows) for (i in 0 until columns) {
                    val cell = row.getOrNull(i)
                    Box(
                        // A rule under the header, and none between the rows.
                        Modifier.drawBehind {
                            if (row === rows.first()) drawRect(line, Offset(0f, size.height - 1.dp.toPx()), Size(size.width, 1.dp.toPx()))
                        }.padding(end = 18.dp, top = 6.dp, bottom = 6.dp)
                    ) {
                        val style = MaterialTheme.typography.bodyMedium
                        if (cell != null) Inline(cell, if (cell.isHeader) style.copy(fontWeight = FontWeight.SemiBold) else style)
                    }
                }
            },
        ) { cells, _ ->
            val limit = 260.dp.roundToPx()
            val widths = IntArray(columns) { c ->
                cells.indices.filter { it % columns == c }.maxOf { cells[it].maxIntrinsicWidth(Constraints.Infinity) }.coerceAtMost(limit)
            }
            val heights = IntArray(rows.size) { r -> (0 until columns).maxOf { cells[r * columns + it].minIntrinsicHeight(widths[it]) } }
            val placed = cells.mapIndexed { i, cell -> cell.measure(Constraints.fixed(widths[i % columns], heights[i / columns])) }
            layout(widths.sum(), heights.sum()) {
                var y = 0
                for (r in rows.indices) {
                    var x = 0
                    for (c in 0 until columns) {
                        placed[r * columns + c].place(x, y)
                        x += widths[c]
                    }
                    y += heights[r]
                }
            }
        }
    }
}
