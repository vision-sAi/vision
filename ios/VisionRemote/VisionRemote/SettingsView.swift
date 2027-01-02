import AVFoundation
import SwiftUI
import UserNotifications

/// Settings. The paired computers first, each opening on everything that is kept there; then what they have together, and
/// what belongs to this iPhone. With one computer its settings are right on this page. The search goes through all of it,
/// of every computer that is on, and its results are the settings themselves.
struct SettingsView: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.dismiss) private var dismiss
    /// The pages open over this one. Kept here, so a computer that was added or removed leads back to the list of them
    /// however deep that was done.
    @State private var path: [SettingsPage]
    @State private var query = ""
    @State private var showingScheduled = false
    /// Bumped as each computer's settings arrive, for what is counted or searched over all of them.
    @State private var loaded = 0
    @State private var notifications: UNAuthorizationStatus?
    @Environment(\.scenePhase) private var phase
    @ObservedObject private var phoneModels = PhoneModels.shared
    @AppStorage(DictationEngine.key) private var engine = DictationEngine.whisper

    /// `computer`: one whose page is open from the start (the line of computers in the chat list).
    init(computer: UUID? = nil) { _path = State(initialValue: computer.map { [.computer($0)] } ?? []) }

    private var words: [String] { query.lowercased().split(whereSeparator: \.isWhitespace).map(String.init) }
    private var computers: [SavedConnection] { client.savedConnections }
    /// The only one there is: its settings are on the first page.
    private var only: ComputerDesk? { computers.count == 1 ? computers.first.map { client.desk($0.id) } : nil }

    var body: some View {
        NavigationStack(path: $path) {
            Group {
                if words.isEmpty { page } else { results }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search settings")
            .autocorrectionDisabled()
            .textInputAutocapitalization(.never)
            .toolbar { SettingsDone() }
            .navigationDestination(for: SettingsPage.self) { page in
                switch page {
                case .computer(let id): ComputerPage(desk: client.desk(id), alone: computers.count == 1)
                case .add: AddComputerPage()
                }
            }
            .modifier(AsksForOneConductor(conductor: client.conductor))
            .sheet(isPresented: $showingScheduled) {
                ScheduledView()
                    .presentationDetents([.large])
                    .presentationDragIndicator(.hidden)
            }
        }
        .environment(\.closeSettings) { dismiss() }
        .environment(\.settingsHome) { path = [] }
        // What the rows say, and what the search goes through, of each computer that is on.
        .task(id: computers.map(\.id.uuidString).joined() + (client.connection == .online ? "on" : "")) {
            await withTaskGroup(of: Void.self) { group in
                for saved in computers {
                    group.addTask { @MainActor in
                        await client.desk(saved.id).load()
                        loaded += 1
                    }
                }
            }
        }
        .task(id: phase) { notifications = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus }
    }

    // MARK: the page

    private var page: some View {
        Form {
            Section {
                ForEach(computers) { saved in
                    ComputerRow(desk: client.desk(saved.id), alone: computers.count == 1)
                }
                if computers.count != 1 { addRow }
            } header: {
                Text(computers.count == 1 ? "Computer" : "Computers")
            } footer: {
                if computers.isEmpty {
                    Text("Vision runs on your computer, and this app talks to it.")
                } else if computers.count > 1 {
                    Text("Each one keeps its own model, voice, memory, permissions and accounts.")
                }
            }

            if let only {
                ComputerSections(desk: only) {
                    if client.connection == .online { comingUpRow }
                    JobUpdatesRow(conductor: client.conductor)
                }
            } else if computers.count > 1 {
                Section("All computers") {
                    if ConductorComputersRow.applies(client.conductor, client) { ConductorComputersRow(conductor: client.conductor) }
                    JobUpdatesRow(conductor: client.conductor)
                    comingUpRow
                }
            }

            Section {
                ForEach(PhoneSetting.allCases.filter(applies)) { phoneRow($0) }
            } header: {
                Text("This iPhone")
            } footer: {
                Text("App \(Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "–")")
            }
        }
    }

    private var addRow: some View {
        NavigationLink(value: SettingsPage.add) {
            Label {
                Text("Add a computer").foregroundStyle(.tint)
            } icon: {
                Image(systemName: "plus").fontWeight(.medium).foregroundStyle(.tint).frame(width: 29)
            }
        }
        .accessibilityIdentifier("add-computer")
    }

    private var comingUpRow: some View {
        _ = loaded
        let coming = computers.flatMap { client.desk($0.id).coming ?? [] }.filter { $0.enabled && !$0.isScoutRun }.count
        return Button { showingScheduled = true } label: {
            SettingsValueRow(value: coming == 0 ? "" : "\(coming)", chevron: true) {
                SettingsLabel("Coming up", systemImage: "clock.fill", tint: .orange)
            }
        }
        .tint(.primary)
        .accessibilityIdentifier("coming-up")
    }

    // MARK: this iPhone

    private enum PhoneSetting: CaseIterable, Identifiable {
        case notifications, dictation, models
        var id: Self { self }

        var title: String {
            switch self {
            case .notifications: "Notifications"
            case .dictation: "Dictation"
            case .models: "Models on this iPhone"
            }
        }

        var hints: [String] {
            switch self {
            case .notifications: ["What it tells you about", "Quiet hours", "Alerts and the Lock Screen", "Break through Focus"]
            case .dictation: ["Turns your voice into text", "Transcription by Whisper or this iPhone", "Microphone and speech"]
            case .models: ["Chat with no computer and no signal", "Offline, on-device and local models", "Apple Intelligence"]
            }
        }
    }

    private func applies(_ setting: PhoneSetting) -> Bool {
        // Left out where the phone can't do it, unless it is what's picked.
        setting != .dictation || PhoneSpeech.canListen || engine == .iphone
    }

    @ViewBuilder private func phoneRow(_ setting: PhoneSetting) -> some View {
        switch setting {
        case .notifications:
            NavigationLink { NotificationsView() } label: {
                LabeledContent {
                    Text(notifications.map { [.denied, .notDetermined].contains($0) ? "Off" : "On" } ?? "")
                } label: {
                    SettingsLabel(setting.title, systemImage: "bell.badge.fill", tint: .red)
                }
            }
        case .dictation:
            NavigationLink { DictationPage() } label: {
                LabeledContent {
                    Text(engine == .whisper ? "Whisper" : "This iPhone")
                } label: {
                    SettingsLabel(setting.title, systemImage: "mic.fill", tint: .orange)
                }
            }
            .accessibilityIdentifier("transcription")
        case .models:
            NavigationLink { PhoneModelsView() } label: {
                LabeledContent {
                    Text(phoneModels.ready.isEmpty ? "" : "\(phoneModels.ready.count) ready")
                } label: {
                    SettingsLabel(setting.title, systemImage: "iphone", tint: .indigo)
                }
            }
        }
    }

    // MARK: search

    /// Every setting the words are about, of each computer that is on and of this iPhone, to change right there.
    private var results: some View {
        let on = computers.filter { client.reach(of: $0.id) == .online }
        let off = computers.filter { client.reach(of: $0.id).isAway }.map(\.name)
        _ = loaded
        let found = on.map { saved in (saved, ComputerSetting.allCases.filter { match($0, on: saved) != nil }) }.filter { !$0.1.isEmpty }
        let named = computers.filter { saved in words.allSatisfy { saved.name.lowercased().contains($0) } }
        let phone = PhoneSetting.allCases.filter { applies($0) && SettingsMatch($0.title, $0.hints, words) != nil }
        let shared = Shared.allCases.filter { applies($0) && SettingsMatch($0.title, $0.hints, words) != nil }
        return Form {
            if !named.isEmpty {
                Section(named.count == 1 ? "Computer" : "Computers") {
                    ForEach(named) { ComputerRow(desk: client.desk($0.id), alone: false) }
                }
            }
            ForEach(found, id: \.0.id) { saved, settings in
                Section(computers.count > 1 ? saved.name : "Computer") {
                    ForEach(settings) { setting in
                        ComputerSettingRow(setting: setting, desk: client.desk(saved.id))
                            .modifier(MatchedRow(match: match(setting, on: saved)))
                    }
                }
            }
            if !shared.isEmpty {
                Section(computers.count > 1 ? "All computers" : "Computer") {
                    ForEach(shared) { setting in sharedRow(setting).modifier(MatchedRow(match: SettingsMatch(setting.title, setting.hints, words))) }
                }
            }
            if !phone.isEmpty {
                Section("This iPhone") {
                    ForEach(phone) { setting in phoneRow(setting).modifier(MatchedRow(match: SettingsMatch(setting.title, setting.hints, words))) }
                }
            }
            if found.isEmpty, named.isEmpty, phone.isEmpty, shared.isEmpty {
                ContentUnavailableView.search(text: query).listRowBackground(Color.clear)
            }
            if !off.isEmpty {
                Section {} footer: {
                    Text("\(off.formatted(.list(type: .and))) \(off.count == 1 ? "is offline, so its settings aren't" : "are offline, so their settings aren't") searched.")
                }
            }
        }
        .environment(\.settingsWords, words)
    }

    /// The words can name the computer too: "tank voice".
    private func match(_ setting: ComputerSetting, on saved: SavedConnection) -> SettingsMatch? {
        guard setting.applies(client.desk(saved.id)) else { return nil }
        if let found = SettingsMatch(setting.title, setting.hints, words) { return found }
        let rest = words.filter { !saved.name.lowercased().contains($0) }
        return rest.isEmpty ? nil : SettingsMatch(setting.title, setting.hints, rest)
    }

    private enum Shared: CaseIterable, Identifiable {
        case conductor, updates, comingUp, add
        var id: Self { self }

        var title: String {
            switch self {
            case .conductor: "Conductor"
            case .updates: "Updates on jobs"
            case .comingUp: "Coming up"
            case .add: "Add a computer"
            }
        }

        var hints: [String] {
            switch self {
            case .conductor: ["Which computers it works on", "Link or unlink computers"]
            case .updates: ["How much Conductor says while a job is at work"]
            case .comingUp: ["Reminders and scheduled tasks"]
            case .add: ["Scan a pairing code or enter an address", "Pair another Vision"]
            }
        }
    }

    private func applies(_ setting: Shared) -> Bool {
        switch setting {
        case .conductor: ConductorComputersRow.applies(client.conductor, client)
        case .updates: client.conductor.state?.updates != nil
        case .comingUp: computers.contains { client.reach(of: $0.id) == .online }
        case .add: true
        }
    }

    @ViewBuilder private func sharedRow(_ setting: Shared) -> some View {
        switch setting {
        case .conductor: ConductorComputersRow(conductor: client.conductor)
        case .updates: JobUpdatesRow(conductor: client.conductor)
        case .comingUp: comingUpRow
        case .add:
            NavigationLink(value: SettingsPage.add) { SettingsLabel(setting.title, systemImage: "plus", tint: .gray) }
        }
    }

    // MARK: words about a connection

    /// Ask the Vision in use how it is, in words for the result row.
    static func check(_ client: VisionClient) async -> (message: String, passed: Bool, version: String?) {
        do {
            let h = try await client.health()
            let chats = h.chats.count
            return ("Connected to Vision \(h.version)"
                    + (chats == 0 ? "." : ", \(chats) chat\(chats == 1 ? "" : "s") open."), true, h.version)
        } catch {
            return (explain(error), false, nil)
        }
    }

    /// Turns a failed connection into what to actually do about it.
    static func explain(_ error: Error) -> String {
        if case ClientError.http(401, _) = error {
            return "The access key wasn't accepted. Run `vision serve` again and rescan the code."
        }
        if case ClientError.http(404, _) = error {
            return "That Vision is older than this app. Update it, then restart `vision serve`."
        }
        guard let error = error as? URLError else { return error.localizedDescription }
        switch error.code {
        case .notConnectedToInternet:
            return "This phone is offline. Check Wi-Fi or mobile data."
        case .cannotFindHost, .dnsLookupFailed:
            return "Couldn't find that address. Check it's typed right, and if it's a Tailscale name, that Tailscale is on here too."
        case .cannotConnectToHost, .timedOut, .networkConnectionLost:
            return "Nothing answered there. Make sure the computer is awake, `vision serve` is running, and the phone can reach it."
        case .secureConnectionFailed, .serverCertificateUntrusted, .serverCertificateHasBadDate, .serverCertificateNotYetValid:
            return "The secure connection failed. Use the exact address `vision serve` prints."
        case .appTransportSecurityRequiresSecureConnection:
            return "That address needs to start with https://."
        case .badURL, .unsupportedURL:
            return "That doesn't look like a web address. It should look like https://vision.example.com."
        default:
            return error.localizedDescription
        }
    }
}

