import AppIntents
import Foundation
import Security
import SwiftUI
import UserNotifications
import WidgetKit

/// A button that carries something out on the computer: a POST to `path` with `body`, as the computer wrote it.
struct RemoteButton: Codable, Hashable {
    var label: String
    var path: String
    var body: [String: String]
}

/// What the Home Screen widgets show, as the computer's `GET /widgets` answers it: what needs you and what is at work,
/// the subscriptions' usage, and what is next on the schedule. Shared by the app (it hands the widgets its pairing,
/// and draws these views on its `--open widgets` screen) and VisionActivity, where the widgets live.
struct Glance: Codable, Equatable {
    struct Threads: Codable, Equatable {
        var working: Int
        var needsYou: Int
        var ready: Int
        var rows: [Row]
        var projects: Int
    }

    struct Row: Codable, Equatable, Hashable {
        var title: String
        var state: String
        var project: String
        var projectTitle: String
    }

    struct Provider: Codable, Equatable {
        var provider: String
        var label: String
        var windows: [Window]
    }

    struct Window: Codable, Equatable {
        var label: String
        var usedPercent: Double?
        var resetsAt: Double?
    }

    struct Next: Codable, Equatable, Hashable {
        var id: String
        var title: String
        var kind: String
        var at: Double

        var reminder: Bool { kind != "task" && kind != "checkin" }
    }

    struct Chat: Codable, Equatable, Hashable {
        var chat: String
        var title: String
        var busy: Bool
        var last: String
        var updated: Double
    }

    /// One thing going on: a chat, or a job of Conductor's (vision/liveactivity.py widget_rows).
    struct Item: Codable, Equatable, Hashable, Identifiable {
        var id: String
        var title: String
        /// The project it is in, "" when it is in none.
        var place: String
        /// "waiting_on_you", "ready_for_review", "failed", "working" or "done".
        var state: String
        var text: String
        var chat: String
        var since: Double
        var at: Double
        /// The computer its chat is on, when that isn't the one that said so.
        var machine: String?
        /// `text` is a command it wants to run.
        var run: Bool?
        var buttons: [RemoteButton]?

        /// "Marquee", or what it is called when it is in no project.
        var name: String { place.isEmpty ? title : place }
        /// "Marquee: Login bug".
        var full: String { place.isEmpty || place == title ? title : "\(place): \(title)" }
        var started: Date? { since > 0 ? Date(timeIntervalSince1970: since) : nil }
        var command: String? { run == true ? (text.hasPrefix("Run ") ? String(text.dropFirst(4)) : text) : nil }
    }

    struct Board: Codable, Equatable {
        var needsCount: Int
        var workingCount: Int
        var needs: [Item]
        var working: [Item]
        var done: [Item]
    }

    struct Computer: Codable, Equatable {
        var name: String
        var cpu: Int?
        var memory: Int?
        var disk: Int?
        var uptime: Double?
        var voiceOn: Bool
        var update: String?
        /// How many of its chats are at work; nil from an older Vision.
        var working: Int?
    }

    var name: String
    var at: Double
    var threads: Threads
    var usage: [Provider]
    var next: Next?
    // Newer than the first widgets: optional, so an answer without them still reads.
    var upcoming: [Next]?
    var chats: [Chat]?
    var computer: Computer?
    var board: Board?
    var machine: String?

    static func decode(_ data: Data) throws -> Glance {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(Glance.self, from: data)
    }

    func encoded() -> Data? {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        return try? encoder.encode(self)
    }
}

/// Where a widget's tap lands in the app (ChatView.open(link:)).
enum GlanceLink {
    static let compose = URL(string: "vision://compose")!
    static let usage = URL(string: "vision://usage")!
    static let scheduled = URL(string: "vision://scheduled")!
    static let projects = URL(string: "vision://projects")!
    static let chats = URL(string: "vision://chats")!
    static let talk = URL(string: "vision://talk")!
    static let conductor = URL(string: "vision://conductor")!

    /// What to do once the chat is up: put the keyboard out, or read its last reply aloud.
    enum Then: String { case reply, read }

    /// `machine`: the computer it is on, switched to when it isn't the one in use.
    static func chat(_ id: String, machine: String? = nil, then: Then? = nil) -> URL {
        var parts = URLComponents(string: "vision://chat/\(id)")
        let asks = [machine.map { URLQueryItem(name: "machine", value: $0) }, then.map { URLQueryItem(name: "then", value: $0.rawValue) }].compactMap { $0 }
        if !asks.isEmpty { parts?.queryItems = asks }
        return parts?.url ?? chats
    }
}

enum GlanceError: Error {
    case notPaired, outdated, unreachable
}

/// GET /widgets from the computer: its main address first, its Wi-Fi one when the main one can't be reached.
enum GlanceFetch {
    static func fetch(_ pairing: SharedPairing.Pairing?) async throws -> Glance {
        guard let pairing, !pairing.token.isEmpty else { throw GlanceError.notPaired }
        for address in pairing.addresses {
            guard let base = URL(string: address) else { continue }
            // Its Wi-Fi address is used over HTTPS, and only once what answers there has proved it is the computer (Proven).
            guard let routed = await Proven.route(base, token: pairing.token) else { continue }
            var req = URLRequest(url: routed.appendingPathComponent("widgets"))
            req.timeoutInterval = 10   // (a widget has about half a minute, and there may be two addresses)
            req.setValue("Bearer \(pairing.token)", forHTTPHeaderField: "Authorization")
            guard let (data, response) = try? await Proven.session.data(for: req),
                  let http = response as? HTTPURLResponse else { continue }
            if http.statusCode == 404 { throw GlanceError.outdated }   // a Vision from before the widgets
            if http.statusCode == 401 { throw GlanceError.notPaired }
            if (200..<300).contains(http.statusCode) { return try Glance.decode(data) }
        }
        throw GlanceError.unreachable
    }

    private static func lastKey(_ machine: String) -> String { "glance.last.\(machine)" }   // the extension's own defaults
    private static let order = "glance.machines"

    /// Every paired computer, the one in use first: what each says now, or said last when it can't be reached.
    static func all() async -> [MachineGlance] {
        let current = SharedPairing.load()
        var pairings = SharedPairing.loadMachines()
        let inUse = pairings.first { $0.value.token == current?.token }?.key ?? "current"
        if let current, pairings[inUse] == nil { pairings[inUse] = current }
        let found = await ask(pairings, inUse: inUse)
        UserDefaults.standard.set(found.map(\.id), forKey: order)
        return found
    }

