import SwiftUI
import os

struct MessageBubble: View {
    let message: Message
    /// Held, not observed: an observed client would redraw every bubble in the thread on each streamed token.
    let client: VisionClient
    @State private var preview: PreviewImage?
    /// "Select Text" on one of your own messages: its words are selectable in the bubble until let go.
    @State private var selecting = false
    @Namespace private var zoom   // the viewer grows out of the tapped picture and shrinks back into it
    @Environment(\.theme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            content
            // Conductor's cards go under its reply, as wide as the chat: the reply's own column leaves room at the right.
            if !message.cards.isEmpty {
                ConductorCards(cards: message.cards, conductor: client.conductor, client: client)
            }
        }
        .imagePreview($preview)
    }

    @ViewBuilder
    private var content: some View {
        switch message.role {
        case .shell:
            ShellRow(message: message)
        case .note where !message.updates.isEmpty:
            JobNews(updates: message.updates, client: client)
        case .note:
            VStack(alignment: .leading, spacing: 8) {
                Text(message.text)
                    .themeFont(.subheadline)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.leading)
                    .frame(maxWidth: .infinity, alignment: .leading)
                // A scout's thread showing its work so far: the picture under its line, as a reply's is drawn.
                if let picture = message.picture {
                    ReplyImage(path: picture, caption: "", client: client) { image in
                        var item = PreviewImage(image: image)
                        item.sources = ["note-picture"]
                        item.zoom = zoom
                        preview = item
                    }
                    .matchedTransitionSource(id: "note-picture", in: zoom)
                }
            }
        case .user:
            VStack(alignment: .trailing, spacing: 6) {
                if !message.images.isEmpty {
                    // Wrapped: in one row, more than a few pictures ran wider than the screen and took the whole chat with them.
                    WrappingRow(spacing: 6) {
                        ForEach(Array(message.images.enumerated()), id: \.offset) { i, image in
                            let video = message.isVideo(at: i)
                            let single = message.images.count == 1
                            // The whole picture, never a square crop, sized to its own shape so it sits flush
                            // right like the text bubbles (a max-size frame would centre it in empty space).
                            let box = CGSize(width: single ? 240 : 120, height: single ? 320 : 120)
                            let scale = min(box.width / max(image.size.width, 1), box.height / max(image.size.height, 1))
                            Image(uiImage: image)
                                .resizable()
                                .frame(width: image.size.width * scale, height: image.size.height * scale)
                                .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                                .overlay { if video { PlayOverlay(size: message.images.count == 1 ? 56 : 40) } }
                                .matchedTransitionSource(id: "\(message.id)-\(i)", in: zoom) {
                                    $0.clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                                }
                                .contentShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                                .onTapGesture {
                                    // Swipe through everything the message carries, photos and clips, opening on this one.
                                    let all = message.images.indices
                                    let path = { (j: Int) in message.imagePaths.indices.contains(j) ? message.imagePaths[j] : "" }
                                    var item = PreviewImage(images: Array(message.images), start: i,
                                                            paths: all.map { message.isVideo(at: $0) ? "" : path($0) },
                                                            clips: all.map { message.isVideo(at: $0) ? client.videoAsset(path: path($0)) : nil },
                                                            fetch: { [client] in $0.isEmpty ? nil : await client.replyImage(path: $0) })
                                    item.sources = all.map { "\(message.id)-\($0)" }
                                    item.zoom = zoom
                                    preview = item
                                }
                                .accessibilityAddTraits(.isButton)
                                .accessibilityLabel(video ? "Sent video, tap to play" : "Sent photo, tap to preview")
                        }
                    }
                }
                ForEach(message.files, id: \.self) { path in
                    FileChip(name: Message.fileName(path))
                }
                if !message.text.isEmpty {
                    if selecting {
                        SelectableBubbleText(text: message.text, lineSpacing: 4) { selecting = false }
                            .padding(.horizontal, 16)
                            .padding(.vertical, 10)
                            .modifier(UserBubble(theme: theme))
                            .drawerSwipeGuard()   // a handle dragged sideways is not a pull on the drawer
                    } else {
                        Text(message.text)
                            .themeFont(.body)
                            .lineSpacing(4)
                            .padding(.horizontal, 16)
                            .padding(.vertical, 10)
                            .foregroundStyle(theme.userInk ?? .primary)
                            .modifier(UserBubble(theme: theme))
                            // Held, the bubble lifts with a menu, as in ChatGPT's app: the whole message to
                            // copy or share, or its words made selectable right here.
                            .contentShape(.contextMenuPreview, RoundedRectangle(cornerRadius: theme.bubbleRadius, style: .continuous))
                            .contextMenu {
                                Button("Copy", systemImage: "doc.on.doc") {
                                    UIPasteboard.general.string = message.text
                                    client.toast = "Copied"
                                }
                                if client.canRewrite {
                                    Button("Edit", systemImage: "pencil") { client.rewrite(message) }
                                }
                                Button("Select Text", systemImage: "text.cursor") { selecting = true }
                                ShareLink(item: message.text) { Label("Share", systemImage: "square.and.arrow.up") }
                            }
                            .accessibilityHint("Long press to copy, edit, select or share")
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .trailing)
            .padding(.leading, 48)
        case .assistant:
            let parts = message.replyParts   // split once: the body and the status line below both read it
            let live = message.streaming && !message.held   // a finished reply whose agents are still at work reads as finished
            VStack(alignment: .leading, spacing: 6) {
                if message.text.isEmpty && message.answered.isEmpty && message.agents.isEmpty && message.tools.isEmpty && message.streaming {
                    // The status line below already says it's working; the spinner is only for a wait with no words.
                    if message.status.isEmpty { ProgressView().padding(.vertical, 4) }
                } else {
                    ForEach(Array(parts.enumerated()), id: \.offset) { index, part in
                        switch part {
                        case .text(let text):
                            ReplyMarkdown(text: text, streaming: live, selectable: true, isError: message.isError)
                                .themeFont(.body)
                                .lineSpacing(5)
                                .selectable(!live)   // selection costs a redraw; nobody selects mid-stream
                                .foregroundStyle(message.isError ? Color.red : Color.primary)
                        case .image(let path, let caption):
                            ReplyImage(path: path, caption: caption, client: client) { image in
                                var item = PreviewImage(image: image)
                                item.sources = ["reply-\(index)"]
                                item.zoom = zoom
                                preview = item
                            }
                                .matchedTransitionSource(id: "reply-\(index)", in: zoom)
                                .padding(.vertical, 4)
                        case .answered(let form):
                            AnsweredBlock(form: form)
                        case .plan(let text):
                            PlanBlock(text: text, streaming: live)
                        case .agents(let rows):
                            AgentBlock(rows: rows)
                        case .tools(let rows):
                            ToolBlock(rows: rows, settled: !live || parts[(index + 1)...].contains(where: \.isProse),
                                      live: live, chatID: client.active?.id ?? "")
                        }
                    }
                }
                // A live tool line is the status while it is last: no second line pulsing under it.
                // A running agent row last carries its own step and clock, so the footer goes altogether.
                let agentLive = live && parts.last?.hasRunningAgent == true
                let showsStatus = !agentLive && !message.status.isEmpty && !message.held && !(live && !message.tools.isEmpty && parts.last?.isTools == true)
                // A finished reply with words in it can be copied or shared whole.
                let actions = !live && !message.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                if showsStatus || (timer != nil && !agentLive) || actions {
                    // The terminal's live line and footer: what it is doing, and how long the turn has taken.
                    HStack(spacing: 6) {
                        if showsStatus {
                            Label(message.status, systemImage: statusIcon)
                                .themeFont(.subheadline)
                                .foregroundStyle(.secondary)
                                .symbolEffect(.pulse, isActive: live)
                        }
                        if showsStatus && timer != nil {
                            Text("·").themeFont(.subheadline).foregroundStyle(.tertiary)
                        }
                        timer
                        if actions {
                            ReplyActions(text: message.text.trimmingCharacters(in: .whitespacesAndNewlines), client: client) { [client] in client.retry(message) }
                                .padding(.leading, showsStatus || timer != nil ? 4 : -8)   // alone, its first icon lines up with the text
                                .drawerSwipeGuard()
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.trailing, 24)
        }
    }

    /// How long the turn has taken: counting while the reply streams, fixed once it is done. Nil for a
    /// reply with no time known (history from before the machine's server started).
    private var timer: ReplyTimer? {
        if message.streaming, let began = message.startedAt {
            if let paused = message.pausedAt { return ReplyTimer(began: nil, took: paused.timeIntervalSince(began)) }
            return ReplyTimer(began: began, took: nil)
        }
        if !message.streaming, let ms = message.durationMs { return ReplyTimer(began: nil, took: Double(ms) / 1000) }
        return nil
    }

    private var statusIcon: String {
        if message.status.hasPrefix("using") { return "wrench.and.screwdriver" }
        if message.status.hasPrefix("connection") { return "wifi.exclamationmark" }
        if message.status.contains("retrying") { return "arrow.clockwise" }
        return "brain"
    }

}

private extension View {
    @ViewBuilder
    func selectable(_ on: Bool) -> some View {
        if on { textSelection(.enabled) } else { textSelection(.disabled) }
    }
}

/// Views of fixed sizes side by side, carrying on in a new row where the next one wouldn't fit. Every row sits flush
/// right, as your own messages do, and it is only as wide as its widest row.
private struct WrappingRow: Layout {
    var spacing: CGFloat

    private struct Row {
        var items: [Int] = []
        var size = CGSize.zero
    }

    private func split(_ sizes: [CGSize], within width: CGFloat) -> [Row] {
        var rows: [Row] = []
        for (i, size) in sizes.enumerated() {
            if var row = rows.last, row.size.width + spacing + size.width <= width + 0.5 {
                row.items.append(i)
                row.size.width += spacing + size.width
                row.size.height = max(row.size.height, size.height)
                rows[rows.count - 1] = row
            } else {
                rows.append(Row(items: [i], size: size))
            }
        }
        return rows
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let rows = split(subviews.map { $0.sizeThatFits(.unspecified) }, within: proposal.width ?? .infinity)
        return CGSize(width: rows.map(\.size.width).max() ?? 0,
                      height: rows.map(\.size.height).reduce(0, +) + spacing * CGFloat(max(0, rows.count - 1)))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let sizes = subviews.map { $0.sizeThatFits(.unspecified) }
        var y = bounds.minY
        for row in split(sizes, within: bounds.width) {
            var x = bounds.maxX - row.size.width
            for i in row.items {
                subviews[i].place(at: CGPoint(x: x, y: y + (row.size.height - sizes[i].height) / 2), proposal: .unspecified)
                x += sizes[i].width + spacing
            }
            y += row.size.height + spacing
        }
    }
}

/// Your bubble: the theme's fill, a hairline where it has one, its radius.
struct UserBubble: ViewModifier {
    let theme: Theme

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: theme.bubbleRadius, style: .continuous)
        if let colors = theme.userBubble {
            // Panes: the violet gradient, the text on it in the theme's ink (links and code too).
            content
                .foregroundStyle(theme.userInk ?? .primary)
                .tint(theme.userInk ?? .primary)
                .background(LinearGradient(colors: colors, startPoint: .topLeading, endPoint: .bottomTrailing), in: shape)
        } else {
            content
                .background(theme.bubbleColor, in: shape)
                .overlay { if let stroke = theme.bubbleStroke { shape.strokeBorder(stroke, lineWidth: 1) } }
        }
    }
}

/// Messages sent during a reply, waiting for it to end: faded copies of your own bubbles just above the
/// composer, so the reply streaming in never pushes them out of sight, with "Queued" under the last. A long
/// press sends one into the running reply now, takes it back to edit, or removes it. Each drops into the
/// transcript as an ordinary bubble when its turn starts. The transcript fades out behind them, so a reply
/// running underneath never reads through.
struct QueuedStrip: View {
    let messages: [Message]
    let client: VisionClient
    @Environment(\.theme) private var theme

    var body: some View {
        VStack(alignment: .trailing, spacing: 6) {
            ForEach(messages) { message in
                bubble(message)
                    .transition(.scale(scale: 0.92, anchor: .bottomTrailing).combined(with: .opacity))
            }
            Label(messages.count > 1 ? "\(messages.count) queued" : "Queued", systemImage: "clock")
                .themeFont(.footnote)
                .foregroundStyle(.tertiary)
                .padding(.trailing, 6)
                .contentTransition(.numericText())
        }
        .frame(maxWidth: .infinity, alignment: .trailing)
        .padding(.leading, 48)
        .padding(.top, 20)
        .background {
            // The chat fades out behind the queue, so the reply streaming underneath never shows through it.
            LinearGradient(stops: [.init(color: theme.backgroundColor.opacity(0), location: 0),
                                   .init(color: theme.backgroundColor, location: 0.35)],
                           startPoint: .top, endPoint: .bottom)
                .padding(.horizontal, -12)
                .padding(.bottom, -12)
        }
        .animation(.snappy(duration: 0.25), value: messages.map(\.id))
    }

    private func bubble(_ message: Message) -> some View {
        VStack(alignment: .trailing, spacing: 4) {
            if !message.images.isEmpty || !message.imagePaths.isEmpty || !message.files.isEmpty {
                HStack(spacing: 4) {
                    ForEach(Array(message.images.prefix(3).enumerated()), id: \.offset) { _, image in
                        Image(uiImage: image)
                            .resizable()
                            .scaledToFill()
                            .frame(width: 44, height: 44)
                            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                    }
                    if message.images.isEmpty && !message.imagePaths.isEmpty {
                        attachmentIcon("photo")
                    }
                    ForEach(message.files.prefix(2), id: \.self) { _ in attachmentIcon("doc") }
                }
                .opacity(0.6)
            }
            if !message.text.isEmpty {
                Text(message.text)
                    .themeFont(.body)
                    .foregroundStyle(theme.userInk.map { AnyShapeStyle($0.opacity(0.8)) } ?? AnyShapeStyle(.secondary))
                    .lineLimit(3)
                    .fixedSize(horizontal: false, vertical: true)   // with a thumbnail row above, it was held to one line
                    .padding(.horizontal, 16)
                    .padding(.vertical, 10)
                    // Solid under the fill: faded text, not a see-through bubble.
                    .modifier(UserBubble(theme: theme))
                    .background(theme.backgroundColor, in: RoundedRectangle(cornerRadius: theme.bubbleRadius, style: .continuous))
            }
        }
        .contentShape(RoundedRectangle(cornerRadius: theme.bubbleRadius, style: .continuous))
        .contextMenu {
            Button("Send now", systemImage: "arrow.up") { client.sendNow(message) }
            Button("Edit", systemImage: "pencil") { client.unqueue(message, edit: true) }
            Button("Remove", systemImage: "xmark", role: .destructive) { client.unqueue(message) }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Queued: \(message.text)")
        .accessibilityHint("Long press to send now, edit or remove")
        .drawerSwipeGuard()
    }

    private func attachmentIcon(_ symbol: String) -> some View {
        Image(systemName: symbol)
            .font(.system(size: 15, weight: .medium))
            .foregroundStyle(.secondary)
            .frame(width: 44, height: 44)
            .background(Color(.secondarySystemFill), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }
}

/// Main reply tool calls: each edit is a card of its own with its diff (EditBlock), and the calls around
/// edits make quiet one-line groups (CallGroup), as the terminal draws them.
struct ToolBlock: View {
    let rows: [ToolRow]
    let settled: Bool
    let live: Bool   // the reply is still coming in: its lines fade in as they change; history draws whole
    let chatID: String

    var body: some View {
        let groups = ToolRow.groups(rows)
        VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(groups.enumerated()), id: \.element.first!.id) { index, group in
                if group[0].isEdit {
                    EditBlock(row: group[0], live: live)
                } else {
                    CallGroup(rows: group, settled: settled || index < groups.count - 1, live: live, chatID: chatID)
                }
            }
        }
    }
}

/// An edit as Claude Code shows one, in the app's own clothes: the file and its `+3 −1` on one line
/// (the words scanning while it runs), then the changed lines on a rounded card, numbered, removals on
/// red and additions on green, scrolling sideways for long lines. Past a dozen lines a tap shows the rest.
private struct EditBlock: View {
    let row: ToolRow
    let live: Bool
    @State private var full = false
    @State private var cardWidth: CGFloat = 0
    @State private var near = false
    @Environment(\.theme) private var theme
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.displayScale) private var scale
    static let shown = 12
    private var shown: Int { Self.shown }

    var body: some View {
        if !near, let height = farHeight {
            // Far off screen, a finished edit is only its exact height until it comes within a screen of view: a reply
            // with a couple of hundred edits laid every one out, header and card, on each switch into its chat.
            Color.clear
                .frame(height: height)
                .background { nearing }
                .accessibilityElement()
                .accessibilityLabel(row.isError ? "Couldn't edit \(row.subject)" : "Edited \(row.subject)")
        } else {
            VStack(alignment: .leading, spacing: 8) {
                EditHeader(row: row, live: live)
                if row.done && !row.isError && !row.diff.isEmpty {
                    card
                        .transition(.opacity)
                }
            }
            .animation(.snappy, value: row.done)
            .padding(.vertical, 4)
            // Drawn while it ran, it stays drawn: standing in for it the moment it finished made its line anew, and
            // the words couldn't turn into the finished ones.
            .onAppear { if !row.done { near = true } }
            .accessibilityElement(children: .combine)
            #if DEBUG
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { drawn in
                if let far = farHeight, abs(far - drawn) > 0.5 { print("PERF edit height off: drawn \(drawn), standing in \(far)") }
            }
            #endif
        }
    }

    /// Turns `near` on, for good, once the block is within a screen of view.
    private var nearing: some View {
        Color.clear
            .padding(.vertical, -800)
            .onScrollVisibilityChange(threshold: 0.01) { if $0 { near = true } }
    }

    /// The drawn block's height, worked out without drawing it: the header and the "Show all" row are one line each,
    /// measured once by EditMetricsProbe, and the card's rows are a fixed pitch. Nil while it can't be known (still
    /// running, or not measured yet), and then it's drawn.
    private var farHeight: CGFloat? {
        guard row.done, !full, let header = EditMetrics.header[typeSize] else { return nil }
        guard !row.isError, !row.diff.isEmpty else { return 4 + header + 4 }
        guard let showAll = EditMetrics.showAll[typeSize] else { return nil }
        var rows: [Bool] = []   // true for a line, false for the gap between hunks; up to the card's cut
        for (i, hunk) in row.diff.enumerated() where rows.count < shown {
            if i > 0 { rows.append(false) }
            rows += Array(repeating: true, count: min(hunk.lines.count, max(0, shown - rows.count)))
        }
        let total = row.diff.reduce(0) { $0 + $1.lines.count } + row.diff.count - 1
        let sheet = DiffSheet.height(lines: rows.count, gaps: rows.filter { !$0 }.count, typeSize: typeSize, scale: scale)
        return 4 + header + 8 + sheet + (total > rows.count ? showAll : 0) + 4
    }

    private var card: some View {
        let lines = row.diffLines
        let cut = full ? lines : Array(lines.prefix(shown))
        let width = max(lines.compactMap { $0?.number.map { String($0).count } }.max() ?? 0, 1)
        let sheet = DiffSheet(lines: cut, numberWidth: CGFloat(width) * 7.5 + 4, minWidth: cardWidth, drawn: near)
        return VStack(alignment: .leading, spacing: 0) {
            if near {
                ScrollView(.horizontal, showsIndicators: false) { sheet }
                    .noScrollEdges()  // iOS 26's soft edge rounded off the rows' leading ends
                    .drawerSwipeGuard()  // a sideways swipe here scrolls the diff, not the chats drawer out
            } else {
                sheet
            }
            if lines.count > cut.count || full && lines.count > shown {
                Button {
                    withAnimation(.snappy) { full.toggle() }
                } label: {
                    ShowAllLabel(text: full ? "Show less" : "Show all \(lines.count) lines")
                }
                .buttonStyle(.plain)
                .background(Color(.quaternarySystemFill))
            }
        }
        .font(.system(.caption, design: .monospaced))
        .background(theme.surfaceColor, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Color(.separator).opacity(0.4), lineWidth: 0.5))
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { cardWidth = $0 }
        // Before EditMetricsProbe has measured, the block itself is drawn but its card stays blank at its drawn
        // size until it comes within a screen of view.
        .background { if !near { nearing } }
    }
}

