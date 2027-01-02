import SwiftUI

// A computer's own settings: its page, and the rows that page, the first page of Settings (with one computer) and the
// search all draw from. Opening or changing any of it never changes which computer the app is connected to.

/// One setting kept on a computer. Each is one row wherever it shows.
enum ComputerSetting: CaseIterable, Identifiable {
    case model, effort, mode, folder
    case voiceSetup, voice, speaksAs, speed, keepLoaded, speech
    case memory, permissions, accounts
    case name, addresses

    var id: Self { self }

    static let newChats: [Self] = [.model, .effort, .mode, .folder]
    static let voices: [Self] = [.voiceSetup, .voice, .speaksAs, .speed, .keepLoaded, .speech]
    static let more: [Self] = [.memory, .permissions, .accounts]

    var title: String {
        switch self {
        case .model: "Model"
        case .effort: "Effort"
        case .mode: "Mode"
        case .folder: "Folder"
        case .voiceSetup: "Set up voice"
        case .voice: "Voice"
        case .speaksAs: "Speaks as"
        case .speed: "Speaking speed"
        case .keepLoaded: "Keep voice loaded"
        case .speech: "Speech recognition"
        case .memory: "Memory"
        case .permissions: "Permissions"
        case .accounts: "Accounts"
        case .name: "Name"
        case .addresses: "Addresses"
        }
    }

    /// What else it is looked for by, as lines that can be shown under it.
    var hints: [String] {
        switch self {
        case .model: ["New chats", "The default model new chats start on"]
        case .effort: ["New chats", "How hard it thinks by default", "Reasoning effort"]
        case .mode: ["New chats", "Auto or Plan"]
        case .folder: ["New chats", "Where new chats start", "Default project folder"]
        case .voiceSetup: ["Talk to Vision and hear it answer", "Calls and spoken replies"]
        case .voice: ["Calls and spoken replies", "Speech on the computer's GPU"]
        case .speaksAs: ["Voice", "How it sounds"]
        case .speed: ["Voice", "Faster or slower"]
        case .keepLoaded: ["Stays in GPU memory between calls"]
        case .speech: ["Voice", "How it hears you in calls", "Whisper"]
        case .memory: ["What it remembers about you", "Facts and notes"]
        case .permissions: ["What it may do without asking", "Rules: asks first, always allowed, never allowed", "Approvals"]
        case .accounts: ["Logins and API keys", "Sign in, subscription and plan"]
        case .name: ["Rename this computer"]
        case .addresses: ["How this iPhone reaches it", "Access key, IP address, Wi-Fi and Tailscale"]
        }
    }

    /// The computer has no voice yet: its switch, speed and speech rows have nothing to say.
    @MainActor private static func voiceMissing(_ desk: ComputerDesk) -> Bool { desk.setup.map { $0.state != "ready" } ?? false }

    @MainActor private static func speaks(_ desk: ComputerDesk) -> Bool { !voiceMissing(desk) && desk.look.voiceOn ?? true }

    /// Whether that computer has it: an older Vision has less, and a voice that is off or missing leaves little to set.
    @MainActor func applies(_ desk: ComputerDesk) -> Bool {
        switch self {
        case .model: desk.defaults?.tabs.contains { !$0.models.isEmpty } ?? false
        case .effort: desk.defaults?.efforts.contains { !$0.id.isEmpty } ?? false
        case .mode: desk.defaults?.mode != nil
        case .folder: desk.defaults?.folder != nil
        // The row outlasts the computer's restart and stays for the sound check after it: going would close the page it opens.
        case .voiceSetup: desk.setup != nil && (desk.justSetUp || desk.setup?.underway == true || Self.voiceMissing(desk))
        case .voice: desk.look.voiceOn != nil && !Self.voiceMissing(desk)
        case .speaksAs: Self.speaks(desk) && ((desk.voices?.voices.count ?? 0) > 1 || desk.voiceStatus != nil)
        case .speed: Self.speaks(desk) && desk.rate != nil
        case .keepLoaded: Self.speaks(desk) && desk.look.voiceOn != nil && desk.look.voiceWarm != nil
        case .speech: Self.speaks(desk) && !desk.otherStatus.isEmpty
        case .memory, .permissions, .name, .addresses: true
        // A Vision from before accounts names no provider on its tabs, and has no list to give.
        case .accounts: desk.defaults?.tabs.contains { $0.provider != nil } ?? false
        }
    }
}

