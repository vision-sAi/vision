import Foundation
import SwiftUI

// Every paired computer side by side: how each can be reached, what it last said of itself, and its settings, asked of
// that computer itself. None of it needs the computer to be the one the app is connected to.

/// How a paired computer can be reached, as far as this phone knows.
enum Reach: Equatable {
    case online, connecting, offline
    /// It answers, and doesn't take this phone's key.
    case refused

    var isAway: Bool { self == .offline || self == .refused }
}

/// What a computer said of itself the last time it was looked at (GET /health, or hello from the one in use).
struct ComputerLook: Equatable {
    var reach = Reach.connecting
    var version: String?
    /// "laptop", "desktop" or "server"; "" from a Vision before it said.
    var kind = ""
    var protocolNumber: Int?
    /// What to run there to update it, when a newer Vision is out.
    var update: String?
    /// Updating it from here; nil where it can't be.
    var serverUpdate: ServerUpdate?
    /// The voice switch; nil from a Vision without one.
    var voiceOn: Bool?
    var voiceWarm: Bool?
    var canSetUpVoice = false
    /// What it runs for speech; nil until asked, or from an older Vision.
    var status: ServerStatus?
    var conductor: ConductorState?
    /// Why it couldn't be reached, in words.
    var why: String?

    mutating func take(_ said: [String: Any]) {
        version = said["version"] as? String
        kind = said["kind"] as? String ?? ""
        protocolNumber = said["protocol"] as? Int
        update = said["update"] as? String
        serverUpdate = ServerUpdate(said["server_update"])
        voiceOn = said["voice_on"] as? Bool
        voiceWarm = said["voice_warm"] as? Bool
        canSetUpVoice = said["voice_setup"] as? Bool ?? false
        conductor = ConductorState.from(said["conductor"])
        // (hello leaves it out: what was known of it stands.)
        if let raw = said["status"] as? [String: Any], let data = try? JSONSerialization.data(withJSONObject: raw) {
            status = try? JSONDecoder().decode(ServerStatus.self, from: data)
        }
    }

    var staleness: Staleness? { Staleness(protocol: protocolNumber, update: update, appProtocol: VisionClient.protocolVersion) }

    /// What is worth keeping for when it can't be reached: what it is, and its chats as rows, none of them at work.
    static func kept(_ said: [String: Any]) -> [String: Any] {
        var out = said.filter { ["version", "protocol", "kind", "voice_on", "voice_warm"].contains($0.key) }
        out["chats"] = (said["chats"] as? [[String: Any]] ?? []).map(row)
        return out
    }

    static func row(_ chat: [String: Any]) -> [String: Any] {
        let keys: Set<String> = ["chat", "source", "title", "provider", "model", "model_id", "effort", "mode", "folder", "scheduled",
                                 "project", "pinned", "conductor", "created", "updated"]
        return chat.filter { keys.contains($0.key) }
    }
}

/// The chat picked while the computer it lives on is off: a page says so in its place, and it opens by itself once that
/// computer is back.
struct AwayChat: Equatable {
    let chat: String
    let machine: UUID
    let title: String
}

/// How computers are drawn and spoken of.
enum ComputerWords {
    /// The symbol for its kind; a Vision that doesn't say is drawn by its name.
    static func symbol(kind: String, name: String) -> String {
        switch kind {
        case "laptop": return "laptopcomputer"
        case "server": return "server.rack"
        case "desktop": return "desktopcomputer"
        default:
            let n = name.lowercased()
            if n.contains("laptop") || n.contains("book") { return "laptopcomputer" }
            if n.contains("mac") { return "macmini" }
            return "desktopcomputer"
        }
    }

    /// Why a chat of its can't be read now.
    static func away(_ name: String, _ reach: Reach) -> String {
        reach == .refused ? "\(name) needs pairing again" : "\(name) is offline"
    }

    /// "today at 7:49 PM", "yesterday at 9:12 AM", "on Dec 2".
    static func when(_ date: Date, calendar: Calendar = .current) -> String {
        let time = date.formatted(date: .omitted, time: .shortened)
        if calendar.isDateInToday(date) { return "today at \(time)" }
        if calendar.isDateInYesterday(date) { return "yesterday at \(time)" }
        return "on " + date.formatted(.dateTime.day().month(.abbreviated))
    }
}

