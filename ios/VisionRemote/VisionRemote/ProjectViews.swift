import SwiftUI

/// An empty page, as the Claude app draws one: a small glyph in a soft circle and one quiet line, centred,
/// with an action under it if there's one to take.
struct ProjectEmptyState<Action: View>: View {
    let icon: String
    let text: String
    @ViewBuilder var action: Action

    init(icon: String, text: String, @ViewBuilder action: () -> Action) {
        self.icon = icon
        self.text = text
        self.action = action()
    }

    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: icon)
                .font(.system(size: 19, weight: .regular))
                .foregroundStyle(.secondary)
                .frame(width: 52, height: 52)
                .background(Circle().fill(Color(.secondarySystemFill)))
                .accessibilityHidden(true)
            Text(text)
                .themeFont(.body)
                .foregroundStyle(.secondary)
            action
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

extension ProjectEmptyState where Action == EmptyView {
    init(icon: String, text: String) {
        self.init(icon: icon, text: text) { EmptyView() }
    }
}

// MARK: the project forms' pieces: a quiet label over a well-rounded card, as Claude's project settings

/// A label over its card.
struct ProjectFormSection<Content: View>: View {
    let name: String
    @ViewBuilder var content: Content

    init(_ name: String, @ViewBuilder content: () -> Content) {
        self.name = name
        self.content = content()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !name.isEmpty {
                Text(name)
                    .themeFont(.subheadline)
                    .foregroundStyle(.secondary)
                    .padding(.leading, 18)
                    .accessibilityAddTraits(.isHeader)
            }
            content
        }
    }
}

/// Rows on one rounded card, parted by hairlines that start under the text: past the glyph, unless `inset` says where.
struct ProjectFormCard<Content: View>: View {
    @Environment(\.theme) private var theme
    let inset: CGFloat
    @ViewBuilder var content: Content

    init(inset: CGFloat = 52, @ViewBuilder content: () -> Content) {
        self.inset = inset
        self.content = content()
    }

    var body: some View {
        VStack(spacing: 0) {
            Group(subviews: content) { rows in
                ForEach(Array(rows.enumerated()), id: \.offset) { i, row in
                    if i > 0 { Divider().padding(.leading, inset).padding(.trailing, 18) }
                    row
                }
            }
        }
        .background(theme.surfaceColor, in: RoundedRectangle(cornerRadius: 24, style: .continuous))
    }
}

/// One row of a card: a glyph, what it says, and something on the right.
struct ProjectFormRow<Content: View, Trailing: View>: View {
    let icon: String
    var tint: Color = .primary
    @ViewBuilder var content: Content
    @ViewBuilder var trailing: Trailing

    init(icon: String, tint: Color = .primary, @ViewBuilder content: () -> Content,
         @ViewBuilder trailing: () -> Trailing = { EmptyView() }) {
        self.icon = icon
        self.tint = tint
        self.content = content()
        self.trailing = trailing()
    }

    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: icon)
                .font(.system(size: 17, weight: .regular))
                .foregroundStyle(tint == .primary ? AnyShapeStyle(HierarchicalShapeStyle.secondary) : AnyShapeStyle(tint))
                .frame(width: 22)
                .accessibilityHidden(true)
            content
                .themeFont(.body)
                .foregroundStyle(tint)
            Spacer(minLength: 8)
            trailing
                .themeFont(.body)
                .foregroundStyle(.secondary)
        }
        .padding(.horizontal, 18)
        .frame(minHeight: 54)
        .contentShape(Rectangle())
    }
}

/// A row's chevron, for one that opens a page or a sheet.
struct ProjectFormChevron: View {
    var body: some View {
        Image(systemName: "chevron.right")
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(.tertiary)
            .accessibilityHidden(true)
    }
}

/// A scout's task, as the lists show it, with its glyph in a small tile beside it.
struct ProjectNameField: View {
    @Binding var title: String

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: "shippingbox")
                .font(.system(size: 16, weight: .regular))
                .foregroundStyle(.secondary)
                .frame(width: 36, height: 36)
                .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color(.tertiarySystemFill)))
                .accessibilityHidden(true)
            TextField("Task", text: $title, prompt: Text("A few words for the list").foregroundStyle(.secondary))
                .themeFont(.body)
                .accessibilityLabel("Task")
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 10)
    }
}

/// A machine path the way the rest of the app writes one: the home folder as ~ (the picker hands back the full path).
func homeAsTilde(_ path: String) -> String {
    path.replacingOccurrences(of: #"^/(home|Users)/[^/]+(?=/|$)"#, with: "~", options: .regularExpression)
}

/// What a long-press on a scout in the drawer lifts: its task, goal and folder, so the right one is retired.
struct ProjectPreview: View {
    @Environment(\.theme) private var theme
    let project: ProjectInfo

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(project.task)
                .themeFont(.headline)
            Text(project.goal)
                .themeFont(.body)
                .foregroundStyle(.secondary)
                .lineLimit(6)
            Label(project.folder.isEmpty ? "default folder" : project.folder, systemImage: "folder")
                .themeFont(.footnote)
                .foregroundStyle(.tertiary)
                .lineLimit(1)
                .truncationMode(.head)
        }
        .padding(20)
        .frame(width: 300, alignment: .leading)
        .background(theme.surfaceColor)
    }
}