extension ComputerDesk {
    /// The server's own word on its voice, and on the rest of what it runs for speech.
    var voiceStatus: ServerStatus.Row? { look.status?.rows.first { $0.label == "Voice" } }
    var otherStatus: [ServerStatus.Row] { look.status?.rows.filter { $0.label != "Voice" } ?? [] }
}

/// A setting of a computer as its row, with its control or the page it leads to.
struct ComputerSettingRow: View {
    let setting: ComputerSetting
    @ObservedObject var desk: ComputerDesk
    @EnvironmentObject private var client: VisionClient
    @State private var saving = false
    @State private var pickingFolder = false
    @State private var renaming = false
    @State private var newName = ""

    var body: some View {
        switch setting {
        case .model: model
        case .effort: effort
        case .mode: mode
        case .folder: folder
        case .voiceSetup:
            NavigationLink { VoiceSetupView(desk: desk) } label: {
                SettingsLabel(setting.title, subtitle: desk.setup?.summary, systemImage: "waveform", tint: .indigo)
            }
            .accessibilityIdentifier("voiceSetup")
        case .voice: voice
        case .speaksAs: speaksAs
        case .speed: SpeedRow(desk: desk)
        case .keepLoaded: keepLoaded
        case .speech:
            ForEach(desk.otherStatus) { row in
                HStack(spacing: 8) {
                    SettingsLabel(row.label, subtitle: row.value, lines: nil, systemImage: "ear", tint: .indigo)
                    Spacer(minLength: 0)
                    SpeechState(state: row.state)
                }
                .accessibilityElement(children: .combine)
            }
        case .memory:
            NavigationLink { MemoryView(desk: desk) } label: {
                value(desk.facts.map { "\($0)" }) { SettingsLabel(setting.title, systemImage: "brain", tint: .pink) }
            }
        case .permissions:
            NavigationLink { PermissionsView(desk: desk) } label: {
                value(desk.rules.flatMap { $0 == 0 ? nil : $0 == 1 ? "1 rule" : "\($0) rules" }) {
                    SettingsLabel(setting.title, systemImage: "checkmark.shield.fill", tint: .green)
                }
            }
        case .accounts:
            NavigationLink { AccountsView(desk: desk) } label: {
                value(desk.accounts.map { "\($0)" }) { SettingsLabel(setting.title, systemImage: "person.2.fill", tint: .blue) }
            }
        case .name:
            Button {
                newName = desk.name
                renaming = true
            } label: {
                SettingsValueRow(value: desk.name, chevron: true) { SettingsLabel(setting.title, systemImage: "pencil", tint: .gray) }
            }
            .tint(.primary)
            .accessibilityIdentifier("computer-name")
            .alert("Name", isPresented: $renaming) {
                TextField("Name", text: $newName)
                Button("Cancel", role: .cancel) {}
                Button("Save") { if let saved = desk.saved { client.rename(saved, to: newName) } }
            } message: {
                Text("What this iPhone calls it.")
            }
        case .addresses:
            NavigationLink { AddressesPage(desk: desk) } label: {
                value(desk.saved.map { "\($0.bases.count)" }) { SettingsLabel(setting.title, systemImage: "globe", tint: .blue) }
            }
            .accessibilityIdentifier("computer-addresses")
        }
    }

    private func value(_ text: String?, @ViewBuilder label: () -> some View) -> some View {
        LabeledContent { Text(text ?? "") } label: { label() }
    }

    // MARK: new chats

    /// The model and effort every new chat starts on there. Chats already open keep their own.
    @ViewBuilder private var model: some View {
        if let defaults = desk.defaults {
            Picker(selection: Binding(get: { defaults.current }, set: { save($0, defaults.effort) })) {
                ForEach(defaults.tabs.filter { !$0.models.isEmpty }) { provider in
                    Section(provider.tab) {
                        ForEach(provider.models) { Text($0.label).tag($0.id) }
                    }
                }
            } label: {
                SettingsLabel(setting.title, systemImage: "sparkles", tint: .purple)
            }
            .pickerStyle(.menu)
            .tint(.secondary)   // a value, like the rows' beside it
            .disabled(saving)
            .accessibilityIdentifier("default-model")
        }
    }