    static func ask(_ pairings: [String: SharedPairing.Pairing], inUse: String) async -> [MachineGlance] {
        var found: [MachineGlance] = []
        await withTaskGroup(of: MachineGlance.self) { group in
            for (id, pairing) in pairings {
                group.addTask {
                    do {
                        let glance = try await fetch(pairing)
                        UserDefaults.standard.set(glance.encoded(), forKey: lastKey(id))
                        return MachineGlance(id: id, glance: glance, problem: nil)
                    } catch {
                        return MachineGlance(id: id, glance: last(id), problem: (error as? GlanceError).map(GlanceProblem.init) ?? .offline)
                    }
                }
            }
            for await one in group { found.append(one) }
        }
        return found.sorted { ($0.id != inUse ? 1 : 0, $0.name) < ($1.id != inUse ? 1 : 0, $1.name) }
    }

    /// What they said last, without asking: for the choices in a widget's settings.
    static func kept() -> [Glance] { (UserDefaults.standard.stringArray(forKey: order) ?? []).compactMap(last) }

    private static func last(_ machine: String) -> Glance? {
        UserDefaults.standard.data(forKey: lastKey(machine)).flatMap { try? Glance.decode($0) }
    }
}

/// One paired computer and its answer; `problem` when it gave none now, and `glance` is the last one.
struct MachineGlance: Equatable, Identifiable {
    var id: String
    var glance: Glance?
    var problem: GlanceProblem?

    var name: String { glance?.computer?.name ?? glance?.name ?? "" }
}

/// What the Vision and Next Up widgets show, all paired computers together.
struct GlanceBoard: Equatable {
    /// One of the lists' rows, with the computer that said so, which its buttons ask.
    struct Row: Equatable, Hashable {
        var item: Glance.Item
        var by: String
        var link: URL { item.chat.isEmpty ? GlanceLink.chats : GlanceLink.chat(item.chat, machine: item.machine ?? (by == "current" ? nil : by)) }
    }

    struct Coming: Equatable, Hashable {
        var next: Glance.Next
        var by: String
        /// Whether that computer takes "done" and "later" (an older Vision doesn't).
        var movable: Bool
    }

    var needs: [Row] = []
    var working: [Row] = []
    var done: [Row] = []
    var coming: [Coming] = []
    var needsCount = 0
    var workingCount = 0
    /// Nothing to show but this.
    var problem: GlanceProblem?
    /// When these were said, if the computer in use couldn't be asked now.
    var asOf: Date?

    init(_ machines: [MachineGlance]) {
        guard let first = machines.first else { problem = .notPaired; return }
        // Another computer that can't be reached is left out: what it last said isn't how things stand.
        let heard = machines.filter { $0.problem == nil || $0.id == first.id }.compactMap { m in m.glance.map { (m.id, $0) } }
        guard !heard.isEmpty else { problem = first.problem ?? .offline; return }
        if first.problem != nil, let at = first.glance?.at { asOf = Date(timeIntervalSince1970: at) }
        guard heard.contains(where: { $0.1.board != nil }) else { problem = .outdated; return }
        // Computers that share a Conductor each tell of the same jobs.
        func rows(_ list: KeyPath<Glance.Board, [Glance.Item]>) -> [Row] {
            var seen: Set<String> = []
            return heard.flatMap { id, g in (g.board?[keyPath: list] ?? []).map { Row(item: $0, by: id) } }.filter { seen.insert($0.item.id).inserted }
        }
        needs = rows(\.needs).sorted { $0.item.at < $1.item.at }
        working = rows(\.working).sorted { $0.item.since < $1.item.since }
        done = rows(\.done).sorted { $0.item.at > $1.item.at }
        needsCount = max(needs.count, heard.map { $0.1.board?.needsCount ?? 0 }.max() ?? 0)
        workingCount = max(working.count, heard.map { $0.1.board?.workingCount ?? 0 }.max() ?? 0)
        coming = heard.flatMap { id, g in
            (g.upcoming ?? g.next.map { [$0] } ?? []).map { Coming(next: $0, by: id, movable: g.board != nil) }
        }.sorted { $0.next.at < $1.next.at }
    }

    /// "1 needs you · 2 working", or "All quiet".
    var line: String {
        let parts = (needsCount > 0 ? ["\(needsCount) need\(needsCount == 1 ? "s" : "") you"] : []) + (workingCount > 0 ? ["\(workingCount) working"] : [])
        return parts.isEmpty ? "All quiet" : parts.joined(separator: " · ")
    }
}

/// A finished thread landed, or a chat's request answered, from a notification's buttons: straight
/// to the computer with the shared pairing, so it works without the app on screen.
enum ScoutActions {
    static let land = "land"
    static let landIt = "land_it"
    /// A chat's "Run this?" waiting on you: answered with the computer's word for each button.
    static let permission = "permission"
    static let allow = "allow"
    static let allowTurn = "allow_turn"
    static let refuse = "refuse"
    static let all: Set<String> = [landIt, allow, allowTurn, refuse]

    /// The categories the app registers: Merge on work ready for review, and
    /// Allow / Allow for this turn / Deny on a chat asking to run something.
    static var categories: Set<UNNotificationCategory> {
        let land = UNNotificationAction(identifier: Self.landIt, title: "Merge", options: [.authenticationRequired])
        let allow = UNNotificationAction(identifier: Self.allow, title: "Allow", options: [.authenticationRequired])
        let allowTurn = UNNotificationAction(identifier: Self.allowTurn, title: "Allow for this turn", options: [.authenticationRequired])
        let refuse = UNNotificationAction(identifier: Self.refuse, title: "Deny", options: [.destructive, .authenticationRequired])
        return [UNNotificationCategory(identifier: Self.land, actions: [land], intentIdentifiers: []),
                UNNotificationCategory(identifier: Self.permission, actions: [allow, allowTurn, refuse], intentIdentifiers: [])]
    }