/// An edit's one line: the file and its `+3 −1`, the words scanning while it runs.
private struct EditHeader: View {
    let row: ToolRow
    let live: Bool

    private var file: String { row.subject.isEmpty ? "file" : row.subject }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: row.isError ? "exclamationmark.circle" : row.name == "Write" && row.removals == 0 && row.done ? "doc.badge.plus" : "pencil")
                .foregroundStyle(row.isError ? Color.red : Color.secondary)
                .contentTransition(.symbolEffect(.replace))
                .frame(width: 18)
            ScanText(text: row.isError ? "Couldn't edit \(file)" : row.done ? "\(row.name == "Write" && row.removals == 0 ? "Wrote" : "Edited") \(file)" : "\(row.doing) \(file)",
                     scanning: !row.done, live: live)
                .foregroundStyle(row.isError ? Color.red : Color.secondary)
            Spacer(minLength: 8)
            if row.done && !row.diff.isEmpty {
                HStack(spacing: 6) {
                    if row.additions > 0 { Text("+\(row.additions)").foregroundStyle(.green) }
                    if row.removals > 0 { Text("−\(row.removals)").foregroundStyle(.red) }
                }
                .font(.system(.caption, design: .monospaced).weight(.medium))
            }
        }
        .themeFont(.subheadline)
    }
}