// MARK: - scouts: every project is a scout, with a buddy, and a schedule if its words named one

/// What a scout's row and title say under its task: work to review, else what it's doing or when it's next.
enum ScoutWords {
    /// How much finished work there is to review, from the project's thread counts.
    static func reviews(_ counts: [String: Int]) -> Int { counts["ready_for_review"] ?? 0 }

    static func line(_ project: ProjectInfo, counts: [String: Int]) -> String {
        let n = reviews(counts)
        if n > 0 { return "\(n) to review" }
        if project.events?.needs ?? 0 > 0 { return "Needs a look" }
        if project.isPaused { return "Paused" }
        if project.checkin?.running != nil { return "Working" }
        // A look runs beside its work, which says more.
        if project.events?.running == true, !["focused", "curious"].contains(project.mood) { return "Looking into something" }
        switch project.mood {
        case "worried": return "Something failed"
        case "focused": return "Working"
        case "curious": return "Reading up"
        case "proud": return "Merged something"
        default: break
        }
        if project.leash != "on_call", project.watching ?? project.triggers ?? 0 == 0, let next = project.checkin?.schedule?.nextRun { return when(next) }
        return idle(project)
    }

    /// A scout with nothing to do: what it watches meanwhile. One that is on call isn't woken by its triggers.
    static func idle(_ project: ProjectInfo) -> String {
        guard let n = project.watching ?? project.triggers, n > 0, project.leash != "on_call" else { return "Resting" }
        return "Watching \(n) thing\(n == 1 ? "" : "s")"
    }

    /// "14:32" as this phone writes times, with the day when it wasn't today.
    static func clock(_ ts: Double) -> String {
        let at = Date(timeIntervalSince1970: ts)
        let time = at.formatted(date: .omitted, time: .shortened)
        if Calendar.current.isDateInToday(at) { return time }
        let recent = Date().timeIntervalSince(at) < 6 * 86400
        return (recent ? at.formatted(.dateTime.weekday(.abbreviated)) : at.formatted(.dateTime.day().month(.abbreviated))) + " " + time
    }

    /// Why something about an event or a trigger couldn't be done: the machine's own words when it gave any.
    static func explain(_ error: Error) -> String {
        if case ClientError.http(let code, let detail) = error, code != 401, !detail.isEmpty { return detail }
        return SettingsView.explain(error)
    }

    /// "In 40 min", "At 14:00", "8:00 tomorrow", "Mon 9:00".
    static func when(_ ts: Double) -> String {
        let at = Date(timeIntervalSince1970: ts)
        let mins = Int(at.timeIntervalSinceNow / 60)
        if mins < 60 { return "In \(max(1, mins)) min" }
        let time = at.formatted(date: .omitted, time: .shortened)
        if Calendar.current.isDateInToday(at) { return "At " + time }
        if Calendar.current.isDateInTomorrow(at) { return time + " tomorrow" }
        return at.formatted(.dateTime.weekday(.abbreviated)) + " " + time
    }

    /// Moods worth moving for in a list; the rest hold still so a list of scouts isn't an aquarium.
    static func lively(_ mood: String) -> Bool { ["worried", "found_it", "waking"].contains(mood) }

    /// The one choice of where a scout stops (its leash underneath): with its work ready to review, or merged.
    static let waitLabel = "Wait for review"
    static func waitHint(_ on: Bool) -> String {
        on ? "It stops when the work is ready, with a pull request open. You merge."
           : "It opens the pull request and merges it to the main branch once the checks pass."
    }
    static func waits(_ leash: String) -> Bool { leash != "autonomous" }
    static func leash(waiting: Bool) -> String { waiting ? "checkins" : "autonomous" }
}

/// A scout's buddy as its project has it.
struct ScoutBuddy: View {
    let project: ProjectInfo
    var size: CGFloat
    var moving: Bool? = nil
    var pokeable = false

    var body: some View {
        BuddyView(hue: project.scout.hue, trait: project.scout.trait, mood: project.mood, size: size,
                  animated: moving ?? ScoutWords.lively(project.mood), pokeable: pokeable)
    }
}

/// Its name, colour and look, with a live buddy: in New scout and a scout's settings.
struct ScoutLookPicker: View {
    @Binding var look: ScoutLook
    var mood = "curious"

