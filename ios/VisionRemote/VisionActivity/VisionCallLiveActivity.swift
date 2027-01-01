import ActivityKit
import AppIntents
import SwiftUI
import WidgetKit

@main
struct VisionActivityBundle: WidgetBundle {
    var body: some Widget {
        VisionCallLiveActivity()
        VisionThreadsLiveActivity()
        VisionWidget()
        UsageWidget()
        NextUpWidget()
        ComputerWidget()
        MessageWidget()
        TalkWidget()
        MessageControl()
    }
}

/// The chats at work, and what came of them. One chat has the card to itself: its name, how long it has been at it, what it
/// asks, with the buttons that answer it, and its reply when it is done. Several are a line each. In the Dynamic Island,
/// Vision's scout and the time or the count (orange when something needs you), the rest when held.
struct VisionThreadsLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: VisionThreadsAttributes.self) { context in
            LockScreenChats(state: context.state, machine: context.attributes.machine)
                .activityBackgroundTint(VisionPalette.backdrop.opacity(0.92))
                .activitySystemActionForegroundColor(VisionPalette.glow)
        } dynamicIsland: { context in
            let state = context.state
            let rows = state.shownRows
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    HStack(spacing: 8) {
                        ChatsFace(state: state, rows: rows, width: 30)
                        Text("Vision").font(.headline)
                    }
                    .padding(.leading, 4)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    Group {
                        if rows.count == 1 { ChatStatus(row: rows[0]) } else { Text(state.brief).foregroundStyle(.secondary) }
                    }
                    .font(.subheadline.weight(.medium))
                    .lineLimit(1)
                    .padding(.top, 5)   // level with the name across from it
                    .padding(.trailing, 4)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    Group {
                        if let row = rows.first, rows.count == 1 {
                            VStack(alignment: .leading, spacing: 5) {
                                HStack {
                                    VStack(alignment: .leading, spacing: 5) {
                                        Text(row.title).font(.subheadline.weight(.semibold)).lineLimit(1)
                                        if let command = row.command {   // no room for the sentence over it
                                            GlanceCommand(command: command, onDark: true, bare: true)
                                        } else {
                                            ChatWords(row: row, lines: row.acts ? 2 : 3)
                                        }
                                    }
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    StopChat(row: row, machine: context.attributes.machine)
                                }
                                ChatActions(row: row, machine: context.attributes.machine)
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                        } else {
                            ChatRows(rows: Array(rows.prefix(3)), machine: context.attributes.machine)
                        }
                    }
                    .padding(.horizontal, 4)
                }
            } compactLeading: {
                ChatsFace(state: state, rows: rows, width: 24)
            } compactTrailing: {
                ChatsMark(state: state, rows: rows, timer: true)
            } minimal: {
                ChatsMark(state: state, rows: rows, timer: false)
            }
            .keylineTint(VisionPalette.glow)
            .widgetURL(chatLink(rows, context.attributes.machine))
        }
    }
}

/// Where a tap on the card goes: the first chat on it.
private func chatLink(_ rows: [VisionThreadsAttributes.Row], _ machine: String?) -> URL {
    rows.first?.chat.map { GlanceLink.chat($0, machine: machine) } ?? GlanceLink.chats
}

private struct LockScreenChats: View {
    var state: VisionThreadsAttributes.ContentState
    var machine: String?