/// The row under a long edit's card that shows the rest of it.
private struct ShowAllLabel: View {
    let text: String

    var body: some View {
        Text(text)
            .themeFont(.footnote)
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 8)
    }
}

/// The heights of an edit's header and "Show all" row per text size, measured off a hidden sample: both are always
/// one line, so a far-off edit can stand in at its exact height without being drawn.
@MainActor enum EditMetrics {
    static var header: [DynamicTypeSize: CGFloat] = [:]
    static var showAll: [DynamicTypeSize: CGFloat] = [:]
}

/// Lays out a sample header and "Show all" row, unseen, and notes their heights in EditMetrics. Mounted behind the
/// transcript, so it has measured before any history lands.
struct EditMetricsProbe: View {
    @Environment(\.dynamicTypeSize) private var typeSize

    private static let sample: ToolRow = {
        var row = ToolRow(id: "probe", at: 0)
        row.apply(["name": "Edit", "detail": "file.swift", "done": true,
                   "diff": [["old": 1, "new": 1, "lines": ["-old", "+new"]]]])
        return row
    }()

    var body: some View {
        VStack(spacing: 0) {
            EditHeader(row: Self.sample, live: false)
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { EditMetrics.header[typeSize] = $0 }
            ShowAllLabel(text: "Show all 99 lines")
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { EditMetrics.showAll[typeSize] = $0 }
        }
        .hidden()
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// An edit card's lines, drawn in one Canvas: number, sign and text on each, a red or green tint the width of the
/// card behind removals and additions, `⋯` between hunks. Laid out as views it was three texts and a tinted row per
/// line, and a long edit-heavy reply holds a couple of hundred cards: switching into one stalled for seconds.
/// Rows are a fixed pitch since a diff line never wraps (the card scrolls sideways instead).
private struct DiffSheet: View {
    let lines: [DiffLine?]
    let numberWidth: CGFloat
    /// The card's own width: every row's tint spans at least that, or the longest line.
    let minWidth: CGFloat
    /// False while the card is far off screen: only its height is taken, nothing is measured or drawn.
    var drawn = true
    @Environment(\.displayScale) private var scale
    @Environment(\.dynamicTypeSize) private var typeSize

    private static let font = Font.system(.caption, design: .monospaced)
    private static let leading: CGFloat = 6
    private static let signWidth: CGFloat = 18
    private static let trailing: CGFloat = 12

    /// The UIKit twin of `font` per text size, made once: building a UIFont costs far more than a card's whole
    /// layout, and asked for on every row it made the cards slower than the views they replaced.
    @MainActor private static var uiFonts: [DynamicTypeSize: UIFont] = [:]
    @MainActor private static func uiFont(_ typeSize: DynamicTypeSize) -> UIFont {
        if let hit = uiFonts[typeSize] { return hit }
        let size = UIFont.preferredFont(forTextStyle: .caption1, compatibleWith: UITraitCollection(preferredContentSizeCategory: UIContentSizeCategory(typeSize))).pointSize
        let made = UIFont.monospacedSystemFont(ofSize: size, weight: .regular)
        uiFonts[typeSize] = made
        return made
    }
    private var uiFont: UIFont { Self.uiFont(typeSize) }

    /// One line's height as a Text would take it, on whole pixels; a row adds 1.5 above and below, the gap between
    /// hunks 2.
    @MainActor private static func lineHeight(_ typeSize: DynamicTypeSize, scale: CGFloat) -> CGFloat {
        (uiFont(typeSize).lineHeight * scale).rounded(.up) / scale
    }
    private var lineHeight: CGFloat { Self.lineHeight(typeSize, scale: scale) }

    /// The sheet's height for so many lines and gaps between hunks, for a far-off edit standing in undrawn.
    @MainActor static func height(lines: Int, gaps: Int, typeSize: DynamicTypeSize, scale: CGFloat) -> CGFloat {
        let line = lineHeight(typeSize, scale: scale)
        return CGFloat(lines - gaps) * (line + 3) + CGFloat(gaps) * (line + 4)
    }

    // Sized from inside the body only: read from the card, the environment above isn't installed yet, and every
    // read logs a runtime fault with a backtrace (that alone cost seconds on a long reply).
    private var height: CGFloat {
        Self.height(lines: lines.count, gaps: lines.filter { $0 == nil }.count, typeSize: typeSize, scale: scale)
    }

    /// The longest line, so the card scrolls sideways as far as it needs.
    private var width: CGFloat {
        let font = uiFont
        let longest = lines.lazy.compactMap { $0 }.map { ($0.text as NSString).size(withAttributes: [.font: font]).width }.max() ?? 0
        return Self.leading + numberWidth + Self.signWidth + longest.rounded(.up) + Self.trailing
    }

    var body: some View {
        if drawn {
            canvas
        } else {
            Color.clear.frame(height: height)
        }
    }

    private var canvas: some View {
        let pitch = lineHeight
        return Canvas { ctx, size in
            var y: CGFloat = 0
            for line in lines {
                let row = pitch + (line == nil ? 4 : 3)
                let middle = y + row / 2
                if let line {
                    let tint: Color = line.sign == "-" ? .red : line.sign == "+" ? .green : .clear
                    if tint != .clear {
                        ctx.fill(Path(CGRect(x: 0, y: y, width: size.width, height: row)), with: .color(tint.opacity(0.16)))
                    }
                    if let number = line.number {
                        ctx.draw(Text(String(number)).font(Self.font).foregroundStyle(.tertiary),
                                 at: CGPoint(x: Self.leading + numberWidth, y: middle), anchor: .trailing)
                    }
                    if line.sign != " " {
                        ctx.draw(Text(String(line.sign)).font(Self.font).foregroundStyle(tint),
                                 at: CGPoint(x: Self.leading + numberWidth + Self.signWidth / 2, y: middle), anchor: .center)
                    }
                    if !line.text.isEmpty {
                        ctx.draw(Text(line.text).font(Self.font).foregroundStyle(line.sign == " " ? Color.secondary : Color.primary),
                                 at: CGPoint(x: Self.leading + numberWidth + Self.signWidth, y: middle), anchor: .leading)
                    }
                } else {
                    ctx.draw(Text("⋯").font(Self.font).foregroundStyle(.tertiary), at: CGPoint(x: 10, y: middle), anchor: .leading)
                }
                y += row
            }
        }
        .frame(width: max(width, minWidth), height: height)
        .accessibilityElement()
        .accessibilityLabel(lines.compactMap { $0.map { "\($0.sign == "-" ? "removed " : $0.sign == "+" ? "added " : "")\($0.text)" } }
            .joined(separator: "\n"))
    }
}

/// Calls with no prose or edit between them, as the terminal draws them: while the group is going it is one
/// quiet line, the tool's symbol and what it is doing ("Reading ChatView.swift"), with a light scan across the
/// words; each new call swaps the symbol and its words come in over the last ones' (see ScanText). Once something
/// follows, or the reply is done, the line settles into the group's total. A tap, live or settled, opens the calls
/// in a sheet (ToolCallsSheet), as the Claude app does: each call on a line, and a tap on one shows what it was
/// called with and what came back.
private struct CallGroup: View {
    let rows: [ToolRow]
    let settled: Bool
    let live: Bool
    /// Passed in, not read off an observed client: a long reply has dozens of these, and each would redraw on every
    /// streamed token of every chat.
    let chatID: String
    @State private var sheet: ToolCallsSheet.Opened?

    private var folded: Bool { settled && rows.allSatisfy(\.done) }
    private var failed: Bool { rows.contains(where: \.isError) }

    var body: some View {
        header
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.vertical, 4)
            .sheet(item: $sheet) { ToolCallsSheet(opened: $0) }
    }

    private var header: some View {
        let latest = rows.last
        let symbol = folded ? (failed ? "exclamationmark.circle" : "checkmark.circle") : latest?.symbol ?? "gearshape"
        // A tap, not a Button: a Button still fires when a slide that started on it lifts, so a pull on the
        // chats drawer from this line opened the sheet. A tap gives up once the finger moves.
        return HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: symbol)
                    .foregroundStyle(folded && failed ? Color.red : Color.secondary)
                    .contentTransition(.symbolEffect(.replace))
                    .frame(width: 18)
                ScanText(text: folded ? ToolRow.summary(rows) : latest.map(\.live) ?? "",
                         scanning: !folded && latest?.waitsOnUser != true, live: live)
                Image(systemName: "chevron.right")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.tertiary)
        }
        .themeFont(.subheadline)
        .foregroundStyle(.secondary)
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .onTapGesture { openSheet() }
        .animation(.snappy, value: folded ? "total" : latest?.id)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
        .accessibilityLabel(folded ? ToolRow.summary(rows) : latest.map(\.live) ?? "")
        .accessibilityHint("Shows every call")
        .accessibilityAction { openSheet() }
    }

    private func openSheet() {
        guard let first = rows.first else { return }
        sheet = ToolCallsSheet.Opened(firstID: first.id, chatID: chatID, rows: rows)
    }
}

/// A group's calls in a sheet, as the Claude app shows them: half height first, pulled up to full; each call on a
/// line threaded to the next, a failed one in red with a warning, and a tap pushes its page (ToolCallPage), with a
/// swipe back. It follows the reply while it runs: the calls are looked up again on every update.
private struct ToolCallsSheet: View {
    struct Opened: Identifiable {
        let firstID: String
        let chatID: String
        let rows: [ToolRow]   // as they were on the tap, for when the chat no longer has them
        var id: String { firstID }
    }

    let opened: Opened
    @EnvironmentObject private var client: VisionClient
    @Environment(\.dismiss) private var dismiss

    /// The group as it is now: the calls that sit where its first one does, cut at edits as the chat cuts them,
    /// so a call that starts while the sheet is up joins it.
    static func rows(_ opened: Opened, in client: VisionClient) -> [ToolRow] {
        for message in (client.transcripts[opened.chatID] ?? []).reversed() {
            guard let first = message.tools.first(where: { $0.id == opened.firstID }) else { continue }
            let run = message.tools.filter { $0.at == first.at }
            return ToolRow.groups(run).first { $0.contains { $0.id == opened.firstID } } ?? opened.rows
        }
        return opened.rows
    }

