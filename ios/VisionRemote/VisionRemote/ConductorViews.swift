import SwiftUI
import UIKit

/// Conductor's screens: its row on top of the drawer, the strip at the top of its chat, the cards under its replies, and
/// Activity, the sheet where everything going on is listed and a worker's job opens to its own page. They draw from
/// ConductorModel and send their taps through VisionClient (both explained in Conductor.swift).

// MARK: - its look

/// The colours a thing's standing is told in, as the rest of Panes has them (PanesDot): amber needs you, green is ready,
/// violet is at work.
enum ConductorTone {
    static let violet = Color.adaptive(light: "#7C5CFF", dark: "#8B6CFF")
    static let blue = Color.adaptive(light: "#5B8CFF", dark: "#5B8CFF")
    static let amber = Color.adaptive(light: "#C88400", dark: "#FFC46B")
    static let green = Color.adaptive(light: "#1FA86A", dark: "#5BE3A0")
    static let red = Color.adaptive(light: "#D23F4A", dark: "#FF7B86")
    static let idle = Color.secondary.opacity(0.6)

    static let gradient = LinearGradient(colors: [violet, blue], startPoint: .topLeading, endPoint: .bottomTrailing)

    static func of(_ stand: ConductorItem.Stand) -> Color {
        switch stand {
        case .merge: green
        case .question, .asking: amber
        case .failed: red
        case .working: violet
        case .queued, .usage, .watching, .scheduled, .done, .merged, .stopped, .other: idle
        }
    }
}

/// Its sign: four points and the routes between them.
struct ConductorGlyph: Shape {
    func path(in rect: CGRect) -> Path {
        let unit = min(rect.width, rect.height) / 24
        func point(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: rect.midX + (x - 12) * unit, y: rect.midY + (y - 12) * unit)
        }
        var path = Path()
        for centre in [point(12, 4.5), point(4.5, 12), point(19.5, 12), point(12, 19.5)] {
            path.addEllipse(in: CGRect(x: centre.x - 2.5 * unit, y: centre.y - 2.5 * unit, width: 5 * unit, height: 5 * unit))
        }
        for (from, to) in [(point(10.2, 6.3), point(6.3, 10.2)), (point(7, 12), point(17, 12)), (point(13.8, 17.7), point(17.7, 13.8))] {
            path.move(to: from)
            path.addLine(to: to)
        }
        return path
    }
}

/// The sign on its tile.
struct ConductorMark: View {
    var size: CGFloat = 40

    var body: some View {
        ConductorGlyph()
            .stroke(.white, style: StrokeStyle(lineWidth: size * 0.042, lineCap: .round, lineJoin: .round))
            .frame(width: size * 0.5, height: size * 0.5)
            .frame(width: size, height: size)
            .background(ConductorTone.gradient, in: RoundedRectangle(cornerRadius: size * 0.28, style: .continuous))
            .accessibilityHidden(true)
    }
}

/// Conductor's buttons: a pill, green to merge, the accent for the answer a tap most likely wants, grey for the rest.
/// Drawn 36 points high and taken from 44.
struct ConductorPill: ButtonStyle {
    enum Look { case merge, accent, quiet }
    var look: Look = .quiet

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .themeFont(.subheadline, weight: .semibold)
            .multilineTextAlignment(.center)
            .foregroundStyle(ink)
            .padding(.horizontal, 15)
            .padding(.vertical, 8)
            .frame(minHeight: 36)
            .background {
                switch look {
                case .merge: Capsule().fill(Color.adaptive(light: "#14804D", dark: "#5BE3A0"))
                case .accent: Capsule().fill(ConductorTone.gradient)
                case .quiet: Capsule().fill(Color.primary.opacity(0.08))
                }
            }
            .contentShape(Capsule().inset(by: -4))
            .scaleEffect(configuration.isPressed ? 0.95 : 1)
            .animation(.spring(duration: 0.2, bounce: 0.3), value: configuration.isPressed)
    }

    private var ink: Color {
        switch look {
        case .merge: .adaptive(light: "#FFFFFF", dark: "#0C2417")
        case .accent: .white
        case .quiet: .primary
        }
    }
}

/// Pills side by side, carrying on in a new row where the next one wouldn't fit. One too wide for a row of its own (a
/// long answer, large type) wraps its words instead of running off the card.
struct PillRow: Layout {
    var spacing: CGFloat = 8

    private func sizes(_ subviews: Subviews, within width: CGFloat) -> [CGSize] {
        subviews.map { view in
            let ideal = view.sizeThatFits(.unspecified)
            return ideal.width <= width ? ideal : view.sizeThatFits(ProposedViewSize(width: width, height: nil))
        }
    }

    private func rows(_ sizes: [CGSize], within width: CGFloat) -> [Range<Int>] {
        var rows: [Range<Int>] = []
        var start = 0
        var x: CGFloat = 0
        for (i, size) in sizes.enumerated() {
            if i > start, x + spacing + size.width > width + 0.5 {
                rows.append(start..<i)
                start = i
                x = 0
            }
            x += (i > start ? spacing : 0) + size.width
        }
        if start < sizes.count { rows.append(start..<sizes.count) }
        return rows
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        let sizes = sizes(subviews, within: width)
        let rows = rows(sizes, within: width)
        let heights = rows.map { row in sizes[row].map(\.height).max() ?? 0 }
        let widths = rows.map { row in sizes[row].map(\.width).reduce(0, +) + spacing * CGFloat(row.count - 1) }
        return CGSize(width: widths.max() ?? 0, height: heights.reduce(0, +) + spacing * CGFloat(max(0, rows.count - 1)))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let sizes = sizes(subviews, within: bounds.width)
        var y = bounds.minY
        for row in rows(sizes, within: bounds.width) {
            let height = sizes[row].map(\.height).max() ?? 0
            var x = bounds.minX
            for i in row {
                subviews[i].place(at: CGPoint(x: x, y: y + (height - sizes[i].height) / 2), proposal: ProposedViewSize(sizes[i]))
                x += sizes[i].width + spacing
            }
            y += height + spacing
        }
    }
}

private extension View {
    /// The card everything of Conductor's sits on.
    func conductorCard(_ theme: Theme) -> some View {
        let shape = RoundedRectangle(cornerRadius: 20, style: .continuous)
        return frame(maxWidth: .infinity, alignment: .leading)
            .background(theme.surfaceColor, in: shape)
            .overlay { shape.strokeBorder(Color.primary.opacity(0.08), lineWidth: 1) }
    }

    /// A button whose computer can't be reached now: off, and looks it.
    func off(_ away: Bool) -> some View { disabled(away).opacity(away ? 0.4 : 1) }

    /// A dot beside a line of text, on the middle of its letters rather than on the line they stand on.
    func dotOnText() -> some View {
        alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 5 }
    }
}

/// What a thing is headed with, the computer it is on kept quiet beside its project.
private func heading(_ words: String, on computer: String) -> Text {
    guard !computer.isEmpty, let whose = words.range(of: " · \(computer)") else { return Text(words) }
    return Text(words[..<whose.lowerBound]) + Text(words[whose]).fontWeight(.regular).foregroundStyle(.secondary) + Text(words[whose.upperBound...])
}

// MARK: - the drawer

/// The row on top of the drawer: what is at work under its name, and how many things need the user. A view of its own,
/// so the computer's list, as often as once a second, redraws this and not the drawer.
struct ConductorRow: View {
    @ObservedObject var conductor: ConductorModel
    /// The computer it is on, when several are paired and each has a Conductor of its own.
    let machine: String?

    var body: some View { ConductorFace(state: conductor.state, machine: machine) }
}

/// What such a row shows, for the computer in use's Conductor as for another computer's own.
struct ConductorFace: View {
    let state: ConductorState?
    let machine: String?
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let needs = state?.unreachable == nil ? state?.needsCount ?? 0 : 0   // not reached, its counts are old news
        let whose = state?.isShared == true ? "" : machine ?? ""             // one for all of them is nobody's in particular
        let glance = [whose, ConductorWords.glance(state)].filter { !$0.isEmpty }.joined(separator: " · ")
        let large = typeSize.isAccessibilitySize
        HStack(spacing: 14) {
            ConductorMark()
            VStack(alignment: .leading, spacing: 2) {
                Text("Conductor")
                    .themeFont(size: 17, weight: .semibold)
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                Text(glance)
                    .themeFont(.footnote)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .contentTransition(.numericText())
                if large, needs > 0 { NeedsBadge(count: needs).padding(.top, 2) }
            }
            Spacer(minLength: 0)
            if !large, needs > 0 {
                NeedsBadge(count: needs).transition(.scale(scale: 0.8).combined(with: .opacity))
            }
        }
        .padding(.vertical, 8)
        .frame(minHeight: 60)
        .contentShape(Rectangle())
        .animation(.snappy(duration: 0.25), value: needs)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(["Conductor", needs > 0 ? ConductorWords.needs(needs) : "", glance].filter { !$0.isEmpty }.joined(separator: ", "))
    }
}

/// Under that row while the app has a computer that Conductor doesn't work on: the way to where it is set up. Looked into or
/// put away, it is gone for good; Activity keeps its longer word until that is put away too.
struct ConductorOfferLine: View {
    @EnvironmentObject private var client: VisionClient
    @ObservedObject var conductor: ConductorModel
    @Environment(\.theme) private var theme
    @Environment(\.accessibilityReduceMotion) private var still
    @AppStorage("conductorOfferDone") private var offerDone = false
    @AppStorage("conductorOfferSeen") private var offerSeen = false

    var body: some View {
        if !offerDone, !offerSeen, !client.apartFromConductor.isEmpty {
            HStack(spacing: 4) {
                Button { conductor.openActivity([.computers]) } label: {
                    Text("Use one Conductor for all your computers")
                        .themeFont(.footnote, weight: .medium)
                        .foregroundStyle(theme.accent ?? .accentColor)
                        .multilineTextAlignment(.leading)
                        .frame(maxWidth: .infinity, minHeight: 36, alignment: .leading)
                        .contentShape(Rectangle())
                }
                .buttonStyle(PressScaleStyle())
                .accessibilityIdentifier("conductor-offer-line")
                Button {
                    withAnimation(still ? nil : .snappy(duration: 0.28)) { offerDone = true }
                } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.secondary)
                        .frame(width: 32, height: 36)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Don't offer this again")
            }
            .padding(.leading, 12)
            .transition(.opacity)
        }
    }
}

/// "2 need you", in amber.
private struct NeedsBadge: View {
    let count: Int

    var body: some View {
        Text(ConductorWords.needs(count))
            .themeFont(.footnote, weight: .semibold, digits: true)
            .foregroundStyle(Color.adaptive(light: "#3A2500", dark: "#2B1C00"))
            .contentTransition(.numericText())
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(Color.adaptive(light: "#FFD28A", dark: "#FFC46B"), in: Capsule())
            .fixedSize()
    }
}

/// The dot on the chat's drawer button: another chat waits on you, or Conductor does while another chat is on screen,
/// else another is at work.
struct ChatsButtonDot: View {
    let waiting: Bool
    let working: Bool
    /// Conductor's own chat is up: what needs you is on the strip there.
    let onConductor: Bool
    @ObservedObject var conductor: ConductorModel

    var body: some View {
        let asked = waiting || (!onConductor && (conductor.state?.needsCount ?? 0) > 0)
        if asked || working {
            Circle().fill(asked ? Color.purple : Color.orange).frame(width: 8, height: 8).offset(x: 4, y: -4)
        }
    }
}

// MARK: - the chat

/// Under the top bar of its chat: how much needs the user and how much is at work, always in sight. A tap opens Activity.
/// Nothing at all has ever gone on: no strip.
struct ConductorStrip: View {
    @ObservedObject var conductor: ConductorModel
    /// Away from the computer it still says how things stood, dimmed.
    let online: Bool

    private struct Part: Identifiable {
        let id: String
        let tone: Color?
        let text: String
    }