    var body: some View {
        HStack(alignment: .center, spacing: 16) {
            VStack(spacing: 6) {
                BuddyView(hue: look.hue, trait: look.trait, mood: mood, size: 88, pokeable: true)
                Text(look.name.isEmpty ? "Scout" : look.name).font(.subheadline.weight(.semibold)).lineLimit(1)
            }
            .frame(width: 110)
            VStack(alignment: .leading, spacing: 12) {
                TextField("Name", text: $look.name)
                    .textFieldStyle(.roundedBorder)
                    .textInputAutocapitalization(.words)
                    .accessibilityLabel("Scout's name")
                HStack(spacing: 8) {
                    ForEach(ScoutLook.hues, id: \.self) { hue in
                        Button { look.hue = hue } label: {
                            Circle().fill(buddyHSL(hue, 85, 60)).frame(width: 22, height: 22)
                                .overlay(Circle().strokeBorder(Color.primary, lineWidth: look.hue == hue ? 2 : 0).padding(-3))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Colour \(Int(hue))")
                        .accessibilityAddTraits(look.hue == hue ? [.isSelected] : [])
                    }
                }
                HStack(spacing: 6) {
                    ForEach(ScoutLook.traits, id: \.self) { trait in
                        Button { look.trait = trait } label: {
                            VStack(spacing: 0) {
                                BuddyView(hue: look.hue, trait: trait, mood: "asleep", size: 34, animated: false)
                                Text(trait).font(.caption2).foregroundStyle(look.trait == trait ? .primary : .secondary)
                            }
                            .padding(.vertical, 4)
                            .frame(maxWidth: .infinity)
                            .background(RoundedRectangle(cornerRadius: 9, style: .continuous)
                                .strokeBorder(look.trait == trait ? Color.accentColor : Color.secondary.opacity(0.25)))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(trait)
                        .accessibilityAddTraits(look.trait == trait ? [.isSelected] : [])
                    }
                }
            }
        }
        .padding(16)
    }
}

/// The Wait for review switch with what it means, as it's set, under it.
struct ScoutWaitToggle: View {
    @Binding var leash: String

    var body: some View {
        Toggle(isOn: Binding(get: { ScoutWords.waits(leash) }, set: { leash = ScoutWords.leash(waiting: $0) })) {
            VStack(alignment: .leading, spacing: 3) {
                Text(ScoutWords.waitLabel).themeFont(.body)
                Text(ScoutWords.waitHint(ScoutWords.waits(leash)))
                    .themeFont(.footnote)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityIdentifier("scout-wait")
    }
}

// MARK: - what wakes a scout

/// Something that woke a scout, in its chat: what it is, what was found, what it needs from you, and what to do about
/// it. Every word but the labels may be a stranger's, so all of it goes through Text(verbatim:): no markdown, no links.
struct ScoutEventCard: View {
    let event: ScoutEvent
    /// Held, not observed, as MessageBubble holds it.
    let client: VisionClient
    @Environment(\.theme) private var theme
    /// The button whose call is under way.
    @State private var asked: Ask?
    @State private var error: String?
    @State private var pausedTrigger = false
    @State private var showingDetails = false

    private enum Ask { case work, dismiss, pause }

    private var name: String {
        client.projects.first { $0.id == event.project }.map(\.scout.name).flatMap { $0.isEmpty ? nil : $0 } ?? "the scout"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(verbatim: event.test ? "Test · " + event.title : event.title)
                        .themeFont(.footnote, weight: .medium)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    if event.at > 0 {
                        Text(verbatim: ScoutWords.clock(event.at) + (event.count > 1 ? " · \(event.count) times" : ""))
                            .themeFont(.footnote)
                            .monospacedDigit()
                    }
                }
                .foregroundStyle(.secondary)
                Text(verbatim: event.headline)
                    .themeFont(.body, weight: .semibold)
                    .accessibilityAddTraits(.isHeader)
                ForEach(Array(event.found.prefix(5).enumerated()), id: \.offset) { _, line in
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(verbatim: "•").foregroundStyle(.secondary).accessibilityHidden(true)
                        Text(verbatim: line)
                    }
                    .themeFont(.subheadline)
                }
                if !event.needsUser.isEmpty { said("Needs you", event.needsUser, strong: true) }
                if !event.suggest.isEmpty { said("Suggested", event.suggest) }
                if !event.why.isEmpty {
                    Text(verbatim: event.why).themeFont(.caption).foregroundStyle(.secondary)
                }
                ForEach(standing, id: \.self) { line in
                    Text(verbatim: line).themeFont(.subheadline).foregroundStyle(.secondary)
                }
            }
            .opacity(event.state == "dismissed" ? 0.55 : 1)
            if event.state == "needs" {
                Button { act(.work) { try await client.work(on: event) } } label: {
                    label("Have \(name) work on it", busy: asked == .work)
                        .foregroundStyle(.white)
                        .background(theme.accent ?? Color.accentColor, in: Capsule())
                }
                .buttonStyle(.plain)
            }
            // One row when it fits, else one under another (large type).
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) { quiet }
                VStack(alignment: .leading, spacing: 8) { quiet }
            }
            if let error {
                Text(verbatim: error)
                    .themeFont(.footnote)
                    .foregroundStyle(.red)
                    .accessibilityIdentifier("event-error")
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(theme.surfaceColor, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("event-card")
        .disabled(asked != nil)
        .sheet(isPresented: $showingDetails) {
            ScoutEventDetails(event: event, client: client)
                .presentationDetents([.medium, .large])
                .presentationDragIndicator(.visible)
        }
    }

    /// Where it stands, in Vision's words: over, back again, or with the scout.
    private var standing: [String] {
        var lines: [String] = []
        if event.again > 0 { lines.append("Down again at " + ScoutWords.clock(event.again)) }
        if event.back > 0 { lines.append("Back to normal at " + ScoutWords.clock(event.back)) }
        switch event.state {
        case "working": lines.append((name == "the scout" ? "The scout" : name) + " is on it")
        case "looking": lines.append("Looking into it")
        case "dismissed": lines.append("Dismissed")
        case "back" where event.back == 0: lines.append("Back to normal")
        default: break
        }
        return lines
    }

    private func said(_ label: String, _ words: String, strong: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(verbatim: label)
                .themeFont(.footnote, weight: .semibold)
                .foregroundStyle(strong ? theme.accent ?? Color.accentColor : Color.secondary)
            Text(verbatim: words).themeFont(.subheadline)
        }
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder private var quiet: some View {
        if event.state == "needs" {
            quietButton("Dismiss", .dismiss) { try await client.dismiss(event) }
            if !event.trigger.isEmpty, !pausedTrigger {
                quietButton("Pause this trigger", .pause) {
                    try await client.setTrigger(project: event.project, id: event.trigger, enabled: false)
                    pausedTrigger = true
                    client.toast = "Trigger paused"
                }
            }
        }
        Button { showingDetails = true } label: { quietLabel("Details", busy: false) }
            .buttonStyle(.plain)
            .accessibilityHint("Shows the raw data behind it")
    }

    private func quietButton(_ words: String, _ ask: Ask, _ call: @escaping () async throws -> Void) -> some View {
        Button { act(ask, call) } label: { quietLabel(words, busy: asked == ask) }
            .buttonStyle(.plain)
    }

    private func quietLabel(_ words: String, busy: Bool) -> some View {
        Text(verbatim: words)
            .themeFont(.footnote, weight: .medium)
            .foregroundStyle(.secondary)
            .opacity(busy ? 0 : 1)
            .overlay { if busy { ProgressView().controlSize(.mini) } }
            .lineLimit(1)
            .padding(.horizontal, 12)
            .frame(minHeight: 32)
            .background(Capsule().fill(Color.primary.opacity(0.08)))
            .contentShape(Capsule())
    }

    private func label(_ words: String, busy: Bool) -> some View {
        Text(verbatim: words)
            .themeFont(.subheadline, weight: .semibold)
            .multilineTextAlignment(.center)
            .opacity(busy ? 0 : 1)
            .overlay { if busy { ProgressView().controlSize(.small).tint(.white) } }
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: 40)
            .contentShape(Capsule())
    }