    var body: some View {
        let rows = Self.rows(opened, in: client)
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(rows.enumerated()), id: \.element.id) { index, row in
                        NavigationLink(value: row.id) {
                            ToolCallLine(row: row, last: index == rows.count - 1)
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 8)
            }
            .navigationTitle(rows.allSatisfy(\.done) ? ToolRow.summary(rows) : rows.last?.live ?? "Working")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { Image(systemName: "xmark") }
                        .accessibilityLabel("Close")
                }
            }
            .navigationDestination(for: String.self) { ToolCallPage(opened: opened, id: $0) }
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Color(.secondarySystemBackground))   // solid, as Claude's is: the glass let the chat wash it out
    }
}

/// One call in the sheet: its symbol on a thread down to the next call's, what it did, and its detail under that.
private struct ToolCallLine: View {
    let row: ToolRow
    let last: Bool

    var body: some View {
        HStack(alignment: .top, spacing: 14) {
            VStack(spacing: 4) {
                Image(systemName: row.symbol)
                    .foregroundStyle(row.isError ? Color.red : Color.secondary)
                    .frame(width: 24, height: 24)
                if !last {
                    Rectangle()
                        .fill(Color(.separator))
                        .frame(width: 1)
                        .frame(maxHeight: .infinity)
                }
            }
            .padding(.top, 12)
            VStack(alignment: .leading, spacing: 2) {
                ScanText(text: row.done ? row.did : row.doing, scanning: !row.done && !row.waitsOnUser, live: false)
                    .foregroundStyle(row.isError ? Color.red : Color.primary)
                if !row.detail.isEmpty {
                    Text(row.detail)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                if !row.done, let latest = row.output.split(whereSeparator: \.isNewline).last {
                    Text(String(latest))
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                }
            }
            .padding(.vertical, 12)
            Spacer(minLength: 0)
            if row.isError {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundStyle(.red)
                    .padding(.top, 14)
            }
        }
        .themeFont(.body)
        .frame(maxWidth: .infinity, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityHint("Shows what it ran and what came back")
    }
}

/// One call's page: what it was called with, field by field (a command in code colours), then what came back.
private struct ToolCallPage: View {
    let opened: ToolCallsSheet.Opened
    let id: String
    @EnvironmentObject private var client: VisionClient

    private let mono = Font.system(.subheadline, design: .monospaced)

    var body: some View {
        let row = ToolCallsSheet.rows(opened, in: client).first { $0.id == id } ?? ToolRow(id: id, at: 0)
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                // A machine from before the call page sends no input: its one-line detail stands in.
                if row.input.isEmpty && !row.detail.isEmpty {
                    field("Detail") { Text(row.detail) }
                }
                ForEach(row.input, id: \.key) { item in
                    field(item.label) {
                        if item.isCode { Text(ShellColours.attributed(item.value)).font(mono) } else { Text(item.value) }
                    }
                }
                field("Output") {
                    if row.done || !row.output.isEmpty {
                        Text(row.output.isEmpty ? "(no output)" : row.output)
                            .font(mono)
                            .foregroundStyle(row.isError ? Color.red : Color.primary)
                    } else {
                        ScanText(text: "Running…", scanning: true, live: false)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .padding(20)
        }
        .navigationTitle(row.name.isEmpty ? "Tool" : row.name)
        .navigationBarTitleDisplayMode(.inline)
    }

    private func field<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .themeFont(.subheadline, weight: .medium)
                .foregroundStyle(.secondary)
            content()
                .themeFont(.body)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(14)
                .background(Color(.tertiarySystemFill), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Color(.separator).opacity(0.6), lineWidth: 0.5))
        }
    }
}

/// A shell command in code colours, as the Claude app draws one: quoted strings green, the word in command
/// position (the start, and after `&&`, `||`, `|` or `;`) amber, the operators between them dimmed.
private enum ShellColours {
    static func attributed(_ command: String) -> AttributedString {
        var out = AttributedString()
        var commandNext = true
        var i = command.startIndex

        func add(_ s: Substring, _ color: Color?) {
            var part = AttributedString(String(s))
            if let color { part.foregroundColor = color }
            out += part
        }

        while i < command.endIndex {
            let c = command[i]
            var j = command.index(after: i)
            if c == "'" || c == "\"" {
                while j < command.endIndex && command[j] != c {
                    let escaped = c == "\"" && command[j] == "\\"
                    j = command.index(j, offsetBy: escaped ? 2 : 1, limitedBy: command.endIndex) ?? command.endIndex
                }
                if j < command.endIndex { j = command.index(after: j) }
                add(command[i..<j], .green)
                commandNext = false
            } else if "&|;".contains(c) {
                while j < command.endIndex && "&|;".contains(command[j]) { j = command.index(after: j) }
                add(command[i..<j], .secondary)
                commandNext = true
            } else if c.isWhitespace {
                while j < command.endIndex && command[j].isWhitespace { j = command.index(after: j) }
                add(command[i..<j], nil)
            } else {
                // A word runs to a space, a quote or an operator; the `&` of a redirect (`2>&1`) is the word's own.
                while j < command.endIndex {
                    let ch = command[j]
                    if ch.isWhitespace || "'\";|".contains(ch) { break }
                    if ch == "&" && !"<>".contains(command[command.index(before: j)]) { break }
                    j = command.index(after: j)
                }
                let word = command[i..<j]
                let assignment = word.contains("=") && !word.hasPrefix("-")
                add(word, commandNext && !assignment ? .orange : nil)
                if !assignment { commandNext = false }   // `FOO=1 make`: the command is the word after
            }
            i = j
        }
        return out
    }
}

/// One line that fades in a character at a time, left to right, when it appears, and while `scanning`
/// has a soft band of light sweep across it, the way a system "thinking" label does. When its words change for
/// ones that start or end the same ("Editing main.ts", then "Edited main.ts") the letters they share slide to their
/// new places and only the others change; quite different words fade in afresh. A project thread's activity line
/// wears it too (ThreadViews.swift).
struct ScanText: View {
    let text: String
    let scanning: Bool
    private let live: Bool
    /// Both motions run from one whole number to the next, `…Goal` being the one they are on their way to: a change
    /// landing in the middle of a motion starts the next from there.
    @State private var reveal = 0.0
    @State private var revealGoal: Double
    @State private var slide = 0.0
    @State private var slideGoal = 0.0
    @State private var trail = GlyphTrail()
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// `live`: the line belongs to a reply still coming in, so it fades in; a line from history draws whole,
    /// as a thread opening with dozens of them fading at once looked ghostly and cost the drawer its frames.
    init(text: String, scanning: Bool, live: Bool) {
        self.text = text
        self.scanning = scanning
        self.live = live
        _revealGoal = State(initialValue: live ? 1 : 0)
    }

    /// The line's width, for the band's travel.
    @State private var width: CGFloat = 0

    var body: some View {
        let line = Text(text)
            .lineLimit(1)
            .truncationMode(.middle)
            .textRenderer(LineRenderer(text: text, trail: trail, reveal: reveal, revealGoal: revealGoal,
                                       slide: slide, slideGoal: slideGoal))
            // New words take their place at once and the renderer does the rest: in the block's own animation SwiftUI
            // fades the old words out behind the sliding ones.
            .animation(nil, value: text)
        // Scanning, the line sits at 55% and the band brings it up to full as it passes: the line again, seen
        // through a soft band the GPU slides across it. The glyphs are drawn once. Drawn afresh every frame with the
        // band worked into them (a text renderer), the sweep kept the main thread a fifth busy for as long as a
        // tool ran, and took frames off whatever else moved meanwhile, the drawer most of all.
        // Side by side, not one over the other: offered the line's own width, the copy of a name cut short was cut
        // again, at another letter.
        ZStack(alignment: .leading) {
            line
                .animation(.easeOut(duration: 0.3)) { $0.opacity(scanning ? 0.55 : 1) }
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
            // Made anew for each width: a sweep under way doesn't take up a new one. Gone at once: fading out, it
            // kept the old words in sight behind the new.
            if scanning, width > 0 { ScanBand(line: line, width: width).id(width).transition(.identity) }
        }
        .onAppear {
            if reveal < revealGoal { withAnimation(.easeOut(duration: 0.45)) { reveal = revealGoal } }
        }
        .onChange(of: text) { old, new in
            if SharedEnds(old, new).worthKeeping, !reduceMotion {
                slideGoal += 1
                withAnimation(.smooth(duration: 0.4)) { slide = slideGoal }
            } else if live {
                revealGoal += 1
                withAnimation(.easeOut(duration: 0.45)) { reveal = revealGoal }
            }
        }
    }
}

/// ScanText's band of light, sweeping from the moment it is there.
private struct ScanBand<Line: View>: View {
    let line: Line
    let width: CGFloat
    @State private var sweep = 0.0

    var body: some View {
        let band = 0.22 * width   // the scan's half-width
        line.mask(alignment: .leading) {
            // The band's profile: the square of a ramp to its middle, in four steps.
            LinearGradient(stops: [.init(color: .clear, location: 0), .init(color: .white.opacity(0.25), location: 0.25),
                                   .init(color: .white, location: 0.5), .init(color: .white.opacity(0.25), location: 0.75),
                                   .init(color: .clear, location: 1)],
                           startPoint: .leading, endPoint: .trailing)
                .frame(width: 2 * band)
                .offset(x: -2 * band + sweep * (width + 2 * band))
        }
        .onAppear { withAnimation(.linear(duration: 1.6).repeatForever(autoreverses: false)) { sweep = 1 } }
    }
}

/// How much two lines share at their start and, past that, at their end, counted as a text layout counts (UTF-16).
private struct SharedEnds {
    private let head: Int
    private let tail: Int
    private let old: Int
    private let new: Int

    init(_ old: String, _ new: String) {
        let a = Array(old.utf16), b = Array(new.utf16), short = min(a.count, b.count)
        var head = 0, tail = 0
        while head < short, a[head] == b[head] { head += 1 }
        while tail < short - head, a[a.count - 1 - tail] == b[b.count - 1 - tail] { tail += 1 }
        (self.head, self.tail, self.old, self.new) = (head, tail, a.count, b.count)
    }

    /// Enough in common that it reads as the same line changing. A letter or two is chance.
    var worthKeeping: Bool { head + tail >= 4 }

    /// Where the new line's letter stood in the old one; nil for one that wasn't there.
    func before(_ place: Int) -> Int? {
        place < head ? place : place >= new - tail ? place - new + old : nil
    }
}

/// Where a ScanText's glyphs were when it last drew, and the same for the words before those: what its letters slide
/// from. Written as it draws, which may be off the main thread.
private final class GlyphTrail: Sendable {
    /// The glyphs by the place in the text each stands for: one cut short in the middle has a gap there.
    struct Line {
        var text = ""
        var glyphs: [Int: Text.Layout.RunSlice] = [:]
        var width: CGFloat { glyphs.values.map(\.typographicBounds.rect.maxX).max() ?? 0 }
    }

    private let lines = OSAllocatedUnfairLock(uncheckedState: (now: Line(), before: Line(), cut: false))