    @ViewBuilder private var effort: some View {
        if let defaults = desk.defaults {
            Picker(selection: Binding(get: { defaults.effort }, set: { save(defaults.current, $0) })) {
                ForEach(defaults.efforts) { Text(ModelPickerState.effortTitle($0.label)).tag($0.id) }
            } label: {
                SettingsLabel(setting.title, systemImage: "gauge.with.dots.needle.67percent", tint: .teal)
            }
            .pickerStyle(.menu)
            .tint(.secondary)   // a value, like the rows' beside it
            .disabled(saving)
            .accessibilityIdentifier("default-effort")
        }
    }

    @ViewBuilder private var mode: some View {
        if let mode = desk.defaults?.mode {
            Picker(selection: Binding(get: { mode }, set: { new in work("Couldn't save the mode") { try await desk.saveNewChats(mode: new) } })) {
                Text("Auto").tag("auto")
                Text("Plan").tag("plan")
            } label: {
                SettingsLabel(setting.title, systemImage: "bolt.fill", tint: .orange)
            }
            .pickerStyle(.menu)
            .tint(.secondary)   // a value, like the rows' beside it
            .disabled(saving)
            .accessibilityIdentifier("default-mode")
        }
    }

    @ViewBuilder private var folder: some View {
        if let folder = desk.defaults?.folder {
            Button { pickingFolder = true } label: {
                SettingsValueRow(value: folder, chevron: true) { SettingsLabel(setting.title, systemImage: "folder.fill", tint: .blue) }
            }
            .tint(.primary)
            .disabled(saving)
            .accessibilityIdentifier("default-folder")
            .sheet(isPresented: $pickingFolder) {
                FolderPickerView(title: "New chats start in", pickLabel: "Use this folder",
                                 fetch: { path in try await client.fetchFolders(path: path, on: desk.id) }) { path in
                    pickingFolder = false
                    work("Couldn't save the folder") { try await desk.saveNewChats(folder: path) }
                }
                .presentationDetents([.fraction(0.88), .large])
                .presentationDragIndicator(.visible)
            }
        }
    }

    private func save(_ model: String, _ effort: String) {
        guard let defaults = desk.defaults, model != defaults.current || effort != defaults.effort else { return }
        work("Couldn't save the default") { try await desk.saveDefaults(model: model, effort: effort) }
    }

    private func work(_ failing: String, _ work: @escaping () async throws -> Void) {
        saving = true
        Task {
            defer { saving = false }
            do { try await work() } catch { client.toast = "\(failing): \(SettingsView.explain(error))" }
        }
    }

    // MARK: voice

    /// The voice switch. Off unloads the voice and speech recognition there, so the GPU is free; calls and spoken replies
    /// wait until it is back on.
    private var voice: some View {
        let on = desk.look.voiceOn ?? true
        return Toggle(isOn: Binding(get: { on }, set: { new in work("Couldn't switch the voice") { try await desk.setVoice(new) } })) {
            SettingsLabel(setting.title, subtitle: on ? nil : "Off, so its GPU is free", systemImage: "waveform", tint: .indigo)
        }
        .disabled(saving)
        .accessibilityIdentifier("voiceSwitch")
    }

    /// The voice it speaks in, with a word from the computer only while it isn't simply ready.
    @ViewBuilder private var speaksAs: some View {
        let status = desk.voiceStatus
        let said = status?.value.components(separatedBy: " · ").first ?? ""
        let spoken = desk.voices?.voice.capitalized ?? said.prefix(1).uppercased() + said.dropFirst()
        let rest = status.flatMap { $0.state == "ready" ? nil : $0.value.components(separatedBy: " · ").dropFirst().joined(separator: " · ") }
        let label = HStack(spacing: 8) {
            SettingsLabel(setting.title, subtitle: rest.flatMap { $0.isEmpty ? nil : $0 }, lines: nil, systemImage: "speaker.wave.2.fill", tint: .pink)
            Spacer(minLength: 8)
            if let status, status.state == "loading" || status.state == "failed" { SpeechState(state: status.state) }
            Text(spoken).foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
        if (desk.voices?.voices.count ?? 0) > 1 {
            NavigationLink { VoiceList(desk: desk) } label: { label }.accessibilityIdentifier("speaks-as")
        } else {
            label
        }
    }

    /// Keep voice loaded: the voice and the ears load on use either way. On keeps them in GPU memory a minute after the last
    /// use, so the next turn starts at once; off frees the GPU as soon as they are done.
    private var keepLoaded: some View {
        let on = desk.look.voiceWarm ?? true
        return Toggle(isOn: Binding(get: { on }, set: { new in work("Couldn't change Keep voice loaded") { try await desk.setVoiceWarm(new) } })) {
            SettingsLabel(setting.title, subtitle: on ? "Stays loaded a minute after use" : "Unloads as soon as it's done",
                          systemImage: "memorychip", tint: .teal)
        }
        .disabled(saving)
        .accessibilityIdentifier("voiceWarmSwitch")
    }
}

/// How a part of its speech is: a light, or a spinner while it loads.
private struct SpeechState: View {
    let state: String