/// What turns dictation into words: the computer's Whisper, or this iPhone. Kept on the phone, for every computer.
private struct DictationPage: View {
    @AppStorage(DictationEngine.key) private var engine = DictationEngine.whisper

    var body: some View {
        Form {
            Section {
                choice(.whisper, "Whisper", "On the computer the chat is on.")
                choice(.iphone, "This iPhone", "The recording never leaves it.")
            } header: {
                Text("Turned into text by")
            } footer: {
                Text("Calls with your computer use Whisper either way.")
            }
        }
        .navigationTitle("Dictation")
        .navigationBarTitleDisplayMode(.inline)
    }

    private func choice(_ one: DictationEngine, _ name: String, _ says: String) -> some View {
        Button { engine = one } label: {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(name).foregroundStyle(.primary)
                    Text(says).themeFont(.footnote).foregroundStyle(.secondary)
                }
                Spacer()
                Image(systemName: "checkmark").fontWeight(.semibold).foregroundStyle(.tint).opacity(engine == one ? 1 : 0).accessibilityHidden(true)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(engine == one ? .isSelected : [])
    }
}

// MARK: - rows

extension EnvironmentValues {
    /// The words searched for, to pick out in the rows found.
    @Entry var settingsWords: [String] = []
    /// What a row was found by, when that isn't in its title: said under it.
    @Entry var settingsWhy: String?
    /// Closes the whole of Settings, from any page of it.
    @Entry var closeSettings: () -> Void = {}
    /// Back to Settings' first page.
    @Entry var settingsHome: () -> Void = {}
}

/// Whether the words are about a setting: each is somewhere in its title or in what is said of it.
struct SettingsMatch {
    /// The line that was matched; nil when the title says it all.
    let why: String?

    init?(_ title: String, _ hints: [String], _ words: [String]) {
        let title = title.lowercased()
        let missing = words.filter { !title.contains($0) }
        if missing.isEmpty { why = nil; return }
        let all = ([title] + hints.map { $0.lowercased() }).joined(separator: "\n")
        guard missing.allSatisfy(all.contains) else { return nil }
        why = hints.first { hint in missing.contains { hint.lowercased().contains($0) } }
    }
}

private struct MatchedRow: ViewModifier {
    let match: SettingsMatch?

    func body(content: Content) -> some View { content.environment(\.settingsWhy, match?.why) }
}

/// The tick that puts Settings away, on each of its pages.
struct SettingsDone: ToolbarContent {
    @Environment(\.closeSettings) private var close

    var body: some ToolbarContent {
        ToolbarItem(placement: .confirmationAction) {
            Button("Done") { close() }
        }
    }
}

/// A row's name after its symbol, and where there is something to add, a quiet line under it. Among search results the words
/// searched for are picked out, and the line says what it was found by.
struct SettingsLabel: View {
    let title: String
    var subtitle: String?
    /// How many lines the one under it may take; nil for as many as it needs.
    var lines: Int? = 1
    let systemImage: String
    let tint: Color
    @Environment(\.settingsWords) private var words
    @Environment(\.settingsWhy) private var why

    init(_ title: String, subtitle: String? = nil, lines: Int? = 1, systemImage: String, tint: Color) {
        self.title = title
        self.subtitle = subtitle
        self.lines = lines
        self.systemImage = systemImage
        self.tint = tint
    }

    var body: some View {
        Label {
            if let under = why ?? subtitle {
                VStack(alignment: .leading, spacing: 2) {
                    Text(marked(title))
                    Text(why == nil ? AttributedString(under) : marked(under))
                        .themeFont(.footnote)
                        .foregroundStyle(.secondary)
                        .lineLimit(lines)
                        .truncationMode(.middle)
                }
            } else {
                Text(marked(title))
            }
        } icon: {
            SettingsIcon(systemImage: systemImage, tint: tint)
        }
    }

    private func marked(_ text: String) -> AttributedString {
        var out = AttributedString(text)
        for word in words {
            var from = text.startIndex
            while let r = text.range(of: word, options: .caseInsensitive, range: from..<text.endIndex) {
                if let a = AttributedString.Index(r.lowerBound, within: out), let b = AttributedString.Index(r.upperBound, within: out) {
                    out[a..<b].backgroundColor = Color.accentColor.opacity(0.3)
                }
                from = r.upperBound
            }
        }
        return out
    }
}

/// The white symbol on a tinted rounded square that starts each Settings row, as in the system Settings app.
struct SettingsIcon: View {
    let systemImage: String
    let tint: Color

    var body: some View {
        Image(systemName: systemImage)
            .font(.system(size: 14, weight: .semibold))
            .foregroundStyle(.white)
            .frame(width: 29, height: 29)
            .background(tint.gradient, in: RoundedRectangle(cornerRadius: 7, style: .continuous))
    }
}

/// A row that is a button, drawn as one that leads on: its value at the end, and a chevron.
struct SettingsValueRow<Title: View>: View {
    let value: String
    var chevron = false
    @ViewBuilder let title: Title