    var body: some View {
        let rows = state.shownRows
        VStack(alignment: .leading, spacing: 7) {
            if let row = rows.first, rows.count == 1 {
                HStack(spacing: 10) {
                    ChatsFace(state: state, rows: rows, width: 28)
                    Text(row.title).font(.headline).foregroundStyle(.white).lineLimit(1)
                    Spacer(minLength: 8)
                    ChatStatus(row: row).font(.subheadline.weight(.medium)).lineLimit(1).layoutPriority(1)
                    StopChat(row: row, machine: machine)
                }
                ChatWords(row: row, lines: row.acts ? 3 : 4)
                ChatActions(row: row, machine: machine)
            } else {
                HStack(spacing: 10) {
                    ChatsFace(state: state, rows: rows, width: 28)
                    Text("Vision").font(.headline).foregroundStyle(.white)
                    Spacer(minLength: 8)
                    Text(state.headline)
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(state.needsYou > 0 ? Color.orange : VisionPalette.glow)
                        .lineLimit(1)
                }
                ChatRows(rows: rows, machine: machine)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .widgetURL(chatLink(rows, machine))
    }
}

/// Vision's scout as things stand: thinking, curious when it needs you, pleased when it is done.
private struct ChatsFace: View {
    var state: VisionThreadsAttributes.ContentState
    var rows: [VisionThreadsAttributes.Row]
    var width: CGFloat

    var body: some View {
        VisionFace(mood: mood, width: width, animated: false)
    }

    private var mood: VisionFaceMood {
        if state.needsYou > 0 { return .listening }
        if state.working > 0 { return .thinking }
        return rows.first?.state == "failed" ? .error : .speaking
    }
}

/// The island's other end: a mark when something needs you or is over, else the time (one chat) or how many.
private struct ChatsMark: View {
    var state: VisionThreadsAttributes.ContentState
    var rows: [VisionThreadsAttributes.Row]
    var timer: Bool

    var body: some View {
        Group {
            if state.needsYou > 0 {
                Image(systemName: "questionmark.bubble.fill").foregroundStyle(.orange)
            } else if state.working > 0 {
                if timer, state.working == 1, let started = rows.first(where: { !$0.finished })?.started {
                    CallTimer(startedAt: started).minimumScaleFactor(0.6).frame(width: 40).foregroundStyle(VisionPalette.glow)
                } else if state.working > 1 {
                    Text("\(state.working)").monospacedDigit().foregroundStyle(VisionPalette.glow)
                } else {
                    Image(systemName: "ellipsis").foregroundStyle(VisionPalette.glow)
                }
            } else {
                let failed = rows.first?.state == "failed"
                Image(systemName: failed ? "exclamationmark.triangle.fill" : "checkmark").foregroundStyle(failed ? VisionPalette.trouble : .green)
            }
        }
        .font(.caption.weight(.bold))
    }
}

/// How a chat stands, in a word or a running clock.
private struct ChatStatus: View {
    var row: VisionThreadsAttributes.Row

    var body: some View {
        switch row.state {
        case "done": Label("Done", systemImage: "checkmark").labelStyle(.tight).foregroundStyle(.green)
        case "failed": Label("Stopped", systemImage: "exclamationmark.triangle.fill").labelStyle(.tight).foregroundStyle(VisionPalette.trouble)
        case "waiting_on_you": Text("Needs you").foregroundStyle(.orange)
        case "ready_for_review": Text("To review").foregroundStyle(.green)
        case "landing": Text("Landing").foregroundStyle(VisionPalette.glow)
        default:
            if let started = row.started {
                CallTimer(startedAt: started).frame(maxWidth: 64, alignment: .trailing).foregroundStyle(VisionPalette.glow)
            } else {
                Text("Working").foregroundStyle(VisionPalette.glow)
            }
        }
    }
}

private struct TightLabelStyle: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 4) {
            configuration.icon.imageScale(.small)
            configuration.title
        }
    }
}

private extension LabelStyle where Self == TightLabelStyle {
    static var tight: TightLabelStyle { .init() }
}

private extension VisionThreadsAttributes.Row {
    /// The command it wants a yes for.
    var command: String? { run == true ? text.map { $0.hasPrefix("Run ") ? String($0.dropFirst(4)) : $0 } : nil }
    /// There are buttons under its words, which take the room of a line or two.
    var acts: Bool { state == "waiting_on_you" ? !(buttons ?? []).isEmpty : state == "done" && chat != nil && !(text ?? "").isEmpty }
}