    var body: some View {
        Group {
            if state == "loading" {
                ProgressView().controlSize(.mini)
            } else {
                Circle().fill(state == "ready" ? Color.green : state == "failed" ? .orange : .secondary).frame(width: 9, height: 9)
            }
        }
        .accessibilityLabel(state == "ready" ? "Ready" : state == "loading" ? "Loading" : state == "failed" ? "Failed" : "Not loaded yet")
    }
}

/// How fast it speaks, saved when the slider is let go; the pitch stays the same, only the pace changes.
private struct SpeedRow: View {
    @ObservedObject var desk: ComputerDesk
    @EnvironmentObject private var client: VisionClient
    @State private var draft = 1.0
    @State private var saving = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                SettingsLabel("Speaking speed", systemImage: "speedometer", tint: .orange)
                Spacer()
                Text("\(speed)×").monospacedDigit().foregroundStyle(.secondary)
            }
            HStack(spacing: 12) {
                Slider(value: $draft, in: 0.5...2.0, step: 0.05) { editing in
                    if !editing { save(draft) }
                }
                .accessibilityLabel("Speaking speed")
                .accessibilityValue("\(speed) times")
                // A tinted capsule, faded at normal speed so the slider never changes width.
                // Borderless, or the Form makes the whole row one button.
                let normal = abs(draft - 1.0) < 0.001
                Button {
                    draft = 1.0
                    save(1.0)
                } label: {
                    Text("Reset to normal")
                        .themeFont(.footnote, weight: .semibold)
                        .foregroundStyle(.tint)
                        .lineLimit(1)
                        .fixedSize()
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .background(.tint.opacity(0.15), in: Capsule())
                }
                .buttonStyle(.borderless)
                .disabled(normal)
                .opacity(normal ? 0.4 : 1)
                .animation(.easeOut(duration: 0.2), value: normal)
                .accessibilityLabel("Reset to normal speed")
            }
        }
        .disabled(saving)
        .onChange(of: desk.rate, initial: true) { draft = desk.rate ?? 1.0 }
    }

    /// "1.15", "1", "0.5": no trailing zeros.
    private var speed: String { draft.formatted(.number.precision(.fractionLength(0...2))) }

    private func save(_ value: Double) {
        guard abs(value - (desk.rate ?? 1.0)) > 0.001 else { return }
        saving = true
        Task {
            defer { saving = false }
            do { try await desk.saveVoiceRate(value) } catch {
                client.toast = "Couldn't save the speaking speed: \(SettingsView.explain(error))"
            }
            draft = desk.rate ?? 1.0
        }
    }
}

// MARK: - a computer

extension Color {
    /// What computers are drawn on, wherever they are listed.
    static let computerTile = Color(red: 0.45, green: 0.44, blue: 0.54)
}

/// A light for how a computer is reached: green, a hollow ring when it is off, orange when it won't take the key.
struct ReachLight: View {
    let reach: Reach
    var size: CGFloat = 9