    var body: some View {
        HStack(spacing: 8) {
            title
            Spacer(minLength: 8)
            if !value.isEmpty { Text(value).foregroundStyle(.secondary).lineLimit(1).truncationMode(.head) }
            if chevron {
                Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(.tertiary).accessibilityHidden(true)
            }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// The logins and API keys each provider runs on: which one new chats start on, taking one away, and adding a key.
/// Signing in to another login opens a browser on the computer, so that is done there.
struct AccountsView: View {
    @EnvironmentObject private var client: VisionClient
    /// The computer whose accounts they are.
    @ObservedObject var desk: ComputerDesk
    @State private var list: AccountList?
    @State private var problem: String?
    @State private var saving: String?
    @State private var removing: (provider: AccountList.Provider, account: BrainAccount)?
    /// Sessions read since the page opened, for rows the computer had no fresh figure for ("provider@account").
    @State private var sessions: [String: BrainAccount.Session] = [:]
    @State private var key = ""
    @State private var adding = false
    @State private var keyProblem: String?

    var body: some View {
        Form {
            if let list {
                ForEach(list.providers) { provider in
                    Section(provider.label) {
                        ForEach(provider.accounts) { row($0, of: provider) }
                    }
                }
                Section {
                } footer: {
                    Text(notes(list))
                }
                keySection
            } else if let problem {
                Section { Text(problem).foregroundStyle(.secondary) }
            } else {
                Section { ProgressView().frame(maxWidth: .infinity) }
            }
        }
        .navigationTitle("Accounts")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: client.accountsVersion) {
            do {
                list = try await desk.fetchAccounts()
                problem = nil
            } catch {
                guard !Task.isCancelled else { return }
                problem = SettingsView.explain(error)
            }
        }
        .alert("Remove \(removing?.account.name ?? "this account")?",
               isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
               presenting: removing) { gone in
            Button("Cancel", role: .cancel) {}
            Button("Remove", role: .destructive) {
                save("\(gone.provider.provider)@\(gone.account.id)") { try await desk.removeAccount(gone.account.id, of: gone.provider.provider) }
            }
        } message: { gone in
            Text("Chats on it carry on with another \(gone.provider.label) account.")
        }
    }

    private func notes(_ list: AccountList) -> String {
        var lines: [String] = []
        if list.providers.contains(where: { $0.accounts.count > 1 }) {
            lines.append("New chats start on the ticked one. A chat's own is picked in its model sheet.")
        }
        if list.providers.contains(where: { $0.can_add?.login == true }) {
            lines.append("To sign in to another account, open Settings › Accounts in Vision on \(desk.name).")
        }
        return lines.joined(separator: "\n\n")
    }

    private func row(_ account: BrainAccount, of provider: AccountList.Provider) -> some View {
        let on = account.isDefault == true
        return Button {
            guard !on, account.kind != "none" else { return }
            save("\(provider.provider)@\(account.id)") { try await desk.setDefaultAccount(account.id, of: provider.provider) }
        } label: {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 8) {
                        Text(account.name).foregroundStyle(.primary).lineLimit(1).truncationMode(.middle)
                        if let plan = account.plan, !plan.isEmpty, !account.isKey {
                            Text(plan)
                                .themeFont(.caption, weight: .semibold)
                                .foregroundStyle(.secondary)
                                .padding(.horizontal, 8).padding(.vertical, 2)
                                .background(Color(.tertiarySystemFill), in: Capsule())
                                .fixedSize()
                        }
                    }
                    let about = about(account, of: provider)
                    if !about.isEmpty { Text(about).themeFont(.footnote).foregroundStyle(.secondary) }
                }
                Spacer(minLength: 0)
                if saving == "\(provider.provider)@\(account.id)" {
                    ProgressView()
                } else if on {
                    Image(systemName: "checkmark").fontWeight(.semibold).foregroundStyle(.tint)
                }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(saving != nil)
        .accessibilityAddTraits(on ? .isSelected : [])
        .swipeActions {
            if account.id != "main" {
                Button("Remove", role: .destructive) { removing = (provider, account) }.tint(.red)
            }
        }
        .task(id: account.id) {
            // Read when the computer has no figure for it, or only an old one.
            guard account.kind == "login", Date().timeIntervalSince1970 - (account.usage?.at ?? 0) > 600 else { return }
            if let now = await desk.accountSession(account.id, of: provider.provider) {
                sessions["\(provider.provider)@\(account.id)"] = now
            }
        }
    }

    /// How much of its plan's session is used, or how a key is billed.
    private func about(_ account: BrainAccount, of provider: AccountList.Provider) -> String {
        if account.isKey { return "Billed by the token, no plan limits" }
        if account.kind == "none" { return "Sign in on \(desk.name) to use it" }
        guard let session = sessions["\(provider.provider)@\(account.id)"] ?? account.usage, let used = session.usedPercent else { return "" }
        let words = "Session \(Int(used.rounded()))% used"
        guard let ts = session.resetsAt, ts > Date().timeIntervalSince1970 else { return words }
        let at = Date(timeIntervalSince1970: ts)
        let today = Calendar.current.isDateInToday(at)
        return words + " · resets " + at.formatted(today ? .dateTime.hour().minute() : .dateTime.weekday(.abbreviated).hour().minute())
    }

    private var keySection: some View {
        Section {
            HStack(spacing: 10) {
                // A plain field on purpose: any SecureField makes iOS offer Passwords and ask to save a login.
                TextField("Paste an API key", text: $key)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .onSubmit(addKey)
                    .accessibilityIdentifier("apiKey")
                if adding {
                    ProgressView()
                } else {
                    Button("Add", action: addKey).disabled(pasted.isEmpty)
                }
            }
            .onChange(of: key) { keyProblem = nil }
        } header: {
            Text("Add an API key")
        } footer: {
            Text(keyProblem ?? owner.map { "That's a key for \($0)." } ?? "Paste any key. Vision works out whose it is and checks it works.")
                .foregroundStyle(keyProblem == nil ? AnyShapeStyle(.secondary) : AnyShapeStyle(.red))
        }
        .disabled(adding)
    }

    private var pasted: String { key.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// Whose key a pasted one is, by its prefix, as the computer will file it (vision/accounts.py KEY_SHAPES).
    private var owner: String? {
        let shapes: [(String, String?)] = [("sk-ant-api", "Claude"), ("sk-ant-", nil), ("sk-or-", "OpenRouter"),
                                           ("gsk_", "Groq"), ("xai-", "xAI"), ("sk-", "OpenAI")]
        return shapes.first { pasted.hasPrefix($0.0) }?.1
    }

    private func addKey() {
        guard !pasted.isEmpty, !adding else { return }
        adding = true
        Task {
            defer { adding = false }
            do {
                client.toast = try await desk.addKey(pasted)
                key = ""
                list = try? await desk.fetchAccounts()
            } catch {
                keyProblem = Self.explain(error)
            }
        }
    }

    private func save(_ row: String, _ work: @escaping () async throws -> AccountList) {
        saving = row
        Task {
            defer { saving = nil }
            do { list = try await work() } catch { client.toast = Self.explain(error) }
        }
    }

    /// The computer's own words for why not, where it gave them.
    private static func explain(_ error: Error) -> String {
        if case ClientError.http(let code, let detail) = error, code != 401, code != 404, !detail.isEmpty { return detail }
        return SettingsView.explain(error)
    }
}

/// The voices made on the machine. A tap on one speaks in it from the next reply on; its play button plays
/// the clip it was made from first, so it can be heard before it is chosen.
struct VoiceList: View {
    @EnvironmentObject private var client: VisionClient
    /// The computer that speaks.
    @ObservedObject var desk: ComputerDesk
    @StateObject private var sampler = VoiceSampler()
    @State private var saving: String?

    private var voices: VoiceCatalogue? { desk.voices }

    var body: some View {
        List {
            Section {
                ForEach(voices?.voices ?? []) { voice in
                    let name = voice.id.capitalized
                    HStack(spacing: 12) {
                        Button { save(voice.id) } label: {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(name).foregroundStyle(.primary)
                                    if !voice.note.isEmpty {
                                        Text(voice.note.capitalized).themeFont(.footnote).foregroundStyle(.secondary)
                                    }
                                }
                                Spacer()
                                if saving == voice.id {
                                    ProgressView()
                                } else if voice.id == voices?.voice {
                                    Image(systemName: "checkmark").fontWeight(.semibold).foregroundStyle(.tint)
                                }
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(name)
                        .accessibilityAddTraits(voice.id == voices?.voice ? [.isButton, .isSelected] : .isButton)
                        if voice.sample == true {
                            let playing = sampler.playing == voice.id
                            Button { sampler.toggle(voice.id, desk: desk) { client.toast = $0 } } label: {
                                Image(systemName: playing ? "stop.circle.fill" : "play.circle").font(.title2)
                            }
                            .buttonStyle(.borderless)
                            .accessibilityLabel(playing ? "Stop \(name)" : "Hear \(name)")
                        }
                    }
                }
            } footer: {
                if voices?.voices.contains(where: { $0.sample == true }) == true {
                    Text("Play is the clip each voice was made from.")
                }
            }
        }
        .navigationTitle("Speaks as")
        .navigationBarTitleDisplayMode(.inline)
        .disabled(saving != nil)
        .onDisappear { sampler.stop() }
    }

    private func save(_ voice: String) {
        guard let voices, voice != voices.voice else { return }
        saving = voice
        Task {
            defer { saving = nil }
            do {
                try await desk.saveVoice(voice)
            } catch {
                client.toast = "Couldn't change the voice: \(SettingsView.explain(error))"
            }
        }
    }
}

/// Plays one voice's sample at a time, fetched from the machine when it is asked for.
private final class VoiceSampler: NSObject, ObservableObject, AVAudioPlayerDelegate {
    @Published private(set) var playing: String?
    private var player: AVAudioPlayer?

    /// Play `id`'s sample, or stop it if it is the one playing.
    @MainActor func toggle(_ id: String, desk: ComputerDesk, failed: @escaping (String) -> Void) {
        let was = playing
        stop()
        guard was != id else { return }
        playing = id
        Task { @MainActor in
            do {
                let wav = try await desk.voiceSample(id)
                guard playing == id, player == nil else { return }   // stopped, or another asked for, while it came
                let session = AVAudioSession.sharedInstance()
                try session.setCategory(.playback, mode: .spokenAudio, options: [.mixWithOthers])
                try session.setActive(true)
                let p = try AVAudioPlayer(data: wav, fileTypeHint: AVFileType.wav.rawValue)
                p.delegate = self
                player = p
                if !p.play() { stop() }
            } catch {
                guard playing == id else { return }
                stop()
                failed("Couldn't play that voice: \(SettingsView.explain(error))")
            }
        }
    }

    func stop() {
        if let player {
            player.stop()
            self.player = nil
            AudioPlayer.deactivateSession()
        }
        playing = nil
    }

    func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        DispatchQueue.main.async { if self.player === player { self.stop() } }
    }

    func audioPlayerDecodeErrorDidOccur(_ player: AVAudioPlayer, error: Error?) {
        DispatchQueue.main.async { if self.player === player { self.stop() } }
    }
}

// MARK: - model and effort pickers

/// Which compact pill a frame or an expansion belongs to: both pickers share one preference key
/// and one overlay chrome, so each has to say which it is.
enum PickerKind: Hashable {
    case model, effort
}

/// Shared state for the model and effort pills and their sliders: the catalogue, the provider
/// tab, and the model or effort previewed while dragging. Lifting a finger sends one change.
@MainActor
final class ModelPickerState: ObservableObject {
    @Published var catalogue: ModelCatalogue?
    @Published var error: String?
    @Published var tab: String?
    @Published var model: String?
    @Published var effort: String?
    @Published var rememberedModels: [String: String] = [:]
    /// The computer the catalogue on show was read from.
    private var loadedFrom: UUID?
    /// The new-chat pills as each computer last showed them: switched back to, they show again before it answers.
    private var drafts: [UUID: (catalogue: ModelCatalogue, tab: String?, model: String?, effort: String?)] = [:]