    var body: some View {
        if let state = conductor.state, !state.isEmpty {
            let parts = parts(state)
            Button { conductor.openActivity() } label: {
                HStack(spacing: 10) {
                    ViewThatFits(in: .horizontal) {
                        row(parts)
                        row(Array(parts.prefix(1)))
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    Image(systemName: "chevron.down")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, minHeight: 30)
                .padding(.horizontal, 4)
                .opacity(online && state.unreachable == nil ? 1 : 0.55)
                .contentShape(Capsule())
            }
            .modifier(StripGlass())
            .animation(.snappy(duration: 0.25), value: parts.map(\.text))
            .accessibilityLabel("Activity")
            .accessibilityValue(parts.map(\.text).joined(separator: ", "))
            .accessibilityHint("Shows everything going on")
            .accessibilityIdentifier("conductor-strip")
            .padding(.horizontal, 20)
            .padding(.top, 8)
            .padding(.bottom, 4)
        }
    }

    private func parts(_ state: ConductorState) -> [Part] {
        var parts: [Part] = []
        if state.needsCount > 0 { parts.append(Part(id: "needs", tone: ConductorTone.amber, text: ConductorWords.needs(state.needsCount))) }
        if let until = state.pausedUntil {
            parts.append(Part(id: "working", tone: ConductorTone.idle, text: until > 0 ? "Paused until \(ConductorWords.when(until))" : "Paused"))
        } else if state.workingCount > 0 {
            parts.append(Part(id: "working", tone: ConductorTone.violet, text: "\(state.workingCount) working"))
        }
        guard parts.isEmpty else { return parts }
        if !state.needs.isEmpty { return [Part(id: "calm", tone: nil, text: "\(state.needs.count) for later")] }
        return [Part(id: "calm", tone: nil, text: "All caught up")]
    }

    private func row(_ parts: [Part]) -> some View {
        HStack(spacing: 18) {
            ForEach(parts) { part in
                HStack(spacing: 8) {
                    if let tone = part.tone { PanesDot(color: tone) }
                    Text(part.text)
                        .themeFont(.subheadline, weight: .medium, digits: true)
                        .foregroundStyle(part.tone == nil ? .secondary : .primary)
                        .contentTransition(.numericText())
                        .lineLimit(1)
                        .fixedSize()
                }
            }
        }
    }
}

/// The strip's surface: the glass of the buttons above it.
private struct StripGlass: ViewModifier {
    @ViewBuilder func body(content: Content) -> some View {
        if #available(iOS 26.0, *) {
            content.buttonStyle(.glass).buttonBorderShape(.capsule)
        } else {
            content
                .buttonStyle(PressScaleStyle())
                .padding(.horizontal, 12)
                .padding(.vertical, 5)
                .background(.regularMaterial, in: Capsule())
                .overlay { Capsule().strokeBorder(Color.primary.opacity(0.08), lineWidth: 1) }
        }
    }
}

/// Its name, where a scout's chat has its own.
struct ConductorTitle: View {
    var body: some View {
        Text("Conductor")
            .themeFont(.headline)
            .accessibilityAddTraits(.isHeader)
    }
}

/// The cards under a reply of Conductor's, each drawn as its thing stands now.
struct ConductorCards: View {
    let cards: [ConductorItem]
    @ObservedObject var conductor: ConductorModel
    /// Held, not observed (see MessageBubble).
    let client: VisionClient

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(cards) { card in
                ConductorCard(item: conductor.current(card), doing: conductor.doing[card.id],
                              refused: conductor.refused[card.id], client: client) { conductor.openActivity($0) }
            }
        }
    }
}

/// What Conductor's jobs said on the way, under each other as it came: each job's name once, its lines and when they were
/// said, the newest to be read first and the older ones folded away. Nobody has to do anything about it, so it is quiet; a
/// tap opens the job.
struct JobNews: View {
    let updates: [JobUpdate]
    /// Held, not observed (see MessageBubble).
    let client: VisionClient
    @State private var unfolded = false
    @Environment(\.theme) private var theme
    @Environment(\.accessibilityReduceMotion) private var still
    private static let shown = 4

    /// Lines of one job with none of another's between them. `id`: its place among them, which it keeps as older ones fold.
    private struct Run: Identifiable {
        let id: Int
        var said: [JobUpdate]
    }

    /// (A fold of one line would take the room of that line.)
    private var folded: Int { unfolded || updates.count <= Self.shown + 1 ? 0 : updates.count - Self.shown }

    private var runs: [Run] {
        var runs: [Run] = []
        var hidden = folded
        for update in updates {
            if runs.last?.said.last?.agent != update.agent || runs.isEmpty { runs.append(Run(id: runs.count, said: [])) }
            runs[runs.count - 1].said.append(update)
        }
        return runs.compactMap { run in
            let left = Array(run.said.dropFirst(hidden))
            hidden = max(0, hidden - run.said.count)
            return left.isEmpty ? nil : Run(id: run.id, said: left)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if folded > 0 {
                Button { unfolded = true } label: {
                    Label("\(folded) earlier", systemImage: "chevron.up")
                        .labelStyle(.titleAndIcon)
                        .themeFont(.footnote, weight: .medium)
                        .foregroundStyle(.secondary)
                        .contentShape(Rectangle().inset(by: -10))
                }
                .buttonStyle(.plain)
                .padding(.leading, 30)
                .accessibilityHint("Shows what was said before")
                .accessibilityIdentifier("job-news-earlier")
            }
            ForEach(runs) { run in
                Button { open(run.said[0]) } label: { lines(run) }
                    .buttonStyle(PressScaleStyle())
                    .accessibilityHint("Opens the job")
                    .accessibilityIdentifier("job-news")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 2)
        .animation(still ? nil : .snappy(duration: 0.28), value: updates.count)
        .animation(still ? nil : .snappy(duration: 0.28), value: unfolded)
    }

    private func lines(_ run: Run) -> some View {
        HStack(alignment: .top, spacing: 17) {
            // Where a card's dot and a settled one's tick are, so the words stand in one column with theirs.
            RoundedRectangle(cornerRadius: 1).fill(ConductorTone.violet.opacity(0.45)).frame(width: 2)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 5) {
                name(run.said[0]).lineLimit(1).foregroundStyle(.secondary)
                ForEach(run.said, id: \.key) { update in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text(update.text)
                            .themeFont(.subheadline)
                            .foregroundStyle(tone(update))
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Text(ConductorWords.said(update.at))
                            .themeFont(.caption, digits: true)
                            .foregroundStyle(.tertiary)
                            .lineLimit(1)
                            .fixedSize()
                    }
                    .transition(.opacity)
                }
            }
            .multilineTextAlignment(.leading)
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(.leading, 11)
        .padding(.trailing, 4)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private func name(_ update: JobUpdate) -> Text {
        let title = update.title == update.place ? "" : update.title
        return Text(update.place.isEmpty ? title : update.place).font(theme.font(.footnote, weight: .semibold))
            + Text(update.place.isEmpty || title.isEmpty ? "" : "  " + title).font(theme.font(.footnote))
    }

    /// The last thing said stands out, and a turning point over a step or a word that it is still at it.
    private func tone(_ update: JobUpdate) -> Color {
        if update == updates.last { return Color.primary.opacity(update.kind == .point ? 0.9 : 0.72) }
        return Color.secondary.opacity(update.kind == .point ? 1 : 0.8)
    }

    private func open(_ update: JobUpdate) {
        // (The computer's list knows whose computer it is on, too.)
        let job = client.conductor.state?.item(update.job.item)?.job ?? update.job
        client.conductor.openActivity([.job(job)])
    }
}

/// One thing that needs the user, with what can be done about it: a job to merge, a question, a worker that got stuck,
/// another chat that waits. A job where it was started shows how it goes. Settled, or not needing anyone, it is one quiet
/// line.
struct ConductorCard: View {
    let item: ConductorItem
    /// What its button is doing; the buttons wait meanwhile.
    let doing: String?
    /// Why the last tap didn't work.
    let refused: String?
    let client: VisionClient
    /// On the page of the job it is about, which has a field of its own: takes an answer in words there. The page says whose
    /// question it is, so the card is only what it asks, and it isn't put off from there.
    var inWords: (() -> Void)? = nil
    /// Go to these pages: in the sheet that is up already, or by opening it on them from the chat.
    let show: ([ConductorPage]) -> Void
    @Environment(\.theme) private var theme
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        Group {
            if item.isUnderWay {
                underWay
            } else if !item.needsYou || item.isSettled || item.started > 0 {
                ConductorLine(item: item, open: closed ? nil : opener)
            } else if item.later, inWords == nil {
                laterLine
            } else {
                card
            }
        }
        .transition(.opacity)
        .animation(still ? nil : .snappy(duration: 0.28), value: shape)
    }

    /// What its look depends on, so a change of it moves and a new line of text doesn't.
    private var shape: String { "\(item.isUnderWay)|\(item.state)|\(item.later)|\(item.settled)|\(item.away)|\(doing ?? "")|\(refused ?? "")" }

    /// Its computer can't be reached, and its page has nothing to show without it: another chat's own screen is there.
    private var closed: Bool { item.away && item.job == nil }
    /// A worker's question is answered by that worker, one of Conductor's own by Conductor.
    private var deaf: Bool { item.away && item.kind == .job }

    /// What a tap on it opens: a worker's page, or the chat it is about.
    private var opener: (() -> Void)? {
        guard inWords == nil else { return nil }
        if let job = item.job { return { show([.job(job)]) } }
        if !item.mine, !item.chat.isEmpty { return { client.openChat(of: item) } }
        return nil
    }

    /// At work: what it is on and for how long, as Activity has it.
    private var underWay: some View {
        Button { opener?() } label: { WorkingRow(item: item, steady: true) }
            .buttonStyle(PressScaleStyle())
            .disabled(opener == nil || closed)
            .accessibilityHint(opener == nil || closed ? "" : "Opens the job")
            .accessibilityIdentifier("conductor-under-way")
    }

    private var card: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    if inWords == nil { PanesDot(color: ConductorTone.of(item.state)).dotOnText() }
                    (inWords == nil ? heading(item.cardTitle, on: item.computer) : Text(words))
                        .themeFont(.callout, weight: inWords == nil ? .semibold : .medium)
                        .foregroundStyle(.primary)
                        .lineLimit(inWords == nil ? 3 : nil)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    if item.state == .question { questionMenu }
                }
                if inWords == nil, !words.isEmpty {
                    Text(words)
                        .themeFont(.callout)
                        .foregroundStyle(Color.primary.opacity(0.85))
                        .lineSpacing(2)
                }
                if let files = item.files, files.n > 0 { FileCount(files: files) }
                if item.away, words != item.line, !item.line.isEmpty { WaitsFor(line: item.line) }
            }
            .contentShape(Rectangle())
            .onTapGesture { if !closed { opener?() } }
            .accessibilityElement(children: item.state == .question ? .contain : .combine)
            .accessibilityAddTraits(opener == nil || closed ? [] : .isButton)
            .accessibilityAction { if !closed { opener?() } }
            if let doing {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text(doing)
                        .themeFont(.subheadline, weight: .medium)
                        .foregroundStyle(.secondary)
                }
                .frame(minHeight: 36)
                .accessibilityElement(children: .combine)
            } else {
                buttons
            }
            if let refused {
                Text(refused)
                    .themeFont(.footnote)
                    .foregroundStyle(ConductorTone.red)
                    .accessibilityIdentifier("conductor-refused")
            }
        }
        .padding(16)
        .conductorCard(theme)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("conductor-card")
    }

    /// A question's own words, or the computer's line on anything else. Why it couldn't be merged is said once: under the
    /// buttons when they have just been told, else here.
    private var words: String {
        if !item.whyNotMerged.isEmpty, refused?.hasPrefix("Not merged") == true { return "" }
        return item.text.isEmpty ? item.line : item.text
    }

    @ViewBuilder private var buttons: some View {
        switch item.state {
        case .question: answers.off(deaf)
        case .merge:
            PillRow {
                if let work = item.worker {
                    Button("Merge") { Task { await client.merge(work) } }.buttonStyle(ConductorPill(look: .merge)).off(item.away)
                    Button("See the changes") {
                        show(item.job.map { [.job($0), .changes($0)] } ?? [.changes(work)])
                    }
                    .buttonStyle(ConductorPill())
                    .off(item.away)
                }
                notYet
            }
        case .failed:
            PillRow {
                if let work = item.worker {
                    Button("Try again") { Task { await client.tryAgain(work) } }.buttonStyle(ConductorPill(look: .accent)).off(item.away)
                }
                if let opener { Button(item.job == nil ? "Open the chat" : "What happened", action: opener).buttonStyle(ConductorPill()).off(closed) }
                notYet
            }
        default:
            PillRow {
                if let opener { Button("Open the chat", action: opener).buttonStyle(ConductorPill(look: .accent)).off(closed) }
                notYet
            }
        }
    }

    private var notYet: some View {
        Button("Not yet") { client.putOff(item, true) }
            .buttonStyle(ConductorPill())
            .accessibilityHint("Puts it at the end of Activity, for later")
    }

    /// A question's options as buttons: pills when they are short, rows when they are long or say more under their name.
    /// Something else hands it to the composer.
    @ViewBuilder private var answers: some View {
        let short = item.options.count <= 4 && item.options.allSatisfy { $0.detail.isEmpty && $0.label.count <= 26 }
        if short {
            PillRow {
                ForEach(Array(item.options.enumerated()), id: \.offset) { i, option in
                    Button(option.label) { Task { await client.answer(item, option.label) } }
                        .buttonStyle(ConductorPill(look: i == 0 ? .accent : .quiet))
                }
                Button(item.options.isEmpty ? "Answer" : "Something else", action: answerInWords)
                    .buttonStyle(ConductorPill(look: item.options.isEmpty ? .accent : .quiet))
            }
        } else {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(Array(item.options.enumerated()), id: \.offset) { _, option in
                    Button { Task { await client.answer(item, option.label) } } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(option.label)
                                .themeFont(.subheadline, weight: .semibold)
                                .foregroundStyle(.primary)
                            if !option.detail.isEmpty {
                                Text(option.detail)
                                    .themeFont(.footnote)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .multilineTextAlignment(.leading)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                        .background(Color.primary.opacity(0.06), in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                        .contentShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                    }
                    .buttonStyle(PressScaleStyle())
                }
                Button("Something else", action: answerInWords).buttonStyle(ConductorPill())
            }
        }
    }

    private func answerInWords() {
        if let inWords { inWords() } else { client.startAnswering(item) }
    }

    /// What is rarely wanted of a question, out of the answers' way. One that is a worker's own is closed with its job.
    private var questionMenu: some View {
        Menu {
            if inWords == nil {
                if let worker = item.worker {
                    Button("Open the job", systemImage: "list.bullet") { show([.job(worker)]) }
                }
                Button("Answer later", systemImage: "clock") { client.putOff(item, true) }
            }
            Button(item.kind == .job ? "Close the job" : "Close the question", systemImage: "xmark") { Task { await client.dismiss(item) } }
        } label: {
            Image(systemName: "ellipsis")
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(.secondary)
                .frame(width: 28, height: 20)
                .contentShape(Rectangle().inset(by: -12))
        }
        .disabled(doing != nil)
        .accessibilityLabel("More")
    }

    /// Put off: one line that brings it back.
    private var laterLine: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: "clock")
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(.secondary)
                .frame(width: 16)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                Text(item.headline).foregroundStyle(.secondary) + Text(" · For later").foregroundStyle(.tertiary)
                if let refused {
                    Text(refused).themeFont(.footnote).foregroundStyle(ConductorTone.red)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Button("Show") { client.putOff(item, false) }
                .buttonStyle(.plain)
                .themeFont(.subheadline, weight: .semibold)
                .foregroundStyle(theme.accent ?? Color.accentColor)
                .contentShape(Rectangle().inset(by: -12))
                .accessibilityHint(item.headline)
        }
        .themeFont(.subheadline)
        .padding(.horizontal, 4)
        .frame(minHeight: 36)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("conductor-later")
    }
}