    var body: some View {
        Group {
            switch reach {
            case .online: Circle().fill(.green)
            case .refused: Circle().fill(.orange)
            case .offline: Circle().strokeBorder(.secondary, lineWidth: 1.5)
            case .connecting: Circle().fill(.secondary.opacity(0.5))
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

extension Reach {
    var word: String {
        switch self {
        case .online: "Online"
        case .connecting: "Connecting"
        case .offline: "Offline"
        case .refused: "No access"
        }
    }
}

/// The pages Settings goes back from on its own.
enum SettingsPage: Hashable {
    case computer(UUID), add
}

/// A computer in a list: what it is, what it is set to or what it needs, and whether it is there. Opens its page.
struct ComputerRow: View {
    @ObservedObject var desk: ComputerDesk
    /// The only computer: its settings are on the first page, and only the rest is behind this row.
    let alone: Bool
    @EnvironmentObject private var client: VisionClient

    var body: some View {
        let reach = desk.reach
        NavigationLink(value: SettingsPage.computer(desk.id)) {
            HStack(spacing: 8) {
                SettingsLabel(desk.name, subtitle: says, systemImage: desk.saved.map(client.symbol) ?? "desktopcomputer", tint: .computerTile)
                Spacer(minLength: 8)
                Text(reach.word).foregroundStyle(.secondary).fixedSize()
                if reach == .connecting { ProgressView().controlSize(.mini) } else { ReachLight(reach: reach) }
            }
            .accessibilityElement(children: .combine)
        }
        .accessibilityIdentifier("computer-\(desk.name)")
    }

    private var says: String? {
        let look = desk.look
        switch look.reach {
        case .offline: return client.lastSeenWords(desk.id).map { "Last seen \($0)" }
        case .refused: return "Needs its pairing code again"
        case .connecting where look.serverUpdate?.underway != true: return nil
        default: break
        }
        if let update = look.serverUpdate, update.underway { return update.state == "restarting" ? "Restarting into its update" : "Updating" }
        if look.serverUpdate?.state == "failed" { return "The update didn't finish" }
        switch look.staleness {
        case .update: return "An update is ready"
        case .server: return "Out of date"
        case .app, nil: break
        }
        guard !alone else { return nil }   // (its settings are right under it)
        return [desk.startsOn, look.voiceOn.map { $0 ? "voice on" : "voice off" }].compactMap { $0 }.joined(separator: " · ").nilIfEmpty
    }
}

private extension String {
    var nilIfEmpty: String? { isEmpty ? nil : self }
}

/// Everything about one computer on a page: how it is, its settings while it can be reached, and what this iPhone keeps of it.
struct ComputerPage: View {
    @ObservedObject var desk: ComputerDesk
    /// The only computer: its settings are on the page before this one.
    var alone = false
    @EnvironmentObject private var client: VisionClient
    @Environment(\.settingsHome) private var home
    @State private var removing = false

    var body: some View {
        Form {
            Section { hero }
                .listRowBackground(Color.clear)
                .listRowInsets(EdgeInsets(top: 0, leading: 0, bottom: 0, trailing: 0))
            if !alone { ComputerSections(desk: desk) { } }
            Section {
                ComputerSettingRow(setting: .name, desk: desk)
                ComputerSettingRow(setting: .addresses, desk: desk)
            } header: {
                Text("On this iPhone")
            }
            if alone {
                Section {
                    NavigationLink(value: SettingsPage.add) {
                        Label {
                            Text("Add another computer").foregroundStyle(.tint)
                        } icon: {
                            Image(systemName: "plus").fontWeight(.medium).foregroundStyle(.tint).frame(width: 29)
                        }
                    }
                    .accessibilityIdentifier("add-computer")
                }
            }
            Section {
                Button("Remove from this iPhone", role: .destructive) { removing = true }
            } footer: {
                Text("Its chats stay safe on \(desk.name).")
            }
        }
        .navigationTitle(desk.name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .principal) { Color.clear.frame(width: 1, height: 1).accessibilityHidden(true) }   // (its name is on the page)
            SettingsDone()
        }
        .alert("Remove \(desk.name)?", isPresented: $removing) {
            Button("Cancel", role: .cancel) {}
            Button("Remove", role: .destructive) {
                guard let saved = desk.saved else { return }
                home()
                client.remove(saved)
            }
        } message: {
            Text("This iPhone forgets its address and key. Your chats stay safe on the computer.")
        }
    }

    private var hero: some View {
        let look = desk.look
        return VStack(spacing: 10) {
            Image(systemName: desk.saved.map(client.symbol) ?? "desktopcomputer")
                .font(.system(size: 30, weight: .medium))
                .foregroundStyle(.white)
                .frame(width: 72, height: 72)
                .background(Color.computerTile.gradient, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
                .opacity(look.reach.isAway ? 0.6 : 1)
                .accessibilityHidden(true)
            VStack(spacing: 4) {
                Text(desk.name).themeFont(.title2, weight: .bold).accessibilityAddTraits(.isHeader)
                HStack(spacing: 7) {
                    ReachLight(reach: look.reach, size: 8)
                    Text(standing(look)).themeFont(.subheadline).foregroundStyle(.secondary)
                }
                .accessibilityElement(children: .combine)
                .accessibilityIdentifier("computer-standing")
            }
        }
        .frame(maxWidth: .infinity)
    }

    private func standing(_ look: ComputerLook) -> String {
        if look.reach == .offline, let seen = client.lastSeenWords(desk.id) { return "Offline · last seen \(seen)" }
        if look.reach == .online, let version = look.version { return "Online · Vision \(version)" }
        return look.reach.word
    }
}

/// A computer's settings as sections, or while it can't be reached why not. `More` joins the last of them.
struct ComputerSections<More: View>: View {
    @ObservedObject var desk: ComputerDesk
    @ViewBuilder let more: More
    @EnvironmentObject private var client: VisionClient
    @State private var trying = false
    @State private var scanning = false
    @State private var wrongCode: String?

    /// A computer that is only connecting, or restarting into an update, keeps its page.
    private var reachable: Bool {
        let look = desk.look
        switch look.reach {
        case .online: return true
        case .connecting: return desk.defaults != nil || look.serverUpdate?.underway == true
        case .offline: return look.serverUpdate?.underway == true && desk.isInUse   // (its restart can take a while)
        case .refused: return false
        }
    }

    var body: some View {
        Group {
            if reachable {
                UpdateSection(desk: desk)
                group("New chats", ComputerSetting.newChats)
                voice
                Section {
                    ForEach(ComputerSetting.more.filter { $0.applies(desk) }) { ComputerSettingRow(setting: $0, desk: desk) }
                    more
                }
            } else if desk.reach == .connecting {
                Section {
                    HStack(spacing: 10) {
                        ProgressView()
                        Text("Connecting to \(desk.name)…").foregroundStyle(.secondary)
                    }
                }
            } else {
                away
            }
        }
        .task { await desk.follow() }
    }

    @ViewBuilder private func group(_ title: String, _ settings: [ComputerSetting]) -> some View {
        let shown = settings.filter { $0.applies(desk) }
        if !shown.isEmpty {
            Section(title) { ForEach(shown) { ComputerSettingRow(setting: $0, desk: desk) } }
        }
    }

    @ViewBuilder private var voice: some View {
        let shown = ComputerSetting.voices.filter { $0.applies(desk) }
        // (Without its voice, the row that sets it up is the way, not a command to run there.)
        let problems = ComputerSetting.voiceSetup.applies(desk) ? [] : desk.look.status?.problems ?? []
        if !shown.isEmpty || !problems.isEmpty {
            Section("Voice") {
                ForEach(shown) { ComputerSettingRow(setting: $0, desk: desk) }
                // In the computer's own words, each saying what to run there to fix it.
                ForEach(problems, id: \.self) { problem in
                    Label {
                        Text(problem).themeFont(.footnote).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                    } icon: {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                    }
                }
            }
        }
    }

    private var away: some View {
        let look = desk.look
        return Section {
            VStack(alignment: .leading, spacing: 14) {
                Text(look.reach == .refused
                     ? "\(desk.name) doesn't take this iPhone's key any more. Scan its pairing code to get back in."
                     : "Its settings are kept on \(desk.name), so they open when it's back.")
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 10) {
                    if look.reach == .refused, PairingScanner.isSupported {
                        Button("Scan pairing code") { scanning = true }.buttonStyle(.borderedProminent)
                    }
                    Button {
                        trying = true
                        Task {
                            await client.tryAgain(desk.id)
                            trying = false
                        }
                    } label: {
                        HStack(spacing: 7) {
                            if trying { ProgressView().controlSize(.mini) } else { Image(systemName: "arrow.clockwise") }
                            Text("Try again")
                        }
                    }
                    .buttonStyle(.bordered)
                    .tint(.primary)
                    .disabled(trying)
                    .accessibilityIdentifier("try-again")
                }
                .fontWeight(.semibold)
                .buttonBorderShape(.capsule)
            }
            .padding(.vertical, 6)
        } footer: {
            if let wrongCode { Text(.init(wrongCode)) } else if look.reach == .offline, let why = look.why { Text(.init(why)) }
        }
        .sheet(isPresented: $scanning) {
            PairingSheet(isPresented: $scanning) { payload in wrongCode = client.pairAgain(desk.id, with: payload) }
        }
    }
}

/// What is out of date there, and the way to put it right: a button where its Vision can update itself, else what to run.
/// An update under way stays through the restart, while the phone is cut off from it.
private struct UpdateSection: View {
    @ObservedObject var desk: ComputerDesk
    @EnvironmentObject private var client: VisionClient
    @State private var asking = false

    var body: some View {
        let look = desk.look
        if let update = look.serverUpdate, update.underway {
            Section {
                if update.state == "restarting" {
                    row("Restarting Vision", "The update is in. It restarts once every reply has finished, and is back by itself.") { ProgressView() }
                } else {
                    row("Updating Vision", "You can close the app: \(desk.name) carries on.") { ProgressView() }
                }
            }
        } else if let update = look.serverUpdate, update.state == "failed" {
            Section {
                row("The update didn't finish", verbatim: update.error, symbol: "exclamationmark.triangle.fill", tint: .orange) { button("Try again") }
            }
        } else if let drift = look.staleness {
            let updatable = look.serverUpdate != nil && drift != .app
            Section {
                switch drift {
                case .update:
                    row("Update ready", updatable ? "Restarts once replies finish" : drift.detail) { if updatable { button("Update") } }
                case .server:
                    row("Vision here is out of date", updatable ? "This app is newer than it, so some things won't work until it's updated." : drift.detail,
                        symbol: "exclamationmark.triangle.fill", tint: .orange) { if updatable { button("Update") } }
                case .app:
                    row("This app is out of date", "Vision on \(desk.name) is newer than this app. Update the app.",
                        symbol: "exclamationmark.triangle.fill", tint: .orange) { }
                }
            }
        }
    }

    /// `detail` is markdown, so a command in it reads as one; `verbatim` is the computer's own words.
    private func row(_ title: String, _ detail: String = "", verbatim: String? = nil, symbol: String = "arrow.down.circle.fill",
                     tint: Color = .blue, @ViewBuilder end: () -> some View) -> some View {
        HStack(spacing: 12) {
            Label {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                    (verbatim.map { Text(verbatim: $0) } ?? Text(.init(detail)))
                        .themeFont(.footnote)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            } icon: {
                SettingsIcon(systemImage: symbol, tint: tint)
            }
            Spacer(minLength: 0)
            end()
        }
    }

    private func button(_ title: String) -> some View {
        Button {
            asking = true
            Task {
                defer { asking = false }
                do { try await desk.update() } catch ClientError.http(409, let why) { client.toast = why } catch {
                    client.toast = SettingsView.explain(error)
                }
            }
        } label: {
            Text(title).fontWeight(.semibold)
        }
        .buttonStyle(.borderedProminent)
        .buttonBorderShape(.capsule)
        .fixedSize()
        .disabled(asking)
        .accessibilityIdentifier("updateServer")
    }
}

// MARK: - pairing

/// How this iPhone reaches a computer: its address, the one on its Wi-Fi, and the key it opens with.
private struct AddressesPage: View {
    @ObservedObject var desk: ComputerDesk
    @EnvironmentObject private var client: VisionClient
    @Environment(\.dismiss) private var dismiss
    @State private var url = ""
    @State private var local = ""
    @State private var key = ""
    @State private var problem: String?
    @State private var scanning = false

    var body: some View {
        Form {
            Section {
                field("https://vision.example.com", $url).accessibilityIdentifier("address")
            } header: {
                Text("Address")
            } footer: {
                if let problem { Text(problem).foregroundStyle(.red) }
            }
            Section {
                field("http://192.168.1.20:8765", $local).accessibilityIdentifier("address-wifi")
            } header: {
                Text("On its Wi-Fi")
            } footer: {
                Text("Used when the first one doesn't answer. Leave it empty if there's only one.")
            }
            Section {
                // A plain field on purpose: any SecureField makes iOS offer Passwords and ask to save a login.
                TextField("Only to replace the one it has", text: $key)
                    .fontDesign(key.isEmpty ? .default : .monospaced)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .accessibilityIdentifier("address-key")
            } header: {
                Text("Access key")
            }
            if PairingScanner.isSupported {
                Section {
                    Button { scanning = true } label: { SettingsLabel("Scan its pairing code", systemImage: "qrcode.viewfinder", tint: .indigo) }
                        .tint(.primary)
                } footer: {
                    Text("Fills in all three. `vision serve` shows the code on the computer.")
                }
            }
        }
        .navigationTitle("Addresses")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) { Button("Save", action: save).disabled(!changed) }
        }
        .onAppear {
            guard url.isEmpty, let saved = desk.saved else { return }
            url = saved.url
            local = saved.local ?? ""
        }
        .sheet(isPresented: $scanning) {
            PairingSheet(isPresented: $scanning) { payload in
                problem = client.pairAgain(desk.id, with: payload)
                if problem == nil { dismiss() }
            }
        }
    }

    private var changed: Bool {
        guard let saved = desk.saved, !url.trimmingCharacters(in: .whitespaces).isEmpty else { return false }
        return url != saved.url || local != saved.local ?? "" || !key.isEmpty
    }

    private func field(_ example: String, _ text: Binding<String>) -> some View {
        TextField(example, text: text)
            .keyboardType(.URL)
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
    }

    private func save() {
        problem = client.change(desk.id, url: url, local: local, token: key)
        if problem == nil { dismiss() }
    }
}

/// Another computer joins the list, which is where this leads back to. The one in use stays in use.
struct AddComputerPage: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.settingsHome) private var home
    @State private var scanning = false
    @State private var added = false
    @State private var notACode = false

    var body: some View {
        Form {
            Section {
                if PairingScanner.isSupported {
                    Button { scanning = true } label: { SettingsLabel("Scan pairing code", systemImage: "qrcode.viewfinder", tint: .indigo) }
                        .tint(.primary)
                }
                NavigationLink {
                    ConnectionEntry(title: "Add a computer", url: "", token: "", done: home)
                } label: {
                    SettingsLabel("Enter address manually", systemImage: "keyboard", tint: .gray)
                }
            } footer: {
                Text(.init(notACode ? PairingSheet.notACode : "Run `vision serve` on the computer: it shows a pairing code, and its address and access key."))
                    .foregroundStyle(notACode ? AnyShapeStyle(.red) : AnyShapeStyle(.secondary))
            }
        }
        .navigationTitle("Add a computer")
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $scanning, onDismiss: { if added { home() } }) {   // (the camera goes first)
            PairingSheet(isPresented: $scanning) { payload in
                added = client.add(with: payload) != nil
                notACode = !added
            }
        }
    }
}