    /// One thing at a time; what couldn't be done is said on the card.
    private func act(_ ask: Ask, _ call: @escaping () async throws -> Void) {
        guard asked == nil else { return }
        asked = ask
        error = nil
        Task {
            do { try await call() } catch { self.error = ScoutWords.explain(error) }
            asked = nil
        }
    }
}

/// What a card was made from, letter by letter: text from outside, in a plain view that opens and loads nothing.
private struct ScoutEventDetails: View {
    @Environment(\.theme) private var theme
    @Environment(\.dismiss) private var dismiss
    let event: ScoutEvent
    let client: VisionClient
    @State private var details: [ScoutEventDetail]?
    @State private var error: String?

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 18) {
                    if let details {
                        Text(details.isEmpty ? "Nothing more was kept." : "This came from outside Vision. It is shown as it arrived.")
                            .themeFont(.footnote)
                            .foregroundStyle(.secondary)
                        ForEach(Array(details.enumerated()), id: \.offset) { _, detail in row(detail) }
                    } else if let error {
                        Text(verbatim: error).themeFont(.footnote).foregroundStyle(.red)
                    } else {
                        ProgressView().frame(maxWidth: .infinity).padding(.top, 40)
                    }
                }
                .padding(16)
            }
            .background(theme.backgroundColor.ignoresSafeArea())
            .navigationTitle("Details")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { Image(systemName: "xmark") }
                        .accessibilityLabel("Close")
                }
            }
        }
        .task {
            do { details = try await client.eventDetails(event) } catch { self.error = ScoutWords.explain(error) }
        }
    }

    private func row(_ detail: ScoutEventDetail) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(verbatim: ([detail.at > 0 ? ScoutWords.clock(detail.at) : "", detail.text, detail.times > 1 ? "\(detail.times) times" : ""])
                .filter { !$0.isEmpty }.joined(separator: " · "))
                .themeFont(.subheadline, weight: .medium)
            if !detail.data.isEmpty {
                Text(verbatim: detail.data)
                    .font(.system(.footnote, design: .monospaced))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12)
                    .background(theme.surfaceColor, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                    .accessibilityIdentifier("event-data")
            }
        }
    }
}