    var currentTab: ModelCatalogue.Tab? {
        catalogue?.tabs.first { $0.tab == tab } ?? catalogue?.tabs.first
    }

    var providers: [ModelCatalogue.Tab] { catalogue?.tabs.filter { !$0.models.isEmpty } ?? [] }

    /// The levels the current model honours, weakest first as the server lists them.
    var efforts: [ModelCatalogue.Entry] { catalogue?.efforts.filter { !$0.id.isEmpty } ?? [] }

    func selectedLabel(fallback: String) -> String {
        currentTab?.models.first { $0.id == model }?.label ?? (fallback.isEmpty ? "Model" : fallback)
    }

    func selectedEffortTitle(fallback: String) -> String {
        Self.effortTitle(effort ?? fallback)
    }

    static func effortTitle(_ level: String) -> String {
        switch level {
        case "": return "Off"
        case "xhigh": return "xHigh"
        case "ultracode": return "Ultracode"
        default: return level.capitalized
        }
    }

    func select(provider value: String) {
        guard let provider = catalogue?.tabs.first(where: { $0.tab == value }) else { return }
        tab = value
        let remembered = rememberedModels[value]
        model = provider.models.first { $0.id == remembered }?.id ?? provider.models.first?.id
    }

    func commit(_ client: VisionClient) {
        guard let model, let provider = currentTab,
              client.connection == .online || PhoneModel.named(model) != nil,
              provider.models.contains(where: { $0.id == model }) else { return }
        rememberedModels[provider.tab] = model
        if PhoneModel.named(model) != nil { effort = "" }
        // A draft leaving the phone for the machine's current model still has to say so.
        let leavingPhone = client.active == nil && client.phoneDraftModel != nil && PhoneModel.named(model) == nil
        guard model != catalogue?.current || leavingPhone else { return }
        client.switchModel(model)
        if leavingPhone { effort = catalogue?.effort }
    }

    func commitEffort(_ client: VisionClient) {
        guard client.connection == .online,
              let effort, let current = catalogue?.current,
              efforts.contains(where: { $0.id == effort }),
              effort != catalogue?.effort else { return }
        client.switchModel(current, effort: effort)
    }

    /// The phone's own models as a provider tab ("iPhone"), strongest first like the machine's; `keep` stays
    /// listed even if it is no longer downloaded (the model a phone chat is on).
    private static func phoneTab(keep: String? = nil) -> ModelCatalogue.Tab? {
        let models = PhoneModel.catalogue.filter { PhoneModels.shared.isReady($0) || $0.id == keep }
        guard !models.isEmpty else { return nil }
        return .init(tab: "iPhone", models: models.reversed().map { .init(id: $0.id, label: $0.label, description: $0.blurb) })
    }

    private func showPhone(_ tabs: [ModelCatalogue.Tab], current: String, server: ModelCatalogue? = nil) {
        catalogue = ModelCatalogue(tabs: tabs, efforts: server?.efforts ?? [], current: current, effort: server?.effort ?? "")
        tab = "iPhone"
        model = current
        effort = ""
        rememberedModels["iPhone"] = current
    }

    func load(_ client: VisionClient) async {
        error = nil
        // A phone chat picks among the phone's models only: its words never went to the machine.
        if let chat = client.active, chat.source == "phone" {
            showPhone([Self.phoneTab(keep: chat.modelID)].compactMap { $0 }, current: chat.modelID)
            return
        }
        let phone = client.active == nil ? Self.phoneTab() : nil   // a draft can go either way
        // A computer saying hello (just switched to, or the socket coming back) is seconds from its own models: the
        // pills hold rather than flash the phone's in between. A chat shows its own model meanwhile, not the last
        // computer's pick.
        if client.connection == .connecting, client.isConfigured, client.phoneDraftModel == nil {
            // Only another computer's pick gives way: a socket coming back to the same one changes nothing.
            if loadedFrom != client.currentConnection?.id {
                if client.active != nil {
                    model = nil; effort = nil
                } else if let id = client.currentConnection?.id, let kept = drafts[id] {
                    catalogue = kept.catalogue; tab = kept.tab; model = kept.model; effort = kept.effort
                    loadedFrom = id
                }
            }
            return
        }
        guard client.connection == .online else {
            if let phone { showPhone([phone], current: client.phoneDraftModel ?? phone.models.last?.id ?? "") }
            return
        }
        do {
            var result = try await client.fetchModels()
            guard !Task.isCancelled else { return }
            if let phone { result = ModelCatalogue(tabs: result.tabs + [phone], efforts: result.efforts, current: result.current, effort: result.effort) }
            if let id = client.phoneDraftModel, client.active == nil, phone != nil {
                showPhone(result.tabs, current: id, server: result)
                loadedFrom = client.currentConnection?.id
                return
            }
            catalogue = result
            loadedFrom = client.currentConnection?.id
            let provider = result.tabs.first { $0.models.contains { $0.id == result.current } }
                ?? result.tabs.first
            tab = provider?.tab
            model = provider?.models.first { $0.id == result.current }?.id ?? provider?.models.first?.id
            effort = result.effort
            if let tab, let model { rememberedModels[tab] = model }
            if client.active == nil, let id = client.currentConnection?.id { drafts[id] = (result, tab, model, effort) }
        } catch {
            guard !Task.isCancelled else { return }
            self.error = error.localizedDescription
        }
    }
}

/// Where each compact pill sits on screen, so its picker can grow out of that exact spot.
struct PillFrameKey: PreferenceKey {
    static let defaultValue: [PickerKind: CGRect] = [:]
    static func reduce(value: inout [PickerKind: CGRect], nextValue: () -> [PickerKind: CGRect]) {
        value.merge(nextValue()) { _, next in next }
    }
}

/// `.plain`, plus a light tap the moment a finger lands rather than when it lifts.
struct PressHapticButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .opacity(configuration.isPressed ? 0.6 : 1)
            .sensoryFeedback(.impact(weight: .light), trigger: configuration.isPressed) { _, pressed in pressed }
    }
}

enum PickerMotion {
    static let animation = Animation.smooth(duration: 0.32)
}

/// The bare text button both pickers share: a short title and an up chevron, no chrome. Tapping it hands
/// over to the matching overlay, which scales up out of this pill's position into the big slider.
private struct PickerPillButton: View {
    let kind: PickerKind
    let title: String
    @Binding var isExpanded: Bool
    /// The up chevron after the title: off for the model half when the effort half follows it in the same pill.
    var chevron = true
    /// A second, quieter word after the title in the same button: the effort, after the model.
    var detail: String? = nil
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        // Opens the model sheet; the pill stays put underneath it, as in the Claude app.
        Button {
            withAnimation(reduceMotion ? nil : PickerMotion.animation) {
                isExpanded.toggle()
            }
        } label: {
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(title)
                    .lineLimit(1)
                    .truncationMode(.tail)
                if let detail, !detail.isEmpty {
                    Text(detail)
                        .themeFont(.footnote, weight: .medium)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .fixedSize()
                        .padding(.leading, 1)
                }
                if chevron {
                    Image(systemName: "chevron.up")
                        .font(.system(size: 10, weight: .bold))
                }
            }
            .themeFont(.subheadline, weight: .medium)
            .padding(.horizontal, 2)
            .frame(height: 38)
            .foregroundStyle(.primary)
            .frame(minHeight: 40)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressHapticButtonStyle())
        .accessibilityValue(detail.map { "\(title), \($0) effort" } ?? title)
    }
}

/// The compact model button; also the one that loads the catalogue for both pickers.
struct ModelPickerButton: View {
    @ObservedObject var state: ModelPickerState
    @Binding var isExpanded: Bool
    var chevron = true
    var detail: String? = nil
    @EnvironmentObject private var client: VisionClient

    var body: some View {
        PickerPillButton(kind: .model, title: state.selectedLabel(fallback: client.modelLabel), isExpanded: $isExpanded, chevron: chevron, detail: detail)
            .accessibilityLabel("Choose model and provider")
            .disabled(client.busy || !(client.connection == .online || client.onPhone || (client.active == nil && PhoneModels.shared.anyReady)))
            .onChange(of: client.activeChatID) { _, _ in isExpanded = false }
            // Effort is in the id too, so a level changed from the machine shows up on the effort pill.
            .task(id: "\(client.activeChatID ?? "")|\(client.modelLabel)|\(client.effort)|\(client.nextModel ?? "")|\(client.nextEffort ?? "")|\(client.connection)|\(client.phoneDraftModel ?? "")|\(client.draft != nil)|\(PhoneModels.shared.ready.count)|\(client.active?.account?.id ?? "")|\(client.accountsVersion)") {
                await state.load(client)
            }
            .task {
                #if DEBUG
                // Screenshot hook: open the slider once the chat has connected.
                if CommandLine.arguments.contains("--model-expanded") {
                    try? await Task.sleep(for: .seconds(3))
                    isExpanded = true
                }
                // Motion hook: animate open, hold, animate closed, exactly like a tap and a tap outside.
                if CommandLine.arguments.contains("--model-toggle") {
                    try? await Task.sleep(for: .seconds(3))
                    withAnimation(.spring(duration: 0.4, bounce: 0.15)) { isExpanded = true }
                    try? await Task.sleep(for: .seconds(2))
                    withAnimation(.easeOut(duration: 0.2)) { isExpanded = false }
                }
                #endif
            }
    }
}

/// The compact effort button, "High ⌃", sitting next to the model one. Same pill, same motion.
struct EffortPickerButton: View {
    @ObservedObject var state: ModelPickerState
    @Binding var isExpanded: Bool
    @EnvironmentObject private var client: VisionClient