// MARK: - a computer's settings

/// One computer's settings as Settings shows them. Everything is asked of that computer itself, whichever the app is
/// connected to. Kept by the client, so a page opened again shows what it knew at once.
@MainActor
final class ComputerDesk: ObservableObject, Identifiable {
    let id: UUID
    private unowned let client: VisionClient

    @Published private(set) var defaults: ModelCatalogue?
    @Published private(set) var rate: Double?
    @Published private(set) var voices: VoiceCatalogue?
    @Published private(set) var setup: VoiceSetup?
    /// When the setup under way began, by this phone's clock.
    @Published private(set) var setupSince: Date?
    /// The voice went in while this app knew of it: its page stays for the sound check.
    @Published var justSetUp = false
    /// How many things it remembers, how many rules it has, and how many accounts: what their rows say.
    @Published private(set) var facts: Int?
    @Published private(set) var rules: Int?
    @Published private(set) var accounts: Int?
    @Published private(set) var coming: [ScheduledTask]?

    init(id: UUID, client: VisionClient) {
        self.id = id
        self.client = client
    }

    var saved: SavedConnection? { client.savedConnections.first { $0.id == id } }
    var name: String { saved?.name ?? "the computer" }
    var look: ComputerLook { client.look(of: id) }
    var reach: Reach { look.reach }
    var isInUse: Bool { client.currentConnection?.id == id }

    private func ask(_ path: String, query: [String: String] = [:], method: String = "GET", json: [String: Any]? = nil,
                     patience: TimeInterval = 20) async throws -> Data {
        try await client.ask(id, path, query: query, method: method, json: json, patience: patience)
    }

    private func ask<T: Decodable>(_ type: T.Type, _ path: String, query: [String: String] = [:], method: String = "GET",
                                   json: [String: Any]? = nil, patience: TimeInterval = 20) async throws -> T {
        try await JSONDecoder().decode(type, from: ask(path, query: query, method: method, json: json, patience: patience))
    }

    // MARK: reading it

    private var loading = false

