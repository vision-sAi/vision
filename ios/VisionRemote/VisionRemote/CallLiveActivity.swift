import ActivityKit
import Foundation

/// The app's side of the call's Live Activity (drawn by the VisionActivity extension): started with
/// the call, told each change of state, ended with it.  Needs "Live Activities" allowed for Vision in
/// Settings; without it the call simply runs without one.
@MainActor
final class CallLiveActivity {
    private var activity: Activity<VisionCallAttributes>?
    private var shown: VisionCallAttributes.ContentState?

    /// `call`: false for a spoken reply outside a call.  iOS only lets an activity start while the app
    /// is in front, so a reply that begins with the phone locked plays without one.
    func start(_ state: VisionCallAttributes.ContentState, call: Bool = true) {
        guard activity == nil, ActivityAuthorizationInfo().areActivitiesEnabled else { return }
        Self.endLeftovers()
        do {
            activity = try Activity.request(
                attributes: VisionCallAttributes(startedAt: .now, call: call),
                content: ActivityContent(state: state, staleDate: nil)
            )
            shown = state
        } catch {
            print("live activity: \(error)")
        }
    }

    func update(_ state: VisionCallAttributes.ContentState) {
        guard let activity, state != shown else { return }
        shown = state
        Task { await activity.update(ActivityContent(state: state, staleDate: nil)) }
    }

    func end() {
        guard let activity else { return }
        self.activity = nil
        shown = nil
        Task { await activity.end(nil, dismissalPolicy: .immediate) }
    }

    /// A call cut off by a force quit or crash leaves its activity behind; clear it on the way back in.
    static func endLeftovers() {
        for activity in Activity<VisionCallAttributes>.activities {
            Task { await activity.end(nil, dismissalPolicy: .immediate) }
        }
    }
}

/// The app's side of the chats' card (VisionThreadsAttributes, drawn by the VisionActivity
/// extension). From launch on it hands the machine the tokens Apple needs to start and change the card
/// with the app shut; while the app is open it starts, changes and ends the card itself as the machine says.
@MainActor
final class ThreadsLiveActivity {
    typealias Card = Activity<VisionThreadsAttributes>
    /// Takes (kind, token, machine): "start" for the token that lets the machine start a card, "card" for each
    /// card's own, which changes and ends it, with the computer whose card it is.
    typealias Register = (String, String, String?) -> Void

    static let shared = ThreadsLiveActivity()
    private var watching = false
    private var followed: Set<String> = []
    /// After the last chat is done, the card stays this long where the machine doesn't say (its LINGER_S).
    static let linger: TimeInterval = 15 * 60

    /// Take the card off the Lock Screen now (Settings › Notifications turned it off).
    func endAll() {
        for card in Card.activities { dismiss(card) }
    }

    /// The token a machine starts a card with, if Apple has given one.
    var startToken: String? { Card.pushToStartToken.map(Self.hex) }

    func watch(register: @escaping Register) {
        guard !watching else { return }
        watching = true
        Task {
            for await token in Card.pushToStartTokenUpdates {
                register("start", Self.hex(token), nil)
            }
        }
        Task {
            for await card in Card.activityUpdates {
                follow(card, register)
            }
        }
        for card in Card.activities {
            follow(card, register)
        }
    }

    /// The tokens Apple has already given, handed over again: Apple only sends a token anew when it changes, so
    /// on every connect, a machine that missed one (or restarted, or wants this phone's key with it) has them.
    func reregister(_ register: Register) {
        if let startToken { register("start", startToken, nil) }
        // Only a card still up: an ended one lingers in the list, and its token would pass for a live card.
        for card in Card.activities where up(card) {
            if let token = card.pushToken { register("card", Self.hex(token), card.attributes.machine) }
        }
    }

    private func follow(_ card: Card, _ register: @escaping Register) {
        guard followed.insert(card.id).inserted else { return }
        // One started by a computer that hasn't heard yet that this phone wants none.
        guard NotificationPrefs.current.liveCard else { dismiss(card); return }
        // The open app and a push can both have started one for the same computer: the newer stays.
        for other in Card.activities where other.id != card.id && up(other) && other.attributes.machine == card.attributes.machine {
            dismiss(other)
        }
        Task {
            for await token in card.pushTokenUpdates {
                register("card", Self.hex(token), card.attributes.machine)
            }
        }
    }

    /// What the machine in use says the card shows (hello, or a "threads_live" frame). `onScreen`: the chat being read in
    /// the app right now, whose reply needs no card.
    func apply(_ said: VisionThreadsAttributes.ContentState, machine: String?, onScreen: String?) {
        let prefs = NotificationPrefs.current
        guard prefs.liveCard else { endAll(); return }   // turned off in Settings › Notifications
        let state = prefs.preview ? said : said.wordless
        let current = Card.activities.first { up($0) && ($0.attributes.machine == machine || $0.attributes.machine == nil) }
        let content = ActivityContent(state: state, staleDate: nil)
        if !state.busy, let onScreen, state.rows.allSatisfy({ $0.chat == onScreen }) {
            if let current { dismiss(current) }
        } else if state.active {
            if let current {
                Task { await current.update(content) }
            } else if state.busy, ActivityAuthorizationInfo().areActivitiesEnabled {
                let attributes = VisionThreadsAttributes(machine: machine)
                do {
                    _ = try Card.request(attributes: attributes, content: content, pushType: .token)
                } catch {
                    // No push here (a simulator without it, say): the card still runs while the app is open.
                    _ = try? Card.request(attributes: attributes, content: content, pushType: nil)
                }
            }
        } else if let current {
            let until = state.until.map(Date.init(timeIntervalSince1970:)) ?? .now.addingTimeInterval(Self.linger)
            Task { await current.end(content, dismissalPolicy: until > .now ? .after(until) : .immediate) }
        }
    }

    /// `chat` was opened from its card: a card that only says it is done has been read.
    func read(chat: String) {
        for card in Card.activities where !card.content.state.busy {
            let rows = card.content.state.shownRows
            if rows.allSatisfy({ $0.chat == chat }) { dismiss(card) }
        }
    }

    private func up(_ card: Card) -> Bool { [.active, .stale].contains(card.activityState) }

    private func dismiss(_ card: Card) {
        Task { await card.end(nil, dismissalPolicy: .immediate) }
    }

    private static func hex(_ data: Data) -> String {
        data.map { String(format: "%02x", $0) }.joined()
    }
}
