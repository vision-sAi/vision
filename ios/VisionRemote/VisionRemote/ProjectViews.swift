import SwiftUI

/// The Scouts screen (each project is a scout), as the Claude app's Projects: the drawer's Scouts
/// row puts it where the chat was, and a tap on a scout pushes its chat on top (back comes here). Each row is its
/// buddy, its task, and under it its name and where it stands; long-press retires one, and the retired ones are
/// a row at the end. Search and New scout float at the bottom.
struct ProjectsHome: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    @Environment(\.drawerBars) private var drawerBars
    /// A project picked: its chat is opened (on the machine too, if it isn't open) and pushed.
    let onOpen: (ProjectInfo) -> Void
    @State private var creating = false
    @State private var inbox = false
    @State private var retired: [ProjectInfo] = []
    @State private var showingRetired = false
    @State private var searching = false
    @State private var query = ""
    @FocusState private var searchFocused: Bool

    private var shown: [ProjectInfo] {
        let q = query.trimmingCharacters(in: .whitespaces)
        guard !q.isEmpty else { return client.projects }
        return client.projects.filter { $0.name.localizedCaseInsensitiveContains(q) || $0.title.localizedCaseInsensitiveContains(q)
            || $0.goal.localizedCaseInsensitiveContains(q) }
    }

    var body: some View {
        Group {
            if client.projects.isEmpty {
                VStack(spacing: 12) {
                    BuddyView(hue: 205, trait: "sprout", mood: "asleep", size: 96)
                    Text("Send your first scout").themeFont(.headline)
                    Text("Say what it should do. Run it now or on a schedule; it works in the background.")
                        .themeFont(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    if !retired.isEmpty { retiredRow.fixedSize() }
                }
                .padding(32)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if shown.isEmpty {
                ProjectEmptyState(icon: "magnifyingglass", text: "No scouts match")
            } else {
                ScrollView {
                    LazyVStack(spacing: 2) {
                        if waiting > 0 && query.isEmpty {
                            NeedsBanner(count: waiting) { inbox = true }
                                .padding(.bottom, 8)
                        }
                        ForEach(shown) { project in
                            Button { onOpen(project) } label: { ProjectRow(project: project) }
                                .buttonStyle(ProjectRowStyle())
                                .contextMenu {
                                    Button { archive(project) } label: { Label("Retire", systemImage: "archivebox") }
                                } preview: {
                                    ProjectPreview(project: project)
                                }
                        }
                        if !retired.isEmpty && query.isEmpty { retiredRow }
                    }
                    .padding(.horizontal, 8)
                    .padding(.top, 4)
                    .padding(.bottom, 24)
                }
                .scrollDismissesKeyboard(.immediately)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(theme.backgroundColor.ignoresSafeArea())
        // Room for the home indicator as padding: in the drawer the screen lays out with no safe area (see SideDrawer).
        .safeAreaInset(edge: .bottom, spacing: 0) { bottomBar.padding(.bottom, drawerBars?.bottom ?? 0) }
        .navigationTitle("Scouts")
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(.hidden, for: .navigationBar)
        .sheet(isPresented: $inbox) {
            NeedsInboxView { project in
                inbox = false
                onOpen(project)
            }
            .presentationDetents([.large])
        }
        .sheet(isPresented: $creating) {
            // Made, its chat opens on the machine and the chat screen pushes it once it arrives.
            NewScoutSheet { creating = false }
                .presentationDetents([.large])
                .presentationDragIndicator(.hidden)
        }
        .sheet(isPresented: $showingRetired) {
            RetiredScoutsView(scouts: $retired) { project in
                showingRetired = false
                onOpen(project)
            }
            .presentationDetents([.medium, .large])
            .presentationDragIndicator(.visible)
        }
        // One retired or brought back, here or elsewhere, changes both lists.
        .task(id: "\(client.connection == .online)|" + client.projects.map(\.id).sorted().joined(separator: ",")) {
            guard client.connection == .online, let list = try? await client.fetchRetired() else { return }
            retired = list
        }
    }

    private var retiredRow: some View {
        Button { showingRetired = true } label: {
            HStack(spacing: 14) {
                Image(systemName: "archivebox")
                    .font(.system(size: 18))
                    .frame(width: 40)
                Text("Retired").themeFont(size: 16)
                Text("\(retired.count)").themeFont(size: 16).monospacedDigit().foregroundStyle(.tertiary)
                Spacer(minLength: 0)
            }
            .foregroundStyle(.secondary)
            .padding(.horizontal, 12)
            .padding(.vertical, 12)
            .contentShape(Rectangle())
        }
        .buttonStyle(ProjectRowStyle())
        .accessibilityLabel("Retired, \(retired.count)")
        .accessibilityIdentifier("retired-scouts")
    }

    /// All the finished work, across the scouts: what the banner counts and To review lists.
    private var waiting: Int {
        client.projects.reduce(0) { $0 + ScoutWords.reviews(client.threadCounts($1)) }
    }

    /// Search on the left, the New scout pill on the right, as the drawer's own bottom bar; searching, a
    /// field takes the whole width.
    private var bottomBar: some View {
        HStack(spacing: 12) {
            if searching {
                HStack(spacing: 8) {
                    Image(systemName: "magnifyingglass")
                        .foregroundStyle(.secondary)
                        .accessibilityHidden(true)
                    TextField("Search scouts", text: $query)
                        .themeFont(.body)
                        .focused($searchFocused)
                        .submitLabel(.search)
                        .autocorrectionDisabled()
                        .onAppear { searchFocused = true }
                    Button {
                        query = ""
                        searchFocused = false
                        searching = false
                    } label: {
                        Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Stop searching")
                }
                .padding(.horizontal, 16)
                .frame(height: 48)
                .background(Capsule().fill(.regularMaterial))
                .transition(.opacity)
            } else {
                Button { searching = true } label: {
                    Image(systemName: "magnifyingglass")
                        .font(.system(size: 18, weight: .medium))
                        .foregroundStyle(.primary)
                        .frame(width: 34, height: 34)
                        .padding(glassPadding)
                        .contentShape(Circle())
                }
                .drawerGlassButton()
                .accessibilityLabel("Search scouts")
                .disabled(client.projects.isEmpty)
                Spacer()
                Button { creating = true } label: {
                    HStack(spacing: 8) {
                        Image(systemName: "plus").font(.system(size: 17, weight: .semibold))
                        Text("New scout").themeFont(size: 17, weight: .semibold)
                    }
                    .foregroundStyle(Color(.systemBackground))
                    .padding(.horizontal, 20)
                    .frame(height: 48)
                    .background(Capsule().fill(Color.primary))
                    .shadow(color: .black.opacity(0.18), radius: 10, y: 4)
                }
                .buttonStyle(PressScaleStyle())
                .disabled(client.connection != .online)
                .opacity(client.connection == .online ? 1 : 0.5)
                .accessibilityLabel("New scout")
            }
        }
        .padding(.horizontal, 16)
        .padding(.bottom, 6)
        .animation(.snappy(duration: 0.25), value: searching)
    }

    /// As the drawer's gear: before iOS 26 the label carries the glass button's padding itself.
    private var glassPadding: CGFloat {
        if #available(iOS 26.0, *) { 0 } else { 7 }
    }

    private func archive(_ project: ProjectInfo) {
        Task {
            do {
                try await client.archiveProject(project.id)
            } catch {
                client.toast = "Couldn't retire \(project.name): \(SettingsView.explain(error))"
            }
        }
    }
}

/// The phone navigates immediately while the machine prepares a project's chat. Keeping this page in the
/// destination avoids making navigation wait on the socket, then swaps to the chat in place.
struct ProjectOpeningView: View {
    @Environment(\.theme) private var theme
    let title: String

    var body: some View {
        VStack(spacing: 12) {
            ProgressView()
            Text("Opening scout…")
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(theme.backgroundColor.ignoresSafeArea())
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(.hidden, for: .navigationBar)
        .accessibilityElement(children: .combine)
    }
}

/// One scout on the Scouts screen: its buddy, its task, and under it its name and where it stands ("2 to review",
/// "Working", "8:00 tomorrow"); how much there is to review sits on the right.
private struct ProjectRow: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    let project: ProjectInfo

    var body: some View {
        let chat = client.chats.first { $0.id == project.chat }
        let waiting = ScoutWords.reviews(client.threadCounts(project))
        HStack(spacing: 14) {
            ScoutBuddy(project: project, size: 40)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(project.task)
                    .themeFont(size: 17, weight: .semibold)
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                HStack(spacing: 5) {
                    if !project.scout.name.isEmpty {
                        Text(project.scout.name).foregroundStyle(.secondary).layoutPriority(1)
                        Text("·").foregroundStyle(.tertiary).accessibilityHidden(true)
                    }
                    Text(status(chat: chat))
                        .foregroundStyle(waiting > 0 || chat?.waiting == true ? AnyShapeStyle(theme.accent ?? Color.accentColor)
                                                                              : AnyShapeStyle(HierarchicalShapeStyle.secondary))
                }
                .themeFont(.subheadline)
                .lineLimit(1)
            }
            Spacer(minLength: 8)
            // Finished work for you to look at: how much, small, in the theme's accent.
            if waiting > 0 {
                Text("\(waiting)")
                    .themeFont(size: 12, weight: .semibold)
                    .monospacedDigit()
                    .foregroundStyle(.white)
                    .padding(.horizontal, 6)
                    .frame(minWidth: 18, minHeight: 18)
                    .background(theme.accent ?? Color.accentColor, in: Capsule())
                    .accessibilityHidden(true)   // the line under the task says it
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityHint("Opens the scout's chat")
    }

    private func status(chat: ChatInfo?) -> String {
        if let chat, chat.waiting { return "Needs your answer" }
        if project.scout.name.isEmpty, let chat, chat.busy { return "Working" }
        return ScoutWords.line(project, counts: client.threadCounts(project))
    }
}

/// A project row: a soft rounded highlight while pressed, as the drawer's rows.
private struct ProjectRowStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .background(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(Color(.label).opacity(configuration.isPressed ? 0.1 : 0))
            )
            .animation(configuration.isPressed ? nil : .easeOut(duration: 0.3), value: configuration.isPressed)
    }
}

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

/// Rows on one rounded card, parted by hairlines that start under the text.
struct ProjectFormCard<Content: View>: View {
    @Environment(\.theme) private var theme
    @ViewBuilder var content: Content

    init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

    var body: some View {
        VStack(spacing: 0) {
            Group(subviews: content) { rows in
                ForEach(Array(rows.enumerated()), id: \.offset) { i, row in
                    if i > 0 { Divider().padding(.leading, 52).padding(.trailing, 18) }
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

/// How a project runs, in a word, for the row that opens its settings.
func projectSettingsSummary(_ settings: ProjectSettings) -> String {
    settings == ProjectSettings() ? "Defaults" : "Up to \(settings.maxThreads) at once"
}

/// How a project runs, on a page of its own: pushed from a project form's row.
struct ProjectRunSettingsPage: View {
    @Binding var settings: ProjectSettings

    var body: some View {
        Form { ProjectSettingsSections(settings: $settings) }
            .themeFont(.body)
            .navigationTitle("How it runs")
            .navigationBarTitleDisplayMode(.inline)
    }
}

/// A machine path the way the rest of the app writes one: the home folder as ~ (the picker hands back the full path).
func homeAsTilde(_ path: String) -> String {
    path.replacingOccurrences(of: #"^/(home|Users)/[^/]+(?=/|$)"#, with: "~", options: .regularExpression)
}

/// What a long-press on a project lifts: its name, goal and folder, so the right one is archived.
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
        if project.isPaused { return "Paused" }
        if project.checkin?.running != nil { return "Working" }
        switch project.mood {
        case "worried": return "Something failed"
        case "focused": return "Working"
        case "curious": return "Reading up"
        case "proud": return "Landed something"
        default: break
        }
        if project.leash == "on_call" { return "Resting" }
        if let next = project.checkin?.schedule?.nextRun { return when(next) }
        return "Resting"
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

/// When a scout runs on its own: Off, every day or weekdays at a time, or every few hours (all day, or part of it). `onChange` gets what
/// POST …/checkins takes.
struct ScoutScheduleEditor: View {
    @State private var kind: String
    @State private var time: Date
    @State private var hours: Int
    @State private var weekday: Int
    /// Every few hours: whether it keeps to part of the day, and which.
    @State private var partly: Bool
    @State private var from: Date
    @State private var until: Date
    let onChange: ([String: Any]) -> Void

    init(schedule: ScoutCheckins.Schedule?, onChange: @escaping ([String: Any]) -> Void) {
        let on = schedule?.enabled ?? false
        let kinds = ["every", "weekdays", "weekly"]
        _kind = State(initialValue: on ? (kinds.first { $0 == schedule?.repeatKind } ?? "daily") : "off")
        _weekday = State(initialValue: schedule?.weekday ?? 0)
        _time = State(initialValue: ScoutCheckins.Schedule.date(schedule?.time ?? "08:00"))
        let (from, until) = (schedule?.from ?? "", schedule?.until ?? "")
        _partly = State(initialValue: !until.isEmpty)
        _from = State(initialValue: ScoutCheckins.Schedule.date(from.isEmpty ? "09:00" : from))
        _until = State(initialValue: ScoutCheckins.Schedule.date(until.isEmpty ? "21:00" : until))
        _hours = State(initialValue: max(1, (schedule?.everyMinutes ?? 120) / 60))
        self.onChange = onChange
    }

    // Each row lays out its own label, so it reads the same in a Form and on a project form's card.
    var body: some View {
        row("Runs") {
            Picker("Runs", selection: $kind) {
                Text("Off").tag("off")
                Text("Every day").tag("daily")
                Text("Weekdays").tag("weekdays")
                Text("Every week").tag("weekly")
                Text("Every few hours").tag("every")
            }
            .pickerStyle(.menu)
        }
        .onChange(of: kind) { send() }
        if kind == "weekly" {
            row("On") {
                Picker("On", selection: $weekday) {
                    ForEach(0..<7, id: \.self) { i in Text(Calendar.current.standaloneWeekdaySymbols[(i + 1) % 7]).tag(i) }
                }
                .pickerStyle(.menu)
            }
            .onChange(of: weekday) { send() }
        }
        if kind == "daily" || kind == "weekdays" || kind == "weekly" {
            row("At") { DatePicker("At", selection: $time, displayedComponents: .hourAndMinute) }
                .onChange(of: time) { send() }
        } else if kind == "every" {
            row("Every \(hours) hour\(hours == 1 ? "" : "s")") { Stepper("Hours", value: $hours, in: 1...12) }
                .onChange(of: hours) { onChange(["repeat": "every", "every_minutes": hours * 60]) }
            row("Only part of the day") { Toggle("Only part of the day", isOn: $partly) }
                .onChange(of: partly) { sendHours() }
            if partly {
                row("From") { DatePicker("From", selection: $from, displayedComponents: .hourAndMinute) }
                    .onChange(of: from) { sendHours() }
                row("Until") { DatePicker("Until", selection: $until, displayedComponents: .hourAndMinute) }
                    .onChange(of: until) { sendHours() }
            }
        }
    }

    private func row<Control: View>(_ label: String, @ViewBuilder control: () -> Control) -> some View {
        HStack {
            Text(label)
            Spacer(minLength: 8)
            control().labelsHidden().fixedSize()
        }
    }

    var payload: [String: Any] {
        switch kind {
        case "off": return ["repeat": "off"]
        case "every":
            let hours: [String: Any] = ["repeat": "every", "every_minutes": hours * 60]
            return partly ? hours.merging(["from": Self.hhmm(from), "until": Self.hhmm(until)]) { $1 } : hours
        default:
            var body: [String: Any] = ["repeat": kind, "time": Self.hhmm(time)]
            if kind == "weekly" { body["weekday"] = weekday }
            return body
        }
    }

    private func send() { onChange(payload) }

    /// The hours alone: the interval stays as it was, which may be one this stepper can't show (90 minutes).
    private func sendHours() {
        onChange(["repeat": "every", "from": partly ? Self.hhmm(from) : "", "until": partly ? Self.hhmm(until) : ""])
    }

    private static func hhmm(_ date: Date) -> String {
        let c = Calendar.current.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", c.hour ?? 8, c.minute ?? 0)
    }
}

/// When a scout with a schedule runs, saved as it's changed. Opened from its settings, which only has the row for one
/// that has a schedule (its words named a time).
struct ScoutSchedulePage: View {
    @EnvironmentObject private var client: VisionClient
    let projectID: String
    @State private var error: String?

    private var project: ProjectInfo? { client.projects.first { $0.id == projectID } }

    var body: some View {
        Form {
            if let project {
                Section {
                    ScoutScheduleEditor(schedule: project.checkin?.schedule) { body in save(body) }
                    if let last = project.checkin?.lastStarted {
                        LabeledContent("Last ran", value: Date(timeIntervalSince1970: last).formatted(date: .abbreviated, time: .shortened))
                    }
                } footer: {
                    Text("Each run does its task again.")
                }
                if let error {
                    Section { Text(error).foregroundStyle(.red) }
                }
            }
        }
        .navigationTitle("Schedule")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func save(_ body: [String: Any]) {
        error = nil
        Task {
            do { try await client.setCheckins(projectID, body) } catch { self.error = SettingsView.explain(error) }
        }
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

/// The row atop the Scouts list when there's finished work to look at, in the list's own style; a tap opens To review.
struct NeedsBanner: View {
    let count: Int
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 14) {
                Image(systemName: "tray")
                    .font(.system(size: 18))
                    .foregroundStyle(.secondary)
                    .frame(width: 40)
                Text("\(count) to review")
                    .themeFont(size: 17, weight: .semibold)
                Spacer()
                Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(.tertiary)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .contentShape(Rectangle())
        }
        .buttonStyle(ProjectRowStyle())
        .accessibilityIdentifier("needs-banner")
    }
}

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
                    Button("Apply") { apply() }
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
                Button { apply() } label: { Label("Apply", systemImage: "arrow.down.to.line") }.tint(.green)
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