/// "Wakes up when" in a scout's sheet: each trigger, where it stands and a switch that pauses it. They are made and
/// edited on the computer. Nothing is drawn until there are some.
struct ScoutTriggerList: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    let project: ProjectInfo
    @State private var triggers: [ScoutTrigger] = []
    @State private var showingAll = false
    @State private var error: String?

    private static let folded = 3

    /// Asked again whenever the scout's view says something about them changed.
    private var key: String {
        "\(project.triggers ?? 0)|\(project.watching ?? 0)|\(project.events?.needs ?? 0)|\(project.events?.running ?? false)|\(project.status)|\(project.leash)|\(client.connection == .online)"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !triggers.isEmpty {
                Text("Wakes up when")
                    .themeFont(.subheadline, weight: .semibold)
                    .padding(.leading, 4)
                    .accessibilityAddTraits(.isHeader)
                VStack(spacing: 0) {
                    ForEach(Array((showingAll ? triggers : Array(triggers.prefix(Self.folded))).enumerated()), id: \.element.id) { i, trigger in
                        if i > 0 { Divider().padding(.leading, 14) }
                        row(trigger)
                    }
                    if triggers.count > Self.folded, !showingAll {
                        Divider().padding(.leading, 14)
                        Button { showingAll = true } label: {
                            Text("Show all \(triggers.count)")
                                .themeFont(.subheadline)
                                .foregroundStyle(.secondary)
                                .frame(maxWidth: .infinity, minHeight: 44)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }
                .background(theme.surfaceColor, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                Text("Add or edit these in the desktop app or with the vision trigger command.")
                    .themeFont(.footnote)
                    .foregroundStyle(.secondary)
                    .padding(.leading, 4)
            }
            if let error {
                Text(verbatim: error).themeFont(.footnote).foregroundStyle(.red).padding(.leading, 4)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .task(id: key) { await load() }
    }

    private func row(_ trigger: ScoutTrigger) -> some View {
        Toggle(isOn: Binding(get: { trigger.enabled }, set: { set(trigger, $0) })) {
            VStack(alignment: .leading, spacing: 3) {
                Text(verbatim: trigger.title).themeFont(.body).lineLimit(2)
                Text(verbatim: line(trigger))
                    .themeFont(.footnote)
                    .foregroundStyle(["down", "error"].contains(trigger.state) ? Color.orange : Color.secondary)
                    .lineLimit(2)
            }
        }
        .disabled(client.connection != .online)
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .accessibilityHint(trigger.enabled ? "Pauses it" : "Lets it carry on")
        .accessibilityIdentifier("trigger-\(trigger.id)")
    }

    /// "Up · checked 2 min. ago", "Paused".
    private func line(_ trigger: ScoutTrigger) -> String {
        let said = trigger.line.prefix(1).uppercased() + trigger.line.dropFirst()
        guard trigger.lastCheck > 0, !["paused", "asleep"].contains(trigger.state) else { return said }
        return said + " · checked " + ThreadWords.ago(trigger.lastCheck)
    }

    private func load() async {
        guard project.triggers ?? 0 > 0 else { triggers = []; return }
        // Left as they were when it can't be reached: the sheet says so elsewhere.
        if let list = try? await client.fetchTriggers(project: project.id) { triggers = list }
    }

    private func set(_ trigger: ScoutTrigger, _ on: Bool) {
        guard let i = triggers.firstIndex(where: { $0.id == trigger.id }) else { return }
        triggers[i].enabled = on
        error = nil
        Task {
            do {
                put(try await client.setTrigger(project: project.id, id: trigger.id, enabled: on))
            } catch {
                put(trigger)
                self.error = ScoutWords.explain(error)
            }
        }
    }

    private func put(_ trigger: ScoutTrigger) {
        if let i = triggers.firstIndex(where: { $0.id == trigger.id }) { triggers[i] = trigger }
    }
}

// MARK: - a new scout in one sentence

/// New scout: say what it should do. It waits for Run now; for one that repeats, when goes in the same words. The machine
/// reads the schedule out and says so in the line beneath as you type (POST /scouts/draft). Name and look opens in
/// place. Create scout makes it in one call (POST /scouts).
struct NewScoutSheet: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    @Environment(\.dismiss) private var dismiss
    let onCreated: () -> Void
    @State private var text = ""
    @State private var draft: ScoutDraft?
    /// What was picked under Name and look, over what the machine suggests.
    @State private var picked = ScoutPick()
    @State private var showingLook = false
    @State private var leash = "checkins"
    @State private var folder: String?
    @State private var pickingFolder = false
    @State private var saving = false
    @State private var error: String?
    @FocusState private var focused: Bool

    static let examples = [
        "Find the flakiest test and fix it",
        "Every weekday at 7, give me the three tech stories worth reading",
        "Watch my homelab and tell me when something looks off, every 2 hours",
        "Bring the dependencies up to date, one tidy PR at a time",
    ]
    @State private var example = NewScoutSheet.examples.randomElement()!

    private var trimmed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var ready: Bool { !trimmed.isEmpty && client.connection == .online }

    /// "Runs every morning at 8 AM and does this each time", or how to say when while the box is empty.
    private var line: String {
        guard !trimmed.isEmpty, let draft, !draft.goal.isEmpty else {
            return "It runs when you start it. To repeat it, say when: every morning, weekdays at 9, every 2 hours."
        }
        return draft.words
    }

    /// The look as it would be sent: the suggestion with the picks over it.
    private var look: Binding<ScoutLook> {
        let suggested = draft?.look ?? ScoutLook(name: "", hue: 205, trait: ScoutLook.traits[0])
        return Binding(get: { picked.over(suggested) }, set: { new in
            let old = picked.over(suggested)
            if new.name != old.name { picked.name = new.name }
            if new.hue != old.hue { picked.hue = new.hue }
            if new.trait != old.trait { picked.trait = new.trait }
        })
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    ProjectFormCard {
                        TextField("What should it do?", text: $text, prompt: Text("What should it do? e.g. \(example)").foregroundStyle(.secondary), axis: .vertical)
                            .themeFont(.body)
                            .lineLimit(3...8)
                            .focused($focused)
                            .padding(18)
                            .accessibilityIdentifier("quick-scout-text")
                    }
                    Text(line)
                        .themeFont(.footnote)
                        .foregroundStyle(.secondary)
                        .padding(.leading, 4)
                        .accessibilityIdentifier("quick-scout-when")
                        .animation(.snappy(duration: 0.2), value: draft)
                    ProjectFormCard {
                        folderRow
                        ScoutWaitToggle(leash: $leash)
                            .padding(.horizontal, 18)
                            .padding(.vertical, 12)
                    }
                    .padding(.top, 8)
                    ProjectFormCard {
                        lookRow
                        if showingLook { ScoutLookPicker(look: look) }
                    }
                    if let error {
                        Text(error).themeFont(.footnote).foregroundStyle(.red).padding(.leading, 4)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 12)
                .padding(.bottom, 24)
            }
            .scrollDismissesKeyboard(.interactively)
            .background(theme.backgroundColor.ignoresSafeArea())
            .safeAreaInset(edge: .bottom, spacing: 0) { sendButton }
            .navigationTitle("New scout")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { Image(systemName: "xmark") }
                        .accessibilityLabel("Cancel")
                }
            }
            .onAppear { focused = true }
            // A pause in the typing asks the machine what it would make of it.
            .task(id: trimmed) {
                guard !trimmed.isEmpty else { draft = nil; return }
                try? await Task.sleep(for: .milliseconds(250))
                guard !Task.isCancelled, let d = try? await client.draftScout(trimmed), !Task.isCancelled else { return }
                draft = d
            }
            .sheet(isPresented: $pickingFolder) {
                FolderPickerView(title: "Scout folder", pickLabel: "Use this folder") { path in
                    folder = path
                    pickingFolder = false
                }
                .presentationDetents([.fraction(0.88), .large])
                .presentationDragIndicator(.visible)
            }
        }
    }

    private var folderRow: some View {
        Button { pickingFolder = true } label: {
            ProjectFormRow(icon: "folder") {
                Text(folder.map(homeAsTilde) ?? "No folder: pick one for code or files")
                    .foregroundStyle(folder == nil ? .secondary : .primary)
                    .lineLimit(1)
                    .truncationMode(.head)
            } trailing: {
                if folder != nil {
                    Button { folder = nil } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary) }
                        .buttonStyle(.plain)
                        .accessibilityLabel("No folder")
                } else {
                    ProjectFormChevron()
                }
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Folder")
    }

    private var lookRow: some View {
        Button {
            focused = false
            withAnimation(.snappy(duration: 0.25)) { showingLook.toggle() }
        } label: {
            ProjectFormRow(icon: "face.smiling") {
                Text("Name and look")
            } trailing: {
                HStack(spacing: 8) {
                    if !showingLook, !look.wrappedValue.name.isEmpty { Text(look.wrappedValue.name) }
                    Image(systemName: "chevron.down")
                        .font(.footnote.weight(.semibold))
                        .rotationEffect(.degrees(showingLook ? 180 : 0))
                }
            }
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Name and look")
    }

    private var sendButton: some View {
        Button { create() } label: {
            Group {
                if saving {
                    ProgressView().tint(.white)
                } else {
                    Text("Create scout").font(.body.weight(.semibold)).foregroundStyle(.white)
                }
            }
            .frame(maxWidth: .infinity)
            .frame(height: 48)
            .background(theme.accent ?? Color.accentColor, in: Capsule())
        }
        .buttonStyle(.plain)
        .disabled(saving || !ready)
        .opacity(ready ? 1 : 0.55)
        .accessibilityLabel("Create")
        .padding(.horizontal, 16)
        .padding(.top, 8)
        .padding(.bottom, 10)
        .background(theme.backgroundColor.ignoresSafeArea())
    }

    private func create() {
        saving = true
        error = nil
        Task {
            do {
                try await client.createScout(text: trimmed, folder: folder, leash: leash, scout: picked.json)
                onCreated()
            } catch {
                self.error = SettingsView.explain(error)
                saving = false
            }
        }
    }
}