/// Why a card's buttons are off, where its own words say something else: "Waits for Mac mini to be back".
private struct WaitsFor: View {
    let line: String

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 7) {
            Image(systemName: "moon.zzz").font(.system(size: 12, weight: .medium)).accessibilityHidden(true)
            Text(line)
        }
        .themeFont(.footnote)
        .foregroundStyle(.secondary)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("conductor-away")
    }
}

/// "2 files +18 −4".
private struct FileCount: View {
    let files: ConductorItem.Files

    var body: some View {
        HStack(spacing: 6) {
            Text(ConductorWords.files(files)).foregroundStyle(.secondary)
            if files.added > 0 { Text("+\(files.added)").foregroundStyle(ConductorTone.green) }
            if files.removed > 0 { Text("−\(files.removed)").foregroundStyle(ConductorTone.red) }
        }
        .themeFont(.footnote, weight: .medium, digits: true)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(ConductorWords.files(files)), \(files.added) lines added, \(files.removed) removed")
    }
}

/// A thing that needs nobody: at work, done, merged, answered. One quiet line; a tap opens it where there's a page.
struct ConductorLine: View {
    let item: ConductorItem
    let open: (() -> Void)?

    var body: some View {
        Group {
            if let open {
                Button(action: open) { line(chevron: true) }.buttonStyle(PressScaleStyle())
            } else {
                line(chevron: false)
            }
        }
        .accessibilityIdentifier(item.ending == nil ? "conductor-line" : closed ? "conductor-line-closed" : "conductor-line-done")
    }

    private func line(chevron: Bool) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Group {
                if item.ending == nil {
                    PanesDot(color: ConductorTone.of(item.state)).dotOnText()
                } else {
                    Image(systemName: closed ? "xmark" : item.settled.hasPrefix("Came back with a question") ? "questionmark" : "checkmark")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.secondary)
                }
            }
            .frame(width: 16)
            .accessibilityHidden(true)
            (Text(item.headline).foregroundStyle(.secondary)
                + Text(standing.isEmpty ? "" : " · " + standing).foregroundStyle(.tertiary))
                .lineLimit(2)
                .multilineTextAlignment(.leading)
                .frame(maxWidth: chevron ? nil : .infinity, alignment: .leading)
            if chevron {
                Image(systemName: "chevron.right")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(.tertiary)
                    .accessibilityHidden(true)
            }
        }
        .themeFont(.subheadline)
        .padding(.horizontal, 4)
        .frame(maxWidth: .infinity, minHeight: 36, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    /// Over without coming to anything: a cross, where the rest get a tick.
    private var closed: Bool {
        item.state == .stopped || ["Closed", "Stopped", "Put aside", "No longer needed", "Couldn't finish"].contains { item.settled.hasPrefix($0) }
    }
    private var standing: String { item.ending ?? item.line }
}

/// Over the composer while it answers a question of Conductor's: which one, and a way out.
struct AnsweringBar: View {
    let question: ConductorItem
    let cancel: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "arrowshape.turn.up.left").foregroundStyle(.secondary).accessibilityHidden(true)
            Text("Answering: \(question.text.isEmpty ? question.headline : question.text)")
                .lineLimit(1)
                .frame(maxWidth: .infinity, alignment: .leading)
            Button(action: cancel) {
                Image(systemName: "xmark").foregroundStyle(.secondary).frame(width: 34, height: 34).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Stop answering")
        }
        .themeFont(.footnote, weight: .medium)
        .padding(.leading, 16)
        .padding(.trailing, 6)
        .background(.regularMaterial, in: Capsule())
        .accessibilityIdentifier("answering-bar")
    }
}

/// Over the composer while the computer Conductor lives on can't be reached from the one in use: nothing sent would arrive.
/// A view of its own, so the computer's list redraws this and not the chat.
struct ConductorAwayBar: View {
    @ObservedObject var conductor: ConductorModel

    var body: some View {
        if let name = conductor.state?.unreachable {
            HStack(spacing: 8) {
                Image(systemName: "wifi.slash").foregroundStyle(ConductorTone.amber).accessibilityHidden(true)
                Text(ConductorWords.away(name))
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .themeFont(.footnote, weight: .medium)
            .padding(.horizontal, 16)
            .padding(.vertical, 9)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("conductor-away-bar")
            .transition(.move(edge: .bottom).combined(with: .opacity))
        }
    }
}

/// Conductor's chat before anything has been said in it: what it is for, and a few things to ask. Tapped, one goes into
/// the composer to be made one's own. Short of room (the keyboard up, large type) the examples go first, then the words.
struct ConductorWelcome: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    /// A project it knows by name, for the first example.
    @State private var place: String?

    private var examples: [(icon: String, text: String)] {
        [("hammer", place.map { "Look over \($0) and fix what's broken" } ?? "Find what's broken in my project and fix it"),
         ("clock", "Every weekday at 8, sum up what happened yesterday"),
         ("eye", "Tell me when my site is back up")]
    }

    var body: some View {
        ViewThatFits(in: .vertical) {
            VStack(spacing: 24) { intro; list }
            intro
            ConductorMark(size: 56)
        }
        .frame(maxWidth: 420)
        .padding(.horizontal, 24)
        .task(id: client.connection == .online) {
            guard client.connection == .online, place == nil else { return }
            place = await client.fetchPlaces().first?.name
        }
    }

    private var intro: some View {
        VStack(spacing: 14) {
            ConductorMark(size: 64)
            VStack(spacing: 6) {
                Text("One chat to run the rest")
                    .themeFont(size: 20, weight: .semibold)
                    .accessibilityAddTraits(.isHeader)
                Text("Ask for anything, in any project. Conductor puts workers on it, checks what they did, and comes to you when something needs you.")
                    .themeFont(.subheadline)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .multilineTextAlignment(.center)
        }
    }

    private var list: some View {
        VStack(spacing: 8) {
            ForEach(examples, id: \.icon) { example in
                Button { client.editDraft = EditDraft(text: example.text, attachments: []) } label: {
                    HStack(spacing: 12) {
                        Image(systemName: example.icon)
                            .font(.system(size: 14, weight: .medium))
                            .foregroundStyle(theme.accent ?? Color.accentColor)
                            .frame(width: 20)
                            .accessibilityHidden(true)
                        Text(example.text)
                            .themeFont(.subheadline)
                            .foregroundStyle(.primary)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 11)
                    .frame(minHeight: 44)
                    .background(theme.surfaceColor, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay { RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Color.primary.opacity(0.08), lineWidth: 1) }
                    .contentShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                }
                .buttonStyle(PressScaleStyle())
                .accessibilityHint("Puts it in the message box")
            }
        }
    }
}

// MARK: - Activity

/// Where the Activity sheet hangs: on the chat page, so it outlives the strip and the card that opened it, and a list a
/// second doesn't redraw the page.
struct ConductorSheetHost: View {
    @ObservedObject var conductor: ConductorModel

    var body: some View {
        Color.clear
            .allowsHitTesting(false)
            .sheet(item: $conductor.sheet) { sheet in
                ActivityView(conductor: conductor, path: sheet.path)
                    .presentationDetents([.large])
                    .presentationDragIndicator(.visible)
            }
    }
}

private extension ConductorItem {
    /// Its row in one section of Activity. By its own id alone the lazy stack takes a thing that moves to another section for
    /// the row it was, and goes on drawing that: a finished job stood under Done as still running its tests.
    subscript(row section: String) -> String { "\(section) \(id)" }
}

/// Everything going on, by what it asks of the user: what needs them, what is at work, what waits in the background, and
/// what is done.
struct ActivityView: View {
    @EnvironmentObject private var client: VisionClient
    @ObservedObject var conductor: ConductorModel
    @Environment(\.theme) private var theme
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var path: [ConductorPage]
    @State private var allBackground = false
    @State private var allDone = false
    /// The computer has been out of reach for a moment, not just for the blink of a reconnect.
    @State private var away = false
    /// The offer to link the other computers was put away, for good.
    @AppStorage("conductorOfferDone") private var offerDone = false

    init(conductor: ConductorModel, path: [ConductorPage] = []) {
        self.conductor = conductor
        _path = State(initialValue: path)
    }

    var body: some View {
        NavigationStack(path: $path) {
            list
                .modifier(ActivityPage(title: "Activity", conductor: conductor))
                .navigationDestination(for: ConductorPage.self) { page in
                    switch page {
                    case .job(let job):
                        JobPage(job: job, conductor: conductor) { next in
                            if let i = path.lastIndex(of: page) { path[i] = .job(next) }
                        }
                    case .session(let job):
                        SessionPage(job: job, conductor: conductor) { next in
                            guard let i = path.lastIndex(of: page) else { return }
                            path.removeSubrange(i...)
                            if path.last == .job(job) { path[i - 1] = .job(next) } else { path.append(.job(next)) }
                        }
                    case .changes(let job):
                        ChangesPage(job: job, conductor: conductor)
                    case .file(let job, let file):
                        FilePage(job: job, file: file).modifier(ActivityPage(title: (file.path as NSString).lastPathComponent, conductor: conductor))
                    case .computers:
                        ConductorComputers(conductor: conductor).modifier(ActivityPage(title: "Computers", conductor: conductor))
                    }
                }
        }
    }