    /// Carry out a button's action, on the computer that sent the notification; nil when done, else what went
    /// wrong in a few words.
    static func perform(_ action: String, info: [AnyHashable: Any]) async -> String? {
        let project = info["project"] as? String ?? ""
        let path: String
        var body: [String: Any] = [:]
        switch action {
        case Self.landIt:
            guard let thread = info["thread"] as? String, !project.isEmpty else { return "nothing to land" }
            path = "projects/\(project)/threads/\(thread)/land"
        case Self.allow, Self.allowTurn, Self.refuse:
            guard let chat = info["chat"] as? String, let asked = info["approval"] as? String, !chat.isEmpty
            else { return "nothing to answer" }
            path = "chats/\(chat)/answer"
            body["asked"] = asked
            body["decision"] = action == Self.allow ? "allow" : action == Self.allowTurn ? "turn" : "deny"
        default:
            return nil
        }
        return await post(path, json: body, machine: info["machine"] as? String)
    }

    /// POST to the computer (the one with that machine id, else the one in use), its main address first; nil on
    /// success, else why not.
    static func post(_ path: String, json: [String: Any], machine: String? = nil) async -> String? {
        let sender = machine.flatMap { SharedPairing.loadMachines()[$0] }
        guard let pairing = sender ?? SharedPairing.load(), !pairing.token.isEmpty else { return "this phone isn't paired" }
        var why = "the computer can't be reached"
        for address in pairing.addresses {
            guard let base = URL(string: address) else { continue }
            guard let routed = await Proven.route(base, token: pairing.token) else { continue }
            var req = URLRequest(url: routed.appendingPathComponent(path))
            req.httpMethod = "POST"
            req.timeoutInterval = 20
            req.setValue("Bearer \(pairing.token)", forHTTPHeaderField: "Authorization")
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try? JSONSerialization.data(withJSONObject: json)
            guard let (data, response) = try? await Proven.session.data(for: req), let http = response as? HTTPURLResponse else { continue }
            if (200..<300).contains(http.statusCode) { return nil }
            if http.statusCode == 404 { why = "it isn't open any more"; break }
            why = ((try? JSONSerialization.jsonObject(with: data)) as? [String: Any])?["detail"] as? String ?? "it answered \(http.statusCode)"
            break
        }
        return why
    }
}

/// A button on a widget or on the chats' card: done on the computer without the app coming up. Runs in the app's process
/// (that is what a `LiveActivityIntent` is), which may change the card; a locked phone asks for Face ID first.
struct PressIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "Answer Vision"
    static let isDiscoverable = false
    static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

    @Parameter(title: "Path") var path: String
    @Parameter(title: "Body") var body: String
    @Parameter(title: "Computer") var machine: String?
    @Parameter(title: "Chat") var chat: String?

    init() {}

    init(_ button: RemoteButton, machine: String?, chat: String? = nil) {
        path = button.path
        body = (try? JSONEncoder().encode(button.body)).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
        self.machine = machine == "current" ? nil : machine
        self.chat = chat
    }

    @MainActor
    func perform() async throws -> some IntentResult {
        let json = (try? JSONSerialization.jsonObject(with: Data(body.utf8))) as? [String: Any] ?? [:]
        if let problem = await ScoutActions.post(path, json: json, machine: machine) {
            await ScoutActions.complain(problem, info: ["chat": chat, "machine": machine].compactMapValues { $0 })
        } else if let chat {
            await VisionThreadsAttributes.pressed(path, chat: chat)
        }
        WidgetCenter.shared.reloadAllTimelines()
        return .result()
    }
}

extension ScoutActions {
    /// A button that couldn't be carried out says so as a notification: there is no app on screen to say it in.
    static func complain(_ problem: String, title: String = "Couldn't pass that on", info: [AnyHashable: Any]) async {
        let note = UNMutableNotificationContent()
        note.title = title
        note.body = problem.prefix(1).uppercased() + problem.dropFirst() + "."
        note.userInfo = info
        try? await UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: UUID().uuidString, content: note, trigger: nil))
    }
}

/// "Message Vision" from the Lock Screen or Control Center: the app comes forward with the keyboard out. Runs in
/// the app; on a cold launch the chat screen isn't up yet, so it leaves `pending` set as well as posting.
struct MessageVisionIntent: AppIntent {
    static let title: LocalizedStringResource = "Message Vision"
    static let description = IntentDescription("Open Vision ready to type a message.")
    static let openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        ComposeRequest.pending = true
        NotificationCenter.default.post(name: ComposeRequest.now, object: nil)
        return .result()
    }
}

enum ComposeRequest {
    @MainActor static var pending = false
    static let now = Notification.Name("VisionComposeNow")
}

// MARK: - the widgets' faces

/// The app's look (Theme.panes, the desktop's base colours) where the app's own Theme isn't: on the widgets and the card.
enum GlanceInk {
    static let ground = pair(0xFFFFFF, 0x17151F)
    static let glow = pair(0xD9CFFF, 0x3B2A75)
    static let card = pair(0xF1EFF8, 0x2C2740)
    static let group = pair(0xE7E3F4, 0x3A3550)
    static let line = pair(0x1E1446, 0xFFFFFF).opacity(0.1)
    static let text = pair(0x1D1A2B, 0xEEEAF8)
    static let dim = pair(0x6F6987, 0x9A93B0)
    static let accent = pair(0x7C5CFF, 0x8B6CFF)
    static let accentText = pair(0x6A48F2, 0xA994FF)
    static let week = Color(red: 0x5B / 255, green: 0x8C / 255, blue: 1)
    static let good = pair(0x1FA86A, 0x5BE3A0)
    static let warn = pair(0xC88400, 0xFFC46B)
    static let bad = pair(0xE0475B, 0xFF7A8A)

    private static func pair(_ light: UInt32, _ dark: UInt32) -> Color {
        func colour(_ hex: UInt32) -> UIColor {
            UIColor(red: CGFloat(hex >> 16 & 0xFF) / 255, green: CGFloat(hex >> 8 & 0xFF) / 255, blue: CGFloat(hex & 0xFF) / 255, alpha: 1)
        }
        let l = colour(light), d = colour(dark)
        return Color(UIColor { $0.userInterfaceStyle == .dark ? d : l })
    }

    /// A meter's colour: the accent, amber from 75 % and red from 90 %, as the Usage pages have it.
    static func meter(_ pct: Double, _ calm: Color = accent) -> Color { pct >= 90 ? bad : pct >= 75 ? warn : calm }
}