/// Under a chat's words: the answers to what it asks, or what to do with its reply (which opens the app: nothing can be
/// typed on a card).
private struct ChatActions: View {
    var row: VisionThreadsAttributes.Row
    var machine: String?

    var body: some View {
        if row.acts, let chat = row.chat {
            if row.state == "waiting_on_you" {
                GlanceButtons(buttons: row.buttons ?? [], by: machine, chat: chat, onDark: true)
            } else {
                HStack(spacing: 8) {
                    link("Reply", "arrowshape.turn.up.left", GlanceLink.chat(chat, machine: machine, then: .reply))
                    link("Read aloud", "speaker.wave.2", GlanceLink.chat(chat, machine: machine, then: .read))
                }
            }
        }
    }

    private func link(_ words: String, _ symbol: String, _ to: URL) -> some View {
        Link(destination: to) {
            Label(words, systemImage: symbol).labelStyle(.tight).padding(.horizontal, 13).modifier(GlancePill(primary: false, height: 29, onDark: true))
        }
    }
}

/// Stops the chat at work, beside its clock.
private struct StopChat: View {
    var row: VisionThreadsAttributes.Row
    var machine: String?

    var body: some View {
        if row.state == "working", let button = row.buttons?.first, let chat = row.chat {
            Button(intent: PressIntent(button, machine: machine, chat: chat)) {
                Image(systemName: "stop.fill").font(.system(size: 12, weight: .semibold)).foregroundStyle(.white)
                    .frame(width: 32, height: 32).background(.white.opacity(0.15), in: Circle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Stop")
        }
    }
}

/// Under a chat's name: its reply or its question in up to `lines`, or what it is doing.
private struct ChatWords: View {
    var row: VisionThreadsAttributes.Row
    var lines: Int

    var body: some View {
        if let command = row.command {
            GlanceCommand(command: command, onDark: true)
        } else if let text = row.text, !text.isEmpty {
            FittedReply(text: text, more: row.more ?? false, lines: lines)
                .font(.subheadline)
                .foregroundStyle(.white.opacity(0.86))
        } else if !row.finished {
            Text(doing).font(.subheadline).foregroundStyle(.white.opacity(0.7)).lineLimit(1)
        }
    }

    private var doing: String {
        if row.state == "waiting_on_you" { return "It's waiting on you" }
        guard let agents = row.agents, agents > 0 else { return "Working on it" }
        return agents == 1 ? "An agent is at work" : "\(agents) agents are at work"
    }
}

/// A reply in the room there is: as many whole sentences as fit, so it stops where a sentence does and not in the middle of a
/// word. One whose first sentence alone is too long is cut with an ellipsis.
private struct FittedReply: View {
    var text: String
    var more: Bool
    var lines: Int

    var body: some View {
        ViewThatFits(in: .vertical) {
            ForEach(Self.beginnings(of: text, more: more), id: \.self) { Text($0).fixedSize(horizontal: false, vertical: true) }
            Text(text).lineLimit(lines)
        }
        .frame(maxWidth: .infinity, maxHeight: CGFloat(lines) * 20.5, alignment: .topLeading)
    }

    /// The whole of it, then with a sentence less each time.
    static func beginnings(of text: String, more: Bool) -> [String] {
        var ends: [String.Index] = []
        text.enumerateSubstrings(in: text.startIndex..., options: [.bySentences, .substringNotRequired]) { _, range, _, _ in ends.append(range.upperBound) }
        let whole = text.trimmingCharacters(in: .whitespaces)
        return ends.reversed().map { text[..<$0].trimmingCharacters(in: .whitespaces) }
            .map { $0 == whole && !more || $0.hasSuffix("…") ? $0 : $0 + " …" }
    }
}

/// One line per chat: a dot in its state's colour, its name, and where it stands; with two, what it says as well.
private struct ChatRows: View {
    var rows: [VisionThreadsAttributes.Row]
    var machine: String?

    var body: some View {
        VStack(alignment: .leading, spacing: rows.count > 2 ? 4 : 6) {
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                Link(destination: row.chat.map { GlanceLink.chat($0, machine: machine) } ?? GlanceLink.chats) {
                    VStack(alignment: .leading, spacing: 1) {
                        HStack(spacing: 8) {
                            Circle().fill(Self.color(row.state)).frame(width: 7, height: 7)
                            Text(row.title).foregroundStyle(.white).lineLimit(1)
                            if let command = row.command, command.count <= 24 {
                                Text(command).font(.system(size: 12, design: .monospaced)).foregroundStyle(.white.opacity(0.7)).lineLimit(1).layoutPriority(1)
                            }
                            Spacer(minLength: 8)
                            // A yes from here only to a command that can be read here.
                            if let command = row.command, command.count <= 24, let allow = row.buttons?.first, let chat = row.chat {
                                Button(intent: PressIntent(allow, machine: machine, chat: chat)) {
                                    Text(allow.label).padding(.horizontal, 12).modifier(GlancePill(primary: true, height: 24, onDark: true))
                                }
                                .buttonStyle(.plain)
                            } else {
                                ChatStatus(row: row).lineLimit(1).layoutPriority(1)
                            }
                        }
                        .font(.subheadline)
                        if rows.count <= 2, (row.command?.count ?? 99) > 24, let text = row.text, !text.isEmpty {
                            Text(text).font(.footnote).foregroundStyle(.white.opacity(0.7)).lineLimit(1).padding(.leading, 15)
                        }
                    }
                }
            }
        }
    }

    static func color(_ state: String) -> Color {
        switch state {
        case "waiting_on_you": return .orange
        case "done", "ready_for_review": return .green
        case "failed": return VisionPalette.trouble
        default: return VisionPalette.glow
        }
    }
}

/// Vision in the Dynamic Island and on the Lock Screen.  A call shows Vision's scout, a mark for who is talking
/// (a waveform while it hears you, a speaker while Vision speaks), a call timer, and mute + hang-up;
/// a spoken reply shows the speaker and a stop button.  Both work without opening the app.
struct VisionCallLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: VisionCallAttributes.self) { context in
            LockScreenCall(state: context.state, attributes: context.attributes)
                .activityBackgroundTint(VisionPalette.backdrop.opacity(0.92))
                .activitySystemActionForegroundColor(VisionPalette.glow)
        } dynamicIsland: { context in
            let state = context.state
            let attributes = context.attributes
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    HStack(spacing: 8) {
                        CallFace(mood: state.mood, width: 34)
                        Text("Vision").font(.headline)
                    }
                    .padding(.leading, 4)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    if attributes.call {
                        CallTimer(startedAt: attributes.startedAt)
                            .font(.headline)
                            .foregroundStyle(.secondary)
                            .padding(.trailing, 4)
                    }
                }
                DynamicIslandExpandedRegion(.bottom) {
                    HStack(spacing: 8) {
                        StateMark(mood: state.mood)
                            .font(.subheadline.weight(.semibold))
                        Text(state.caption)
                            .font(.subheadline.weight(.medium))
                            .foregroundStyle(moodColor(state.mood))
                            .lineLimit(1)
                        Spacer()
                        CallButtons(call: attributes.call, muted: state.muted)
                    }
                    .padding(.horizontal, 4)
                }
            } compactLeading: {
                CallFace(mood: state.mood, width: 24)
            } compactTrailing: {
                // Who is talking, at a glance; between turns a call shows its timer.
                if state.mood.shown || !attributes.call {
                    StateMark(mood: state.mood)
                        .font(.caption.weight(.bold))
                } else {
                    CallTimer(startedAt: attributes.startedAt)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(moodColor(state.mood))
                        .frame(width: 40)
                }
            } minimal: {
                StateMark(mood: state.mood)
                    .font(.caption.weight(.bold))
            }
            .keylineTint(VisionPalette.glow)
        }
    }
}