    private var list: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                notice
                let waiting = conductor.waiting + conductor.forLater
                if !waiting.isEmpty {
                    title("Needs you")
                    ForEach(waiting, id: \.[row: "needs"]) { item in
                        ConductorCard(item: item, doing: conductor.doing[item.id], refused: conductor.refused[item.id],
                                      client: client) { path += $0 }
                            .padding(.bottom, 10)
                    }
                }
                offer
                if let working = conductor.state?.working, !working.isEmpty {
                    title("Working")
                    ForEach(working, id: \.[row: "working"]) { item in
                        Button { open(item) } label: { WorkingRow(item: item) }
                            .buttonStyle(PressScaleStyle())
                            .disabled(item.away && item.job == nil)   // its chat is on a computer that is off
                            .accessibilityHint(item.job == nil ? "Opens its chat" : "Opens the job")
                            .padding(.bottom, 10)
                    }
                }
                if let background = conductor.state?.background, !background.isEmpty {
                    title("In the background")
                    ForEach(allBackground ? background : Array(background.prefix(6)), id: \.[row: "background"]) { item in backgroundRow(item) }
                    if background.count > 6 { more($allBackground, count: background.count) }
                }
                ForEach(days, id: \.title) { day in
                    title(day.title)
                    ForEach(day.items, id: \.[row: day.title]) { item in
                        Button { open(item) } label: { DoneRow(item: item) }
                            .buttonStyle(.plain)
                            .disabled(item.away && item.job == nil)
                    }
                }
                if let done = conductor.state?.done, done.count > 6 { more($allDone, count: done.count) }
                if conductor.state?.isEmpty ?? true { empty }
            }
            .padding(.horizontal, 16)
            .padding(.bottom, 24)
            .animation(still ? nil : .snappy(duration: 0.28), value: order)
        }
        .softScrollEdges()
        .task(id: client.connection == .online) {
            guard client.connection != .online else { return away = false }
            try? await Task.sleep(for: .seconds(2))
            if !Task.isCancelled { away = true }
        }
    }

    /// What is where: the list moves when a job goes from one section to the next, not when its words change meanwhile.
    private var order: [String] {
        guard let state = conductor.state else { return [] }
        return (conductor.waiting + conductor.forLater + state.working + state.background + state.done).map(\.id)
    }

    /// Done today and yesterday, the newest few until more is asked for.
    private var days: [(title: String, items: [ConductorItem])] {
        let done = conductor.state?.done ?? []
        let shown = allDone ? done : Array(done.prefix(6))
        let today = shown.filter { Calendar.current.isDateInToday(Date(timeIntervalSince1970: $0.at)) }
        let before = shown.filter { !Calendar.current.isDateInToday(Date(timeIntervalSince1970: $0.at)) }
        return [("Done today", today), ("Done yesterday", before)].filter { !$0.1.isEmpty }.map { (title: $0.0, items: $0.1) }
    }

    /// Why nothing moves, when that is so.
    @ViewBuilder private var notice: some View {
        if away {
            Notice(icon: "wifi.slash", text: "Can't reach the computer, so this is how things stood. If it is asleep, work goes on when it wakes.")
        } else if let name = conductor.state?.unreachable {
            Notice(icon: "wifi.slash", text: "\(ConductorWords.away(name)) This is how things stood.")
        } else if let until = conductor.state?.pausedUntil {
            Notice(icon: "hourglass", text: until > 0 ? "Out of usage. Work goes on by itself, \(ConductorWords.goesOn(until))."
                                                      : "Out of usage. Work goes on by itself once there is more.")
        }
    }

    /// Conductor knows one computer and the app has more: once, until it is taken up or put away.
    @ViewBuilder private var offer: some View {
        let others = client.apartFromConductor
        if !offerDone, !others.isEmpty, conductor.state?.unreachable == nil {
            LinkOffer(others: others.map(\.name)) { path.append(.computers) } putAway: {
                withAnimation(still ? nil : .snappy(duration: 0.28)) { offerDone = true }
            }
            .padding(.top, 18)
            .padding(.bottom, 10)
        }
    }

    private var empty: some View {
        VStack(spacing: 12) {
            ConductorMark(size: 48)
            Text("Nothing going on")
                .themeFont(.headline)
            Text("Work you hand to Conductor shows up here while it runs, and what came of it after.")
                .themeFont(.subheadline)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
        .padding(.horizontal, 24)
        .padding(.top, 120)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
    }

    private func title(_ text: String) -> some View {
        Text(text)
            .themeFont(.footnote, weight: .semibold)
            .foregroundStyle(.secondary)
            .accessibilityAddTraits(.isHeader)
            .padding(.horizontal, 4)
            .padding(.top, 18)
            .padding(.bottom, 8)
    }

    private func more(_ all: Binding<Bool>, count: Int) -> some View {
        Button(all.wrappedValue ? "Show fewer" : "Show all \(count)") {
            withAnimation(still ? nil : .snappy(duration: 0.25)) { all.wrappedValue.toggle() }
        }
        .buttonStyle(.plain)
        .themeFont(.subheadline, weight: .medium)
        .foregroundStyle(theme.accent ?? Color.accentColor)
        .padding(.leading, 38)
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }

    /// A worker of Conductor's opens its page; what belongs to another chat opens that chat.
    private func open(_ item: ConductorItem) {
        if let job = item.job { path.append(.job(job)) } else if !item.chat.isEmpty { client.openChat(of: item) }
    }

    /// A watch, a reminder or a scheduled prompt: a tap offers what can be done with it.
    private func backgroundRow(_ item: ConductorItem) -> some View {
        Menu {
            Section(item.line.isEmpty ? item.headline : item.line) {
                Group {
                    if item.kind == .prompt { Button("Run it now", systemImage: "play") { Task { await client.runNow(item) } } }
                    if !item.chat.isEmpty, item.chat != client.conductorChat {
                        Button("Open its chat", systemImage: "bubble.left") { client.openChat(of: item) }
                    }
                    Button(item.kind == .watch ? "Stop watching" : "Cancel it", systemImage: "trash", role: .destructive) {
                        Task { await client.cancel(item) }
                    }
                }
                .disabled(item.away)
            }
        } label: {
            BackgroundRow(item: item, doing: conductor.doing[item.id], refused: conductor.refused[item.id])
        }
        .buttonStyle(.plain)
    }
}

/// What every page of the sheet shares: the sheet's ground, a title in the bar and a way out of the whole of it.
private struct ActivityPage: ViewModifier {
    let title: String
    let conductor: ConductorModel
    @Environment(\.theme) private var theme

    func body(content: Content) -> some View {
        content
            .background(theme.backgroundColor.ignoresSafeArea())
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { conductor.sheet = nil } label: { Image(systemName: "xmark") }
                        .accessibilityLabel("Close")
                }
            }
    }
}

private struct Notice: View {
    let icon: String
    let text: String
    @Environment(\.theme) private var theme

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: icon)
                .font(.system(size: 14, weight: .medium))
                .foregroundStyle(ConductorTone.amber)
                .accessibilityHidden(true)
            Text(text)
                .themeFont(.subheadline)
                .foregroundStyle(.primary)
        }
        .padding(14)
        .conductorCard(theme)
        .padding(.top, 12)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("conductor-notice")
    }
}

/// How long something has been going, kept by the phone's own clock.
private struct Elapsed: View {
    let since: Double

    var body: some View {
        if since > 0 {
            TimelineView(.periodic(from: .now, by: 20)) { context in
                let seconds = context.date.timeIntervalSince1970 - since
                Text(ConductorWords.clock(seconds))
                    .accessibilityLabel("for " + ConductorWords.spoken(seconds))
            }
            .monospacedDigit()
        }
    }
}

/// Something at work: where, what, for how long, and what it is doing now.
private struct WorkingRow: View {
    let item: ConductorItem
    /// In the chat: once it has taken two lines it keeps their room, or the chat would shift with each thing it goes on to.
    var steady = false
    @State private var tallest: CGFloat = 0
    @Environment(\.theme) private var theme

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            PanesDot(color: ConductorTone.of(item.state)).dotOnText()
            VStack(alignment: .leading, spacing: 3) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    name.lineLimit(2).frame(maxWidth: .infinity, alignment: .leading)
                    Group {
                        if item.state == .usage, item.next > 0 {
                            Text(ConductorWords.when(item.next))
                        } else if item.state != .queued {
                            Elapsed(since: item.since > 0 ? item.since : item.began)
                        }
                    }
                    .themeFont(.footnote)
                    .foregroundStyle(.secondary)
                }
                if !under.isEmpty {
                    Text(under)
                        .themeFont(.subheadline)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { if steady { tallest = max(tallest, $0) } }
                        .frame(minHeight: tallest, alignment: .top)
                }
            }
            .multilineTextAlignment(.leading)
        }
        .padding(16)
        .conductorCard(theme)
        .contentShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
        .accessibilityElement(children: .combine)
    }

    private var name: Text {
        let title = item.title.isEmpty ? item.chatTitle : item.title
        guard !item.place.isEmpty, title != item.place else {
            return Text(title.isEmpty ? item.place : title).font(theme.font(.callout, weight: .semibold)).foregroundStyle(.primary) + whose
        }
        return Text(item.place).font(theme.font(.callout, weight: .semibold)).foregroundStyle(.primary) + whose
            + Text("  " + title).font(theme.font(.callout)).foregroundStyle(.secondary)
    }

    /// The computer it is on, with several.
    private var whose: Text {
        Text(item.computer.isEmpty ? "" : " · \(item.computer)").font(theme.font(.callout)).foregroundStyle(.secondary)
    }

    /// Another chat's worker says whose it is.
    private var under: String {
        [item.mine || item.kind == .chat || item.chatTitle == item.title ? "" : item.chatTitle, item.line]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

/// A watch, a reminder or a scheduled prompt, with when it runs.
private struct BackgroundRow: View {
    let item: ConductorItem
    let doing: String?
    let refused: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                Image(systemName: item.kind == .watch ? "eye" : item.kind == .reminder ? "bell" : "clock")
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(.secondary)
                    .frame(width: 22)
                    .accessibilityHidden(true)
                heading(item.headline, on: item.computer)
                    .themeFont(.callout)
                    .foregroundStyle(.primary)
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(doing ?? when)
                    .themeFont(.footnote)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            if let refused {
                Text(refused).themeFont(.footnote).foregroundStyle(ConductorTone.red).padding(.leading, 34)
            }
        }
        .padding(.horizontal, 4)
        .padding(.vertical, 10)
        .frame(minHeight: 44)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private var when: String {
        item.kind == .watch ? "watching" : item.next > 0 ? ConductorWords.step(ConductorWords.when(item.next)) : ""
    }
}

/// Something that ended, and when.
private struct DoneRow: View {
    let item: ConductorItem

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Image(systemName: item.state == .stopped ? "xmark" : "checkmark")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(.secondary)
                .frame(width: 22)
                .accessibilityLabel(item.ending ?? "Done")
            heading(item.headline, on: item.computer)
                .themeFont(.callout)
                .foregroundStyle(.primary)
                .lineLimit(2)
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
            Text(ConductorWords.time(item.at))
                .themeFont(.footnote)
                .foregroundStyle(.secondary)
                .lineLimit(1)
        }
        .padding(.horizontal, 4)
        .padding(.vertical, 10)
        .frame(minHeight: 44)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

// MARK: - a job