    /// Everything its page shows. What can't be read keeps what was there.
    func load() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        await client.look(at: id)
        guard reach == .online else { return }
        async let defaults: Void = readDefaults()
        async let voice: Void = readVoice()
        async let counts: Void = readCounts()
        _ = await (defaults, voice, counts)
    }

    /// The same, then kept up to date for as long as its page is open.
    func follow() async {
        await load()
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(setup?.underway == true ? 1 : changing ? 3 : 10))
            guard !Task.isCancelled else { return }
            let was = reach
            await client.look(at: id)
            if setup?.underway == true { await readSetup() }
            if reach == .online, was != .online || defaults == nil { await load() }
        }
    }

    /// Something is on its way there: its voice loading, being set up, or an update going in.
    private var changing: Bool {
        let look = look
        return look.status?.isLoading == true || look.serverUpdate?.underway == true
    }

    private func readDefaults() async {
        guard let fresh = try? await ask(ModelCatalogue.self, "defaults") else { return }
        took(fresh)
    }

    private func readVoice() async {
        await readSetup()
        struct Rate: Decodable { let rate: Double }
        if let fresh = try? await ask(Rate.self, "voice/rate").rate { rate = fresh }
        if let fresh = try? await ask(VoiceCatalogue.self, "voice") { voices = fresh }
    }

    private func readCounts() async {
        async let memory = try? ask(MemoryPage.self, "memory")
        async let permissions = try? ask(Permissions.self, "permissions")
        async let list = try? ask(AccountList.self, "accounts")
        async let tasks = try? ask([ScheduledTask].self, "scheduled")
        if let page = await memory { took(page) }
        if let all = await permissions { rules = all.count }
        if let list = await list { took(list) }
        if let tasks = await tasks { coming = tasks }
    }

    private func took(_ page: MemoryPage) { facts = page.facts.count + page.topics.reduce(0) { $0 + $1.count } }
    private func took(_ list: AccountList) { accounts = list.providers.reduce(0) { $0 + $1.accounts.filter { $0.kind != "none" }.count } }

    /// The defaults for new chats as the computer has them. The new-chat screen follows the one in use.
    private func took(_ catalogue: ModelCatalogue, folder: Bool = false) {
        defaults = catalogue
        client.took(catalogue, of: id, folder: folder)
    }

    /// "Opus 5.6 High", for its row.
    var startsOn: String? {
        guard let defaults else { return nil }
        let model = defaults.tabs.lazy.flatMap(\.models).first { $0.id == defaults.current }?.label ?? defaults.current
        return defaults.effort.isEmpty ? model : "\(model) \(ModelPickerState.effortTitle(defaults.effort))"
    }

    // MARK: new chats

    func saveDefaults(model: String, effort: String) async throws {
        took(try await ask(ModelCatalogue.self, "defaults", method: "POST", json: ["model": model, "effort": effort]))
    }

    /// Where new chats start and in which mode ("" for the folder: the computer's own), for every app on that computer.
    func saveNewChats(folder: String? = nil, mode: String? = nil) async throws {
        var body: [String: Any] = [:]
        if let folder { body["workdir"] = folder }
        if let mode { body["mode"] = mode }
        took(try await ask(ModelCatalogue.self, "defaults", method: "POST", json: body), folder: folder != nil)
    }

    // MARK: voice

    private struct Switched: Decodable { let on: Bool }

    /// The voice switch: off unloads the voice and speech recognition there, freeing its GPU; on loads them again (in the
    /// background: its status says so).
    func setVoice(_ on: Bool) async throws {
        let now = try await ask(Switched.self, "voice/power", method: "POST", json: ["on": on]).on
        client.took(voiceOn: now, of: id)
        await client.look(at: id)
    }

    /// Keep voice loaded: on holds the voice and speech recognition in its GPU memory (loading them now); off loads them on
    /// use and unloads them after [voice] idle_unload_s.
    func setVoiceWarm(_ on: Bool) async throws {
        client.took(voiceWarm: try await ask(Switched.self, "voice/warm", method: "POST", json: ["on": on]).on, of: id)
    }

    /// Save a new speaking speed; the computer clamps it to 0.5 to 2.0 and answers with what it saved.
    func saveVoiceRate(_ value: Double) async throws {
        struct Rate: Decodable { let rate: Double }
        rate = try await ask(Rate.self, "voice/rate", method: "POST", json: ["rate": min(2.0, max(0.5, value))]).rate
    }

    /// Save a new voice; the computer speaks in it from the next reply on.
    func saveVoice(_ voice: String) async throws {
        voices = try await ask(VoiceCatalogue.self, "voice", method: "POST", json: ["voice": voice])
    }

    /// A voice to hear before choosing it: the clip it was made from, as a WAV.
    func voiceSample(_ voice: String) async throws -> Data {
        try await ask("voice/sample", query: ["voice": voice])
    }

    /// Words in the computer's own voice, as a WAV. Throws when the voice is off there (503) or can't load.
    func speak(_ words: String, wait: TimeInterval) async throws -> Data {
        try await ask("speak", method: "POST", json: ["text": words, "spoken": true], patience: wait)
    }

    func take(_ new: VoiceSetup) {
        if new.state == "ready", setup?.underway == true { justSetUp = true }
        if new.underway {
            let began = Date().addingTimeInterval(-(new.elapsed_s ?? 0))
            // The same one, a beat later: its clock stays put instead of twitching.
            if setupSince.map({ abs($0.timeIntervalSince(began)) > 3 }) ?? true { setupSince = began }
        } else if setupSince != nil {
            setupSince = nil
        }
        if setup != new { setup = new }
    }

    /// Whether the computer has its voice, or could have it. Nothing from a Vision that can't be asked.
    func readSetup() async {
        guard look.canSetUpVoice, let now = try? await ask(VoiceSetup.self, "voice/setup") else { return }
        take(now)
    }

    /// Set the voice up on the computer, as `vision voice setup` does there.
    func startVoiceSetup() async throws {
        justSetUp = false
        take(try await ask(VoiceSetup.self, "voice/setup", method: "POST"))
    }

    func stopVoiceSetup() async throws {
        _ = try await ask("voice/setup/stop", method: "POST")
        if !isInUse { await readSetup() }   // (the one in use says so itself, in a frame)
    }

    // MARK: updating it

    /// Update its Vision, as `vision upgrade` does there. It restarts by itself.
    func update() async throws {
        client.took(serverUpdate: ServerUpdate(try JSONSerialization.jsonObject(with: await ask("update", method: "POST"))), of: id)
    }

    // MARK: memory

    /// The core's facts and the list of topic files, or one topic's facts with `topic`.
    func fetchMemory(topic: String = "") async throws -> MemoryPage {
        let page = try await ask(MemoryPage.self, "memory", query: topic.isEmpty ? [:] : ["topic": topic])
        if topic.isEmpty { took(page) }
        return page
    }

    /// Every fact, in every file, that holds those words.
    func searchMemory(_ words: String) async throws -> [MemoryFact] {
        try await ask(MemoryPage.self, "memory", query: ["q": words]).facts
    }

    /// Reword one fact in place; it keeps its date.
    func reword(_ fact: MemoryFact, to text: String, topic: String) async throws {
        _ = try await ask("memory/edit", method: "POST", json: ["line": fact.line, "text": text, "topic": topic])
    }

    func remember(_ fact: String, topic: String = "") async throws {
        _ = try await ask("memory", method: "POST", json: ["fact": fact, "topic": topic])
    }

    func forget(_ fact: MemoryFact, topic: String) async throws {
        _ = try await ask("memory/forget", method: "POST", json: ["line": fact.line, "topic": topic])
    }

    // MARK: permissions

    func fetchPermissions() async throws -> Permissions {
        let all = try await ask(Permissions.self, "permissions")
        rules = all.count
        return all
    }

    /// Change the rules: each list given replaces that list. Answers with all of them as saved.
    func savePermissions(_ change: [String: Any]) async throws -> Permissions {
        let all = try await ask(Permissions.self, "permissions", method: "POST", json: change)
        rules = all.count
        return all
    }

    // MARK: accounts

    func fetchAccounts() async throws -> AccountList {
        let list = try await ask(AccountList.self, "accounts")
        took(list)
        return list
    }

    /// New chats on `provider` start on this account; open chats keep their own.
    func setDefaultAccount(_ account: String, of provider: String) async throws -> AccountList {
        let list = try await ask(AccountList.self, "accounts/default", method: "POST", json: ["provider": provider, "account": account])
        took(list)
        return list
    }

    func removeAccount(_ account: String, of provider: String) async throws -> AccountList {
        let list = try await ask(AccountList.self, "accounts/remove", method: "POST", json: ["provider": provider, "account": account])
        took(list)
        return list
    }

    /// Save a pasted API key where its prefix says it belongs; answers with what to say of it.
    func addKey(_ key: String) async throws -> String {
        struct Added: Decodable { let label: String?; let endpoint: Bool? }
        let added = try await ask(Added.self, "accounts/key", method: "POST", json: ["key": key], patience: 60)
        let name = added.label ?? "API"
        return added.endpoint == true ? "\(name) added: its models are in the model sheet." : "\(name) key added."
    }

    /// One account's session, read now: for a row with no figure, or an old one.
    func accountSession(_ account: String, of provider: String) async -> BrainAccount.Session? {
        guard let report = try? await ask(UsageReport.self, "usage", query: ["provider": provider, "account": account, "wait": "true"], patience: 60),
              let window = report.providers.first?.windows.first else { return nil }
        return .init(usedPercent: window.usedPercent, resetsAt: window.resetsAt, at: Date().timeIntervalSince1970)
    }

    // MARK: coming up

    @discardableResult
    func fetchScheduled() async throws -> [ScheduledTask] {
        let tasks = try await ask([ScheduledTask].self, "scheduled")
        coming = tasks
        return tasks
    }

    func saveScheduled(_ task: ScheduledTask) async throws {
        _ = try await ask("scheduled", method: "POST", json: task.body)
        _ = try? await fetchScheduled()
    }

    func deleteScheduled(_ task: String) async throws {
        _ = try await ask("scheduled/\(task)", method: "DELETE")
        coming?.removeAll { $0.id == task }
    }

    /// Run a task now. The computer opens a chat for it, which comes up here.
    func runScheduled(_ task: String) async throws {
        let data = try await ask("scheduled/\(task)/run", method: "POST")
        guard let chat = (try? JSONDecoder().decode([String: String].self, from: data))?["chat"] else { return }
        try? await Task.sleep(for: .milliseconds(300))   // its `chat` frame is on the way
        client.open(chat: chat, on: id)
    }
}