    /// Called as a line is laid out: notes whether words not drawn yet will be cut short in the room they get.
    func fit(_ text: String, in width: CGFloat, whole: () -> CGFloat) {
        guard lines.withLockUnchecked({ !$0.now.text.isEmpty && $0.now.text != text }) else { return }
        let cut = whole() > width
        lines.withLockUnchecked { $0.cut = cut }
    }

    /// The room the last words' letters need to leave in, past the line's end. None for words cut short: a Text is laid
    /// out in the room it draws in, so they would run on into it.
    func room(after text: String) -> CGFloat {
        lines.withLockUnchecked { $0.cut ? 0 : ($0.now.text == text ? $0.before : $0.now).width }
    }

    /// Notes the line as it is now and gives back the one before it.
    func draw(_ text: String, _ glyphs: [Int: Text.Layout.RunSlice]) -> Line {
        lines.withLockUnchecked { lines in
            if lines.now.text != text { lines.before = lines.now }
            lines.now = Line(text: text, glyphs: glyphs)
            return lines.before
        }
    }
}

/// Draws a ScanText a glyph at a time: fading in left to right, or sliding over from where the last words had them.
private struct LineRenderer: TextRenderer, Animatable {
    let text: String
    let trail: GlyphTrail
    var reveal: Double
    let revealGoal: Double
    var slide: Double
    let slideGoal: Double

    var animatableData: AnimatablePair<Double, Double> {
        get { AnimatablePair(reveal, slide) }
        set { (reveal, slide) = (newValue.first, newValue.second) }
    }

    var displayPadding: EdgeInsets {
        slide < slideGoal ? EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: trail.room(after: text)) : EdgeInsets()
    }

    func sizeThatFits(proposal: ProposedViewSize, text line: TextProxy) -> CGSize {
        if let width = proposal.width, width > 0, width < .infinity {
            trail.fit(text, in: width) { line.sizeThatFits(.unspecified).width }
        }
        return line.sizeThatFits(proposal)
    }

    func draw(layout: Text.Layout, in ctx: inout GraphicsContext) {
        let glyphs = layout.flatMap { $0 }.flatMap { $0 }
        let first = glyphs.first?.characterIndices.first
        let placed = Dictionary(glyphs.compactMap { glyph in
            glyph.characterIndices.first.flatMap { at in first.map { ($0.distance(to: at), glyph) } }
        }, uniquingKeysWith: { one, _ in one })
        let before = trail.draw(text, placed)
        let moved = 1 - (slideGoal - slide)
        if moved < 1, !before.glyphs.isEmpty {
            drawSliding(placed, from: before, moved: max(0, moved), in: ctx)
            return
        }
        let shown = 1 - (revealGoal - reveal)
        let count = Double(max(glyphs.count, 1))
        let spread = 0.35  // of the fade-in, how long one glyph takes to come up
        for (i, glyph) in glyphs.enumerated() {
            let start = Double(i) / count * (1 - spread)
            var copy = ctx
            copy.opacity = min(max((shown - start) / spread, 0), 1)
            copy.draw(glyph)
        }
    }

    /// The letters both lines have slide across, the last words' others blur out and the new ones blur in.
    private func drawSliding(_ glyphs: [Int: Text.Layout.RunSlice], from before: GlyphTrail.Line, moved: Double, in ctx: GraphicsContext) {
        let same = SharedEnds(before.text, text)
        let leaving = min(moved / 0.45, 1), coming = min(max((moved - 0.25) / 0.6, 0), 1)
        var left = before.glyphs
        for (place, glyph) in glyphs {
            guard let was = same.before(place).flatMap({ left.removeValue(forKey: $0) }) else {
                drawBlurred(glyph, coming, in: ctx)
                continue
            }
            var copy = ctx
            copy.translateBy(x: (was.typographicBounds.rect.minX - glyph.typographicBounds.rect.minX) * (1 - moved), y: 0)
            copy.draw(glyph)
        }
        if leaving < 1 {
            for glyph in left.values { drawBlurred(glyph, 1 - leaving, in: ctx) }
        }
    }

    private func drawBlurred(_ glyph: Text.Layout.RunSlice, _ shown: Double, in ctx: GraphicsContext) {
        var copy = ctx
        copy.opacity = shown
        if shown < 1 { copy.addFilter(.blur(radius: 3 * (1 - shown))) }
        copy.draw(glyph)
    }
}

/// A picture from a reply, fetched from the machine; tap for the full-screen viewer.
struct ReplyImage: View {
    let path: String
    let caption: String
    /// Held, not observed, as the bubble holds it.
    let client: VisionClient
    let open: (UIImage) -> Void
    @State private var image: UIImage?
    @State private var failed = false

    init(path: String, caption: String, client: VisionClient, open: @escaping (UIImage) -> Void) {
        self.path = path
        self.caption = caption
        self.client = client
        self.open = open
        // One already in memory is drawn in the first frame, not a frame of placeholder first.
        _image = State(initialValue: client.cachedReplyImage(path: path))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let image {
                Image(uiImage: image)
                    .resizable()
                    .scaledToFit()
                    .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .frame(maxHeight: 440, alignment: .leading)
                    .contentShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .onTapGesture { open(image) }
                    .accessibilityAddTraits(.isButton)
                    .accessibilityLabel(caption.isEmpty ? "Picture, tap to preview" : "\(caption), tap to preview")
            } else if failed {
                FileChip(name: (path as NSString).lastPathComponent)
            } else if let size = client.replyImageSize(path: path) {
                // Fetched before: the picture's own room, laid out as the picture is, so its arrival moves nothing.
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .fill(Color(.tertiarySystemFill))
                    .aspectRatio(size, contentMode: .fit)
                    .overlay { ProgressView() }
                    .frame(maxHeight: 440, alignment: .leading)
            } else {
                RoundedRectangle(cornerRadius: 16, style: .continuous)
                    .fill(Color(.tertiarySystemFill))
                    .frame(height: 200)
                    .overlay { ProgressView() }
            }
            if !caption.isEmpty {
                Text(caption)
                    .themeFont(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .task(id: path) {
            image = await client.replyImage(path: path)
            failed = image == nil
        }
    }
}

/// A plan the reply proposed, set apart from the prose around it: a card edged in plan mode's green.
private struct PlanBlock: View {
    let text: String
    let streaming: Bool

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 16, style: .continuous)
        VStack(alignment: .leading, spacing: 8) {
            Label("Plan", systemImage: "list.bullet.clipboard")
                .themeFont(.subheadline, weight: .semibold)
                .foregroundStyle(Color.green)
            ReplyMarkdown(text: text, streaming: streaming, selectable: true)
                .themeFont(.body)
                .lineSpacing(5)
                .selectable(!streaming)
                .foregroundStyle(Color.primary)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.green.opacity(0.07), in: shape)
        .overlay(shape.strokeBorder(Color.green.opacity(0.35), lineWidth: 1))
        .padding(.vertical, 4)
    }
}

/// A settled question form inside a reply, as the terminal prints it: a headline, then one
/// dim "question → answer" line per question (the options offered, when it was declined).
private struct AnsweredBlock: View {
    let form: AnsweredForm