/// One worker: what it was asked, what it is doing step by step, what it came back with or waits to be told, and a field
/// to tell it something. The page follows it live and stays put when it ends: what it did takes the place of what it is doing.
struct JobPage: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    @Environment(\.accessibilityReduceMotion) private var still
    let job: ConductorJobRef
    @ObservedObject var conductor: ConductorModel
    /// A word to one whose work was merged goes to a new worker that carries it on: its page takes this one's place.
    let carriedOn: (ConductorJobRef) -> Void

    @State private var full: ConductorJob?
    @StateObject private var follower = WorkFollower(limit: 8, brief: true)
    /// Its steps as a Vision from before sessions tells them: kinds of things, one after the other.
    @State private var log = StepLog()
    /// Why the page couldn't be read.
    @State private var missing: String?
    /// Why the last thing asked of it didn't work.
    @State private var refused: String?
    @State private var stopping = false
    @State private var allSteps = false
    @State private var openLists: Set<String> = []
    @FocusState private var typing: Bool

    /// The same worker as its chat's frames keep it, ahead of what was fetched.
    private var live: ChatCrewAgent? { client.crewAgents[job.chat]?.first { $0.id == job.agent } }
    /// Its row in the computer's list, which words how it stands.
    private var item: ConductorItem? { conductor.state?.item(job.item) }
    /// "" until it is known. The computer has one whose work it is merging as "working", which the worker isn't.
    private var state: String { merging ? "merging" : live?.state ?? full?.state ?? "" }
    private var working: Bool { state == "working" }
    private var merging: Bool { live?.merging ?? full?.merging ?? false }
    private var merged: Bool { live?.merged == true || full?.merged == true }
    private var toMerge: Bool { state == "review" && !merged && conductor.settled[job.item] == nil }
    private var title: String { full.map { $0.title.isEmpty ? job.title : $0.title } ?? job.title }

    private var question: ConductorItem? { conductor.question(of: job) }

    /// Read again when it moves on, or the computer is back.
    private var loadKey: String { "\(live?.state ?? item?.state.rawValue ?? "")|\(live?.queued ?? false)|\(away)|\(client.connection == .online)" }

    /// Its computer can't be reached: what is known of it stays to be read, and nothing can be asked of it.
    private var away: Bool { conductor.isAway(job) }
    /// At it just now, not waiting for its turn, more usage or its computer.
    private var busy: Bool { working && !merging && !isQueued && !isPaused && !away }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                header
                if let question {
                    ConductorCard(item: question, doing: conductor.doing[question.id], refused: conductor.refused[question.id],
                                  client: client, inWords: { typing = true }) { _ in }
                }
                if let missing, full == nil {
                    Text(missing).themeFont(.subheadline).foregroundStyle(.secondary)
                } else if full == nil {
                    ProgressView().frame(maxWidth: .infinity).padding(.top, 40)
                }
                if let full { report(full) }
                actions
                if follower.log.loaded { doings } else if follower.unknown || follower.failed != nil, !log.steps.isEmpty { steps }
                if let brief = full?.task, !brief.isEmpty { AskedCard(text: brief) }
                if let full { details(full) }
            }
            .padding(.horizontal, 20)
            .padding(.top, 8)
            .padding(.bottom, 24)
            .frame(maxWidth: .infinity, alignment: .leading)
            .animation(still ? nil : .snappy(duration: 0.28), value: state)
            .animation(still ? nil : .snappy(duration: 0.28), value: question?.id)
            .animation(still ? nil : .snappy(duration: 0.28), value: log.steps.count)
            .animation(still ? nil : .snappy(duration: 0.28), value: follower.log.rows.map(\.calls.count))
        }
        .scrollDismissesKeyboard(.interactively)
        .softScrollEdges()
        .accessibilityIdentifier("conductor-job")   // before the field, or the field is called this too
        .safeAreaInset(edge: .bottom, spacing: 0) {
            TellField(prompt: tellPrompt(conductor, job, working: working, toMerge: toMerge || merging), off: conductor.isDeaf(job), typing: $typing, send: send)
        }
        .modifier(ActivityPage(title: "", conductor: conductor))
        .task(id: loadKey) { await load() }
        .task(id: "\(loadKey)|\(busy)") { await follower.follow(job, with: client, working: busy) }
        .onChange(of: live?.steps, initial: true) { _, steps in
            if let steps, !steps.isEmpty { log.take(steps) }
        }
        .sensoryFeedback(trigger: state) { was, now in was == "working" && now != "working" ? .success : nil }
    }

    private func load() async {
        do {
            let now = try await client.fetchJob(job)
            full = now
            missing = nil
            if live?.steps.isEmpty ?? true { log.take(now.steps) }
        } catch {
            guard !Task.isCancelled else { return }
            missing = ConductorWords.explain(error)
        }
    }

    // MARK: its parts

    private var header: some View {
        VStack(alignment: .leading, spacing: 5) {
            if !job.whereabouts.isEmpty {
                heading(job.whereabouts, on: job.place.isEmpty ? "" : job.computer)
                    .themeFont(.subheadline, weight: .semibold)
                    .foregroundStyle(.secondary)
            }
            Text(title.isEmpty ? "Job" : title)
                .themeFont(.title2, weight: .bold)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if !state.isEmpty {
                let standing = standing
                HStack(spacing: 8) {
                    PanesDot(color: standing.tone)
                    Text(standing.words)
                        .themeFont(.subheadline, weight: .semibold)
                        .foregroundStyle(standing.tone == ConductorTone.idle ? Color.secondary : standing.tone)
                    Group {
                        if working, !isQueued, !isPaused {
                            Elapsed(since: live?.beganAt ?? full?.beganAt ?? 0)
                        } else if !working, !merging, question == nil, let worked = full?.workedS, worked >= 60 {
                            Text("took \(ConductorWords.clock(worked))")
                        }
                    }
                    .themeFont(.subheadline)
                    .foregroundStyle(.secondary)
                }
                .padding(.top, 2)
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("conductor-job-state")
            }
        }
    }

    private var isQueued: Bool { working && (live?.queued ?? full?.queued ?? false) }
    private var isPaused: Bool { working && (live?.retryAt ?? full?.retryAt ?? 0) > Date.now.timeIntervalSince1970 }

    private var standing: (words: String, tone: Color) {
        if away, working, let line = item?.line, !line.isEmpty { return (line, ConductorTone.idle) }   // "Waits for Mac mini to be back"
        if merging || (toMerge && conductor.doing[job.item] != nil) { return ("Merging", ConductorTone.green) }
        if question != nil, !working { return ("Has a question for you", ConductorTone.amber) }
        if state == "stopped", full?.gone != true, !(live?.question ?? full?.question ?? "").isEmpty {
            // Conductor has it: it is looking at the question, or passing the answer on. Its list says which.
            if let item, item.state == .working, !item.line.isEmpty { return (item.line, ConductorTone.violet) }
            return ("Has a question", ConductorTone.idle)
        }
        switch state {
        case "working":
            if isPaused { return ("Out of usage, goes on \(ConductorWords.goesOn(live?.retryAt ?? full?.retryAt ?? 0))", ConductorTone.idle) }
            return isQueued ? ("Waiting its turn", ConductorTone.idle) : ("Working", ConductorTone.violet)
        case "review": return toMerge ? ("Ready to merge", ConductorTone.green) : ("Merged", ConductorTone.green)
        case "failed": return ("Got stuck", ConductorTone.red)
        case "stopped": return (full?.gone == true ? "Closed" : "Stopped", ConductorTone.idle)
        default: return (merged ? "Merged" : "Done", ConductorTone.green)
        }
    }

    /// What it came back with: its summary, why it stopped, and its lists folded.
    @ViewBuilder private func report(_ full: ConductorJob) -> some View {
        if !working {
            let summary = full.report?.summary ?? ""
            VStack(alignment: .leading, spacing: 12) {
                if !full.error.isEmpty, full.error != summary, state == "failed" {
                    Text(ConductorWords.sentence(full.error))
                        .themeFont(.body)
                        .foregroundStyle(ConductorTone.red)
                        .textSelection(.enabled)
                }
                if !summary.isEmpty {
                    Text(summary)
                        .themeFont(.body)
                        .lineSpacing(4)
                        .textSelection(.enabled)
                }
            }
            let lists = lists(full.report)
            if !lists.isEmpty {
                VStack(spacing: 0) {
                    ForEach(Array(lists.enumerated()), id: \.element.title) { i, list in
                        if i > 0 { Divider().padding(.leading, 16) }
                        folding(list.title, list.items)
                    }
                }
                .conductorCard(theme)
            }
        }
    }

    private func lists(_ report: ConductorJob.Report?) -> [(title: String, items: [String])] {
        guard let report else { return [] }
        return [(title: "What changed", items: report.changes), (title: "What it checked", items: report.checks),
                (title: "What it found", items: report.findings), (title: "What it decided", items: report.decisions),
                (title: "Files it made", items: report.artifacts.map { ($0 as NSString).lastPathComponent })]
            .filter { !$0.items.isEmpty }
    }

    /// One of the report's lists as a row ("What it checked  3  ›") that opens in place.
    private func folding(_ title: String, _ items: [String]) -> some View {
        let open = openLists.contains(title)
        return VStack(alignment: .leading, spacing: 0) {
            Button {
                withAnimation(still ? nil : .snappy(duration: 0.25)) {
                    if open { openLists.remove(title) } else { openLists.insert(title) }
                }
            } label: {
                HStack(spacing: 8) {
                    Text(title).themeFont(.subheadline, weight: .medium).foregroundStyle(.primary)
                    Spacer(minLength: 0)
                    Text("\(items.count)").themeFont(.subheadline, digits: true).foregroundStyle(.secondary)
                    Image(systemName: "chevron.right")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.tertiary)
                        .rotationEffect(.degrees(open ? 90 : 0))
                }
                .padding(.horizontal, 16)
                .frame(minHeight: 48)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(open ? "Open" : "Folded")
            if open {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                        Text(item)
                            .themeFont(.callout)
                            .foregroundStyle(Color.primary.opacity(0.85))
                            .textSelection(.enabled)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 16)
                .transition(.opacity)
            }
        }
    }

    /// What a button of its own is doing. (A question that is the worker's own says it on its card.)
    private var doing: String? {
        if merging { return "Merging…" }
        return question?.id == job.item ? nil : conductor.doing[job.item]
    }

    /// Why the last thing asked of it didn't work, or its last merge.
    private var why: String? {
        if question?.id != job.item, let said = conductor.refused[job.item] { return said }
        if let refused { return refused }
        guard toMerge, doing == nil, let line = item?.whyNotMerged, !line.isEmpty else { return nil }
        return line
    }

    /// Merge, See the changes and Stop, as they apply.
    @ViewBuilder private var actions: some View {
        let branch = full?.branch ?? ""
        let changes = !branch.isEmpty && !merged
        if toMerge || merging || working || changes || why != nil {
            VStack(alignment: .leading, spacing: 10) {
                if let doing {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        Text(doing).themeFont(.subheadline, weight: .medium).foregroundStyle(.secondary)
                    }
                    .frame(minHeight: 36)
                    .accessibilityElement(children: .combine)
                } else {
                    PillRow {
                        if toMerge {
                            Button("Merge") { Task { await client.merge(job) } }.buttonStyle(ConductorPill(look: .merge)).off(away)
                        }
                        if changes {
                            NavigationLink("See the changes", value: ConductorPage.changes(job)).buttonStyle(ConductorPill()).off(away)
                        }
                        if working, away, let item, item.state == .queued {
                            // It hasn't begun there, so there is nothing to stop: it needn't begin at all.
                            Button("Close the job") { Task { await client.dismiss(item) } }.buttonStyle(ConductorPill())
                        } else if working {
                            Button(stopping ? "Stopping…" : "Stop", action: stop).buttonStyle(ConductorPill()).disabled(stopping).off(away)
                        }
                    }
                }
                if away, !working, let line = item?.line, !line.isEmpty { WaitsFor(line: line) }
                if let why {
                    Text(why)
                        .themeFont(.footnote)
                        .foregroundStyle(ConductorTone.red)
                        .accessibilityIdentifier("conductor-refused")
                }
            }
        }
    }

    /// What it is doing, in its own words: the last few things it said, and under each what it then ran, read and changed.
    /// Under the newest the calls themselves. All of it is a tap away.
    @ViewBuilder private var doings: some View {
        let said = follower.log.parts.filter { $0.who == .worker }
        // Once it is over its last words are its report, which is above.
        let parts = Array((working || said.last?.calls.isEmpty == false ? said : said.dropLast()).suffix(3))
        if !parts.isEmpty || (follower.log.loaded && !follower.log.rows.isEmpty) {
            VStack(alignment: .leading, spacing: 0) {
                VStack(alignment: .leading, spacing: 14) {
                    Text(working ? "What it's doing" : "What it did")
                        .themeFont(.footnote, weight: .semibold)
                        .foregroundStyle(.secondary)
                        .accessibilityAddTraits(.isHeader)
                    if parts.isEmpty {
                        Text(working ? "Getting started" : "It answered without running anything.").themeFont(.callout).foregroundStyle(.secondary)
                    }
                    ForEach(parts) { part in
                        WorkStep(part: part, look: part.id != parts.last?.id ? .done : busy ? .running : state == "failed" ? .failed : .done,
                                 listed: working && part.id == parts.last?.id)
                            .transition(.opacity)
                    }
                    if !follower.log.older.isEmpty {
                        Text("Update Vision on \(follower.log.older) to see each step.").themeFont(.footnote).foregroundStyle(.secondary)
                    }
                }
                .padding(16)
                .accessibilityElement(children: .contain)
                .accessibilityIdentifier("conductor-steps")
                Divider().padding(.leading, 16)
                NavigationLink(value: ConductorPage.session(job)) {
                    HStack(spacing: 8) {
                        Text("See the whole session").themeFont(.subheadline, weight: .medium).foregroundStyle(theme.accent ?? Color.accentColor)
                        Spacer(minLength: 0)
                        Image(systemName: "chevron.right").font(.system(size: 12, weight: .semibold)).foregroundStyle(.tertiary)
                    }
                    .padding(.horizontal, 16)
                    .frame(minHeight: 48)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("conductor-session-link")
            }
            .conductorCard(theme)
        }
    }

    /// What it did, newest last, with the one it is on still turning. The last few until more is asked for.
    private var steps: some View {
        let few = 6
        let shown = allSteps ? log.steps : Array(log.steps.suffix(few))
        return VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Steps")
                    .themeFont(.footnote, weight: .semibold)
                    .foregroundStyle(.secondary)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                if log.steps.count > few {
                    Button(allSteps ? "Show fewer" : "Show earlier") {
                        withAnimation(still ? nil : .snappy(duration: 0.25)) { allSteps.toggle() }
                    }
                    .buttonStyle(.plain)
                    .themeFont(.footnote, weight: .medium)
                    .foregroundStyle(theme.accent ?? Color.accentColor)
                    .contentShape(Rectangle().inset(by: -10))
                }
            }
            .padding(.bottom, 4)
            ForEach(shown) { step in
                let last = step.id == log.steps.last?.id
                HStack(alignment: .firstTextBaseline, spacing: 14) {
                    StepMark(look: !last ? .done : working && !isQueued && !isPaused ? .running : state == "failed" ? .failed : .done)
                    Text(ConductorWords.step(step.text))
                        .themeFont(.callout)
                        .foregroundStyle(last && working ? Color.primary : Color.primary.opacity(0.8))
                        .lineLimit(3)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .padding(.vertical, 8)
                .accessibilityElement(children: .combine)
                .transition(.opacity)
            }
        }
        .padding(.horizontal, 4)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("conductor-steps")
    }

    /// Where and with what it works, small and last.
    private func details(_ full: ConductorJob) -> some View {
        let rows = [("folder", full.folder), ("arrow.triangle.branch", full.branch),
                    ("cpu", [full.model, full.effort].filter { !$0.isEmpty }.joined(separator: " · "))].filter { !$0.1.isEmpty }
        return VStack(alignment: .leading, spacing: 8) {
            ForEach(rows, id: \.0) { icon, text in
                HStack(spacing: 10) {
                    Image(systemName: icon).font(.system(size: 12, weight: .medium)).frame(width: 18).accessibilityHidden(true)
                    Text(text).themeFont(.footnote).lineLimit(1).truncationMode(icon == "folder" ? .head : .middle)
                }
                .foregroundStyle(.secondary)
            }
        }
        .padding(.horizontal, 4)
    }

    // MARK: talking to it

    private func send(_ text: String) async -> Bool {
        refused = nil
        if let question { return await client.answer(question, text) }   // why it couldn't be sent is on the question's card
        do {
            let now = try await client.tell(job, text)
            UINotificationFeedbackGenerator().notificationOccurred(.success)
            if now.id == job.agent { full = now } else { carriedOn(job.carried(on: now)) }
            return true
        } catch {
            refused = ConductorWords.explain(error)
            UINotificationFeedbackGenerator().notificationOccurred(.error)
            return false
        }
    }

    private func stop() {
        guard !stopping else { return }
        stopping = true
        refused = nil
        Task {
            do {
                full = try await client.stop(job)
            } catch {
                refused = ConductorWords.explain(error)
                UINotificationFeedbackGenerator().notificationOccurred(.error)
            }
            stopping = false
        }
    }
}