/// The parts of a scout's look picked by hand; the rest stays the machine's suggestion.
struct ScoutPick: Equatable {
    var name: String?
    var hue: Double?
    var trait: String?

    func over(_ look: ScoutLook) -> ScoutLook { ScoutLook(name: name ?? look.name, hue: hue ?? look.hue, trait: trait ?? look.trait) }

    var json: [String: Any] {
        var d: [String: Any] = [:]
        if let name = name?.trimmingCharacters(in: .whitespaces), !name.isEmpty { d["name"] = name }
        if let hue { d["hue"] = Int(hue) }
        if let trait { d["trait"] = trait }
        return d
    }
}

// MARK: - the retired ones

/// The scouts that were retired: bring one back as it was, or delete it for good.
struct RetiredScoutsView: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    @Environment(\.dismiss) private var dismiss
    @Binding var scouts: [ProjectInfo]
    /// One brought back: its chat opens.
    let onOpen: (ProjectInfo) -> Void
    @State private var deleting: ProjectInfo?
    @State private var busy = ""
    @State private var error: String?

    var body: some View {
        NavigationStack {
            List {
                ForEach(scouts) { scout in row(scout) }
                if let error { Text(error).themeFont(.footnote).foregroundStyle(.red).listRowBackground(Color.clear) }
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)
            .disabled(!busy.isEmpty || client.connection != .online)
            .background(theme.backgroundColor.ignoresSafeArea())
            .navigationTitle("Retired")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { Image(systemName: "xmark") }.accessibilityLabel("Close")
                }
            }
            .confirmationDialog("Delete “\(deleting?.task ?? "this scout")” for good?",
                                isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
                                titleVisibility: .visible, presenting: deleting) { scout in
                Button("Delete", role: .destructive) { delete(scout) }
            } message: { _ in
                Text("Its chat, threads and memory go. The folder it worked in is left alone.")
            }
        }
    }

    private func row(_ scout: ProjectInfo) -> some View {
        HStack(spacing: 14) {
            BuddyView(hue: scout.scout.hue, trait: scout.scout.trait, mood: "asleep", size: 36, animated: false)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(scout.task).themeFont(.body, weight: .medium).lineLimit(1)
                if !scout.scout.name.isEmpty { Text(scout.scout.name).themeFont(.footnote).foregroundStyle(.secondary) }
            }
            Spacer(minLength: 8)
            Menu {
                Button { restore(scout) } label: { Label("Bring back", systemImage: "arrow.uturn.backward") }
                Button(role: .destructive) { deleting = scout } label: { Label("Delete for good", systemImage: "trash") }
            } label: {
                if busy == scout.id {
                    ProgressView()
                } else {
                    Image(systemName: "ellipsis").frame(width: 34, height: 34).contentShape(Rectangle())
                }
            }
            .foregroundStyle(.secondary)
            .accessibilityLabel("\(scout.task) options")
        }
        .listRowBackground(Color.clear)
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            Button { deleting = scout } label: { Label("Delete", systemImage: "trash") }.tint(.red)
            Button { restore(scout) } label: { Label("Bring back", systemImage: "arrow.uturn.backward") }.tint(.green)
        }
    }

    private func restore(_ scout: ProjectInfo) {
        run(scout) {
            let back = try await client.setProjectPaused(scout.id, false)
            scouts.removeAll { $0.id == scout.id }
            onOpen(back)
        }
    }

    private func delete(_ scout: ProjectInfo) {
        run(scout) {
            let kept = try await client.deleteProject(scout.id)
            scouts.removeAll { $0.id == scout.id }
            if let first = kept.first { client.toast = first }
            if scouts.isEmpty { dismiss() }
        }
    }

    private func run(_ scout: ProjectInfo, _ work: @escaping () async throws -> Void) {
        busy = scout.id
        error = nil
        Task {
            do { try await work() } catch { self.error = SettingsView.explain(error) }
            busy = ""
        }
    }
}