/// Behind a widget: the app's ground with its violet light from the top left corner.
struct GlanceBackdrop: View {
    var body: some View {
        ZStack {
            GlanceInk.ground
            RadialGradient(colors: [GlanceInk.glow, GlanceInk.glow.opacity(0)], center: .topLeading, startRadius: 0, endRadius: 230)
        }
    }
}

/// The sizes the faces come in: the Home Screen's small, medium and large, and the Lock Screen's (round, a strip of
/// a few lines, and the line above the clock).
enum GlanceSize {
    case small, medium, large, lockScreen, round, inline
}

/// What a widget has to say instead of numbers, or under old ones.
enum GlanceProblem: Equatable {
    case notPaired, outdated, offline

    init(_ error: GlanceError) {
        switch error {
        case .notPaired: self = .notPaired
        case .outdated: self = .outdated
        case .unreachable: self = .offline
        }
    }

    var text: String {
        switch self {
        case .notPaired: return "Open Vision and pair it with your computer."
        case .outdated: return "Update Vision on your computer: run vision upgrade."
        case .offline: return "Can't reach your computer."
        }
    }
}

enum GlanceWords {
    private static func said(_ date: Date, _ format: String) -> String {
        let f = DateFormatter()
        f.setLocalizedDateFormatFromTemplate(format)
        return f.string(from: date)
    }

    /// "Today 6:00 PM", "Tomorrow 9:00 AM", "Mon 9:00 AM".
    static func when(_ ts: Double) -> String {
        let date = Date(timeIntervalSince1970: ts), calendar = Calendar.current
        if calendar.isDateInToday(date) { return "Today \(said(date, "jmm"))" }
        if calendar.isDateInTomorrow(date) { return "Tomorrow \(said(date, "jmm"))" }
        return said(date, "EEEjmm")
    }

    /// "resets in 3h 12m", "resets in 48m", and by its day from a day away: "resets Thu".
    static func resets(_ ts: Double, now: Date) -> String {
        let left = ts - now.timeIntervalSince1970
        guard left > 0 else { return "resets now" }
        if left >= 86400 { return "resets \(said(Date(timeIntervalSince1970: ts), "EEE"))" }
        let minutes = max(1, Int((left / 60).rounded(.up)))
        return "resets in " + (minutes >= 60 ? "\(minutes / 60)h \(minutes % 60)m" : "\(minutes)m")
    }

    /// "Current session" → "Session", as there's no room for the rest.
    static func short(_ label: String) -> String {
        label.hasPrefix("Current ") ? String(label.dropFirst("Current ".count)).capitalized : label
    }
}

/// Vision's face on a widget. In a tinted or clear Home Screen everything is drawn in one colour by how opaque it is,
/// which would fill its eyes in: there it goes in as a picture, in greys.
struct GlanceFace: View {
    var mood: VisionFaceMood
    var width: CGFloat
    @Environment(\.widgetRenderingMode) private var mode

    var body: some View {
        if mode == .accented, let picture {
            Image(uiImage: picture).resizable().widgetAccentedRenderingMode(.desaturated)
                .frame(width: width, height: width / 0.7 * 0.66).accessibilityHidden(true)
        } else {
            VisionFace(mood: mood, width: width, animated: false).accessibilityHidden(true)
        }
    }

    @MainActor private var picture: UIImage? {
        let renderer = ImageRenderer(content: VisionFace(mood: mood, width: width, animated: false))
        renderer.scale = 3
        return renderer.uiImage
    }
}

/// How a button looks: the first one in the accent, the others grey. In one colour (a tinted Home Screen) both are washes.
struct GlancePill: ViewModifier {
    var primary: Bool
    var height: CGFloat = 32
    /// On the card, which is dark whatever the phone is.
    var onDark = false
    @Environment(\.widgetRenderingMode) private var mode

    func body(content: Content) -> some View {
        let plain = mode != .fullColor
        content
            .font(.system(size: height > 28 ? 14 : 12.5, weight: .semibold))
            .lineLimit(1).minimumScaleFactor(0.8)
            .foregroundStyle(plain ? Color.primary : primary || onDark ? .white : GlanceInk.text)
            .frame(height: height)
            .background {
                if plain {
                    Capsule().fill(.primary.opacity(primary ? 0.28 : 0.14))
                } else if primary {
                    Capsule().fill(LinearGradient(colors: [GlanceInk.accent, GlanceInk.week], startPoint: .leading, endPoint: .trailing))
                } else {
                    Capsule().fill(onDark ? Color.white.opacity(0.15) : GlanceInk.group)
                }
            }
            .contentShape(Capsule())
    }
}

/// A row's buttons side by side, as wide as there is room.
struct GlanceButtons: View {
    var buttons: [RemoteButton]
    /// The computer they ask.
    var by: String?
    /// The chat they are about, for the card.
    var chat: String?
    var height: CGFloat = 32
    var onDark = false

    var body: some View {
        HStack(spacing: 8) {
            ForEach(Array(buttons.prefix(2).enumerated()), id: \.offset) { i, button in
                Button(intent: PressIntent(button, machine: by, chat: chat)) {
                    Text(button.label).padding(.horizontal, 6).frame(maxWidth: .infinity).modifier(GlancePill(primary: i == 0, height: height, onDark: onDark))
                }
                .buttonStyle(.plain)
            }
        }
        .invalidatableContent()
    }
}

/// A command it wants to run, in a box. One that takes more than a line has the room of the sentence over it too.
struct GlanceCommand: View {
    var command: String
    var onDark = false
    /// The opened Dynamic Island has no room for the sentence, nor for three lines.
    var bare = false

    var body: some View {
        let long = bare || command.count > 42
        VStack(alignment: .leading, spacing: 5) {
            if !long { Text("Can I run this?").font(.footnote).foregroundStyle(onDark ? .white : GlanceInk.text) }
            Text(command).font(.system(size: 12.5, design: .monospaced)).lineLimit(bare ? 2 : long ? 3 : 1).minimumScaleFactor(0.75)
                .foregroundStyle(onDark ? .white : GlanceInk.text)
                .padding(.horizontal, 10).padding(.vertical, 5).frame(maxWidth: .infinity, alignment: .leading)
                .background(onDark ? Color.white.opacity(0.1) : GlanceInk.group.opacity(0.6), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        }
    }
}

/// How long something has been at work, counting by itself.
struct GlanceClock: View {
    var since: Date
    var width: CGFloat = 54