/// A step's mark: a tick, a turning ring for the one it is on, a warning for the one it got stuck at.
private struct StepMark: View {
    enum Look { case done, running, failed }
    let look: Look

    var body: some View {
        Group {
            switch look {
            case .done: Image(systemName: "checkmark").foregroundStyle(ConductorTone.green).accessibilityHidden(true)
            case .running: Ring().accessibilityLabel("Now")
            case .failed: Image(systemName: "exclamationmark.triangle").foregroundStyle(ConductorTone.amber).accessibilityLabel("Got stuck")
            }
        }
        .font(.system(size: 13, weight: .semibold))
        .frame(width: 18)
    }

    /// A turning ring; with reduced motion it holds still.
    private struct Ring: View {
        @Environment(\.accessibilityReduceMotion) private var still
        @State private var turned = false

        var body: some View {
            Circle()
                .trim(from: 0, to: 0.75)
                .stroke(ConductorTone.violet, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                .frame(width: 13, height: 13)
                .rotationEffect(.degrees(turned ? 360 : 0))
                .onAppear {
                    guard !still else { return }
                    withAnimation(.linear(duration: 1).repeatForever(autoreverses: false)) { turned = true }
                }
                .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 5 }
        }
    }
}

/// What Conductor asked of a worker, which can run to a page: a few lines of it until a tap.
private struct AskedCard: View {
    let text: String
    @Environment(\.theme) private var theme
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var open = false

    var body: some View {
        let long = text.count > 260 || text.filter { $0 == "\n" }.count > 3
        VStack(alignment: .leading, spacing: 6) {
            Text("What Conductor asked for")
                .themeFont(.footnote, weight: .semibold)
                .foregroundStyle(.secondary)
                .accessibilityAddTraits(.isHeader)
            Text(text)
                .themeFont(.callout)
                .foregroundStyle(Color.primary.opacity(0.9))
                .lineSpacing(2)
                .lineLimit(open || !long ? nil : 4)
                .textSelection(.enabled)
            if long {
                Button(open ? "Show less" : "Show more") {
                    withAnimation(still ? nil : .snappy(duration: 0.25)) { open.toggle() }
                }
                .buttonStyle(.plain)
                .themeFont(.subheadline, weight: .medium)
                .foregroundStyle(theme.accent ?? Color.accentColor)
                .frame(minHeight: 30)
                .contentShape(Rectangle().inset(by: -8))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
        .conductorCard(theme)
    }
}

/// One thing a worker said it would do, and what it then did: a line that adds it up, or for the newest the last calls.
private struct WorkStep: View {
    let part: WorkRow
    let look: StepMark.Look
    let listed: Bool

    private static let few = 3

    var body: some View {
        let shown = listed ? part.calls.suffix(Self.few) : []
        let summed = part.calls.dropLast(shown.count)
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            StepMark(look: look)
            VStack(alignment: .leading, spacing: 7) {
                if !part.text.isEmpty {
                    Text(ReplyMarkdown.inline(part.text, cache: !listed))
                        .themeFont(.callout, weight: listed ? .medium : .regular)
                        .foregroundStyle(listed ? Color.primary : Color.primary.opacity(0.8))
                        .lineLimit(listed ? 6 : 3)
                }
                if !summed.isEmpty {
                    Text(ToolRow.summary(Array(summed)))
                        .themeFont(part.text.isEmpty ? .callout : .footnote)
                        .foregroundStyle(.secondary)
                }
                ForEach(Array(shown)) { call in line(call) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .accessibilityElement(children: .combine)
    }

    private func line(_ call: ToolRow) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: call.symbol)
                .font(.system(size: 11, weight: .medium))
                .frame(width: 16)
                .accessibilityHidden(true)
            if call.done {
                Text(call.line).lineLimit(1).truncationMode(.middle)
            } else {
                ScanText(text: call.line, scanning: look == .running, live: false)
            }
        }
        .themeFont(.footnote)
        .foregroundStyle(call.isError ? ConductorTone.red : call.done ? Color.secondary : Color.primary.opacity(0.85))
    }
}

// MARK: talking to it

@MainActor private func tellPrompt(_ conductor: ConductorModel, _ job: ConductorJobRef, working: Bool, toMerge: Bool) -> String {
    if conductor.isDeaf(job) { return "Not until \(job.computer.isEmpty ? "its computer" : job.computer) is back" }
    if conductor.question(of: job) != nil { return "Your answer" }
    if working { return "Tell this worker something" }
    return toMerge ? "Ask for changes" : "Ask it to carry on"
}

/// A word to a worker, at the foot of its page and of its session.
private struct TellField: View {
    let prompt: String
    let off: Bool
    var typing: FocusState<Bool>.Binding
    /// Whether it took the words: they stay in the field when it didn't.
    let send: (String) async -> Bool
    @Environment(\.theme) private var theme
    @Environment(\.accessibilityReduceMotion) private var still
    @State private var draft = ""
    @State private var sending = false
    /// Said to it just now, for a moment.
    @State private var told = false

    var body: some View {
        let text = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        VStack(alignment: .leading, spacing: 6) {
            if told {
                Label("Sent", systemImage: "checkmark")
                    .themeFont(.footnote, weight: .medium)
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 10)
                    .transition(.opacity)
            }
            HStack(alignment: .bottom, spacing: 8) {
                TextField(prompt, text: $draft, axis: .vertical)
                    .themeFont(.body)
                    .lineLimit(1...5)
                    .focused(typing)
                    .padding(.vertical, 10)
                    .padding(.leading, 10)
                    .accessibilityLabel(prompt)
                    .accessibilityIdentifier("conductor-tell")
                if !text.isEmpty || sending {
                    Button { say(text) } label: {
                        Group {
                            if sending {
                                ProgressView().controlSize(.small).tint(.white)
                            } else {
                                Image(systemName: "arrow.up").font(.system(size: 14, weight: .bold)).foregroundStyle(.white)
                            }
                        }
                        .frame(width: 32, height: 32)
                        .background(theme.accent ?? Color.accentColor, in: Circle())
                        .contentShape(Circle().inset(by: -6))
                    }
                    .buttonStyle(PressScaleStyle())
                    .disabled(sending)
                    .padding(.bottom, 5)
                    .accessibilityLabel("Send")
                    .transition(.scale(scale: 0.7).combined(with: .opacity))
                }
            }
            .padding(.horizontal, 8)
            .themeSurface(theme.composer, radius: 22)
            .off(off)
        }
        .padding(.horizontal, 12)
        .padding(.top, 6)
        .padding(.bottom, 8)
        .background(theme.backgroundColor.ignoresSafeArea())
        .animation(still ? nil : .snappy(duration: 0.2), value: text.isEmpty)
        .animation(still ? nil : .snappy(duration: 0.2), value: told)
    }

    private func say(_ text: String) {
        guard !text.isEmpty, !sending else { return }
        sending = true
        Task {
            if await send(text) {   // it has the words: the field is empty again and says so for a moment
                draft = ""
                typing.wrappedValue = false
                told = true
                Task {
                    try? await Task.sleep(for: .seconds(3))
                    told = false
                }
            }
            sending = false
        }
    }
}

// MARK: - its session