    var body: some View {
        let plural = form.rows.count > 1 ? "s" : ""
        VStack(alignment: .leading, spacing: 4) {
            Text(form.declined ? "You declined to answer Vision's question\(plural)" : "You answered Vision's question\(plural):")
                .themeFont(.subheadline)
                .foregroundStyle(.primary)
            ForEach(Array(form.rows.enumerated()), id: \.offset) { _, row in
                Text(form.declined ? "\(row.question) (\(row.answer))" : "\(row.question) → \(row.answer)")
                    .themeFont(.subheadline)
                    .foregroundStyle(.secondary)
                    .padding(.leading, 12)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }
}

/// How a piece of work stands, as one mark: a ring turning while it is at it, which closes as it ends, fills green and
/// draws its own tick (red and a cross if it failed). Only an ending seen live is played; work that was over before it
/// came on screen is just its tick.
struct RingCheck: View {
    enum Mark { case working, done, failed }

    let mark: Mark
    /// Whose mark it is: one that ends as its row moves to another list, and so is drawn anew there, still closes.
    let id: String
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        // The symbol it stands in for, unseen, gives it its size and its baseline at every text size.
        Image(systemName: "checkmark.circle.fill")
            .hidden()
            .overlay { Ring(mark: mark, id: id, still: reduceMotion) }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(mark == .working ? "Working" : mark == .done ? "Done" : "Failed")
    }

    /// Turned, closed and drawn by Core Animation, so a dozen agents at work cost the app nothing a frame.
    private struct Ring: UIViewRepresentable {
        let mark: Mark
        let id: String
        let still: Bool

        func makeUIView(context: Context) -> RingView { RingView() }
        func updateUIView(_ view: RingView, context: Context) { view.show(mark, id: id, still: still) }
        static func dismantleUIView(_ view: RingView, coordinator: ()) { view.left() }
    }

    private final class RingView: UIView {
        /// When each was last drawn at work; still going counts as now.
        private static var atWork: [String: CFTimeInterval] = [:]

        private let ring = CALayer()
        private let track = CAShapeLayer(), arc = CAShapeLayer()
        private let disc = CAShapeLayer(), sign = CAShapeLayer()
        private var mark: Mark?
        private var id = ""
        private var still = false
        private var closing = false   // it ended just now, and that is still to be played
        private static let gap = 0.3  // how much of the ring the turning arc fills
        private static let turn = 0.9

        override init(frame: CGRect) {
            super.init(frame: frame)
            isUserInteractionEnabled = false
            for layer in [track, arc, sign] { layer.fillColor = nil; layer.lineCap = .round; layer.lineJoin = .round }
            ring.addSublayer(track)
            ring.addSublayer(arc)
            layer.addSublayer(ring)
            layer.addSublayer(disc)
            layer.addSublayer(sign)
            registerForTraitChanges([UITraitUserInterfaceStyle.self]) { (view: RingView, _: UITraitCollection) in view.setNeedsLayout() }
        }

        required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

        func show(_ mark: Mark, id: String, still: Bool) {
            guard mark != self.mark || id != self.id || still != self.still else { return }
            let now = CACurrentMediaTime()
            if mark == .working {
                Self.atWork[id] = .infinity
                closing = false
            } else if mark != self.mark || id != self.id {
                closing = Self.atWork[id].map { now - $0 < 1 } ?? false
                if closing { Self.atWork[id] = now }
            }
            (self.mark, self.id, self.still) = (mark, id, still)
            setNeedsLayout()
        }

        /// Off the screen for good: if it was at work, this is when it was last seen so.
        func left() {
            let now = CACurrentMediaTime()
            Self.atWork = Self.atWork.filter { now - $0.value < 1 }
            if mark == .working { Self.atWork[id] = now }
        }

        // Core Animation drops animations when the view leaves the window, so they are put back.
        override func didMoveToWindow() {
            super.didMoveToWindow()
            setNeedsLayout()
        }

        override func layoutSubviews() {
            super.layoutSubviews()
            let side = min(bounds.width, bounds.height)
            guard side > 0, let mark else { return }
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            let box = CGRect(x: 0, y: 0, width: side, height: side), line = side * 0.13
            for layer in [ring, track, arc, disc, sign] as [CALayer] {
                layer.bounds = box
                layer.position = layer.superlayer === ring ? CGPoint(x: side / 2, y: side / 2) : CGPoint(x: bounds.midX, y: bounds.midY)
            }
            let circle = UIBezierPath(arcCenter: CGPoint(x: side / 2, y: side / 2), radius: (side - line) / 2,
                                      startAngle: -.pi / 2, endAngle: 1.5 * .pi, clockwise: true).cgPath
            let working = mark == .working
            let tone = (working ? UIColor.systemCyan : mark == .done ? .systemGreen : .systemRed).resolvedColor(with: traitCollection)
            for layer in [track, arc] { layer.path = circle; layer.lineWidth = line }
            track.strokeColor = tone.withAlphaComponent(0.25).cgColor
            arc.strokeColor = tone.cgColor
            arc.strokeEnd = working ? Self.gap : 1
            disc.path = CGPath(ellipseIn: box, transform: nil)
            disc.fillColor = tone.cgColor
            disc.opacity = working ? 0 : 1
            let points: [[CGPoint]] = mark == .failed ? [[.init(x: 0.34, y: 0.34), .init(x: 0.66, y: 0.66)], [.init(x: 0.66, y: 0.34), .init(x: 0.34, y: 0.66)]]
                                                      : [[.init(x: 0.29, y: 0.53), .init(x: 0.44, y: 0.68), .init(x: 0.71, y: 0.35)]]
            let drawn = CGMutablePath()
            for stroke in points { drawn.addLines(between: stroke.map { CGPoint(x: $0.x * side, y: $0.y * side) }) }
            sign.path = drawn
            sign.lineWidth = side * 0.115
            sign.strokeColor = UIColor.white.cgColor
            sign.strokeEnd = working ? 0 : 1
            CATransaction.commit()
            guard window != nil else { return }
            if working { turn() } else if closing { close(tone) }
        }

        private func turn() {
            guard ring.animation(forKey: "turn") == nil else { return }
            for layer in [arc, disc, sign] { layer.removeAllAnimations() }
            let turn: CABasicAnimation
            if still {
                // Reduce Motion: it stays put and breathes.
                turn = CABasicAnimation(keyPath: "opacity")
                (turn.fromValue, turn.toValue, turn.autoreverses) = (1, 0.4, true)
            } else {
                turn = CABasicAnimation(keyPath: "transform.rotation.z")
                (turn.fromValue, turn.toValue) = (0, 2 * Double.pi)
                // By the clock, so one drawn anew carries on where it was and several turn as one.
                turn.timeOffset = CACurrentMediaTime().truncatingRemainder(dividingBy: Self.turn)
            }
            turn.duration = Self.turn
            turn.repeatCount = .infinity
            turn.isRemovedOnCompletion = false
            ring.add(turn, forKey: "turn")
        }

        /// The arc runs on until the ring is whole, the disc comes up inside it and the tick is drawn on that.
        private func close(_ tone: UIColor) {
            closing = false
            if still {
                ring.removeAllAnimations()
                let fade = CATransition()
                fade.duration = 0.25
                layer.add(fade, forKey: "fade")
                return
            }
            let now = layer.convertTime(CACurrentMediaTime(), from: nil)
            func play(_ layer: CALayer, _ path: String, from: Any, to: Any, at: Double, for duration: Double,
                      _ curve: CAMediaTimingFunctionName = .easeOut) {
                let move = CABasicAnimation(keyPath: path)
                (move.fromValue, move.toValue) = (from, to)
                (move.beginTime, move.duration, move.fillMode) = (now + at, duration, .backwards)
                move.timingFunction = CAMediaTimingFunction(name: curve)
                layer.add(move, forKey: path)
            }
            CATransaction.begin()
            CATransaction.setCompletionBlock { [weak self] in if self?.mark != .working { self?.ring.removeAllAnimations() } }
            if ring.animation(forKey: "turn") == nil { turn() }   // drawn anew on another list: the last of its turn
            let cyan = UIColor.systemCyan.resolvedColor(with: traitCollection)
            play(arc, "strokeEnd", from: Self.gap, to: 1, at: 0, for: 0.3, .easeInEaseOut)
            play(arc, "strokeColor", from: cyan.cgColor, to: tone.cgColor, at: 0.1, for: 0.2)
            play(disc, "opacity", from: 0, to: 1, at: 0.26, for: 0.08)
            play(disc, "transform.scale", from: 0.3, to: 1, at: 0.26, for: 0.18)
            play(sign, "strokeEnd", from: 0, to: 1, at: 0.38, for: 0.24)
            let pop = CAKeyframeAnimation(keyPath: "transform.scale")
            (pop.values, pop.keyTimes) = ([1, 1.16, 1], [0, 0.4, 1])
            (pop.beginTime, pop.duration) = (now + 0.28, 0.36)
            pop.timingFunctions = [CAMediaTimingFunction(name: .easeOut), CAMediaTimingFunction(name: .easeInEaseOut)]
            layer.add(pop, forKey: "pop")
            CATransaction.commit()
        }
    }
}

/// Subagents a reply ran, two lines each: what it was asked, with a green tick or red cross and how long
/// it took, then the model, effort and tool count. Running ones sit here too, where they started, with a
/// turning ring, a live clock and a verb for what they're doing. More than three fold to one line; tap to open it.
private struct AgentBlock: View {
    let rows: [AgentRow]
    @EnvironmentObject private var client: VisionClient
    @State private var open = false
    @State private var selected: AgentRow?
    @State private var selectedChat = ""

    private var folded: Bool { rows.count > 3 && !open }

    var body: some View {
        if !rows.isEmpty { block }
    }

    private var block: some View {
        VStack(alignment: .leading, spacing: 2) {
            if folded {
                let failed = rows.filter { $0.done && $0.failed }.count
                let running = rows.filter { !$0.done }.count
                let state = running > 0 ? "\(running) running" : failed == 0 ? "all done" : "\(failed) failed"
                // Taps, not Buttons, as on CallGroup: a slide from here pulls the chats drawer and opens nothing.
                Label("\(rows.count) agents · \(state)", systemImage: "chevron.right")
                    .labelStyle(.titleAndIcon)
                    .themeFont(.subheadline)
                    .foregroundStyle(failed == 0 || running > 0 ? Color.secondary : Color.red)
                    .contentShape(Rectangle())
                    .onTapGesture { withAnimation(.snappy) { open = true } }
                    .accessibilityAddTraits(.isButton)
            } else {
                ForEach(rows) { row in
                    AgentLine(row: row)
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                        .contentShape(Rectangle())
                        .onTapGesture {
                            selectedChat = client.active?.id ?? ""
                            selected = row
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityAddTraits(.isButton)
                        .accessibilityHint("Open task, activity and result")
                }
                if open {
                    Button("Show less") { withAnimation(.snappy) { open = false } }
                        .themeFont(.footnote)
                        .foregroundStyle(.secondary)
                        .buttonStyle(.plain)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 4)
        .sheet(item: $selected) { row in
            AgentDetailView(initial: row, chatID: selectedChat)
        }
    }
}

private struct AgentDetailView: View {
    let initial: AgentRow
    let chatID: String
    @EnvironmentObject private var client: VisionClient
    @Environment(\.dismiss) private var dismiss

    // Resolve the row on every update so the sheet follows live frames and completion.
    private var row: AgentRow {
        for message in (client.transcripts[chatID] ?? []).reversed() {
            if let current = message.agents.first(where: { $0.id == initial.id }) { return current }
        }
        return client.liveAgents[chatID]?.first { $0.id == initial.id } ?? initial
    }

    var body: some View {
        let current = row
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    AgentLine(row: current)
                    if !current.done && client.connection != .online {
                        Text("Reconnecting. Activity will update when connected.")
                            .themeFont(.footnote)
                            .foregroundStyle(.secondary)
                    }
                    section("Task") {
                        Text(current.prompt.isEmpty ? current.label : current.prompt)
                            .textSelection(.enabled)
                    }
                    section("Activity") {
                        if current.steps.isEmpty {
                            Text(current.done ? "No activity was recorded for this agent." : "Waiting for activity…")
                                .foregroundStyle(.secondary)
                        } else {
                            LazyVStack(alignment: .leading, spacing: 16) {
                                ForEach(Array(current.steps.enumerated()), id: \.offset) { index, step in
                                    HStack(alignment: .top, spacing: 12) {
                                        Text("\(index + 1)")
                                            .monospacedDigit()
                                            .foregroundStyle(.tertiary)
                                            .frame(minWidth: 24, alignment: .trailing)
                                        VStack(alignment: .leading, spacing: 4) {
                                            Text(step.tool).bold()
                                            if !step.detail.isEmpty {
                                                Text(step.detail).foregroundStyle(.secondary)
                                            }
                                        }
                                        .textSelection(.enabled)
                                    }
                                }
                            }
                        }
                    }
                    if !current.summary.isEmpty || !current.details.isEmpty {
                        section("Result") {
                            if !current.summary.isEmpty { Text(current.summary).textSelection(.enabled) }
                            ForEach(Array(current.details.enumerated()), id: \.offset) { _, detail in
                                Text(detail).textSelection(.enabled)
                            }
                        }
                    } else if current.done {
                        Text("No result was recorded for this agent.")
                            .foregroundStyle(.secondary)
                    }
                }
                .themeFont(.subheadline)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(20)
            }
            .navigationTitle("Agent")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
        .presentationDragIndicator(.visible)
    }

    private func section<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title).themeFont(.headline)
            content()
        }
    }
}

/// Work that belongs to this chat, including agents that outlive a reply.
struct ChatCrewBar: View {
    let chatID: String
    @EnvironmentObject private var client: VisionClient
    @State private var open = false

    private var agents: [ChatCrewAgent] { client.crewAgents[chatID] ?? [] }
    private var running: Int { agents.filter { $0.state == "working" || $0.queued }.count }
    private var title: String {
        running > 0 ? "\(running) background agent\(running == 1 ? "" : "s")" : "Background agents"
    }