    var body: some View {
        PickerPillButton(kind: .effort, title: state.selectedEffortTitle(fallback: client.effort), isExpanded: $isExpanded)
            .accessibilityLabel("Choose effort")
            .disabled(client.connection != .online || client.busy)
            .onChange(of: client.activeChatID) { _, _ in isExpanded = false }
            .task {
                #if DEBUG
                if CommandLine.arguments.contains("--effort-toggle") {
                    try? await Task.sleep(for: .seconds(3))
                    withAnimation(.spring(duration: 0.4, bounce: 0.15)) { isExpanded = true }
                    try? await Task.sleep(for: .seconds(2))
                    withAnimation(.easeOut(duration: 0.2)) { isExpanded = false }
                }
                #endif
            }
    }
}

/// The full-screen chrome under both pickers: the chat dims, and the content scales out of the
/// compact pill's position and back into it. A tap on the dim, or the chat going busy, closes it.
private struct PickerOverlay<Content: View>: View {
    @Binding var isExpanded: Bool
    /// The compact pill's frame in global coordinates: the whole picker scales out of, and back into, that point.
    let pillFrame: CGRect
    /// The composer card in global coordinates: the slider's track sits centred over it while it blurs underneath.
    let composer: CGRect
    let closeLabel: String
    /// A card rather than a lone slider: its bottom edge sits on the composer's, covering it, and it runs nearly edge to edge.
    var card = false
    @ViewBuilder let content: () -> Content
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @EnvironmentObject private var client: VisionClient
    /// True from the moment the shrink starts, so a stray tap on the departing slider can't change anything.
    @State private var closing = false

    var body: some View {
        // Always mounted, empty when closed: the `if` has to sit right here so the dim and the
        // picker get their own transitions (a transition buried inside an inserted subtree is ignored).
        GeometryReader { geometry in
            let frame = geometry.frame(in: .named(SideDrawerMotion.card))
            // Scale around the pill's centre so nothing travels: the picker just grows out of the pill.
            let anchor = pillFrame == .zero ? UnitPoint.bottom : UnitPoint(
                x: (pillFrame.midX - frame.minX) / max(1, frame.width),
                y: (pillFrame.midY - frame.minY) / max(1, frame.height))
            ZStack(alignment: .bottom) {
                if isExpanded {
                    Color.black.opacity(card ? 0.4 : 0.6)
                        .ignoresSafeArea()
                        .contentShape(Rectangle())
                        .onTapGesture { collapse() }
                        .transition(.opacity)
                        .accessibilityLabel(closeLabel)
                        .accessibilityAddTraits(.isButton)
                    content()
                        .padding(.horizontal, card ? 12 : 28)
                        .padding(.bottom, composer.isEmpty ? 16
                                 : card ? max(16, frame.maxY - composer.maxY)
                                 : max(16, frame.maxY - composer.maxY + (composer.height - GlassChoiceSlider.height) / 2))
                        .allowsHitTesting(!closing)
                        .frame(width: geometry.size.width, height: geometry.size.height, alignment: .bottom)
                        .transition(reduceMotion ? .opacity : .scale(scale: 0.28, anchor: anchor).combined(with: .opacity))
                }
            }
        }
        .allowsHitTesting(isExpanded)
        .onChange(of: isExpanded) { _, open in
            guard open else { return }
            closing = false
            // The keyboard would hold the card up against it, and the composer's selection handles
            // draw above everything, so they'd float over the card.
            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        }
        .onChange(of: client.busy) { _, busy in if busy { collapse() } }
    }

    private func collapse() {
        closing = true
        withAnimation(reduceMotion ? nil : PickerMotion.animation) { isExpanded = false }
    }
}

/// Full-screen model picker: the model name sits above a big glass slider laid over the blurred composer
/// card, and the provider is a small menu above that. Release to apply and shrink back.
struct ModelPickerOverlay: View {
    @ObservedObject var state: ModelPickerState
    @Binding var isExpanded: Bool
    let pillFrame: CGRect
    let composer: CGRect
    @EnvironmentObject private var client: VisionClient
    /// Bumped on every provider pick, so a pick ticks even when the catalogue reload moves `tab` quietly.
    @State private var providerPicks = 0

    var body: some View {
        PickerOverlay(isExpanded: $isExpanded, pillFrame: pillFrame, composer: composer, closeLabel: "Close model slider") {
            picker
        }
    }

    private var picker: some View {
        VStack(spacing: 10) {
            Menu {
                ForEach(state.providers) { provider in
                    Button {
                        providerPicks += 1
                        state.select(provider: provider.tab)
                        state.commit(client)     // the label already shows the new model; switch for real too
                    } label: {
                        if provider.tab == state.tab {
                            Label(provider.tab, systemImage: "checkmark")
                        } else {
                            Text(provider.tab)
                        }
                    }
                }
            } label: {
                HStack(spacing: 4) {
                    Text(state.tab ?? "Provider")
                    Image(systemName: "chevron.down").font(.system(size: 9, weight: .bold))
                }
                .themeFont(.subheadline, weight: .medium)
                .foregroundStyle(.white.opacity(0.7))
                .padding(.horizontal, 12)
                .frame(height: 32)
                .contentShape(Capsule())
            }
            // Opening upward from low on the screen, a menu would put the first provider at the bottom.
            .menuOrder(.fixed)
            .accessibilityLabel("Provider")
            .sensoryFeedback(.selection, trigger: providerPicks)
            Group {
                if state.catalogue != nil {
                    GlassChoiceSlider(title: "Model",
                                      selection: $state.model,
                                      // The server lists strongest first; the slider runs weakest → strongest left to right.
                                      options: (state.currentTab?.models ?? []).reversed().map { .init(id: $0.id, title: $0.label) },
                                      empty: "No models available",
                                      only: "The only model on \(state.tab ?? "this provider")",
                                      onCommit: { state.commit(client) })
                } else if let error = state.error {
                    Button("Retry loading models") { Task { await state.load(client) } }
                        .foregroundStyle(.white)
                        .accessibilityHint(error)
                } else {
                    ProgressView().tint(.white).frame(height: GlassChoiceSlider.height)
                }
            }
        }
    }
}

/// Full-screen effort picker: the level's name above a glass slider running low → high.
struct EffortPickerOverlay: View {
    @ObservedObject var state: ModelPickerState
    @Binding var isExpanded: Bool
    let pillFrame: CGRect
    let composer: CGRect
    @EnvironmentObject private var client: VisionClient

    var body: some View {
        PickerOverlay(isExpanded: $isExpanded, pillFrame: pillFrame, composer: composer, closeLabel: "Close effort slider") {
            if state.catalogue != nil {
                GlassChoiceSlider(title: "Effort",
                                  selection: $state.effort,
                                  options: state.efforts.map { .init(id: $0.id, title: ModelPickerState.effortTitle($0.label)) },
                                  empty: "No effort levels for this model",
                                  only: "The only level for this model",
                                  onCommit: { state.commitEffort(client) })
            } else {
                ProgressView().tint(.white).frame(height: GlassChoiceSlider.height)
            }
        }
    }
}

/// Tells its sheet's owner the moment the person dismisses it (a tap outside, or a swipe down let go). SwiftUI's
/// binding only turns false once the sheet has finished leaving. The sheet's own delegate keeps every other call.
/// `closing` (the owner no longer wants the sheet) slides it away at once, ahead of a keyboard coming back up.
struct SheetDismissWatcher: UIViewControllerRepresentable {
    var closing = false
    /// How long the sheet takes to drop off the bottom once closed: the keyboard waits this long to come back.
    static let slideDuration: Double = 0.26
    let onWillDismiss: () -> Void

    func makeUIViewController(context: Context) -> Watcher { Watcher(onWillDismiss) }
    func updateUIViewController(_ vc: Watcher, context: Context) {
        vc.proxy.onWillDismiss = onWillDismiss
        if closing { vc.slideOut() }
    }

    final class Watcher: UIViewController {
        let proxy: Proxy
        init(_ onWillDismiss: @escaping () -> Void) {
            proxy = Proxy(onWillDismiss)
            super.init(nibName: nil, bundle: nil)
        }
        required init?(coder: NSCoder) { fatalError() }

        /// The sheet drops off the bottom on a slide of its own, quicker than the system's. A keyboard rising under a
        /// closing sheet makes UIKit lay the sheet out again above the keys: on the phone it stopped dead for most of
        /// a second, its top showing over the keys, and then blinked out. The slide is a whole screen long, so the
        /// sheet is gone wherever that layout puts its frame, and it is an animation on the layer alone, added to
        /// whatever UIKit does. Setting the view's own transform went wrong: UIKit lays the sheet out by its frame,
        /// which takes the transform back off the centre, so the sheet jumped a screen up and fell in from the top.
        /// Touches go through to the chat meanwhile.
        private var sliding = false
        func slideOut() {
            guard !sliding else { return }
            var top: UIViewController = self
            while let p = top.parent { top = p }
            guard let pc = top.presentationController, let container = pc.containerView,
                  let sheet = pc.presentedView else { return }
            sliding = true
            container.isUserInteractionEnabled = false
            let slide = CABasicAnimation(keyPath: "transform.translation.y")
            slide.fromValue = 0
            slide.toValue = container.bounds.height
            slide.duration = SheetDismissWatcher.slideDuration
            slide.timingFunction = CAMediaTimingFunction(name: .easeIn)
            slide.isAdditive = true
            // Held at the end until the sheet's view is taken away.
            slide.fillMode = .forwards
            slide.isRemovedOnCompletion = false
            sheet.layer.add(slide, forKey: "vision.slideOut")
        }

