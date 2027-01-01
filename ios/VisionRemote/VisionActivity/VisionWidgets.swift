import AppIntents
import SwiftUI
import WidgetKit

/// The Home Screen and Lock Screen widgets. They ask the paired computers (GET /widgets, through the pairings the app
/// shares) about every quarter of an hour, when a notification arrives, when one of their buttons was pressed, and
/// whenever the app has been used (it reloads them). A computer that can't be reached shows as it last was, with "as
/// of". Message Vision is a button.
struct GlanceEntry: TimelineEntry {
    let date: Date
    let machines: [MachineGlance]
    /// What was chosen in the widget's settings: a subscription, or a computer.
    var picked: String?

    /// The computer in use, which is the first.
    var glance: Glance? { machines.first?.glance }
    var problem: GlanceProblem? { machines.isEmpty ? .notPaired : machines.first?.problem }

    static let every: TimeInterval = 15 * 60

    static func now(previewing: Bool = false, picked: String? = nil) async -> GlanceEntry {
        GlanceEntry(date: .now, machines: previewing ? Glance.sample : await GlanceFetch.all(), picked: picked)
    }

    /// The same answer every few minutes until the next one, for what counts down in words.
    var timeline: Timeline<GlanceEntry> {
        let steps = stride(from: 0, to: Self.every, by: 180).map { GlanceEntry(date: date.addingTimeInterval($0), machines: machines, picked: picked) }
        return Timeline(entries: steps, policy: .after(date.addingTimeInterval(Self.every)))
    }
}

struct GlanceProvider: TimelineProvider {
    func placeholder(in context: Context) -> GlanceEntry { GlanceEntry(date: .now, machines: Glance.sample) }

    func getSnapshot(in context: Context, completion: @escaping (GlanceEntry) -> Void) {
        let preview = context.isPreview
        Task { completion(await .now(previewing: preview)) }
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<GlanceEntry>) -> Void) {
        Task {
            let entry = await GlanceEntry.now()
            completion(Timeline(entries: [entry], policy: .after(entry.date.addingTimeInterval(GlanceEntry.every))))
        }
    }
}

// MARK: the widgets you choose something for

struct SubscriptionChoices: DynamicOptionsProvider {
    func results() async throws -> [String] { GlanceFetch.kept().first?.usage.map(\.label) ?? [] }
}

struct ComputerChoices: DynamicOptionsProvider {
    func results() async throws -> [String] { GlanceFetch.kept().compactMap { $0.computer?.name } }
}

struct PickSubscription: WidgetConfigurationIntent {
    static let title: LocalizedStringResource = "Usage"
    static let description = IntentDescription("The subscription the small widget and the Lock Screen's ring show.")
    @Parameter(title: "Subscription", optionsProvider: SubscriptionChoices()) var subscription: String?
}

struct PickComputer: WidgetConfigurationIntent {
    static let title: LocalizedStringResource = "Computer"
    static let description = IntentDescription("The computer the small widget shows.")
    @Parameter(title: "Computer", optionsProvider: ComputerChoices()) var computer: String?
}

protocol GlancePick: WidgetConfigurationIntent { var picked: String? { get } }
extension PickSubscription: GlancePick { var picked: String? { subscription } }
extension PickComputer: GlancePick { var picked: String? { computer } }

struct PickedProvider<Pick: GlancePick>: AppIntentTimelineProvider {
    func placeholder(in context: Context) -> GlanceEntry { GlanceEntry(date: .now, machines: Glance.sample) }
    func snapshot(for pick: Pick, in context: Context) async -> GlanceEntry { await .now(previewing: context.isPreview, picked: pick.picked) }
    func timeline(for pick: Pick, in context: Context) async -> Timeline<GlanceEntry> { await GlanceEntry.now(picked: pick.picked).timeline }
}