    var body: some View {
        Button { open = true } label: {
            HStack(spacing: 8) {
                Image(systemName: "sparkle").foregroundStyle(.cyan)
                Text(title).fixedSize()
                Text(agents.first(where: { $0.state == "working" })?.title ?? "")
                    .foregroundStyle(.secondary).lineLimit(1)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: "chevron.up").foregroundStyle(.tertiary)
            }
            .themeFont(.footnote, weight: .medium)
            .padding(.horizontal, 16).frame(minHeight: 38)
            .background(.regularMaterial, in: Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier("chat-crew-bar")
        .accessibilityHint("Shows background agent progress")
        .sheet(isPresented: $open) {
            NavigationStack {
                List(agents) { agent in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(agent.title).themeFont(.body, weight: .medium)
                        Text(agent.status).themeFont(.subheadline).foregroundStyle(.secondary)
                        if !agent.model.isEmpty { Text(agent.model).themeFont(.caption).foregroundStyle(.tertiary) }
                        if !agent.summary.isEmpty { Text(agent.summary).themeFont(.subheadline) }
                    }
                    .padding(.vertical, 4)
                }
                .navigationTitle("Background agents")
                .navigationBarTitleDisplayMode(.inline)
            }
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
        }
    }
}

/// Over the composer while a turn has agents at work, wherever in the chat their rows are: how many, how many are
/// done, and a tap for the list. Also a finished reply's other background work, as the computer words it.
struct AgentsBar: View {
    let rows: [AgentRow]
    let background: String
    let chatID: String
    @State private var open = false

    static func shows(_ rows: [AgentRow], background: String) -> Bool {
        !background.isEmpty || rows.contains { !$0.done }
    }

    private var running: Int { rows.filter { !$0.done }.count }
    private var ended: Int { rows.count - running }

    private var title: String {
        if running > 0 { return "\(running) agent\(running == 1 ? "" : "s") running" }
        if !rows.isEmpty, background.contains("agent") { return "Agents finished" }
        return background.replacingOccurrences(of: "…", with: "").capitalizedFirst
    }

    private var note: String {
        if running == 1, ended == 0 { return rows.first { !$0.done }?.label ?? "" }
        return ended > 0 && running > 0 ? "\(ended) done" : ""
    }

    var body: some View {
        Button { open = true } label: {
            HStack(spacing: 8) {
                Image(systemName: "sparkle")
                    .foregroundStyle(Color.cyan)
                    .symbolEffect(.pulse, options: .repeating)
                    .accessibilityHidden(true)
                Text(title).monospacedDigit().contentTransition(.numericText()).fixedSize()
                Text(note)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: "chevron.up")
                    .themeFont(.caption2, weight: .semibold)
                    .foregroundStyle(.tertiary)
                    .accessibilityHidden(true)
            }
            .themeFont(.footnote, weight: .medium)
            .padding(.horizontal, 16)
            .frame(minHeight: 38)
            .background(.regularMaterial, in: Capsule())
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .animation(.snappy, value: running)
        .accessibilityLabel([title, note].filter { !$0.isEmpty }.joined(separator: ", "))
        .accessibilityHint("Shows what each one is doing")
        .accessibilityIdentifier("agents-bar")
        .sheet(isPresented: $open) { AgentsSheet(chatID: chatID, last: rows) }
    }
}

private extension String {
    var capitalizedFirst: String { prefix(1).uppercased() + dropFirst() }
}

/// The turn's agents: the ones at work first, with what each is doing and a stop of its own, then the finished ones.
private struct AgentsSheet: View {
    let chatID: String
    let last: [AgentRow]   // as it opened: what it shows once the turn has ended and the live rows are gone
    @EnvironmentObject private var client: VisionClient
    @Environment(\.dismiss) private var dismiss
    @State private var selected: AgentRow?
    @State private var stopping: Set<String> = []
    @State private var confirming = false

    private var chat: ChatInfo? { client.chats.first { $0.id == chatID } }

    private var rows: [AgentRow] {
        if let live = client.liveAgents[chatID] { return live }
        // The turn is over: the rows as its bubbles have them now.
        let kept = (client.transcripts[chatID] ?? []).flatMap(\.agents)
        return last.map { row in kept.last { $0.id == row.id } ?? row }
    }

    var body: some View {
        let running = rows.filter { !$0.done }
        let ended = rows.filter(\.done)
        NavigationStack {
            List {
                if !running.isEmpty {
                    Section("Running") { ForEach(running) { line($0) } }
                }
                if !ended.isEmpty {
                    Section("Finished") { ForEach(ended) { line($0) } }
                }
                if rows.isEmpty {
                    Text(chat.map(\.background).flatMap { $0.isEmpty ? nil : $0 } ?? "Nothing running.")
                        .foregroundStyle(.secondary)
                }
                if chat?.busy == true, chat?.background.isEmpty == false {
                    Button("Stop everything", role: .destructive) { confirming = true }
                        .frame(maxWidth: .infinity)
                        .confirmationDialog("Stop everything still running?", isPresented: $confirming, titleVisibility: .visible) {
                            Button("Stop everything", role: .destructive) { client.stopAll(chat: chatID); dismiss() }
                        } message: {
                            Text("Work they haven't finished stays as it is.")
                        }
                }
            }
            .animation(.snappy, value: rows.map(\.done))
            .navigationTitle("Agents")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
            }
        }
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .sheet(item: $selected) { AgentDetailView(initial: $0, chatID: chatID) }
    }

    private func line(_ row: AgentRow) -> some View {
        HStack(spacing: 10) {
            AgentLine(row: row)
                .contentShape(Rectangle())
                .onTapGesture { selected = row }
                .accessibilityAddTraits(.isButton)
                .accessibilityHint("Open task, activity and result")
            if !row.done, row.canStop {
                Button {
                    stopping.insert(row.id)
                    client.stopAgent(row.id, chat: chatID)
                } label: {
                    Group {
                        if stopping.contains(row.id) { ProgressView() } else { Image(systemName: "stop.circle").font(.system(size: 22)) }
                    }
                    .frame(width: 36, height: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .foregroundStyle(.secondary)
                .disabled(stopping.contains(row.id))
                .accessibilityLabel("Stop \(row.label.isEmpty ? row.kind : row.label)")
            }
        }
    }
}

private struct AgentLine: View {
    let row: AgentRow

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            RingCheck(mark: !row.done ? .working : row.failed || row.cutOff ? .failed : .done, id: row.id)
                .themeFont(.footnote, weight: .semibold)
                .frame(width: 16)
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    // The task wraps rather than truncating: it is the one thing on the row worth reading whole.
                    Text(row.label.isEmpty ? row.kind.capitalized : row.label)
                        .themeFont(.subheadline, weight: .medium)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 4)
                    clock
                        .themeFont(.footnote)
                        .monospacedDigit()
                        .foregroundStyle(.tertiary)
                    Image(systemName: "chevron.right")
                        .themeFont(.caption2, weight: .semibold)
                        .foregroundStyle(.tertiary)
                }
                detail
                    .themeFont(.footnote)
                    .lineLimit(1)
            }
        }
        .padding(.vertical, 6)
        .accessibilityElement(children: .combine)
    }

    /// Running: a live clock. Done: how long it took, the time out of the status (`3 tools · 17.3s · ↓1,204`).
    @ViewBuilder private var clock: some View {
        if !row.done {
            TimelineView(.periodic(from: row.started, by: 1)) { context in
                Text(AgentRow.clock(Int(context.date.timeIntervalSince(row.started))))
            }
        } else if let took = statusParts.first(where: { $0.first?.isNumber == true && !$0.contains("tool") }) {
            Text(took)
        }
    }

    private var statusParts: [String] {
        row.status.components(separatedBy: " · ")
    }

    /// Under the task. Running: who's on it, steady, then a plain verb for what it's doing, darker and
    /// shimmering since that's the part that changes. Done: who did it and how many tools it used.
    @ViewBuilder private var detail: some View {
        if !row.done {
            HStack(alignment: .firstTextBaseline, spacing: 0) {
                if !brain.isEmpty {
                    Text(row.step.isEmpty ? brain : brain + " · ").foregroundStyle(Color.primary.opacity(0.75))
                }
                if !row.step.isEmpty {
                    ScanText(text: verb, scanning: true, live: false)
                        .foregroundStyle(.secondary)
                        .id(verb)
                }
            }
        } else {
            let end = row.cutOff ? "Cut off" : row.failed ? "Failed" : ""
            let tools = row.tools > 0 ? "\(row.tools) tool\(row.tools == 1 ? "" : "s")" : ""
            let rest = [brain, tools].filter { !$0.isEmpty }.joined(separator: " · ")
            if end.isEmpty {
                Text(rest).foregroundStyle(.secondary)
            } else {
                Text(end).foregroundStyle(Color.red) + Text(rest.isEmpty ? "" : " · \(rest)").foregroundStyle(.secondary)
            }
        }
    }

    private var brain: String {
        [row.model, row.effort].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// The newest step's tool as a verb; the full step stays in the detail sheet.
    private var verb: String {
        let tool = row.steps.last?.tool ?? row.step.split(separator: " ").first.map(String.init) ?? ""
        switch tool {
        case "Read", "NotebookRead": return "Reading"
        case "Grep", "Glob", "LS", "ToolSearch": return "Searching"
        case "Edit", "MultiEdit", "NotebookEdit": return "Editing"
        case "Write": return "Writing"
        case "Bash", "BashOutput": return "Running a command"
        case "WebSearch": return "Searching the web"
        case "WebFetch": return "Reading a page"
        case "Weather": return "Checking the weather"
        case "Add reminder", "Reminders": return "Checking reminders"
        case "Add event", "Calendar": return "Checking the calendar"
        case "Location": return "Finding where you are"
        case "Music": return "Playing music"
        case "Timer", "Alarm": return "Setting an alarm"
        case "Shortcut", "Open": return "Opening"
        case "Agent", "Task": return "Handing off"
        case "TodoWrite": return "Planning"
        case "message": return "Messaging"
        default: return "Working"
        }
    }
}

extension View {
    @ViewBuilder
    func noScrollEdges() -> some View {
        if #available(iOS 26.0, *) {
            scrollEdgeEffectHidden(true, for: .all)
        } else {
            self
        }
    }
}

/// "12.3s" under a reply, as the terminal shows it: ticking from `began` while the reply streams, or
/// the fixed `took` once it is done. Only this text redraws on each tick, not the bubble above it.
struct ReplyTimer: View {
    let began: Date?
    let took: TimeInterval?

    var body: some View {
        Group {
            if let took {
                Text(Message.took(took))
            } else if let began {
                TimelineView(.periodic(from: began, by: 0.1)) { context in
                    Text(Message.took(context.date.timeIntervalSince(began)))
                }
            }
        }
        .themeFont(.footnote)
        .monospacedDigit()
        .foregroundStyle(.tertiary)
        .accessibilityLabel(took != nil ? "Took \(Message.took(took ?? 0))" : "Working")
    }
}