private struct LockScreenCall: View {
    var state: VisionCallAttributes.ContentState
    var attributes: VisionCallAttributes

    var body: some View {
        HStack(spacing: 12) {
            CallFace(mood: state.mood, width: 44)
            VStack(alignment: .leading, spacing: 2) {
                Text("Vision").font(.headline).foregroundStyle(.white)
                HStack(spacing: 6) {
                    StateMark(mood: state.mood)
                    Text(state.caption).foregroundStyle(moodColor(state.mood))
                    if attributes.call {
                        Text("·").foregroundStyle(.white.opacity(0.5))
                        CallTimer(startedAt: attributes.startedAt).foregroundStyle(.white.opacity(0.7))
                    }
                }
                .font(.subheadline)
                .lineLimit(1)
            }
            Spacer()
            CallButtons(call: attributes.call, muted: state.muted)
        }
        .padding(16)
    }
}

private struct CallButtons: View {
    var call: Bool
    var muted: Bool

    var body: some View {
        HStack(spacing: 10) {
            if call {
                Button(intent: ToggleCallMuteIntent()) {
                    Image(systemName: muted ? "mic.slash.fill" : "mic.fill")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(muted ? Color.red : Color.white)
                        .frame(width: 40, height: 40)
                        .background(Color.white.opacity(0.16), in: Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(muted ? "Unmute" : "Mute")
                Button(intent: EndCallIntent()) {
                    Image(systemName: "phone.down.fill")
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 40, height: 40)
                        .background(Color.red, in: Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("End voice chat")
            } else {
                Button(intent: StopSpeakingIntent()) {
                    Image(systemName: "stop.fill")
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 40, height: 40)
                        .background(Color.white.opacity(0.16), in: Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Stop speaking")
            }
        }
    }
}

/// Vision's scout, still: widgets draw one frame, so it holds the face for the state rather than animating it.
private struct CallFace: View {
    var mood: VisionCallAttributes.Mood
    var width: CGFloat

    var body: some View {
        VisionFace(mood: face, width: width, animated: false)
    }

    private var face: VisionFaceMood {
        switch mood {
        case .starting, .muted: return .idle
        case .listening, .hearing: return .listening
        case .thinking: return .thinking
        case .speaking: return .speaking
        case .error: return .error
        }
    }
}

/// One symbol for the state: whose voice it is right now, or why neither.
private struct StateMark: View {
    var mood: VisionCallAttributes.Mood

    var body: some View {
        Image(systemName: symbol)
            .foregroundStyle(moodColor(mood))
            .accessibilityHidden(true)
    }

    private var symbol: String {
        switch mood {
        case .starting: return "circle.dotted"
        case .listening: return "mic.fill"
        case .hearing: return "waveform"
        case .thinking: return "ellipsis"
        case .speaking: return "speaker.wave.2.fill"
        case .muted: return "mic.slash.fill"
        case .error: return "exclamationmark.triangle.fill"
        }
    }
}

/// Counts up from the start of the call, the way the phone app's own call timer does.
private struct CallTimer: View {
    var startedAt: Date

    var body: some View {
        Text(timerInterval: startedAt...Date.distantFuture, countsDown: false)
            .monospacedDigit()
            .multilineTextAlignment(.trailing)
    }
}

private extension VisionCallAttributes.Mood {
    /// States worth the compact island's corner over the timer.
    var shown: Bool {
        switch self {
        case .hearing, .thinking, .speaking, .muted, .error: return true
        case .starting, .listening: return false
        }
    }
}

private func moodColor(_ mood: VisionCallAttributes.Mood) -> Color {
    switch mood {
    case .muted, .error: return VisionPalette.trouble
    case .starting, .listening, .thinking: return .secondary
    case .hearing, .speaking: return VisionPalette.glow
    }
}