extension GlanceSize {
    init(_ family: WidgetFamily) {
        switch family {
        case .systemSmall: self = .small
        case .systemLarge: self = .large
        case .accessoryRectangular: self = .lockScreen
        case .accessoryInline: self = .inline
        case .accessoryCircular: self = .round
        default: self = .medium
        }
    }
}

// MARK: the widgets

/// (Its kind is what it was when it showed projects, so one already on a Home Screen becomes this.)
struct VisionWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "VisionProjects", provider: GlanceProvider()) { entry in
            VisionWidgetView(entry: entry).containerBackground(for: .widget) { GlanceBackdrop() }
        }
        .configurationDisplayName("Vision")
        .description("What needs you, what Vision is working on, and what's done. Answer it right here.")
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge, .accessoryRectangular, .accessoryInline])
    }
}

private struct VisionWidgetView: View {
    let entry: GlanceEntry
    @Environment(\.widgetFamily) private var family

    var body: some View {
        let board = GlanceBoard(entry.machines)
        VisionGlanceView(board: board, size: GlanceSize(family)).widgetURL(VisionGlanceView.link(board))
    }
}

struct UsageWidget: Widget {
    var body: some WidgetConfiguration {
        AppIntentConfiguration(kind: "VisionUsage", intent: PickSubscription.self, provider: PickedProvider<PickSubscription>()) { entry in
            UsageWidgetView(entry: entry)
                .widgetURL(GlanceLink.usage)
                .containerBackground(for: .widget) { GlanceBackdrop() }
        }
        .configurationDisplayName("Usage")
        .description("How much of your Claude, Codex and Grok limits you've used, and when they reset.")
        .supportedFamilies([.systemSmall, .systemMedium, .accessoryCircular])
    }
}

private struct UsageWidgetView: View {
    let entry: GlanceEntry
    @Environment(\.widgetFamily) private var family

    var body: some View {
        UsageGlanceView(glance: entry.glance, problem: entry.problem, size: GlanceSize(family), picked: entry.picked, now: entry.date)
    }
}

struct NextUpWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "VisionNextUp", provider: GlanceProvider()) { entry in
            NextUpWidgetView(entry: entry)
                .widgetURL(GlanceLink.scheduled)
                .containerBackground(for: .widget) { GlanceBackdrop() }
        }
        .configurationDisplayName("Next Up")
        .description("Your next reminders and scheduled prompts. Tick a reminder off, or put it an hour off.")
        .supportedFamilies([.systemSmall, .systemMedium, .accessoryRectangular])
    }
}

private struct NextUpWidgetView: View {
    let entry: GlanceEntry
    @Environment(\.widgetFamily) private var family

    var body: some View { NextUpGlanceView(board: GlanceBoard(entry.machines), size: GlanceSize(family)) }
}

struct ComputerWidget: Widget {
    var body: some WidgetConfiguration {
        AppIntentConfiguration(kind: "VisionComputer", intent: PickComputer.self, provider: PickedProvider<PickComputer>()) { entry in
            ComputerWidgetView(entry: entry).containerBackground(for: .widget) { GlanceBackdrop() }
        }
        .configurationDisplayName("Computers")
        .description("Whether your computers can be reached, and how busy they are.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

private struct ComputerWidgetView: View {
    let entry: GlanceEntry
    @Environment(\.widgetFamily) private var family

    var body: some View { ComputersGlanceView(machines: entry.machines, size: GlanceSize(family), picked: entry.picked) }
}

/// Message Vision on the Lock Screen: a round button that opens the app with the keyboard up.
struct MessageWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "VisionMessage", provider: MessageProvider()) { _ in
            ZStack {
                AccessoryWidgetBackground()
                Image(systemName: "square.and.pencil").font(.title3.weight(.semibold))
            }
            .widgetURL(GlanceLink.compose)
            .containerBackground(.clear, for: .widget)
            .accessibilityLabel("Message Vision")
        }
        .configurationDisplayName("Message Vision")
        .description("Open Vision ready to type.")
        .supportedFamilies([.accessoryCircular])
    }
}