/// One of your own messages with its words selectable where they sit, after "Select Text": laid out as the
/// Text it stands in for, all of it selected to begin with, the handles there to drag. Letting the
/// selection go (a tap on it, or anywhere else on the chat) hands the bubble back.
private struct SelectableBubbleText: UIViewRepresentable {
    let text: String
    let lineSpacing: CGFloat
    let onDone: () -> Void
    @Environment(\.theme) private var theme

    final class Coordinator: NSObject, UITextViewDelegate {
        var onDone: () -> Void = {}
        /// The opening selection is in: from here an empty one means it was let go.
        var armed = false

        func textViewDidChangeSelection(_ view: UITextView) {
            if view.selectedRange.length > 0 {
                ReplySelection.began(in: view)
            } else if armed {
                armed = false
                onDone()
            }
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> UITextView {
        let view = UITextView()
        view.delegate = context.coordinator
        view.isEditable = false
        view.isScrollEnabled = false
        view.backgroundColor = .clear
        view.textContainerInset = .zero
        view.textContainer.lineFragmentPadding = 0
        view.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        view.isAccessibilityElement = true
        view.accessibilityTraits = .staticText
        view.accessibilityLabel = text
        let style = NSMutableParagraphStyle()
        style.lineSpacing = lineSpacing
        view.attributedText = NSAttributedString(string: text, attributes: [
            .font: theme.uiFont(.body), .foregroundColor: theme.userInk.map { UIColor($0) } ?? UIColor.label, .paragraphStyle: style])
        DispatchQueue.main.async { [coordinator = context.coordinator] in
            view.becomeFirstResponder()
            view.selectedRange = NSRange(location: 0, length: (text as NSString).length)
            coordinator.armed = true
        }
        return view
    }

    func updateUIView(_ view: UITextView, context: Context) {
        context.coordinator.onDone = onDone
    }

    func sizeThatFits(_ proposal: ProposedViewSize, uiView view: UITextView, context: Context) -> CGSize? {
        guard let width = proposal.width, width.isFinite, width > 0 else { return nil }
        let size = view.sizeThatFits(CGSize(width: width, height: .greatestFiniteMagnitude))
        return CGSize(width: min(width, ceil(size.width)), height: ceil(size.height))
    }
}

/// Copy, Share and Read aloud under a finished reply, beside its time: the whole reply as the machine wrote it
/// (markdown and all), for when selecting it by hand is too fiddly. Small and quiet, like the time.
struct ReplyActions: View {
    let text: String
    /// Held, not observed, as the bubble holds it.
    let client: VisionClient
    /// Send the message this answered again.
    let retry: () -> Void

    var body: some View {
        HStack(spacing: 0) {
            Button {
                UIPasteboard.general.string = text
                client.toast = "Copied"
            } label: {
                ReplyActionIcon(name: "doc.on.doc")
            }
            .accessibilityLabel("Copy reply")
            ShareLink(item: text) { ReplyActionIcon(name: "square.and.arrow.up") }
                .accessibilityLabel("Share reply")
            if client.canReadAloud {
                ReadAloudButton(text: text, readAloud: client.readAloud)
            }
            Button(action: retry) { ReplyActionIcon(name: "arrow.clockwise") }
                .accessibilityLabel("Retry")
        }
        .buttonStyle(PressHapticButtonStyle())
        .foregroundStyle(.tertiary)
    }
}

private struct ReplyActionIcon: View {
    let name: String

    var body: some View {
        Image(systemName: name)
            .font(.system(size: 13, weight: .medium))
            .frame(width: 34, height: 30)
            .contentShape(Rectangle())
    }
}

/// Reads the reply aloud, or stops it while it is being read. Observes only the read-aloud state, which
/// changes when reading starts or stops, so streaming text elsewhere never redraws it.
private struct ReadAloudButton: View {
    let text: String
    @ObservedObject var readAloud: ReadAloud

    var body: some View {
        let reading = readAloud.reading == text
        Button {
            readAloud.toggle(text)
        } label: {
            ReplyActionIcon(name: reading ? "stop.fill" : "speaker.wave.2")
                .contentTransition(.symbolEffect(.replace))
        }
        .foregroundStyle(reading ? AnyShapeStyle(.secondary) : AnyShapeStyle(.tertiary))
        .accessibilityLabel(reading ? "Stop reading" : "Read aloud")
    }
}


extension Color {
    /// Shell mode (`!`): its composer border, send button and rows. Claude Code's bash pink, as the terminal's.
    static let shellPink = Color(red: 0xfd / 255, green: 0x5d / 255, blue: 0xb1 / 255)
    /// A `/goal`, typed or under way: its composer border, send button and strip.
    static let goalTeal = Color(red: 0x14 / 255, green: 0xb8 / 255, blue: 0xa6 / 255)
}

/// A command run in shell mode: `! command` in pink, then what it printed, dim and monospaced (the first
/// lines until tapped), and how it ended when that wasn't cleanly.
private struct ShellRow: View {
    let message: Message
    @State private var expanded = false
    private static let folded = 12

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text("!").font(.system(.body, design: .monospaced).bold()).foregroundStyle(Color.shellPink)
                Text(message.text).font(.system(.body, design: .monospaced)).textSelection(.enabled)
            }
            if message.shellRunning {
                if !message.shellOutput.isEmpty {
                    // So far, the end of it: a command that prints and then waits (a login's code) shows it now.
                    let lines = message.shellOutput.split(separator: "\n", omittingEmptySubsequences: false)
                    Text(lines.suffix(Self.folded).joined(separator: "\n"))
                        .font(.system(.footnote, design: .monospaced))
                        .foregroundStyle(.secondary)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                HStack(spacing: 6) {
                    ProgressView().controlSize(.small)
                    Text("running…").themeFont(.footnote).foregroundStyle(.secondary)
                }
            } else {
                let lines = message.shellOutput.split(separator: "\n", omittingEmptySubsequences: false)
                let long = lines.count > Self.folded
                Text(message.shellOutput.isEmpty ? "(no output)" : long && !expanded ? lines.prefix(Self.folded).joined(separator: "\n") : message.shellOutput)
                    .font(.system(.footnote, design: .monospaced))
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if long {
                    Button(expanded ? "Show less" : "Show all \(lines.count) lines") { expanded.toggle() }
                        .font(.footnote)
                }
                if message.shellCode != 0 {
                    Text(message.shellCode.map { "exit \($0)" } ?? "stopped")
                        .font(.system(.footnote, design: .monospaced))
                        .foregroundStyle(.red)
                }
            }
        }
        .padding(12)
        .background(Color(.secondarySystemBackground), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }
}

/// A message's bubble, or, while it is finished and far off screen, an empty box of its last drawn height. Every
/// bubble in a long chat was built on each switch into it, text views and all, though only the last screen was
/// seen; standing in, only the bubbles within a couple of screens draw, and the others as they come within reach.
/// A chat opened for the first time (no heights known yet) draws whole, as before.
struct BubbleSlot: View {
    let message: Message
    let client: VisionClient
    @State private var near: Bool
    @Environment(\.dynamicTypeSize) private var typeSize

    /// `drawn`: built straight away rather than standing in (the latest bubbles, on screen as the chat opens).
    init(message: Message, client: VisionClient, drawn: Bool) {
        self.message = message
        self.client = client
        _near = State(initialValue: drawn)
    }

    var body: some View {
        // (One with a card still open draws at once: the card is as tall as its thing stands now, not as it was measured.)
        if !near, message.cards.allSatisfy({ $0.isSettled }), let known = BubbleHeights.known(message, typeSize: typeSize) {
            Color.clear
                .frame(maxWidth: .infinity)
                .frame(height: known.height)
                // Drawn once within a couple of screens of view, or in a slot wider or narrower than the height was
                // measured at (the phone turned). Read off the slot's own place in the scroll view, which is known
                // from its first layout: `onScrollVisibilityChange` only reports a change, so a slot already within
                // reach as the chat opened never heard from it and stayed blank.
                .onGeometryChange(for: Reach.self) { proxy in
                    let box = proxy.frame(in: .scrollView)
                    let seen = proxy.bounds(of: .scrollView) ?? .zero
                    return Reach(near: box.maxY > seen.minY - 1200 && box.minY < seen.maxY + 1200, width: proxy.size.width)
                } action: { reach in
                    if reach.near || abs(reach.width - known.width) > 0.5 { near = true }
                }
                .accessibilityElement()
                .accessibilityLabel(message.text)
        } else {
            MessageBubble(message: message, client: client)
                .frame(maxWidth: .infinity, alignment: .leading)
                .onGeometryChange(for: CGSize.self) { $0.size } action: { size in
                    guard !message.streaming, !message.shellRunning, !message.queued, size.width > 0 else { return }
                    #if DEBUG
                    if BubbleHeights.known(message, typeSize: typeSize) == nil { BubbleHeights.builtUnknown += 1 }
                    if let known = BubbleHeights.known(message, typeSize: typeSize), known.width == size.width, abs(known.height - size.height) > 0.5 {
                        print("PERF bubble height off: drawn \(size.height), stood in \(known.height)")
                    }
                    #endif
                    BubbleHeights.note(size, for: message, typeSize: typeSize)
                }
        }
    }

    private struct Reach: Equatable {
        let near: Bool
        let width: CGFloat
    }
}

/// The heights bubbles were last drawn at, by what they hold and the type size, so a chat opened again can stand
/// its far bubbles in (BubbleSlot). Keyed on the message's content, not its id: a history fetch gives new ids.
@MainActor enum BubbleHeights {
    private static var heights: [String: (width: CGFloat, height: CGFloat)] = [:]
    #if DEBUG
    static var builtUnknown = 0   // bubbles drawn with no height known (the benchmark reads it)
    static func forget() { heights.removeAll() }
    #endif

    static func known(_ message: Message, typeSize: DynamicTypeSize) -> (width: CGFloat, height: CGFloat)? {
        heights[key(message, typeSize)]
    }

    static func note(_ size: CGSize, for message: Message, typeSize: DynamicTypeSize) {
        if heights.count >= 4096 { heights.removeAll(keepingCapacity: true) }
        heights[key(message, typeSize)] = (size.width, size.height)
    }

    private static func key(_ m: Message, _ typeSize: DynamicTypeSize) -> String {
        [m.role.rawValue, m.text, m.picture ?? "", m.imagePaths.joined(separator: ","), m.files.joined(separator: ","), m.shellOutput,
         m.cards.map { "\($0.id) \($0.headline) \($0.settled)" }.joined(separator: ","),
         "\(m.updates.count) \(m.updates.last?.at ?? 0)",   // `text` has the last few of them
         "\(m.durationMs ?? -1)", "\(m.tools.count)", "\(m.agents.count)", "\(m.answered.count)", "\(m.isError)", "\(m.held)",
         "\(typeSize)"].joined(separator: "\u{1F}")
    }
}