// MARK: - To review: every scout's finished work in one place

/// To review: every scout's finished work (GET /needs), newest first, a row each with Apply when it has a branch to
/// land. A tap opens the scout.
struct NeedsInboxView: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    @Environment(\.dismiss) private var dismiss
    let onOpen: (ProjectInfo) -> Void
    @State private var items: [NeedItem]?
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Group {
                if let items, items.isEmpty {
                    VStack(spacing: 10) {
                        BuddyView(hue: 140, trait: "sprout", mood: "proud", size: 80, animated: false)
                        Text("Nothing to review").themeFont(.headline)
                        Text("Your scouts are getting on with it. Finished work lands here.")
                            .themeFont(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    }
                    .padding(32)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if let items {
                    List {
                        ForEach(items) { item in
                            NeedRow(item: item, onDone: { Task { await load() } }) {
                                if let p = client.projects.first(where: { $0.id == item.project }) { onOpen(p) }
                            }
                            .listRowBackground(Color.clear)
                            .listRowSeparator(.hidden, edges: .top)
                        }
                    }
                    .listStyle(.plain)
                    .scrollContentBackground(.hidden)
                    .refreshable { await load() }
                } else if let error {
                    Text(error).themeFont(.footnote).foregroundStyle(.red)
                } else {
                    ProgressView()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(theme.backgroundColor.ignoresSafeArea())
            .navigationTitle("To review")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button { dismiss() } label: { Image(systemName: "xmark") }.accessibilityLabel("Close")
                }
            }
            .task { await load() }
            // A thread moving on can change the list.
            .onChange(of: client.projects) { Task { await load() } }
        }
    }

    private func load() async {
        do {
            let list = try await client.fetchNeeds()
            withAnimation(.snappy(duration: 0.25)) { items = list }
            error = nil
        } catch {
            if items == nil { self.error = SettingsView.explain(error) }
        }
    }
}