/// All a worker said and did, as a chat reads, and followed while it works: its calls open to what they ran and what came
/// back. It opens at its end and stays there as more comes, unless one has scrolled up to read.
struct SessionPage: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    let job: ConductorJobRef
    @ObservedObject var conductor: ConductorModel
    let carriedOn: (ConductorJobRef) -> Void

    @StateObject private var follower = WorkFollower(limit: 30)
    @State private var refused: String?
    /// What was said to it from here, and the last row there was then.
    @State private var told: [(text: String, after: Int)] = []
    @State private var place = ScrollPosition(edge: .bottom)
    @State private var atEnd = true
    @State private var hold = Hold()
    @FocusState private var typing: Bool

    /// What the scrolling needs to know from one moment to the next, which nothing is drawn from.
    private final class Hold {
        let view = TranscriptShotter.Box()
        var nearStart = false
        var fetching = false
        /// The first row that is laid out.
        var first: Int?
    }

    private var live: ChatCrewAgent? { client.crewAgents[job.chat]?.first { $0.id == job.agent } }
    private var item: ConductorItem? { conductor.state?.item(job.item) }
    private var away: Bool { conductor.isAway(job) }
    private var state: String { live?.state ?? (item?.state == .working ? "working" : item == nil ? "" : "stopped") }
    private var working: Bool { state == "working" && live?.merging != true }
    private var busy: Bool { working && live?.queued != true && (live?.retryAt ?? 0) <= Date.now.timeIntervalSince1970 && !away }

    var body: some View {
        let parts = follower.log.parts
        Group {
            if !parts.isEmpty {
                transcript(parts)
            } else if follower.log.loaded || follower.unknown {
                message(follower.unknown ? "Update Vision on \(job.computer.isEmpty ? "the computer" : job.computer) to read a worker's session here."
                        : working ? "Nothing yet. It is just starting." : "Its session isn't kept any more.")
            } else if let failed = follower.failed {
                message(failed)
            } else {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .accessibilityIdentifier("conductor-session")
        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(alignment: .leading, spacing: 0) {
                if let refused {
                    Text(refused)
                        .themeFont(.footnote)
                        .foregroundStyle(ConductorTone.red)
                        .padding(.horizontal, 20)
                        .accessibilityIdentifier("conductor-refused")
                }
                TellField(prompt: tellPrompt(conductor, job, working: working, toMerge: state == "review"), off: conductor.isDeaf(job), typing: $typing, send: send)
            }
        }
        .modifier(ActivityPage(title: live?.title ?? job.title, conductor: conductor))
        .task(id: "\(state)|\(busy)|\(client.connection == .online)") { await follower.follow(job, with: client, working: busy) }
    }

    private func transcript(_ parts: [WorkRow]) -> some View {
        ScrollView {
            // Not lazy: rows put in above the ones on screen must be as tall as they are for these to stay where they are.
            VStack(alignment: .leading, spacing: 18) {
                if follower.log.hasEarlier {
                    ProgressView().frame(maxWidth: .infinity).accessibilityLabel("Earlier")
                }
                if !follower.log.older.isEmpty {
                    Text("Update Vision on \(follower.log.older) to see what it ran as well.").themeFont(.footnote).foregroundStyle(.secondary)
                }
                ForEach(parts) { part in
                    row(part, last: part.id == parts.last?.id).id(part.id)
                }
                // Until it has taken it in, which is when it is in its session.
                ForEach(Array(waiting.enumerated()), id: \.offset) { _, text in
                    VStack(alignment: .trailing, spacing: 4) {
                        bubble(text).opacity(0.6)
                        if working { Text("It takes this in at its next step").themeFont(.caption).foregroundStyle(.secondary) }
                    }
                }
                if busy, parts.last.map({ $0.who != .worker || $0.calls.isEmpty }) ?? true {
                    ScanText(text: "Working…", scanning: true, live: false).themeFont(.subheadline).foregroundStyle(.secondary)
                }
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(alignment: .top) { TranscriptShotter(box: hold.view).frame(width: 0, height: 0) }
        }
        .scrollPosition($place)
        .defaultScrollAnchor(.bottom, for: .initialOffset)
        .defaultScrollAnchor(atEnd ? .bottom : nil, for: .sizeChanges)   // at its end it stays there as more comes
        // Rows that come in above move the page by as much as they are tall, so what is being read stays where it is.
        .onScrollGeometryChange(for: CGFloat.self) { $0.contentSize.height } action: { was, now in
            let first = follower.log.rows.first?.id
            if let first, let before = hold.first, first < before, !atEnd { hold.view.shift(by: now - was) }
            hold.first = first
        }
        .onScrollGeometryChange(for: [Bool].self) { g in
            let y = g.contentOffset.y + g.contentInsets.top
            return [y >= g.contentSize.height - g.containerSize.height - 40, y < 500]
        } action: { _, now in
            atEnd = now[0]
            hold.nearStart = now[1]
            if now[1] { Task { await earlier() } }
        }
        .scrollDismissesKeyboard(.interactively)
        .softScrollEdges()
        .overlay(alignment: .bottomTrailing) {
            if !atEnd {
                Button { withAnimation(.snappy) { place.scrollTo(edge: .bottom) } } label: {
                    Image(systemName: "arrow.down").font(.system(size: 15, weight: .semibold)).frame(width: 40, height: 40)
                        .background(.regularMaterial, in: Circle())
                }
                .buttonStyle(PressScaleStyle())
                .padding(16)
                .accessibilityLabel("To the end")
                .transition(.opacity)
            }
        }
        .animation(.snappy(duration: 0.2), value: atEnd)
    }

    @ViewBuilder private func row(_ part: WorkRow, last: Bool) -> some View {
        switch part.who {
        case .note:
            Text(part.text).themeFont(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center).frame(maxWidth: .infinity)
        case .asked where part.id == 0:
            AskedCard(text: part.text)
        case .asked:
            bubble(part.text)
        case .worker:
            VStack(alignment: .leading, spacing: 8) {
                if !part.text.isEmpty {
                    ReplyMarkdown(text: part.text, selectable: true).themeFont(.body).lineSpacing(5)
                }
                if !part.calls.isEmpty {
                    ToolBlock(rows: part.calls, settled: !(last && busy), live: false, chatID: "")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var waiting: [String] {
        told.filter { said in !follower.log.rows.contains { $0.who == .asked && $0.id > said.after && $0.text.contains(said.text) } }.map(\.text)
    }

    private func bubble(_ text: String) -> some View {
        Text(text)
            .themeFont(.body)
            .lineSpacing(4)
            .textSelection(.enabled)
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .foregroundStyle(theme.userInk ?? .primary)
            .modifier(UserBubble(theme: theme))
            .frame(maxWidth: .infinity, alignment: .trailing)
            .padding(.leading, 48)
    }

    private func earlier() async {
        guard !hold.fetching else { return }
        hold.fetching = true
        defer { hold.fetching = false }
        while hold.nearStart, follower.log.hasEarlier {
            let first = follower.log.rows.first?.id
            await follower.earlier(job, with: client)
            guard follower.log.rows.first?.id != first else { return }   // it couldn't be read: again with the next scroll
            try? await Task.sleep(for: .milliseconds(150))   // they are laid out, and the page has moved with them
        }
    }

    private func send(_ text: String) async -> Bool {
        refused = nil
        if let question = conductor.question(of: job) {
            if await client.answer(question, text) { return true }
            refused = conductor.refused[question.id]
            return false
        }
        do {
            let now = try await client.tell(job, text)
            UINotificationFeedbackGenerator().notificationOccurred(.success)
            if now.id != job.agent { carriedOn(job.carried(on: now)) } else { told.append((text, follower.log.rows.last?.id ?? 0)) }
            return true
        } catch {
            refused = ConductorWords.explain(error)
            UINotificationFeedbackGenerator().notificationOccurred(.error)
            return false
        }
    }

    private func message(_ text: String) -> some View {
        Text(text)
            .themeFont(.subheadline)
            .foregroundStyle(.secondary)
            .multilineTextAlignment(.center)
            .padding(32)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

// MARK: - its changes

/// What merging a job would bring in: its files, each opening to its lines, with Merge at the foot while it waits for it.
struct ChangesPage: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    let job: ConductorJobRef
    @ObservedObject var conductor: ConductorModel
    @Environment(\.dismiss) private var dismiss
    @State private var diff: WorkDiff?
    @State private var failed: String?

    private var item: ConductorItem? { conductor.state?.item(job.item) }

    /// Merge stays at the foot while it is being merged: refused, this is where it says why.
    private var toMerge: Bool {
        guard let item, conductor.settled[job.item] == nil else { return false }
        return item.state == .merge || item.isMerging
    }

    /// What Merge is doing, tapped here or anywhere else.
    private var doing: String? {
        if let doing = conductor.doing[job.item] { return doing }
        return item?.isMerging == true && conductor.refused[job.item] == nil ? "Merging…" : nil
    }

    private var why: String? {
        guard doing == nil else { return nil }
        if let said = conductor.refused[job.item] { return said }
        guard let line = item?.whyNotMerged, !line.isEmpty else { return nil }
        return line
    }

    var body: some View {
        Group {
            if let failed {
                message(failed)
            } else if let diff, diff.files.isEmpty {
                message("Nothing changed yet.")
            } else if let diff {
                files(diff)
            } else {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { if toMerge { mergeBar } }
        .modifier(ActivityPage(title: "Changes", conductor: conductor))
        .task {
            guard diff == nil else { return }
            do { diff = try await client.changes(job) } catch {
                guard !Task.isCancelled else { return }
                failed = ConductorWords.explain(error)
            }
        }
    }

    private func files(_ diff: WorkDiff) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    heading([job.whereabouts, job.title].filter { !$0.isEmpty }.joined(separator: ": "), on: job.computer)
                        .themeFont(.headline)
                    HStack(spacing: 6) {
                        let count = diff.files.count + diff.more
                        Text("\(count) file\(count == 1 ? "" : "s")").foregroundStyle(.secondary)
                        Text("+\(diff.files.reduce(0) { $0 + max($1.added, 0) })").foregroundStyle(ConductorTone.green)
                        Text("−\(diff.files.reduce(0) { $0 + max($1.removed, 0) })").foregroundStyle(ConductorTone.red)
                    }
                    .themeFont(.subheadline, digits: true)
                }
                .padding(.horizontal, 4)
                .accessibilityElement(children: .combine)
                LazyVStack(spacing: 0) {
                    ForEach(Array(diff.files.enumerated()), id: \.element.id) { i, file in
                        if i > 0 { Divider().padding(.leading, 16) }
                        NavigationLink(value: ConductorPage.file(job, file)) { row(file) }.buttonStyle(.plain)
                    }
                    if diff.more > 0 {
                        Divider().padding(.leading, 16)
                        Text("\(diff.more) more file\(diff.more == 1 ? "" : "s") not listed here")
                            .themeFont(.footnote)
                            .foregroundStyle(.secondary)
                            .frame(maxWidth: .infinity, minHeight: 44)
                    }
                }
                .conductorCard(theme)
            }
            .padding(16)
        }
        .softScrollEdges()
    }

    private func row(_ file: WorkDiff.File) -> some View {
        let folder = (file.path as NSString).deletingLastPathComponent
        return HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 1) {
                Text((file.path as NSString).lastPathComponent)
                    .themeFont(.subheadline, weight: .medium)
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                    .truncationMode(.middle)
                if !folder.isEmpty {
                    Text(folder).themeFont(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.head)
                }
            }
            Spacer(minLength: 8)
            HStack(spacing: 6) {
                if file.added < 0 {
                    Text("binary").foregroundStyle(.secondary)
                } else {
                    if file.added > 0 { Text("+\(file.added)").foregroundStyle(ConductorTone.green) }
                    if file.removed > 0 { Text("−\(file.removed)").foregroundStyle(ConductorTone.red) }
                }
            }
            .themeFont(.footnote, weight: .medium, digits: true)
            Image(systemName: "chevron.right").font(.system(size: 12, weight: .semibold)).foregroundStyle(.tertiary)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 9)
        .frame(minHeight: 50)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    /// Merged, it goes back to the page it came from, which says so.
    private var mergeBar: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let why {
                Text(why)
                    .themeFont(.footnote)
                    .foregroundStyle(ConductorTone.red)
                    .padding(.horizontal, 6)
                    .accessibilityIdentifier("conductor-refused")
            }
            Button { Task { if await client.merge(job) { dismiss() } } } label: {
                HStack(spacing: 8) {
                    if let doing {
                        ProgressView().tint(.white)
                        Text(doing)
                    } else {
                        Text("Merge")
                    }
                }
                .frame(maxWidth: .infinity, minHeight: 30)
            }
            .buttonStyle(ConductorPill(look: .merge))
            .disabled(doing != nil)
            .off(conductor.isAway(job))
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .background(theme.backgroundColor.ignoresSafeArea())
    }

    private func message(_ text: String) -> some View {
        Text(text)
            .themeFont(.subheadline)
            .foregroundStyle(.secondary)
            .multilineTextAlignment(.center)
            .padding(32)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// One file's change: each part under a quiet "Line N", added lines on green, removed ones on red, wrapped to the screen.
private struct FilePage: View {
    @EnvironmentObject private var client: VisionClient
    let job: ConductorJobRef
    let file: WorkDiff.File
    @State private var lines: [WorkDiff.Line]?
    @State private var cut = false
    @State private var failed: String?

    var body: some View {
        Group {
            if let failed {
                message(failed)
            } else if let lines, lines.isEmpty {
                message(file.added < 0 ? "Not a text file, so there are no lines to show." : "No changed lines to show.")
            } else if let lines {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 0) {
                        ForEach(lines) { line in row(line) }
                        if cut {
                            Text("The rest is too long to show here.")
                                .themeFont(.footnote)
                                .foregroundStyle(.secondary)
                                .padding(16)
                        }
                    }
                    .padding(.vertical, 8)
                }
                .softScrollEdges()
            } else {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .task {
            guard lines == nil else { return }
            do {
                let diff = try await client.changes(job, path: file.path)
                lines = diff.lines
                cut = diff.cut
            } catch {
                guard !Task.isCancelled else { return }
                failed = ConductorWords.explain(error)
            }
        }
    }

    private func message(_ text: String) -> some View {
        Text(text)
            .themeFont(.subheadline)
            .foregroundStyle(.secondary)
            .multilineTextAlignment(.center)
            .padding(32)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    @ViewBuilder private func row(_ line: WorkDiff.Line) -> some View {
        let tone: Color? = line.kind == .added ? .green : line.kind == .removed ? .red : nil
        if line.kind == .hunk {
            Text(line.text)
                .themeFont(.caption, weight: .semibold)
                .foregroundStyle(.secondary)
                .padding(.horizontal, 16)
                .padding(.top, line.id == 0 ? 4 : 18)
                .padding(.bottom, 6)
        } else {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(line.kind == .added ? "+" : line.kind == .removed ? "−" : " ")
                    .foregroundStyle(tone ?? .clear)
                    .frame(width: 10)
                Text(line.text.isEmpty ? " " : line.text)
                    .foregroundStyle(tone == nil ? Color.primary.opacity(0.6) : Color.primary)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .font(.system(size: 12, design: .monospaced))
            .padding(.horizontal, 12)
            .padding(.vertical, 1.5)
            .background((tone ?? .clear).opacity(tone == nil ? 0 : 0.12))
        }
    }
}

// MARK: - its computers

/// In Activity, while Conductor works on one of the app's computers only: an offer, once, with a way to put it away.
private struct LinkOffer: View {
    let others: [String]
    let open: () -> Void
    let putAway: () -> Void
    @Environment(\.theme) private var theme

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Let Conductor work on \(others.formatted(.list(type: .and))) too")
                        .themeFont(.callout, weight: .semibold)
                        .foregroundStyle(.primary)
                    Text("One Conductor for all your computers, the same whichever of them the app is on.")
                        .themeFont(.subheadline)
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
                Button(action: putAway) {
                    Image(systemName: "xmark")
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(.secondary)
                        .frame(width: 28, height: 20)
                        .contentShape(Rectangle().inset(by: -12))
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Don't offer this again")
            }
            Button("Set it up", action: open).buttonStyle(ConductorPill(look: .accent))
        }
        .padding(16)
        .conductorCard(theme)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("conductor-offer")
    }
}

/// Asked where computers are added, right after another one was, which is when it first matters. "Not now" leaves the line in
/// the drawer and the offer in Activity.
struct AsksForOneConductor: ViewModifier {
    @EnvironmentObject private var client: VisionClient
    @ObservedObject var conductor: ConductorModel
    @AppStorage("conductorOfferDone") private var offerDone = false
    @State private var asks = false
    @State private var opens = false

    /// Not before the new one has said which computer it is, and the one in use how its Conductor stands.
    private var due: Bool {
        client.addedComputer && !offerDone && conductor.state?.isShared == false && !client.apartFromConductor.isEmpty
    }

    func body(content: Content) -> some View {
        let names = [client.currentConnection?.name].compactMap { $0 } + client.apartFromConductor.map(\.name)
        let two = names.count == 2
        content
            .task(id: due) {
                guard due else { return }
                try? await Task.sleep(for: .milliseconds(700))   // the camera, or the page it was typed on, goes first
                guard !Task.isCancelled else { return }
                asks = true
                client.addedComputer = false
            }
            .onDisappear { client.addedComputer = false }   // later it would come out of nowhere
            .alert(two ? "Use one Conductor for \(names.formatted(.list(type: .and)))?" : "Use one Conductor for all your computers?", isPresented: $asks) {
                Button("Not now", role: .cancel) {}
                Button("Set it up") { opens = true }
            } message: {
                Text("It lives on one of them and works on the other\(two ? "" : "s") too. Every app shows the same one.")
            }
            .navigationDestination(isPresented: $opens) {
                ConductorComputers(conductor: conductor)
                    .navigationTitle("Conductor")
                    .navigationBarTitleDisplayMode(.inline)
            }
    }
}

/// Which computers Conductor works on. Until they are linked: which one it is to live on, which others it works on, and
/// what the user agrees to, said before anything is done. After that, how each of them is, and a way to let one go.
struct ConductorComputers: View {
    @EnvironmentObject private var client: VisionClient
    @ObservedObject var conductor: ConductorModel
    @Environment(\.theme) private var theme
    /// The computer picked for it to live on (nil: the one in use), and those it isn't to work on.
    @State private var picked: UUID?
    @State private var without: Set<UUID> = []
    @State private var leaving: ConductorState.Computer?
    /// The line in the drawer that leads here has done its work.
    @AppStorage("conductorOfferSeen") private var offerSeen = false

    private var computers: [ConductorState.Computer] { conductor.state?.computers ?? [] }
    private var working: Bool { conductor.linking?.isWorking ?? false }

    /// The computer to ask: the one it lives on, or is to live on. One this phone isn't paired with is asked through the one in use.
    private var lives: SavedConnection? {
        if let home = conductor.state?.home, !computers.isEmpty { return client.paired(home.machine, name: home.name) ?? client.currentConnection }
        return client.savedConnections.first { $0.id == picked } ?? client.currentConnection
    }
    private var livesName: String {
        if let home = conductor.state?.home, !computers.isEmpty { return home.name }
        return lives?.name ?? "this computer"
    }

    /// The app's computers it doesn't work on yet.
    private var apart: [SavedConnection] {
        client.savedConnections.filter { saved in
            guard saved.id != lives?.id else { return false }
            guard let machine = saved.machine else { return !computers.contains { $0.name == saved.name } }
            return machine != lives?.machine && !computers.contains { $0.machine == machine }
        }
    }
    private var others: [SavedConnection] { apart.filter { !without.contains($0.id) } }
    private var names: String { others.map(\.name).formatted(.list(type: .and)) }

    var body: some View {
        Form {
            if case .done(let joined) = conductor.linking {
                Section { ForEach(joined, id: \.self) { said($0, icon: "checkmark.circle.fill", tone: .green) } }
            }
            if conductor.state?.home == nil {
                Section { Text("Update Vision on \(client.currentConnection?.name ?? "the computer") first.").foregroundStyle(.secondary) }
            } else {
                if computers.isEmpty { whereItLives } else { list }
                if !apart.isEmpty { linking }
                if apart.isEmpty || !showsAgain, case .failed(let why, _) = conductor.linking {
                    Section { said(why, icon: "exclamationmark.triangle.fill", tone: .orange) }
                }
            }
        }
        .animation(.snappy(duration: 0.28), value: computers.map(\.machine))
        .onAppear { offerSeen = true }
        .onDisappear { if !working { conductor.linking = nil } }   // read by now
        .alert("Unlink \(leaving?.name ?? "it")?", isPresented: Binding(get: { leaving != nil }, set: { if !$0 { leaving = nil } }),
               presenting: leaving) { computer in
            Button("Cancel", role: .cancel) {}
            Button("Unlink", role: .destructive) { Task { await client.unlinkConductor(computer) } }
        } message: { computer in
            Text("Conductor on \(livesName) stops working there, and \(computer.name) has its own Conductor back as it was.")
        }
    }

    private var showsAgain: Bool { if case .failed(_, again: true) = conductor.linking { true } else { false } }

    private var whereItLives: some View {
        Section {
            ForEach(client.savedConnections) { saved in
                let chosen = saved.id == lives?.id
                Button {
                    picked = saved.id
                    conductor.linking = nil
                } label: {
                    HStack {
                        Text(saved.name)
                        Spacer(minLength: 12)
                        if chosen {
                            Image(systemName: "checkmark").fontWeight(.semibold).foregroundStyle(theme.accent ?? Color.accentColor).accessibilityHidden(true)
                        }
                    }
                    .contentShape(Rectangle())
                }
                .foregroundStyle(.primary)
                .accessibilityAddTraits(chosen ? .isSelected : [])
            }
            .disabled(working)
        } header: {
            Text("Where should Conductor live?")
        } footer: {
            Text("Pick the one that is usually on. What the others have going joins it there.")
        }
    }

    private var list: some View {
        Section {
            ForEach(computers) { computer in
                HStack(spacing: 10) {
                    Circle().fill(computer.online ? Color.green : .orange).frame(width: 9, height: 9).accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(computer.name)
                        Text(standing(computer)).themeFont(.footnote).foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityElement(children: .combine)
                    if !computer.home {
                        Button("Unlink") { leaving = computer }
                            .buttonStyle(.borderless)
                            .disabled(working || client.connection != .online)
                            .accessibilityLabel("Unlink \(computer.name)")
                    }
                }
            }
            if apart.isEmpty, case .working(let words) = conductor.linking { spinner(words) }
        } header: {
            Text("Works on")
        } footer: {
            Text("It is the same Conductor whichever of them the app is on. Work runs on the computer its project is on.")
        }
    }

    private func standing(_ computer: ConductorState.Computer) -> String {
        if !computer.trouble.isEmpty { return computer.trouble }
        if !computer.online { return "Can't be reached right now." }
        let places = computer.places == 0 ? "No projects yet" : "\(computer.places) project\(computer.places == 1 ? "" : "s")"
        return computer.home ? "Conductor lives here · \(places)" : places
    }

    @ViewBuilder private var linking: some View {
        if apart.count > 1 {
            Section {
                ForEach(apart) { saved in
                    Toggle(saved.name, isOn: Binding(get: { !without.contains(saved.id) },
                                                     set: { if $0 { without.remove(saved.id) } else { without.insert(saved.id) } }))
                }
                .disabled(working)
            } header: {
                Text(computers.isEmpty ? "Works on these too" : "Not linked yet")
            }
        }
        if !others.isEmpty {
            Section {
                Text("""
                    Conductor on \(livesName) can then start work, run commands and read files on \(names), and ask you before it \
                    merges, pushes or deletes, as it does now. Apps connected to \(names) show the same Conductor.
                    """)
                    .themeFont(.subheadline)
                    .accessibilityIdentifier("conductor-agreement")
                if case .working(let words) = conductor.linking {
                    spinner(words)
                } else {
                    if case .failed(let why, again: true) = conductor.linking { said(why, icon: "exclamationmark.triangle.fill", tone: .orange) }
                    Button {
                        guard let lives else { return }
                        Task { await client.linkConductor(on: lives, to: others) }
                    } label: {
                        Text(showsAgain ? "Try again" : "Link \(names)").fontWeight(.semibold).frame(maxWidth: .infinity)
                    }
                    .accessibilityIdentifier("conductor-link")
                }
            } header: {
                Text("What that means")
            }
        }
    }

    private func spinner(_ words: String) -> some View {
        HStack(spacing: 10) {
            ProgressView()
            Text(words).foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
    }

    private func said(_ words: String, icon: String, tone: Color) -> some View {
        Label {
            Text(words).themeFont(.subheadline)
        } icon: {
            Image(systemName: icon).foregroundStyle(tone)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("conductor-link-said")
    }
}

/// The way there from where the app's computers are managed. Nothing with a single computer, or a Vision from before this.
struct ConductorComputersRow: View {
    @ObservedObject var conductor: ConductorModel

    static func applies(_ conductor: ConductorModel, _ client: VisionClient) -> Bool {
        guard let state = conductor.state, state.home != nil else { return false }
        return state.isShared || client.hasOtherMachines
    }

    var body: some View {
        if let state = conductor.state {
            NavigationLink {
                ConductorComputers(conductor: conductor)
                    .navigationTitle("Conductor")
                    .navigationBarTitleDisplayMode(.inline)
            } label: {
                LabeledContent {
                    Text(state.isShared ? "Shared" : "One each")
                } label: {
                    SettingsLabel("Conductor", systemImage: "point.3.connected.trianglepath.dotted", tint: .purple)
                }
            }
            .accessibilityIdentifier("conductor-computers")
        }
    }
}

/// How much Conductor's jobs say in its chat while they are at work. Nothing where its Vision is from before they did.
struct JobUpdatesRow: View {
    @ObservedObject var conductor: ConductorModel

    var body: some View {
        if let level = conductor.state?.updates {
            NavigationLink {
                JobUpdatesPage(conductor: conductor)
            } label: {
                LabeledContent {
                    Text(level.name)
                } label: {
                    SettingsLabel("Updates on jobs", systemImage: "text.bubble", tint: .purple)
                }
            }
            .accessibilityIdentifier("job-updates")
        }
    }
}

private struct JobUpdatesPage: View {
    @EnvironmentObject private var client: VisionClient
    @ObservedObject var conductor: ConductorModel
    @Environment(\.theme) private var theme
    @State private var refused: String?

    var body: some View {
        Form {
            Section {
                ForEach(UpdatesLevel.allCases) { level in
                    let chosen = conductor.state?.updates == level
                    Button {
                        Task { refused = await client.setUpdates(level) }
                    } label: {
                        HStack(spacing: 12) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(level.name)
                                Text(level.says).themeFont(.footnote).foregroundStyle(.secondary)
                            }
                            .multilineTextAlignment(.leading)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            Image(systemName: "checkmark")
                                .fontWeight(.semibold)
                                .foregroundStyle(theme.accent ?? Color.accentColor)
                                .opacity(chosen ? 1 : 0)
                                .accessibilityHidden(true)
                        }
                        .contentShape(Rectangle())
                    }
                    .foregroundStyle(.primary)
                    .accessibilityAddTraits(chosen ? .isSelected : [])
                    .accessibilityIdentifier("job-updates-\(level.rawValue)")
                }
            } header: {
                Text("While a job is at work, Conductor's chat shows")
            } footer: {
                VStack(alignment: .leading, spacing: 8) {
                    if let refused { Text(refused).foregroundStyle(ConductorTone.red) }
                    Text("None of it makes your phone buzz. For one job, tell Conductor: “keep me posted on this one”, or “quiet until it's done”.")
                }
            }
        }
        .navigationTitle("Updates on jobs")
        .navigationBarTitleDisplayMode(.inline)
    }
}