    var body: some View {
        Text(timerInterval: since...Date.distantFuture, countsDown: false)
            .monospacedDigit().multilineTextAlignment(.trailing).lineLimit(1).minimumScaleFactor(0.7)
            .frame(width: width, alignment: .trailing)
    }
}

/// "as of 2:40", under what the widget couldn't refresh.
private struct AsOf: View {
    let at: Date?

    var body: some View {
        if let at {
            HStack(spacing: 3) {
                Image(systemName: "wifi.slash")
                Text("as of \(at, style: .time)")
            }
            .font(.caption2).foregroundStyle(GlanceInk.dim)
        }
    }
}

private struct ProblemView: View {
    let title: String
    let problem: GlanceProblem

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            GlanceFace(mood: problem == .offline ? .asleep : .idle, width: 34)
            Spacer(minLength: 0)
            Text(title).font(.subheadline.weight(.semibold)).foregroundStyle(GlanceInk.text)
            Text(problem.text).font(.caption).foregroundStyle(GlanceInk.dim)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

/// The Vision widget: what needs you, answered on the spot, then what is at work and what has just been done.
struct VisionGlanceView: View {
    let board: GlanceBoard
    let size: GlanceSize

    var body: some View {
        Group {
            switch size {
            case .inline: Label(board.problem == nil ? board.line : "Vision", systemImage: "sparkles")
            case .lockScreen, .round: strip
            case .small where board.problem != nil, .medium where board.problem != nil, .large where board.problem != nil:
                ProblemView(title: "Vision", problem: board.problem ?? .offline)
            case .small: small
            case .medium: medium
            case .large: large
            }
        }
    }

    /// Where a tap on the whole of it goes: what it is about.
    static func link(_ board: GlanceBoard) -> URL {
        (board.needs.first ?? board.working.first ?? board.done.first)?.link ?? GlanceLink.chats
    }

    private var mood: VisionFaceMood { board.needsCount > 0 ? .listening : board.workingCount > 0 ? .thinking : .speaking }

    private var strip: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(board.problem == nil ? headline : "Vision").font(.headline).lineLimit(1)
            if let problem = board.problem {
                Text(problem.text).font(.caption).lineLimit(2)
            } else if let row = board.needs.first ?? board.working.first {
                Text("\(row.item.name): \(row.item.text)").font(.caption).lineLimit(board.needsCount > 0 && board.workingCount > 0 ? 1 : 2)
                if board.needsCount > 0, board.workingCount > 0 { Text("\(board.workingCount) working").font(.caption).foregroundStyle(.secondary) }
            } else if let next = board.coming.first?.next {
                Text(next.title).font(.caption).lineLimit(1)
                Text(GlanceWords.when(next.at)).font(.caption).foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var headline: String {
        board.needsCount > 0 ? "\(board.needsCount) need\(board.needsCount == 1 ? "s" : "") you" : board.workingCount > 0 ? "\(board.workingCount) working" : "All quiet"
    }

    // MARK: small

    private var small: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                GlanceFace(mood: mood, width: 34)
                Spacer(minLength: 0)
                let n = board.needsCount > 0 ? board.needsCount : board.workingCount
                if n > 0 {
                    Text("\(n)").font(.system(size: 26, weight: .bold)).monospacedDigit()
                        .foregroundStyle(board.needsCount > 0 ? GlanceInk.warn : GlanceInk.accentText).widgetAccentable()
                }
            }
            Spacer(minLength: 4)
            if let row = board.needs.first {
                Text(row.item.name).font(.subheadline.weight(.semibold)).foregroundStyle(GlanceInk.text).lineLimit(1)
                // Two short ones fit, under a command that can be read whole.
                let buttons = (row.item.command?.count ?? 0) > 36 ? [] : (row.item.buttons ?? []).filter { $0.label.count <= 7 }
                Text(row.item.command ?? row.item.text).font(row.item.run == true ? .caption.monospaced() : .caption).foregroundStyle(GlanceInk.dim)
                    .lineLimit(buttons.count == 2 ? 2 : 3).padding(.top, 2)
                if buttons.count == 2 { GlanceButtons(buttons: buttons, by: row.by, height: 27).padding(.top, 7) }
            } else if board.workingCount > 0 {
                Text("Working").font(.subheadline.weight(.semibold)).foregroundStyle(GlanceInk.text).padding(.bottom, 5)
                ForEach(board.working.prefix(2), id: \.self) { row in
                    HStack(spacing: 4) {
                        Text(row.item.name).foregroundStyle(GlanceInk.text).lineLimit(1)
                        Spacer(minLength: 2)
                        clock(row)
                    }
                    .font(.caption).padding(.top, 2)
                }
            } else {
                Text("All quiet").font(.subheadline.weight(.semibold)).foregroundStyle(GlanceInk.text)
                Text(quiet).font(.caption).foregroundStyle(GlanceInk.dim).lineLimit(2).padding(.top, 3)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .overlay(alignment: .topTrailing) { if board.needsCount + board.workingCount == 0 { AsOf(at: board.asOf) } }
    }

    private var quiet: String {
        if let next = board.coming.first?.next { return "Next: \(next.title), \(GlanceWords.when(next.at))" }
        return board.done.first.map { "\($0.item.name): \($0.item.text)" } ?? "Nothing running"
    }

    // MARK: medium