        override func viewDidAppear(_ animated: Bool) {
            super.viewDidAppear(animated)
            var top: UIViewController = self
            while let p = top.parent { top = p }
            guard let pc = top.presentationController, !(pc.delegate === proxy) else { return }
            proxy.original = pc.delegate
            pc.delegate = proxy
        }
    }

    final class Proxy: NSObject, UISheetPresentationControllerDelegate {
        weak var original: UIAdaptivePresentationControllerDelegate?
        var onWillDismiss: () -> Void
        init(_ onWillDismiss: @escaping () -> Void) { self.onWillDismiss = onWillDismiss }

        override func responds(to sel: Selector!) -> Bool {
            super.responds(to: sel) || (original?.responds(to: sel) ?? false)
        }
        override func forwardingTarget(for sel: Selector!) -> Any? { original }

        func presentationControllerWillDismiss(_ pc: UIPresentationController) {
            // A drag down is only a dismissal once the finger lets go, and it may be let go to stay: said at the
            // start of the drag, the keyboard came up and the sheet shot away under a finger still holding it.
            if let coordinator = pc.presentedViewController.transitionCoordinator, coordinator.isInteractive {
                coordinator.notifyWhenInteractionChanges { [weak self] context in
                    if !context.isCancelled { self?.onWillDismiss() }
                }
            } else {
                onWillDismiss()
            }
            original?.presentationControllerWillDismiss?(pc)
        }
    }
}

/// The model sheet, as in the Claude app: it slides up from the bottom with a grabber, an X and "Model" at the
/// top, a provider switcher under that, the shown provider's models in a rounded group with a tick on the one in
/// use, and the effort slider under them. One provider at a time: switching tabs only browses, a row switches.
struct ModelSheet: View {
    @ObservedObject var state: ModelPickerState
    @Binding var isPresented: Bool
    @EnvironmentObject private var client: VisionClient
    @State private var picks = 0
    /// The provider on show; opens on the one in use.
    @State private var viewing: String?
    @State private var tabTaps = 0
    @State private var managing = false
    @Namespace private var tabSpace
    /// Each provider's list height and the effort card's: the sheet is cut to the provider on show, the effort right
    /// under its last row with no dead space, and glides to the next provider's height as the tabs change. Kept
    /// across openings and launches (`Measured`), so the sheet rises straight to its height instead of rising short
    /// and then growing once it has measured itself; the very first opening goes on an estimate.
    @State private var listHeights: [String: CGFloat] = Measured.lists
    @State private var effortHeight: CGFloat? = Measured.effort
    /// The detent the sheet sits at: the shown provider's fitted height, or full height once pulled up.
    @State private var selection: PresentationDetent?
    private var atLarge: Bool { selection == .large }

    private func listHeight(_ tab: String?) -> CGFloat {
        if let tab, let h = listHeights[tab] { return h }
        // About a two-line row each, until measured.
        let rows = state.providers.first { $0.tab == tab }?.models.count ?? 4
        return CGFloat(max(rows, 1)) * 72
    }

    private func fittedHeight(_ tab: String?) -> CGFloat {
        (Self.headerHeight + (showsSwitcher ? Self.switcherHeight : 0) + listHeight(tab) + 18
                + (effortHeight ?? GlassChoiceSlider.height + 40) + 16)
    }

    /// Every provider's fitted height is on offer all along, so a tab change only moves the selection, which the
    /// sheet animates; a new set of detents each time made it snap, and one detent resized underneath fell a step
    /// behind. A drag that settles on another provider's height is taken back to the shown one's.
    private var detents: Set<PresentationDetent> {
        Set(state.providers.map { .height(fittedHeight($0.tab)) } + [.height(fittedHeight(shown)), .large])
    }

    private var detent: Binding<PresentationDetent> {
        Binding(get: { selection ?? .height(fittedHeight(shown)) }, set: { selection = $0 })
    }

    /// Where the sheet should rest: full height if pulled up, else the shown provider's height.
    private func settle() {
        let fit = PresentationDetent.height(fittedHeight(shown))
        guard selection != .large, selection != fit else { return }
        withAnimation(.smooth(duration: 0.3)) { selection = fit }
    }

