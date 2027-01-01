import ActivityKit
import AppIntents
import Foundation

/// Vision's Live Activity: the Dynamic Island and Lock Screen show a live voice call (whether it is
/// hearing you, thinking or speaking, with mute and hang-up) or a spoken reply (with stop), so the
/// app can sit in the background.  Compiled into the app and the widget extension; the widget draws
/// it, the app starts, updates and ends it.
struct VisionCallAttributes: ActivityAttributes {
    enum Mood: String, Codable, Hashable {
        case starting, listening, hearing, thinking, speaking, muted, error
    }

    struct ContentState: Codable, Hashable {
        var mood: Mood
        /// A word or two: "Listening", "Thinking", or what went wrong.
        var caption: String
        var muted: Bool
    }

    var startedAt: Date
    /// A live voice call; false for a spoken reply outside one (no timer, no mute, stop instead of hang-up).
    var call = true
}

/// Where the island's buttons land.  The intents run in the app's process (that is what a
/// `LiveActivityIntent` is), and the app sets these.  Unset in the widget.
@MainActor
enum CallRemote {
    static var toggleMute: (() -> Void)?
    static var end: (() -> Void)?
    static var stopSpeaking: (() -> Void)?
}

struct StopSpeakingIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "Stop Vision speaking"
    static let isDiscoverable = false

    init() {}

    @MainActor
    func perform() async throws -> some IntentResult {
        CallRemote.stopSpeaking?()
        return .result()
    }
}

struct ToggleCallMuteIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "Mute or unmute Vision"
    static let isDiscoverable = false

    init() {}

    @MainActor
    func perform() async throws -> some IntentResult {
        CallRemote.toggleMute?()
        return .result()
    }
}

struct EndCallIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "End voice chat with Vision"
    static let isDiscoverable = false

    init() {}

    @MainActor
    func perform() async throws -> some IntentResult {
        CallRemote.end?()
        return .result()
    }
}

/// The chats' card on the Lock Screen and in the Dynamic Island: each chat that has been at work a while, by name,
/// what it asks when it needs you, and its reply once it is finished. The machine works out what it shows
/// (vision/liveactivity.py) and starts, changes and ends it through Apple, so it follows the chats with the app shut;
/// while the app is open it keeps the card in step itself (ThreadsLiveActivity). Through Apple the rows come sealed
/// (`enc`, opened with PushKey as the card is drawn), so only the counts pass readable.
/// (Called what it was when it showed project threads only: a push starts the card by this name.)
struct VisionThreadsAttributes: ActivityAttributes {
    struct Row: Codable, Hashable {
        var title: String
        /// "waiting_on_you", "working", "done" or "failed"; of a project's threads (an older Vision) also "landing" and "ready_for_review".
        var state: String
        /// The chat a tap opens; nil from an older Vision, as all that follows.
        var chat: String?
        /// Since when it is at work (seconds since 1970), for the timer.
        var since: Double?
        /// How many agents of its own are at work.
        var agents: Int?
        /// What it asks, its reply, or why it failed, as plain words; `more`: there is more of it in the app.
        var text: String?
        var more: Bool?
        /// `text` is a command it wants to run ("Run git push").
        var run: Bool?
        /// What answers it, or stops it; none from an older Vision, or when it takes more than a button.
        var buttons: [RemoteButton]?

        var finished: Bool { state == "done" || state == "failed" }
        var started: Date? { since.map(Date.init(timeIntervalSince1970:)) }
    }

    struct ContentState: Codable, Hashable {
        /// The rows as they are: from the open app, which hears them over the paired connection.
        var rows: [Row]
        var working: Int
        var needsYou: Int
        var ready: Int
        /// The rows sealed for this phone: from a push, which carries them through Apple.
        var enc: String?
        /// Whether the card stays up (finished, it does for a while); nil from an older Vision.
        var open: Bool?
        /// When the card that ends now leaves the Lock Screen (seconds since 1970).
        var until: Double?

        /// What the card lists: the rows, or the sealed ones opened; none when they can't be (a phone that
        /// has since re-paired, say), and the counts carry the card.
        var shownRows: [Row] {
            guard rows.isEmpty, let enc, let plain = PushKey.unseal(enc) else { return rows }
            return (try? JSONDecoder().decode([Row].self, from: plain)) ?? []
        }

        /// Something is working or waiting on you: what a card is started for.
        var busy: Bool { working > 0 || needsYou > 0 }
        var active: Bool { open ?? busy }

        /// "1 needs you · 2 working", "Done".
        var headline: String { counts.isEmpty ? "Done" : counts.joined(separator: " · ") }

        /// The first of it, for the Dynamic Island, which has no room for both: "1 needs you".
        var brief: String { counts.first ?? "Done" }

        private var counts: [String] {
            var parts: [String] = []
            if needsYou > 0 { parts.append("\(needsYou) need\(needsYou == 1 ? "s" : "") you") }
            if working > 0 { parts.append("\(working) working") }
            return parts
        }

        /// The card with no words on it, for a phone that hides them on its Lock Screen (the machine does the same: `hidden`).
        var wordless: ContentState {
            var out = self
            out.rows = rows.map { Row(title: "A chat", state: $0.state, chat: $0.chat, since: $0.since, agents: $0.agents) }
            return out
        }
    }

    /// The computer whose chats these are (its machine id), for a phone paired with several; nil from an older Vision.
    var machine: String?
}

extension VisionThreadsAttributes {
    /// A button on the card was carried out: the row says so at once, and the computer's word on it follows.
    static func pressed(_ path: String, chat: String) async {
        for card in Activity<VisionThreadsAttributes>.activities {
            var state = card.content.state
            var rows = state.shownRows
            guard let i = rows.firstIndex(where: { $0.chat == chat && ($0.buttons ?? []).contains { $0.path == path } }) else { continue }
            if rows[i].state == "waiting_on_you" {
                rows[i].state = "working"
                rows[i].text = nil
                rows[i].run = nil
                state.needsYou = max(0, state.needsYou - 1)
                state.working += 1
            }
            rows[i].buttons = nil
            state.rows = rows
            state.enc = nil
            await card.update(ActivityContent(state: state, staleDate: nil))
        }
    }
}