/// Talk to Vision on the Lock Screen: a round button that opens the app listening.
struct TalkWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "VisionTalk", provider: MessageProvider()) { _ in
            ZStack {
                AccessoryWidgetBackground()
                Image(systemName: "waveform").font(.title3.weight(.semibold))
            }
            .widgetURL(GlanceLink.talk)
            .containerBackground(.clear, for: .widget)
            .accessibilityLabel("Talk to Vision")
        }
        .configurationDisplayName("Talk to Vision")
        .description("Open Vision in a voice chat.")
        .supportedFamilies([.accessoryCircular])
    }
}

/// A button has nothing to refresh.
struct MessageProvider: TimelineProvider {
    func placeholder(in context: Context) -> SimpleEntry { SimpleEntry(date: .now) }
    func getSnapshot(in context: Context, completion: @escaping (SimpleEntry) -> Void) { completion(SimpleEntry(date: .now)) }
    func getTimeline(in context: Context, completion: @escaping (Timeline<SimpleEntry>) -> Void) {
        completion(Timeline(entries: [SimpleEntry(date: .now)], policy: .never))
    }

    struct SimpleEntry: TimelineEntry { let date: Date }
}

/// Message Vision in Control Center, on the Lock Screen's buttons, or the Action button.
struct MessageControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: "VisionMessageControl") {
            ControlWidgetButton(action: MessageVisionIntent()) {
                Label("Message Vision", systemImage: "square.and.pencil")
            }
        }
        .displayName("Message Vision")
        .description("Open Vision ready to type.")
    }
}

extension Glance {
    /// The widget gallery's preview: made-up chats and usage, so it looks like something.
    static var sample: [MachineGlance] {
        let now = Date().timeIntervalSince1970, hour = 3600.0
        func item(_ id: String, _ place: String, _ title: String, _ state: String, _ text: String, since: Double) -> Item {
            Item(id: id, title: title, place: place, state: state, text: text, chat: "", since: now - since, at: now - since)
        }
        func usage(_ name: String, _ session: Double, _ week: Double, _ hours: Double) -> Provider {
            Provider(provider: name.lowercased(), label: name, windows: [
                .init(label: "Current session", usedPercent: session, resetsAt: now + hours * hour),
                .init(label: "Current week", usedPercent: week, resetsAt: now + 96 * hour)])
        }
        func machine(_ name: String, _ cpu: Int, _ working: Int, _ board: Board?, _ upcoming: [Next]) -> MachineGlance {
            MachineGlance(id: name, glance: Glance(
                name: name, at: now, threads: .init(working: 0, needsYou: 0, ready: 0, rows: [], projects: 0),
                usage: [usage("Claude", 24, 41, 3.2), usage("Codex", 82, 37, 0.8), usage("Grok", 9, 15, 1.5)],
                next: upcoming.first, upcoming: upcoming, chats: [],
                computer: .init(name: name, cpu: cpu, memory: 48, disk: 63, uptime: 3 * 86400, voiceOn: true, update: nil, working: working),
                board: board, machine: name))
        }
        var asks = item("1", "Website", "Dark mode", "waiting_on_you", "Should it follow the phone, or have its own switch?", since: 90)
        asks.buttons = [.init(label: "Follow", path: "", body: [:]), .init(label: "Switch", path: "", body: [:])]
        let board = Board(needsCount: 1, workingCount: 2, needs: [asks], working: [
            item("2", "Recipes", "Import from a photo", "working", "Running the tests", since: 372),
            item("3", "Garden", "Watering plan", "working", "Reading the code", since: 160),
        ], done: [item("4", "Budget", "Monthly chart", "done", "The chart shows each month now.", since: 1500)])
        return [machine("desktop", 12, 2, board, [.init(id: "1", title: "Call the dentist", kind: "reminder", at: now + 2 * hour),
                                                   .init(id: "2", title: "Take the bins out", kind: "reminder", at: now + 7 * hour)]),
                machine("laptop", 34, 0, nil, [])]
    }
}