    private var medium: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Link(destination: GlanceLink.conductor) { GlanceFace(mood: mood, width: 28) }.accessibilityLabel("Conductor")
                let row = board.needs.first
                Text(row?.item.name ?? (board.workingCount > 0 ? "\(board.workingCount) working" : "All quiet"))
                    .font(.headline).foregroundStyle(GlanceInk.text).lineLimit(1)
                Spacer(minLength: 4)
                if let row { status(row) } else { AsOf(at: board.asOf) }
            }
            if let row = board.needs.first {
                Spacer(minLength: 6)
                words(row, lines: row.item.buttons == nil ? 5 : 3)
                Spacer(minLength: 6)
                if let buttons = row.item.buttons { GlanceButtons(buttons: buttons, by: row.by) }
            } else {
                Spacer(minLength: 8)
                let rows = Array((board.working + board.done).prefix(3))
                VStack(alignment: .leading, spacing: 8) { ForEach(rows, id: \.self) { line($0, two: rows.count < 3) } }
                if rows.count < 3 { Spacer(minLength: 4); next }
                Spacer(minLength: 0)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    // MARK: large

    private var large: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 9) {
                Link(destination: GlanceLink.conductor) { GlanceFace(mood: mood, width: 30) }.accessibilityLabel("Conductor")
                VStack(alignment: .leading, spacing: 0) {
                    Text("Vision").font(.headline).foregroundStyle(GlanceInk.text)
                    AsOf(at: board.asOf)
                }
                Spacer(minLength: 4)
                Link(destination: GlanceLink.talk) { Image(systemName: "waveform").frame(width: 32).modifier(GlancePill(primary: false)) }
                    .accessibilityLabel("Talk to Vision")
                Link(destination: GlanceLink.compose) { Image(systemName: "square.and.pencil").frame(width: 32).modifier(GlancePill(primary: true)) }
                    .accessibilityLabel("Message Vision")
            }
            if let row = board.needs.first {
                VStack(alignment: .leading, spacing: 0) {
                    HStack(spacing: 8) {
                        Circle().fill(colour(row.item)).frame(width: 8, height: 8)
                        Text(row.item.name).font(.footnote.weight(.semibold)).foregroundStyle(GlanceInk.text).lineLimit(1)
                        Spacer(minLength: 4)
                        status(row)
                    }
                    words(row, lines: 3).padding(.top, 5)
                    if let buttons = row.item.buttons { GlanceButtons(buttons: buttons, by: row.by).padding(.top, 10) }
                }
                .padding(12)
                .background(GlanceInk.card.opacity(0.75), in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                .overlay { RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(GlanceInk.line) }
                .padding(.top, 11)
            }
            let rows = Array((board.needs.dropFirst() + board.working + board.done).prefix(board.needs.isEmpty ? 6 : 4))
            if rows.isEmpty, board.needs.isEmpty {
                Spacer(minLength: 0)
                Text("All quiet").font(.title3.weight(.semibold)).foregroundStyle(GlanceInk.text)
                Text("Nothing running").font(.subheadline).foregroundStyle(GlanceInk.dim).padding(.top, 2)
            }
            // As many as there is room for: a long question takes one of them.
            ViewThatFits(in: .vertical) {
                ForEach((0...rows.count).reversed(), id: \.self) { n in
                    VStack(alignment: .leading, spacing: 10) { ForEach(rows.prefix(n), id: \.self) { line($0, two: true) } }
                }
            }
            .padding(.horizontal, 4).padding(.top, 13)
            Spacer(minLength: 0)
            next.padding(.horizontal, 4)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    // MARK: parts

    private func colour(_ item: Glance.Item) -> Color {
        switch item.state {
        case "waiting_on_you": return GlanceInk.warn
        case "ready_for_review", "done": return GlanceInk.good
        case "failed": return GlanceInk.bad
        default: return GlanceInk.accent
        }
    }

    private func status(_ row: GlanceBoard.Row) -> some View {
        let more = board.needsCount > 1 ? " · \(board.needsCount - 1) more" : ""
        let word = row.item.state == "ready_for_review" ? "To review" : row.item.state == "failed" ? "Stopped" : "Needs you"
        return Text(word + (size == .large ? "" : more)).font(.footnote.weight(.semibold)).foregroundStyle(colour(row.item)).lineLimit(1).layoutPriority(1)
    }

    /// What it asks: a command in a box of its own, else the words.
    @ViewBuilder
    private func words(_ row: GlanceBoard.Row, lines: Int) -> some View {
        if let command = row.item.command {
            GlanceCommand(command: command)
        } else {
            Text(row.item.text).font(.footnote).foregroundStyle(GlanceInk.text).lineLimit(lines).frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private func clock(_ row: GlanceBoard.Row) -> some View {
        if row.item.state == "done" {
            Image(systemName: "checkmark").font(.caption.weight(.semibold)).foregroundStyle(GlanceInk.good)
        } else if row.item.state == "working", let started = row.item.started {
            GlanceClock(since: started).foregroundStyle(GlanceInk.dim)
        } else if row.item.state != "working" {
            Text(row.item.state == "ready_for_review" ? "To review" : row.item.state == "failed" ? "Stopped" : "Needs you").foregroundStyle(colour(row.item))
        }
    }

    /// Something going on or done: its name over what it says, or both on one line.
    private func line(_ row: GlanceBoard.Row, two: Bool) -> some View {
        Link(destination: row.link) {
            HStack(alignment: .firstTextBaseline, spacing: 9) {
                Circle().fill(colour(row.item)).frame(width: 7, height: 7)
                if two {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(row.item.full).font(.footnote.weight(.semibold)).foregroundStyle(GlanceInk.text).lineLimit(1)
                        Text(row.item.text).font(.caption).foregroundStyle(GlanceInk.dim).lineLimit(1)
                    }
                } else {
                    (Text(row.item.name).fontWeight(.semibold).foregroundStyle(GlanceInk.text) + Text("  \(row.item.text)").foregroundStyle(GlanceInk.dim))
                        .font(.footnote).lineLimit(1)
                }
                Spacer(minLength: 4)
                clock(row).font(.caption).layoutPriority(1)
            }
        }
    }

    @ViewBuilder private var next: some View {
        if let next = board.coming.first?.next {
            Link(destination: GlanceLink.scheduled) {
                HStack(spacing: 6) {
                    Image(systemName: next.reminder ? "bell" : "clock")
                    Text(next.title).lineLimit(1)
                    Spacer(minLength: 4)
                    Text(GlanceWords.when(next.at)).layoutPriority(1)
                }
                .font(.caption).foregroundStyle(GlanceInk.dim)
            }
        }
    }
}

/// Two rings in one: the session outside, the week inside.
private struct UsageRings: View {
    let windows: [Glance.Window]
    let size: CGFloat

    var body: some View {
        let stroke = size * 0.088
        ZStack {
            ForEach(Array(windows.prefix(2).enumerated()), id: \.offset) { i, window in
                let pct = min(100, max(0, window.usedPercent ?? 0))
                ZStack {
                    Circle().stroke(GlanceInk.dim.opacity(0.22), lineWidth: stroke)
                    Circle().trim(from: 0, to: pct / 100).rotation(.degrees(-90))
                        .stroke(GlanceInk.meter(pct, i == 0 ? GlanceInk.accent : GlanceInk.week), style: StrokeStyle(lineWidth: stroke, lineCap: .round))
                        .widgetAccentable()
                }
                .padding(stroke / 2 + CGFloat(i) * stroke * 1.32)
            }
        }
        .frame(width: size, height: size)
    }
}

/// The subscriptions' usage as rings, and when each is free again.
struct UsageGlanceView: View {
    let glance: Glance?
    let problem: GlanceProblem?
    let size: GlanceSize
    /// The subscription the small and the round one show; the first when it isn't there.
    var picked: String?
    var now = Date()

    var body: some View {
        let usage = glance?.usage ?? []
        let one = usage.first { $0.label == picked } ?? usage.first
        if size == .round {
            let window = one?.windows.first
            Gauge(value: min(100, max(0, window?.usedPercent ?? 0)), in: 0...100) {
                Image(systemName: "gauge.with.dots.needle.50percent")
            } currentValueLabel: {
                Text(window?.usedPercent.map { "\(Int($0.rounded()))" } ?? "–")
            }
            .gaugeStyle(.accessoryCircularCapacity)
            .accessibilityLabel("\(one?.label ?? "Usage") \(GlanceWords.short(window?.label ?? "session")) used")
        } else if let one {
            Group {
                if size == .small { small(one) } else { medium(usage) }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else if glance != nil, problem == nil {
            VStack(alignment: .leading) {
                GlanceFace(mood: .idle, width: 34)
                Spacer(minLength: 0)
                Text("No usage to show").font(.footnote).foregroundStyle(GlanceInk.dim)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        } else {
            ProblemView(title: "Usage", problem: problem ?? .offline)
        }
    }

    private func percent(_ window: Glance.Window?) -> String { window?.usedPercent.map { "\(Int($0.rounded()))%" } ?? "?" }

    @ViewBuilder private func resets(_ p: Glance.Provider) -> some View {
        if problem != nil, let glance {
            AsOf(at: Date(timeIntervalSince1970: glance.at))
        } else if let at = p.windows.first?.resetsAt {
            Text(GlanceWords.resets(at, now: now)).font(.caption).monospacedDigit().foregroundStyle(GlanceInk.dim).lineLimit(1).minimumScaleFactor(0.8)
        }
    }

    private func small(_ p: Glance.Provider) -> some View {
        VStack(spacing: 2) {
            UsageRings(windows: p.windows, size: 92)
                .overlay { Text(percent(p.windows.first)).font(.system(size: 18, weight: .bold)).monospacedDigit().foregroundStyle(GlanceInk.text) }
            Spacer(minLength: 2)
            Text(p.label).font(.footnote.weight(.semibold)).foregroundStyle(GlanceInk.text).lineLimit(1)
            resets(p)
        }
    }

    private func medium(_ usage: [Glance.Provider]) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                Text("Usage").font(.footnote.weight(.semibold)).foregroundStyle(GlanceInk.text)
                Spacer()
                ForEach(Array((usage.first?.windows ?? []).prefix(2).enumerated()), id: \.offset) { i, window in
                    HStack(spacing: 4) {
                        Circle().fill(i == 0 ? GlanceInk.accent : GlanceInk.week).frame(width: 7, height: 7)
                        Text(GlanceWords.short(window.label)).font(.caption).foregroundStyle(GlanceInk.dim)
                    }
                }
            }
            Spacer(minLength: 4)
            HStack(alignment: .top, spacing: 6) {
                ForEach(usage.prefix(3), id: \.provider) { p in
                    VStack(spacing: 1) {
                        UsageRings(windows: p.windows, size: 70)
                            .overlay { Text(percent(p.windows.first)).font(.system(size: 12, weight: .bold)).monospacedDigit().foregroundStyle(GlanceInk.text) }
                            .padding(.bottom, 3)
                        Text(p.label).font(.footnote.weight(.semibold)).foregroundStyle(GlanceInk.text).lineLimit(1)
                        resets(p)
                    }
                    .frame(maxWidth: .infinity)
                }
            }
        }
    }
}

/// The next reminders and scheduled prompts. A reminder can be ticked off or put an hour off where it stands.
struct NextUpGlanceView: View {
    let board: GlanceBoard
    let size: GlanceSize

    var body: some View {
        if size == .lockScreen {
            strip
        } else if let problem = board.problem, board.coming.isEmpty {
            ProblemView(title: "Next up", problem: problem)
        } else if board.coming.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                GlanceFace(mood: .speaking, width: 34)
                Spacer(minLength: 0)
                Text("Nothing scheduled").font(.subheadline.weight(.semibold)).foregroundStyle(GlanceInk.text)
                Text("Ask Vision to remind you").font(.caption).foregroundStyle(GlanceInk.dim)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        } else {
            VStack(alignment: .leading, spacing: 0) {
                HStack {
                    Text("Next up").font(.footnote.weight(.semibold)).foregroundStyle(GlanceInk.text)
                    Spacer(minLength: 4)
                    AsOf(at: board.asOf)
                }
                Spacer(minLength: 6)
                if size == .small, let first = board.coming.first {
                    Text(first.next.title).font(.subheadline.weight(.semibold)).foregroundStyle(GlanceInk.text).lineLimit(first.movable ? 2 : 3)
                    Text(GlanceWords.when(first.next.at)).font(.caption).foregroundStyle(GlanceInk.dim).padding(.top, 2)
                    if first.movable, first.next.reminder {
                        GlanceButtons(buttons: [Self.done(first), Self.later(first)], by: first.by, height: 27).padding(.top, 8)
                    }
                } else {
                    VStack(alignment: .leading, spacing: 8) { ForEach(board.coming.prefix(3), id: \.self, content: row) }
                    Spacer(minLength: 0)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        }
    }

    private static func done(_ c: GlanceBoard.Coming) -> RemoteButton { .init(label: "Done", path: "scheduled/\(c.next.id)/done", body: [:]) }
    private static func later(_ c: GlanceBoard.Coming) -> RemoteButton { .init(label: "+1 hour", path: "scheduled/\(c.next.id)/later", body: ["minutes": "60"]) }

    private func row(_ c: GlanceBoard.Coming) -> some View {
        HStack(spacing: 10) {
            if c.movable, c.next.reminder {
                Button(intent: PressIntent(Self.done(c), machine: c.by)) {
                    Circle().strokeBorder(GlanceInk.dim, lineWidth: 1.7).frame(width: 21, height: 21).contentShape(Circle())
                }
                .buttonStyle(.plain).accessibilityLabel("Done: \(c.next.title)")
            } else {
                Image(systemName: c.next.reminder ? "bell" : "clock").font(.footnote).foregroundStyle(GlanceInk.dim).frame(width: 21)
            }
            VStack(alignment: .leading, spacing: 0) {
                Text(c.next.title).font(.footnote.weight(.semibold)).foregroundStyle(GlanceInk.text).lineLimit(1)
                Text(GlanceWords.when(c.next.at)).font(.caption).foregroundStyle(GlanceInk.dim).lineLimit(1)
            }
            Spacer(minLength: 4)
            if c.movable, c.next.reminder {
                Button(intent: PressIntent(Self.later(c), machine: c.by)) {
                    Text("+1 hour").padding(.horizontal, 11).modifier(GlancePill(primary: false, height: 25))
                }
                .buttonStyle(.plain).accessibilityLabel("An hour later: \(c.next.title)")
            }
        }
        .invalidatableContent()
    }

    @ViewBuilder private var strip: some View {
        if let next = board.coming.first?.next {
            VStack(alignment: .leading, spacing: 1) {
                Label(GlanceWords.when(next.at), systemImage: next.reminder ? "bell" : "clock").font(.headline).lineLimit(1)
                Text(next.title).font(.caption).lineLimit(2)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            Label(board.problem == nil ? "Nothing scheduled" : "Vision", systemImage: "clock").font(.caption)
        }
    }
}

/// The paired computers: one with its meters, or all of them, a line each.
struct ComputersGlanceView: View {
    let machines: [MachineGlance]
    let size: GlanceSize
    /// The computer the small one shows, by name; the one in use when it isn't there.
    var picked: String?

    var body: some View {
        let known = machines.filter { $0.glance?.computer != nil }
        if size == .small || known.count == 1, let m = known.first(where: { $0.name == picked }) ?? known.first, let c = m.glance?.computer {
            one(m, c)
        } else if !known.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                HStack {
                    Text("Computers").font(.footnote.weight(.semibold)).foregroundStyle(GlanceInk.text)
                    Spacer()
                    Text("CPU").font(.caption).foregroundStyle(GlanceInk.dim)
                }
                Spacer(minLength: 6)
                VStack(alignment: .leading, spacing: known.count > 3 ? 8 : 12) {
                    ForEach(known.prefix(4)) { m in if let c = m.glance?.computer { line(m, c) } }
                }
                Spacer(minLength: 0)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        } else {
            ProblemView(title: "Computers", problem: machines.first.map { $0.problem ?? .outdated } ?? .notPaired)
        }
    }

    private func dot(_ m: MachineGlance) -> some View {
        Circle().fill(m.problem == nil ? GlanceInk.good : GlanceInk.dim).frame(width: 8, height: 8)
    }

    private func status(_ m: MachineGlance, _ c: Glance.Computer) -> String {
        if m.problem != nil, let at = m.glance?.at {
            return "Out of reach since \(Date(timeIntervalSince1970: at).formatted(date: .omitted, time: .shortened))"
        }
        if let n = c.working, n > 0 { return "\(n) working" }
        return c.update != nil ? "Update available" : c.uptime.map { "Up \(Self.uptime($0))" } ?? "Ready"
    }

    private func line(_ m: MachineGlance, _ c: Glance.Computer) -> some View {
        HStack(spacing: 9) {
            dot(m)
            Text(c.name).font(.footnote.weight(.semibold)).foregroundStyle(GlanceInk.text).lineLimit(1).layoutPriority(1)
            Text(status(m, c)).font(.caption).foregroundStyle(GlanceInk.dim).lineLimit(1)
            Spacer(minLength: 4)
            if m.problem == nil, let cpu = c.cpu {
                bar(cpu).frame(width: 54)
                Text("\(cpu)%").font(.caption).monospacedDigit().foregroundStyle(GlanceInk.text).frame(width: 34, alignment: .trailing)
            }
        }
    }

    private func one(_ m: MachineGlance, _ c: Glance.Computer) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 7) {
                dot(m)
                Text(c.name).font(.footnote.weight(.semibold)).foregroundStyle(GlanceInk.text).lineLimit(1)
            }
            Text(status(m, c)).font(.caption2).foregroundStyle(status(m, c) == "Update available" ? GlanceInk.warn : GlanceInk.dim)
                .lineLimit(1).minimumScaleFactor(0.8).padding(.top, 2)
            Spacer(minLength: 4)
            VStack(spacing: 7) {
                meter("CPU", c.cpu)
                meter("Memory", c.memory)
                meter("Disk", c.disk)
            }
            .opacity(m.problem == nil ? 1 : 0.5)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func bar(_ pct: Int) -> some View {
        let used = Double(min(100, max(0, pct)))
        return GeometryReader { geo in
            ZStack(alignment: .leading) {
                Capsule().fill(GlanceInk.dim.opacity(0.22))
                Capsule().fill(GlanceInk.meter(used)).frame(width: max(5, geo.size.width * used / 100)).widgetAccentable()
            }
        }
        .frame(height: 5)
    }

    @ViewBuilder
    private func meter(_ label: String, _ pct: Int?) -> some View {
        if let pct {
            VStack(spacing: 3) {
                HStack {
                    Text(label).foregroundStyle(GlanceInk.dim)
                    Spacer(minLength: 2)
                    Text("\(pct)%").monospacedDigit().foregroundStyle(GlanceInk.text)
                }
                .font(.caption2)
                bar(pct)
            }
        }
    }

    /// "3 d", "5 h", "12 min".
    static func uptime(_ seconds: Double) -> String {
        if seconds >= 86400 { return "\(Int(seconds / 86400)) d" }
        if seconds >= 3600 { return "\(Int(seconds / 3600)) h" }
        return "\(max(1, Int(seconds / 60))) min"
    }
}