/// One piece of finished work: what it is in bold, whose and how long ago, what came of it, and Apply.
struct NeedRow: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    let item: NeedItem
    let onDone: () -> Void
    let onOpen: () -> Void
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            BuddyView(hue: item.look.hue, trait: item.look.trait, mood: "proud", size: 32, animated: false)
                .padding(.top, 2)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                HStack(alignment: .firstTextBaseline) {
                    Text(item.title).themeFont(.subheadline, weight: .semibold).lineLimit(2)
                    Spacer(minLength: 8)
                    Text(Self.ago(item.at)).themeFont(.caption).foregroundStyle(.secondary)
                }
                Text([item.task, item.look.name].filter { !$0.isEmpty }.joined(separator: " · "))
                    .themeFont(.caption).foregroundStyle(.secondary).lineLimit(1)
                if !item.text.isEmpty {
                    Text(item.text).themeFont(.footnote).foregroundStyle(.secondary).lineLimit(4)
                }
                if item.canApply {
                    Button("Merge") { apply() }
                        .themeFont(.subheadline, weight: .semibold)
                        .buttonStyle(.borderless)
                        .disabled(busy || client.connection != .online)
                }
                if let error { Text(error).themeFont(.caption).foregroundStyle(.red) }
            }
        }
        .padding(.vertical, 6)
        .opacity(busy ? 0.5 : 1)
        .contentShape(Rectangle())
        .onTapGesture(perform: onOpen)
        .swipeActions(edge: .trailing, allowsFullSwipe: false) {
            if item.canApply {
                Button { apply() } label: { Label("Merge", systemImage: "arrow.triangle.merge") }.tint(.green)
            }
        }
        .contextMenu {
            Button(action: onOpen) { Label("Open \(item.look.name)", systemImage: "arrow.up.right") }
        }
        .accessibilityIdentifier("need-\(item.id)")
    }

    /// "15m", "2h", "3d".
    static func ago(_ ts: Double) -> String {
        let s = max(0, Date().timeIntervalSince1970 - ts)
        if s < 3600 { return "\(max(1, Int((s / 60).rounded())))m" }
        if s < 86400 { return "\(Int((s / 3600).rounded()))h" }
        return "\(Int((s / 86400).rounded()))d"
    }

    private func apply() {
        busy = true
        error = nil
        Task {
            do {
                try await client.landThread(project: item.project, id: item.id)
                onDone()
            } catch {
                self.error = SettingsView.explain(error)
                busy = false
            }
        }
    }
}