    private var showsSwitcher: Bool { state.providers.count > 1 }
    private var shown: String? {
        state.providers.contains { $0.tab == viewing } ? viewing : (state.tab ?? state.providers.first?.tab)
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            if showsSwitcher { switcher }
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        if state.catalogue != nil {
                            // Every provider laid out on top of each other, the shown one alone visible, each
                            // measured on its own; the stack is cut to the shown one's height so the effort sits
                            // right under it.
                            ZStack(alignment: .topLeading) {
                                ForEach(state.providers) { provider in
                                    let on = provider.tab == shown
                                    section(provider)
                                        .fixedSize(horizontal: false, vertical: true)
                                        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { h in
                                            guard h > 0, listHeights[provider.tab] != h else { return }
                                            listHeights[provider.tab] = h
                                            Measured.lists[provider.tab] = h
                                        }
                                        .opacity(on ? 1 : 0)
                                        .allowsHitTesting(on)
                                        .accessibilityHidden(!on)
                                }
                            }
                            .frame(height: listHeight(shown), alignment: .top)
                            .animation(.smooth(duration: 0.2), value: shown)
                        } else if let error = state.error {
                            Button("Retry loading models") { Task { await state.load(client) } }
                                .foregroundStyle(.primary)
                                .accessibilityHint(error)
                                .frame(maxWidth: .infinity, minHeight: 64)
                        } else {
                            ProgressView().frame(maxWidth: .infinity, minHeight: 64)
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.bottom, 18)
                }
                .scrollIndicators(.hidden)
                .scrollBounceBehavior(.basedOnSize)
                // Short, the list holds still on the model in use and a swipe anywhere on it moves the sheet. The
                // system only hands a list's swipe to the sheet while the list is at its top, and this one opens
                // scrolled down to its tick: a swipe up bounced the list instead of lifting the sheet.
                .scrollDisabled(!atLarge)
                .onAppear { viewing = state.tab; proxy.scrollTo(selectedRow, anchor: .center) }
                .onChange(of: atLarge) { _, large in
                    if !large { withAnimation(.smooth(duration: 0.25)) { proxy.scrollTo(selectedRow, anchor: .center) } }
                }
                // Another provider starts at its top, or at its tick if it holds the model in use.
                .onChange(of: shown) { _, new in
                    withAnimation(.smooth(duration: 0.25)) {
                        if new == state.tab { proxy.scrollTo(selectedRow, anchor: .center) }
                        else { proxy.scrollTo("\(new ?? ""):top", anchor: .top) }
                    }
                }
                // The computer moving the model (a reload) brings its provider to the front.
                .onChange(of: state.tab) { _, new in viewing = new }
            }
            // Pinned under the list rather than its last row: swiping through the models leaves it where it is.
            // Down into the home-bar area, the same 16 from the sheet's bottom edge as from its sides.
            effort
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { h in
                    guard h > 0, effortHeight != h else { return }
                    effortHeight = h
                    Measured.effort = h
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 16)
        }
        // Held to the top: with the keyboard on its way back up under a closing sheet there is less room than the
        // header and list want, and centred in it the header rode up over the grabber.
        .frame(maxHeight: .infinity, alignment: .top)
        .ignoresSafeArea(.keyboard, edges: .bottom)
        .ignoresSafeArea(.container, edges: .bottom)
        // Cut to the shown provider's models and the effort; pulled up, it goes full height and the list gets the room.
        .presentationDetents(detents, selection: detent)
        .onAppear { selection = .height(fittedHeight(shown)) }
        .onChange(of: fittedHeight(shown)) { _, _ in settle() }
        .onChange(of: selection) { _, _ in DispatchQueue.main.async { settle() } }
        // As in Claude: a swipe up on the list first pulls the sheet to full height, and only then scrolls the models.
        .presentationContentInteraction(.resizes)
        .presentationDragIndicator(.visible)
        .presentationCornerRadius(32)
        .presentationBackground(Color(.secondarySystemBackground))
        .sensoryFeedback(.selection, trigger: picks)
        .sheet(isPresented: $managing) {
            NavigationStack {
                if let id = client.currentConnection?.id {
                    AccountsView(desk: client.desk(id))
                        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { managing = false } } }
                }
            }
        }
        // A tap above the sheet or a swipe down: say so as it starts to go, not once it has gone, so it slides away
        // on the same quick drop as the X.
        .background(SheetDismissWatcher(closing: !isPresented) { isPresented = false })
        .onChange(of: client.busy) { _, busy in if busy { isPresented = false } }
        .onChange(of: client.activeChatID) { _, _ in isPresented = false }
        #if DEBUG
        .task { await demo() }
        #endif
    }

    private static let headerHeight: CGFloat = 76
    private static let switcherHeight: CGFloat = 58

    /// One tab per provider in a track cut from the same cloth as the model group, the lit one sliding between
    /// them; picking one shows its models without switching to any of them. While they fit, the tabs share the
    /// width evenly (with their marks, then without); once even the names don't, each keeps its natural width and
    /// the row scrolls sideways, keeping the lit one in view.
    private var switcher: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 0) { tabs(icons: true, even: true) }.padding(4)
            HStack(spacing: 0) { tabs(icons: false, even: true) }.padding(4)
            ScrollViewReader { proxy in
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 0) { tabs(icons: false, even: false) }
                        .padding(.vertical, 4)
                }
                .contentMargins(.horizontal, 4, for: .scrollContent)
                .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
                .onAppear { if let shown { proxy.scrollTo(shown, anchor: .center) } }
                .onChange(of: shown) { _, new in
                    guard let new else { return }
                    withAnimation(.smooth(duration: 0.28)) { proxy.scrollTo(new, anchor: .center) }
                }
            }
        }
        .frame(height: 44)
        .background(RoundedRectangle(cornerRadius: 22, style: .continuous).fill(Color(.tertiarySystemBackground)))
        .sensoryFeedback(.selection, trigger: tabTaps)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Provider")
        .padding(.horizontal, 16)
        .frame(height: Self.switcherHeight, alignment: .top)
    }

    private func tabs(icons: Bool, even: Bool) -> some View {
        ForEach(state.providers) { provider in
            let on = provider.tab == shown
            Button {
                guard !on else { return }
                tabTaps += 1
                withAnimation(.smooth(duration: 0.28)) { viewing = provider.tab }
            } label: {
                HStack(spacing: 6) {
                    if icons {
                        Image(systemName: provider.tab == "iPhone" ? "iphone" : ProviderStyle.icon(provider.tab.lowercased()))
                            .font(.system(size: 12, weight: .semibold))
                    }
                    Text(provider.tab).lineLimit(1).fixedSize()
                }
                .themeFont(.subheadline, weight: on ? .semibold : .medium)
                .foregroundStyle(on ? .primary : .secondary)
                .padding(.horizontal, even ? 6 : 14)
                .frame(maxWidth: even ? .infinity : nil, maxHeight: .infinity)
                .background {
                    if on {
                        RoundedRectangle(cornerRadius: 18, style: .continuous)
                            .fill(Color.primary.opacity(0.1))
                            .matchedGeometryEffect(id: "tab", in: tabSpace)
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .id(provider.tab)
            .accessibilityAddTraits(on ? .isSelected : [])
        }
    }

    private var header: some View {
        ZStack {
            Text("Model")
                .themeFont(.headline, weight: .semibold)
                .accessibilityAddTraits(.isHeader)
            HStack {
                Button { isPresented = false } label: {
                    Image(systemName: "xmark")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(.primary)
                        .frame(width: 44, height: 44)
                        .background(Circle().fill(Color.primary.opacity(0.12)))
                }
                .buttonStyle(PressHapticButtonStyle())
                .accessibilityLabel("Close")
                Spacer()
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 18)
        .frame(height: Self.headerHeight)
    }

    /// The selected model takes effort levels: the iPhone's never do, and some of the computer's don't either.
    private var hasEffort: Bool { !state.efforts.isEmpty && PhoneModel.named(state.model ?? "") == nil }

    private var effort: some View {
        GlassChoiceSlider(title: "Effort",
                          selection: $state.effort,
                          options: hasEffort ? state.efforts.map { .init(id: $0.id, title: ModelPickerState.effortTitle($0.label)) } : [],
                          empty: "Off",
                          only: "The only level for this model",
                          onCommit: { state.commitEffort(client) },
                          compact: true,
                          none: "This model has no effort levels")
            .disabled(client.connection != .online && hasEffort)
            // The levels are the model's own: when the computer answers with another set (or none), the track
            // crossfades to it rather than swapping under the finger.
            .animation(.smooth(duration: 0.25), value: effortShape)
            .padding(.horizontal, 4)
            .padding(.vertical, 8)
    }

    private var effortShape: String { hasEffort ? state.efforts.map(\.id).joined(separator: ",") : "" }

    private var selectedRow: String { "\(state.tab ?? ""):\(state.model ?? "")" }

    /// One provider: the account it runs on, then its models, a rounded group of rows split by hairlines.
    private func section(_ provider: ModelCatalogue.Tab) -> some View {
        VStack(spacing: 10) {
            if let account = client.account(of: provider) { accountRow(account, of: provider) }
            VStack(spacing: 0) {
                ForEach(Array(provider.models.enumerated()), id: \.element.id) { index, entry in
                    if index > 0 {
                        Divider().overlay(Color.primary.opacity(0.08)).padding(.leading, 18)
                    }
                    row(entry, in: provider.tab).id("\(provider.tab):\(entry.id)")
                }
            }
            .modifier(SheetGroup())
        }
        .id("\(provider.tab):top")
    }

    /// The login or key a provider runs on, always named. Where it can be changed a tap lists the others: the pick
    /// is for this chat, or the new one, alone.
    @ViewBuilder private func accountRow(_ account: BrainAccount, of tab: ModelCatalogue.Tab) -> some View {
        if let provider = tab.provider, client.canPickAccount(of: tab) {
            Menu {
                Section(client.active == nil ? "Account for the new chat" : "Account for this chat") {
                    ForEach((tab.accounts ?? []).filter { $0.kind != "none" }) { other in
                        Toggle(isOn: Binding(get: { other.id == account.id }, set: { _ in
                            guard other.id != account.id else { return }
                            picks += 1
                            client.pickAccount(other.id, of: provider)
                        })) {
                            Text(other.name)
                            Text([other.plan ?? "", other.isDefault == true ? "default" : ""].filter { !$0.isEmpty }.joined(separator: " · "))
                        }
                    }
                }
                Button { managing = true } label: { Label("Manage…", systemImage: "person.2") }
            } label: {
                accountFace(account, opens: true)
            }
            .menuOrder(.fixed)
            .buttonStyle(ModelRowStyle())
            .disabled(client.busy)
            .modifier(SheetGroup())
            .accessibilityLabel("Account")
            .accessibilityValue(account.name)
        } else {
            accountFace(account, opens: false)
                .modifier(SheetGroup())
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Account, \(account.name)")
        }
    }

    private func accountFace(_ account: BrainAccount, opens: Bool) -> some View {
        HStack(spacing: 10) {
            Image(systemName: account.isKey ? "key.fill" : "person.crop.circle")
                .font(.system(size: 15, weight: .medium))
                .foregroundStyle(.secondary)
                .frame(width: 20)
            Text(account.name)
                .themeFont(.subheadline, weight: .medium)
                .foregroundStyle(.primary)
                .lineLimit(1)
                .truncationMode(.middle)
            Spacer(minLength: 8)
            if let plan = account.plan, !plan.isEmpty {
                Text(plan).themeFont(.footnote).foregroundStyle(.secondary).lineLimit(1).fixedSize()
            }
            if opens {
                Image(systemName: "chevron.up.chevron.down")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.horizontal, 18)
        .frame(minHeight: 46)
        .contentShape(Rectangle())
    }

    private func pick(_ entry: ModelCatalogue.Entry, in tab: String) {
        guard entry.id != state.model || tab != state.tab else { return }
        picks += 1
        withAnimation(.smooth(duration: 0.25)) {
            state.tab = tab
            state.model = entry.id
        }
        state.commit(client)
    }

    #if DEBUG
    /// Motion hook (`--open model-sheet`): a pick, the effort slid up two notches, two more picks, then closed, as fingers would.
    private func demo() async {
        guard CommandLine.arguments.contains(where: { $0.hasPrefix("model-sheet") }) else { return }
        func pause(_ seconds: Double) async { try? await Task.sleep(for: .seconds(seconds)) }
        await pause(1.6)
        if let tab = state.providers.first, let entry = tab.models.last { pick(entry, in: tab.tab) }
        await pause(1.2)
        for _ in 0..<2 {
            let levels = state.efforts.map(\.id)
            if let at = levels.firstIndex(of: state.effort ?? ""), at + 1 < levels.count {
                withAnimation(.interactiveSpring(duration: 0.15)) { state.effort = levels[at + 1] }
                state.commitEffort(client)
            }
            await pause(0.5)
        }
        if let tab = state.providers.last, let entry = tab.models.first { pick(entry, in: tab.tab) }
        await pause(1.2)
        if let tab = state.providers.first, let entry = tab.models.first { pick(entry, in: tab.tab) }
        await pause(0.8)
        isPresented = false
    }
    #endif

    private func row(_ entry: ModelCatalogue.Entry, in tab: String) -> some View {
        let selected = entry.id == state.model && tab == state.tab
        return Button {
            pick(entry, in: tab)
        } label: {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(entry.label)
                        .themeFont(.body)
                        .foregroundStyle(.primary)
                        .lineLimit(1)
                    if !entry.description.isEmpty {
                        Text(entry.description)
                            .themeFont(.footnote)
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                    }
                }
                Spacer(minLength: 0)
                // The tick lands with a little spring on the new row and slips off the old one.
                Image(systemName: "checkmark")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(.blue)
                    .opacity(selected ? 1 : 0)
                    .scaleEffect(selected ? 1 : 0.4)
                    .animation(selected ? .spring(duration: 0.35, bounce: 0.35) : .easeOut(duration: 0.15), value: selected)
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 14)
            .contentShape(Rectangle())
        }
        .buttonStyle(ModelRowStyle())
        .disabled(client.busy)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

/// The model sheet's measured list and effort heights, kept across launches so it opens at its height.
private enum Measured {
    private static let key = "modelSheetHeights"
    static var lists: [String: CGFloat] {
        get { (UserDefaults.standard.dictionary(forKey: key) as? [String: Double])?.mapValues { CGFloat($0) } ?? [:] }
        set { UserDefaults.standard.set(newValue.mapValues { Double($0) }, forKey: key) }
    }
    static var effort: CGFloat? {
        get { (UserDefaults.standard.object(forKey: key + ".effort") as? Double).map { CGFloat($0) } }
        set { UserDefaults.standard.set(newValue.map { Double($0) }, forKey: key + ".effort") }
    }
}

/// The rounded group the sheet's rows sit in; a pressed row lights to its corners.
private struct SheetGroup: ViewModifier {
    func body(content: Content) -> some View {
        content
            .background(RoundedRectangle(cornerRadius: 22, style: .continuous).fill(Color(.tertiarySystemBackground)))
            .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
    }
}

/// A row of the model sheet: a press lights the whole row, at once on the way in and slowly on the way out, and
/// the words stay crisp. The tick moving is the one haptic (ModelSheet), so none on the press.
private struct ModelRowStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .background(Color.primary.opacity(configuration.isPressed ? 0.07 : 0))
            .animation(.easeOut(duration: configuration.isPressed ? 0.06 : 0.35), value: configuration.isPressed)
    }
}

/// A discrete pill slider: native Liquid Glass, a white fill and an inset dark thumb, with the
/// chosen title in big type above. VoiceOver adjusts the same choices without a drag gesture.
private struct GlassChoiceSlider: View {
    struct Option: Identifiable {
        let id: String
        let title: String
    }

    static let height: CGFloat = 68
    /// The model card's slider is slimmer: a thin pill and a small thumb under a one-line label.
    private var trackHeight: CGFloat { compact ? 34 : Self.height }
    private var inset: CGFloat { compact ? 4 : 11 }
    private var diameter: CGFloat { compact ? 26 : 46 }
    private var dot: CGFloat { compact ? 5 : 8 }

    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.layoutDirection) private var layoutDirection
    @State private var dragging = false
    let title: String
    @Binding var selection: String?
    let options: [Option]
    /// Shown as the title when there is nothing to choose from.
    let empty: String
    /// Shown inside the track when there is exactly one choice, in place of a slider that can't move.
    let only: String
    /// Called on release; the slider stays open, the dimmed chat behind it closes it.
    let onCommit: () -> Void
    /// Inside the model card: a small "Effort ... High" line above the track instead of the big title.
    var compact = false
    /// Compact with nothing to choose: said inside a quiet track the same size as the slider.
    var none = ""

    /// White on the dimmed chat; in the model card on a light screen the card is light, so it flips to black.
    private var ink: Color { compact && colorScheme == .light ? .black : .white }
    private var paper: Color { compact && colorScheme == .light ? .white : Color(white: 0.035) }
    /// Light card: a soft charcoal fill and a white thumb lifted by a shadow, not solid black with a heavy ring.
    private var light: Bool { compact && colorScheme == .light }
    private var fill: Color { light ? Color(white: 0.22) : ink }

    private var index: Int { options.firstIndex { $0.id == selection } ?? 0 }
    private var selectedTitle: String { options.isEmpty ? empty : options[index].title }
    private var fraction: CGFloat { CGFloat(index) / CGFloat(max(1, options.count - 1)) }

    var body: some View {
        VStack(spacing: compact ? 8 : 14) {
            if compact {
                HStack {
                    Text(title)
                        .themeFont(.subheadline, weight: .medium)
                        .foregroundStyle(ink.opacity(0.6))
                    Spacer()
                    Text(selectedTitle)
                        .themeFont(.subheadline, weight: .semibold)
                        .foregroundStyle(ink)
                        .contentTransition(.numericText())
                }
                .padding(.horizontal, 4)
            } else {
                Text(selectedTitle)
                    .themeFont(.title2, weight: .semibold)
                    .foregroundStyle(.white)
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
                    .frame(maxWidth: .infinity)
                    .contentTransition(.numericText())
            }
            if options.count == 1 {
                single
            } else if options.isEmpty && compact {
                Text(none)
                    .themeFont(.subheadline, weight: .medium)
                    .foregroundStyle(ink.opacity(0.45))
                    .frame(maxWidth: .infinity)
                    .frame(height: trackHeight)
                    .modifier(ChoiceGlass(interactive: false))
                    .opacity(0.6)
            } else {
                track
            }
        }
        .opacity(isEnabled || options.isEmpty ? 1 : 0.45)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(title)
        .accessibilityValue(options.count == 1 ? "\(selectedTitle), \(only)" : selectedTitle)
        .accessibilityAdjustableAction { direction in
            guard isEnabled, options.count > 1 else { return }
            let next: Int
            switch direction {
            case .increment: next = min(index + 1, options.count - 1)
            case .decrement: next = max(index - 1, 0)
            @unknown default: return
            }
            guard next != index else { return }
            withAnimation(.snappy(duration: 0.18)) { selection = options[next].id }
            onCommit()
        }
        // Under a finger only: a model picked in the sheet moves the level too, and that pick has ticked already.
        .sensoryFeedback(.selection, trigger: index) { _, _ in dragging || !compact }
    }

    /// One choice: nothing to slide, so the track becomes a quiet glass pill with the thumb
    /// already settled, holding a check, and a line saying why it can't move.
    private var single: some View {
        HStack(spacing: 12) {
            Circle()
                .fill(ink)
                .frame(width: diameter, height: diameter)
                .overlay(Image(systemName: "checkmark").font(.system(size: compact ? 12 : 17, weight: .bold)).foregroundStyle(paper))
            Text(only)
                .themeFont(.subheadline, weight: .medium)
                .foregroundStyle(ink.opacity(0.7))
                .lineLimit(1)
                .minimumScaleFactor(0.8)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, inset)
        .frame(maxWidth: .infinity)
        .frame(height: trackHeight)
        .modifier(ChoiceGlass(interactive: false))
    }

    private var track: some View {
        GeometryReader { geometry in
            let travel = max(0, geometry.size.width - 2 * inset - diameter)
            let centre = inset + diameter / 2 + travel * fraction
            ZStack(alignment: .leading) {
                Capsule()
                    .fill(fill)
                    .frame(width: diameter + travel * fraction, height: diameter)
                    .offset(x: inset)
                ForEach(Array(options.enumerated()), id: \.element.id) { offset, _ in
                    Circle()
                        .fill(offset <= index ? paper.opacity(0.2) : ink.opacity(0.3))
                        .frame(width: dot, height: dot)
                        .offset(x: inset + diameter / 2 + travel * CGFloat(offset) / CGFloat(max(1, options.count - 1)) - dot / 2)
                }
                Circle()
                    .fill(paper)
                    .overlay(Circle().strokeBorder(light ? Color(white: 0.22) : ink, lineWidth: compact ? 2 : (light ? 2 : 3)))
                    .shadow(color: .black.opacity(light ? 0.18 : 0), radius: 4, y: 1)
                    .frame(width: diameter, height: diameter)
                    .scaleEffect(dragging ? 1.06 : 1)
                    .offset(x: centre - diameter / 2)
            }
            .frame(width: geometry.size.width, height: trackHeight, alignment: .leading)
            .modifier(ChoiceGlass(interactive: false))
            .scaleEffect(x: layoutDirection == .rightToLeft ? -1 : 1, y: 1)
            // UIKit touch tracking rather than a SwiftUI DragGesture: the thumb jumps the instant
            // a finger lands, with nothing deciding first whether this is a drag.
            .overlay(TouchTrack(
                onChange: { x in
                    dragging = true
                    select(at: x, width: geometry.size.width, travel: travel)
                },
                onEnd: { x in
                    dragging = false
                    if let x { select(at: x, width: geometry.size.width, travel: travel) }
                    onCommit()
                }))
        }
        .frame(height: trackHeight)
    }

    private func select(at position: CGFloat, width: CGFloat, travel: CGFloat) {
        guard isEnabled, !options.isEmpty, travel > 0 else { return }
        let x = layoutDirection == .rightToLeft ? width - position : position
        let value = min(max((x - inset - diameter / 2) / travel, 0), 1)
        let next = options[Int((value * CGFloat(options.count - 1)).rounded())].id
        guard next != selection else { return }
        // withAnimation rather than .animation(value:): that modifier would also swallow the
        // picker's scale transition on its subtree.
        withAnimation(.interactiveSpring(duration: 0.15)) { selection = next }
    }
}

/// A clear view that reports where a finger is on it from the moment it lands, in its own
/// coordinates, then where it lifted (nil when the system cancelled the touch). It claims the
/// touch with a zero-duration press recogniser, so the drawer's swipe (a SwiftUI drag on an
/// ancestor) can't recognise mid-slide and cut the touch off; raw touchesMoved got cancelled that way.
private struct TouchTrack: UIViewRepresentable {
    let onChange: (CGFloat) -> Void
    let onEnd: (CGFloat?) -> Void

    func makeUIView(context: Context) -> TrackView { TrackView() }

    func updateUIView(_ view: TrackView, context: Context) {
        view.onChange = onChange
        view.onEnd = onEnd
    }

    final class TrackView: UIView, UIGestureRecognizerDelegate {
        var onChange: ((CGFloat) -> Void)?
        var onEnd: ((CGFloat?) -> Void)?

        override init(frame: CGRect) {
            super.init(frame: frame)
            backgroundColor = .clear
            isMultipleTouchEnabled = false
            let press = UILongPressGestureRecognizer(target: self, action: #selector(handle))
            press.minimumPressDuration = 0
            press.allowableMovement = .greatestFiniteMagnitude
            press.cancelsTouchesInView = false
            press.delegate = self
            addGestureRecognizer(press)
        }

        required init?(coder: NSCoder) { nil }

        @objc private func handle(_ press: UILongPressGestureRecognizer) {
            let x = press.location(in: self).x
            switch press.state {
            case .began, .changed: onChange?(x)
            case .ended: onEnd?(x)
            case .cancelled, .failed: onEnd?(nil)
            default: break
            }
        }

        /// Nothing else gets a say on a touch that started on the track: every other recogniser
        /// on the way up (the drawer swipe, the transcript's scroll) has to wait for this one to fail.
        func gestureRecognizer(_ gestureRecognizer: UIGestureRecognizer,
                               shouldBeRequiredToFailBy other: UIGestureRecognizer) -> Bool { true }
    }
}

private struct ChoiceGlass: ViewModifier {
    @Environment(\.colorScheme) private var colorScheme
    /// Interactive glass runs its own press recogniser, which holds the first touch back a beat;
    /// the pill wants that press feel, the slider track wants the touch the instant it lands.
    var interactive = true

    func body(content: Content) -> some View {
        if #available(iOS 26, *) {
            let glass = Glass.regular.tint(colorScheme == .light ? .black.opacity(0.1) : .clear)
            content.glassEffect(interactive ? glass.interactive() : glass, in: Capsule())
        } else {
            content
                .background(.regularMaterial, in: Capsule())
                .overlay(Capsule().strokeBorder(.white.opacity(0.2), lineWidth: 0.5))
        }
    }
}