/// The camera, full screen in its own sheet, reading a `vision serve` pairing code.
struct PairingSheet: View {
    static let notACode = "That isn't a Vision pairing code. Scan the one `vision serve` shows."

    @Binding var isPresented: Bool
    let onScan: (String) -> Void

    var body: some View {
        PairingScanner { payload in
            isPresented = false
            onScan(payload)
        }
        .ignoresSafeArea()
        // A pull-down chevron instead of a close button: the sheet swipes away, this says so.
        .overlay(alignment: .top) {
            Button { isPresented = false } label: {
                Image(systemName: "chevron.compact.down")
                    .font(.system(size: 34, weight: .semibold))
                    .foregroundStyle(.white.opacity(0.9))
                    .shadow(color: .black.opacity(0.4), radius: 4)
                    .frame(width: 80, height: 44)
                    .contentShape(Rectangle())
            }
            .padding(.top, 8)
            .accessibilityLabel("Close")
        }
    }
}

/// Address and access key typed by hand, on their own page. Saving adds it to the list and closes the page; only the first one connects.
struct ConnectionEntry: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.dismiss) private var dismiss
    let title: String
    @State var url: String
    @State var token: String
    /// Where saving leads; nil: back.
    var done: (() -> Void)?

    var body: some View {
        Form {
            Section {
                TextField("https://vision.example.com", text: $url)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
            } header: {
                Text("Address")
            }
            Section {
                // A plain field on purpose: any SecureField makes iOS offer Passwords and ask to save a login.
                TextField("Access key", text: $token)
                    .fontDesign(.monospaced)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
            } header: {
                Text("Access key")
            }
            Section {
                Button("Save") {
                    client.save(url: url, token: token)
                    if let done { done() } else { dismiss() }
                }
                .disabled(url.trimmingCharacters(in: .whitespaces).isEmpty || token.isEmpty)
            }
        }
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
    }
}
