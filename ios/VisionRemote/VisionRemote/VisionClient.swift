import AVFoundation
import Combine
import Foundation
import UIKit
import UniformTypeIdentifiers
import UserNotifications
import WidgetKit

/// A Vision this phone has paired with. Its access key lives in the keychain under "token.<id>".
struct SavedConnection: Codable, Identifiable, Equatable {
    let id: UUID
    var url: String
    var name: String
    /// Its address on the computer's Wi-Fi, when `url` is another (Tailscale, a tunnel): tried when `url`
    /// doesn't answer, say at home with Tailscale off. From the pairing code; nil for older ones.
    var local: String?
    /// The computer's own id (hello's and the pairing code's `machine`): a notification names it, so a tap opens the
    /// chat on the right computer. Nil until that computer is reached, or from a Vision before it.
    var machine: String?

    /// Its addresses as URLs: the main one, then its Wi-Fi one.
    var bases: [URL] {
        [url, local].compactMap { $0.flatMap(VisionClient.normalize).flatMap(URL.init(string:)) }
            .reduce(into: []) { if !$0.contains($1) { $0.append($1) } }
    }
}

/// The phone's end of `vision serve`: one WebSocket for the conversation, plain HTTPS for speech and lists.
@MainActor
final class VisionClient: ObservableObject {
    /// The app's one client, for AppDelegate's notification callbacks (they arrive outside SwiftUI).
    static weak var shared: VisionClient?

    enum Connection: Equatable {
        case offline, connecting, online
        case failed(String)
    }

    // MARK: settings (persisted)
    @Published var serverURL: String { didSet { UserDefaults.standard.set(serverURL, forKey: "serverURL"); sharePairing() } }
    @Published var token: String { didSet { Keychain.set(token, for: "token"); sharePairing() } }
    /// Every Vision paired so far, in the order they were added; the one in use is among them.
    /// A computer was added beside another just now: Addresses asks whether one Conductor should work on them all.
    @Published var addedComputer = false
    @Published private(set) var savedConnections: [SavedConnection] = [] {
        didSet {
            UserDefaults.standard.set(try? JSONEncoder().encode(savedConnections), forKey: "savedConnections")
            sharePairing()   // the Wi-Fi address may have come or gone
        }
    }

    // MARK: live state
    @Published private(set) var connection: Connection = .offline {
        didSet {
            if oldValue == .online, connection != .online {
                if let id = currentConnection?.id { lastSeen[id] = Date() }
                keepLooks()
            }
            followConnection()
        }
    }
    /// Why Vision can't be reached, worked out while the app keeps trying: nil while it connects normally.
    /// The socket alone can't say (a phone on the wrong Wi-Fi waits out its 60 s timeout, over and over).
    @Published private(set) var trouble: String?
    /// Every chat the machine has open, oldest first; each runs on its own.
    @Published private(set) var chats: [ChatInfo] = []
    /// The machine's projects, latest activity first (none from a Vision older than projects).
    @Published private(set) var projects: [ProjectInfo] = []
    /// Each project's threads, oldest first, by project id: fetched when its chat opens, kept live by `thread` frames.
    @Published private(set) var threads: [String: [ProjectThread]] = [:]
    /// Projects whose whole thread list has been fetched since the socket last came up; for the rest, a
    /// `thread` frame alone is only part of the list, so their counts come from the project.
    private var threadsLoaded: Set<String> = []
    /// A project thread to put on screen once its project's chat is (a tapped notification): ThreadStrip opens
    /// the project with that thread on top, then clears it.
    @Published var shownThread: ShownThread?
    struct ShownThread: Equatable {
        let project: String
        let thread: String
    }
    @Published private(set) var transcripts: [String: [Message]] = [:]
    @Published private(set) var activeChatID: String? { didSet { UserDefaults.standard.set(activeChatID, forKey: "activeChatID") } }
    @Published var pendingQuestions: QuestionForm?
    /// Subscription usage, fetched when the app connects and every `usageInterval` after while it is open,
    /// so the Usage sheet opens on it straight away.
    @Published private(set) var usage: UsageReport?
    @Published private(set) var usageFetchedAt: Date?
    private var usageSeenAt: [String: Date] = [:]
    private var usageReads = Set<String>()
    private var lastLiveUsage: [String: Date] = [:]
    @Published private(set) var usageRefreshing = false
    @Published private(set) var usageError: String?
    /// Providers whose last read failed, and why. Tried again soon (keepUsageFresh).
    @Published private(set) var usageFailed: [String: String] = [:]
    /// The providers the computer reads usage for: each has a card, read yet or not.
    var usageProviders: [String] {
        let names = providers.filter { $0.has_usage == true }.map(\.name)
        return names.isEmpty ? ["claude", "codex", "grok"] : names
    }
    static let usageInterval: TimeInterval = 5 * 60
    private var usageTask: Task<Void, Never>?
    @Published var toast: String?
    /// What this app needs from the server and the server from it, as one number: the server's
    /// PROTOCOL (vision/server.py). Raise both in the change that makes one side need something new.
    nonisolated static let protocolVersion = 1
    /// What each paired computer last said of itself (Computers.swift), by its saved id. Of the one in use, `look(of:)`.
    @Published private(set) var looks: [UUID: ComputerLook] = [:]
    /// When each last answered.
    private(set) var lastSeen: [UUID: Date] = [:]
    /// What is kept of each for when it can't be reached, across launches: what it is and its chats as rows. The rows of
    /// the one in use are gathered beside, as its chats change.
    private var kept: [UUID: [String: Any]] = [:]
    private var keptRows: [String: [String: Any]] = [:]
    /// The address each other computer answered on last: the one to ask first.
    private var answersAt: [UUID: URL] = [:]
    private var desks: [UUID: ComputerDesk] = [:]
    /// The chats of the computer in use as they were last time, until it has said hello.
    @Published private(set) var standIns: [ChatInfo] = []
    /// A chat picked on another computer that is off: said in its place until that computer is back.
    @Published private(set) var away: AwayChat? {
        didSet { if away == nil { awayTask?.cancel(); awayTask = nil } }
    }
    private var awayTask: Task<Void, Never>?
    /// The computer's Vision runs shell-mode commands (hello's "shell"): the composer offers `!` only then.
    @Published var canShell = false
    @Published var canGoal = false   // hello's "goal": a message `/goal …` keeps a chat working
    /// The computer's Vision cuts a reply up to read aloud (hello's "read_aloud"): the speaker button shows only then.
    @Published var canReadAloud = false
    /// The voice switch on the computer ([voice] enabled): off, nothing is loaded on its GPU for speech, so calls
    /// and spoken replies wait. `canSwitchVoice`: the computer's Vision has the switch (hello's "voice_on").
    @Published var voiceOn = true
    @Published var canSwitchVoice = false
    /// Keep voice loaded on the computer ([voice] keep_warm, hello's "voice_warm"): off, it loads the voice when
    /// needed and frees the GPU after a few idle minutes. nil: a Vision without the switch.
    @Published var voiceWarm: Bool?
    @Published var providers: [ProviderInfo] = []   // GET /providers, taken on connect; ProviderStyle draws from it
    @Published var editDraft: EditDraft?   // a message taken back to edit: the composer picks it up
    /// A sent message being reworded (its Edit): the next send goes, with the conversation before it, to a new chat.
    @Published private(set) var rewriting: Rewrite?
    struct Rewrite: Equatable {
        let chat: String
        let message: Message
    }
    /// The reworded message on its way: shown in its new chat as that opens.
    private var branching: (rewrite: Rewrite, earlier: [Message], message: Message)?
    /// The computer takes `compact` frames (hello's "compact"): the context gauge offers it only then.
    @Published private(set) var canCompact = false
    /// What the computer is loading for voice mode ("Loading speech recognition (turbo)…"), nil when it has it all.
    @Published private(set) var voiceLoading: String?
    /// The model and effort picked with no chat open: for the next chat alone, sent with its `new`.
    /// The saved default (Settings) is left alone.
    @Published private(set) var nextModel: String?
    @Published private(set) var nextEffort: String?
    /// The account picked for the next chat, by provider; one not here starts on its default.
    @Published private(set) var nextAccounts: [String: String] = [:]
    /// The account new chats start on, by provider, for the providers that can have several.
    @Published private(set) var startAccounts: [String: String] = [:]
    /// Providers with more than one account: their usage says whose it is.
    @Published private(set) var severalAccounts: Set<String> = []
    /// Bumped when the computer says an account was added, removed or made the default.
    @Published private(set) var accountsVersion = 0
    private var modelProviders: [String: String] = [:]   // model id → its provider, from the last catalogue
    private var startModel = ""                          // the model new chats start on
    private var ringKey: String?                         // whose usage the ring last followed
    /// A new chat being started here ("New chat", or a folder picked for one): the empty screen, with nothing
    /// opened on the machine until its first message is sent. So a tap that never gets a message leaves no
    /// empty chat behind on every device. `folder`: the one picked for it (nil: the folder last picked on
    /// this machine, else the machine's own).
    struct Draft: Equatable { var folder: String? }
    @Published private(set) var draft: Draft?
    /// The machine's own folder (where a chat opens when none is picked), fetched the first time it's needed.
    @Published private(set) var machineFolder: String?
    private var questionsByChat: [String: QuestionForm] = [:]
    /// Chats closed while this app ran: a late frame about one (its reply still winding down) can't bring it back.
    private var closedChats: Set<String> = []
    private var wantsNewChat = false
    /// The `new` on its way went to the remembered folder rather than one just picked: if the machine
    /// says it's gone, the folder is forgotten and the chat opens in the machine's own instead.
    private var newChatInLastFolder = false
    /// The folder just picked for the `new` on its way: remembered once the machine has opened the chat there.
    private var pickedFolder: String?
    /// A message typed with no chat open: sent into the chat the machine opens for it.
    private var pendingSend: (text: String, voice: Bool, images: [String], thumbnails: [UIImage])?
    /// Uploaded photos fetched back from the machine, by their path there.
    private var uploadCache = NSCache<NSString, UIImage>()
    /// Pictures replies show, fetched from the machine by their path there.
    private var replyImageCache = NSCache<NSString, UIImage>()
    /// Those pictures' sizes, kept across launches though the cache above only fits a few screenshots: a bubble
    /// holds its picture's exact room before it arrives, so a late picture never shoves the transcript.
    private var replyImageSizes: [String: CGSize] = [:]
    private var thumbCache = NSCache<NSString, UIImage>()
    private var loadingImages: Set<UUID> = []
    /// Bumped when the machine says the scheduled tasks changed (or one ran), so an open list refetches.
    @Published private(set) var scheduledVersion = 0

    // MARK: other computers (light links, at the end of this file)
    /// The open chats of every other paired computer, as rows the drawer lists beside this one's (ChatInfo.elsewhere).
    @Published private(set) var otherChats: [ChatInfo] = []
    /// What a long-pressed row of another computer's shows (its last turns, asked of that computer), by the row's id.
    @Published private(set) var otherTranscripts: [String: [Message]] = [:]
    /// The computer in use takes a chat carried on from another (hello's "continue"): Continue on… is offered only then.
    @Published private(set) var canContinue = false
    private var linksTask: Task<Void, Never>?
    /// A chat to open once the computer just switched to has said hello (another computer's row, or a notification).
    private var pendingHistory: String?
    /// Each other paired computer's conversations as they were when it was left, by its saved id: back in use, its
    /// chats are on screen at once (and drawn from the heights already measured) while their history is fetched anew.
    private var shelved: [UUID: [String: [Message]]] = [:]
    /// What a new chat was set to on each other computer when it was left (the model and effort picked for it, the
    /// folder it works in): back on it, the new-chat screen is as it was, at once.
    private var heldDrafts: [UUID: (model: String?, effort: String?, accounts: [String: String], folder: String?)] = [:]
    /// The chat opened from another computer's row, until its transcript is here: the screen says it is opening
    /// rather than showing an empty chat.
    @Published private(set) var landing: String?

    // MARK: phone chats (PhoneModels.swift)
    /// Chats with a model running on this iPhone: in `chats` and `transcripts` like the machine's (source "phone"),
    /// kept here and on disk, never sent to the machine.
    private var phoneRecords: [PhoneChatRecord] = []
    private var phoneReplies: [String: Task<Void, Never>] = [:]
    /// The phone model the draft on screen will open its chat with; nil: the draft opens one on the machine.
    @Published private(set) var phoneDraftModel: String?
    private var prefsResend: Task<Void, Never>?
    /// A voice call is on a phone chat: each sentence of its reply, to be read out (VoiceCall sets it).
    var phoneSay: ((String) -> Void)?
    /// The phone chat a call's first words just opened (the call began on its empty draft): the call goes with it.
    var callMovedTo: String?

    // MARK: Conductor (Conductor.swift; its requests are at the end of this file)
    /// Everything its views draw from, on an object of its own (see ConductorModel).
    let conductor = ConductorModel()
    /// Its chat on the computer in use; nil when that computer has no Conductor (an older Vision, or turned off).
    @Published private(set) var conductorChat: String?
    /// The question the composer is answering in words (a card's Something else): the next send goes to it.
    @Published private(set) var answering: ConductorItem?
    /// Each other computer's as it was when it was left, so its row is in place at once on the way back.
    private var heldConductors: [UUID: (state: ConductorState, chat: ChatInfo)] = [:]

    // The chat on screen: none while a new one is being drafted.
    var active: ChatInfo? { draft != nil ? nil : chats.first { $0.id == activeChatID } ?? lastChat }
    /// The chat to show when none was picked. Never Conductor's: it is always open, so it would come up each time the
    /// last of the others is closed.
    private var lastChat: ChatInfo? { chats.last { $0.id != conductorChat && !$0.conductor } }
    /// Conductor's chat is the one on screen.
    var onConductor: Bool { conductorChat != nil && active?.id == conductorChat }
    /// Where the chat the next message opens will work, with no chat on screen: the draft's folder, else the
    /// one last picked on this machine, else the machine's own. Home written as ~, like a chat's `folder`.
    var nextFolder: String? { (draft?.folder ?? lastFolder).map(homeAsTilde) ?? machineFolder }
    var messages: [Message] { active.flatMap { transcripts[$0.id] } ?? [] }
    /// The chat on screen runs on this iPhone, or the draft on screen will.
    var onPhone: Bool { active.map { $0.source == "phone" } ?? (draft != nil && phoneDraftModel != nil) }
    /// A message can go now: to the machine while it is connected, or to the phone's own model.
    var canTalk: Bool { onPhone || (connection == .online && active?.source != "phone") }
    var busy: Bool { active?.busy ?? false }
    /// The model itself is at work on a reply. A turn whose reply is finished stays `busy` while its agents run.
    var replying: Bool { busy && (active?.background.isEmpty ?? true) }
    /// The running turn's agents by chat, whichever bubble their rows were drawn in: a message sent mid-reply splits
    /// the reply, and leaves them up the page. Gone when the turn ends.
    @Published private(set) var liveAgents: [String: [AgentRow]] = [:]
    @Published private(set) var crewAgents: [String: [ChatCrewAgent]] = [:]
    var modelLabel: String { active?.model ?? "" }
    /// How full the active chat's context is, once its brain has reported a turn.
    var context: (tokens: Int, window: Int)? {
        guard let chat = active, let tokens = chat.contextTokens, let window = chat.contextWindow else { return nil }
        return (tokens, window)
    }
    var effort: String { active?.effort ?? "" }
    /// "auto" or "plan" for the chat on screen; "" with no chat open, or from an older Vision.
    var mode: String { active?.mode ?? "" }
    var sessionID: String? { active?.sessionID }
    var chatTitle: String { active.map { $0.title.isEmpty ? "New chat" : $0.title } ?? (draft != nil ? "New chat" : "Vision") }
    /// The project whose chat is on screen, if it is one's.
    var activeProject: ProjectInfo? {
        guard let id = active?.project, !id.isEmpty else { return nil }
        return projects.first { $0.id == id }
    }

    let player = AudioPlayer()
    /// The speaker button under a finished reply.
    let readAloud = ReadAloud()
    /// The live call owns speech playback while it is open.
    var stopCallSpeech: (() -> Void)?
    /// Live voice mode takes the spoken reply while it is up, so it can play through the engine that
    /// is cancelling the echo.  Nil the rest of the time: then `player` has it.
    var audioSink: ((Data) -> Void)?
    /// A live voice call is running in the chat on screen: typed messages go to its model.
    /// A typed turn queued behind another reply stays silent.
    @Published var inCall = false { didSet { syncVoiceMode() } }
    /// The computer takes `voice_mode` frames (hello's "voice_mode"), and what this connection last told it.
    private var canSayVoiceMode = false
    private var voiceModeSent = false

    /// Tell the computer whether voice mode is open here, so it keeps the voice loaded between the call's turns.
    private func syncVoiceMode() {
        guard canSayVoiceMode, socket != nil, inCall != voiceModeSent else { return }  // no socket: hello says it again
        voiceModeSent = inCall
        sendFrame(["type": "voice_mode", "on": inCall])
    }

    private let session = Proven.session   // takes a computer's own certificate at its HTTPS port, by its fingerprint
    private var takingOwnKey = false       // asking the computer for a key of this phone's own (takeOwnKey)
    private var socket: URLSessionWebSocketTask?
    private var provingTask: Task<Void, Never>?   // asking an http address to prove itself before the socket opens (openSocket)
    private var wantConnection = false
    private var reconnectAttempt = 0
    private var reconnectTask: Task<Void, Never>?
    private var diagnoseTask: Task<Void, Never>?
    private var pingTask: Task<Void, Never>?

    init() {
        serverURL = UserDefaults.standard.string(forKey: "serverURL") ?? ""
        // VISION_TOKEN in the environment pairs a simulator run without the QR (development only).
        token = Keychain.get("token") ?? ProcessInfo.processInfo.environment["VISION_TOKEN"] ?? ""
        activeChatID = UserDefaults.standard.string(forKey: "activeChatID")
        if let data = UserDefaults.standard.data(forKey: "savedConnections"),
           let saved = try? JSONDecoder().decode([SavedConnection].self, from: data) {
            savedConnections = saved
        }
        if let sizes = UserDefaults.standard.dictionary(forKey: "replyImageSizes") as? [String: [Double]] {
            replyImageSizes = sizes.compactMapValues { $0.count == 2 ? CGSize(width: $0[0], height: $0[1]) : nil }
        }
        loadPhoneChats()
        rememberCurrent()   // a phone paired before the saved list existed keeps its one
        loadLooks()
        sharePairing()      // a phone paired before the widgets existed hands them its pairing now
        VisionClient.shared = self
        readAloud.attach(self)
        #if DEBUG
        // Development: `--pair '{"url": …, "token": …}'` on launch pairs as a scanned code would (UI tests).
        if let i = CommandLine.arguments.firstIndex(of: "--pair"), i + 1 < CommandLine.arguments.count {
            pair(with: CommandLine.arguments[i + 1])
        }
        // `--also-pair '{"url": …, "token": …, "name": …}'`: another computer saved beside it, not switched to (UI tests).
        for (i, arg) in CommandLine.arguments.enumerated() where arg == "--also-pair" && i + 1 < CommandLine.arguments.count {
            guard let data = CommandLine.arguments[i + 1].data(using: .utf8),
                  let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                  let url = obj["url"] as? String, let tok = obj["token"] as? String else { continue }
            save(url: url, token: tok)
            if let name = obj["name"] as? String, let saved = savedConnections.first(where: { Self.sameServer($0.url, url) }) {
                rename(saved, to: name)
            }
            addedComputer = false   // it was there from the start, for all the test knows
        }
        // `--offer-linking`: Conductor's offer to work on another computer too is made again after it was put away (UI tests).
        if CommandLine.arguments.contains("--offer-linking") {
            for key in ["conductorOfferDone", "conductorOfferSeen"] { UserDefaults.standard.removeObject(forKey: key) }
        }
        #endif
        ThreadsLiveActivity.shared.watch { [weak self] kind, token, machine in self?.registerActivity(kind: kind, token: token, machine: machine) }
        CallRemote.stopSpeaking = { [weak self] in   // the spoken reply's stop, in the Dynamic Island
            if let stopCallSpeech = self?.stopCallSpeech { stopCallSpeech() }
            else if self?.readAloud.isReading == true { self?.player.stop() }   // a reply read back: no turn to cancel
            else { self?.cancel() }
        }
        for cache in [uploadCache, replyImageCache, thumbCache] {
            cache.countLimit = 30
            cache.totalCostLimit = 96 * 1024 * 1024
        }
    }

    private func cacheCost(_ image: UIImage) -> Int {
        guard let bitmap = image.cgImage else { return 1024 * 1024 }
        return bitmap.bytesPerRow * bitmap.height
    }

    var isConfigured: Bool { baseURL != nil && !token.isEmpty }

    var baseURL: URL? { Self.normalize(serverURL).flatMap(URL.init(string:)) }

    /// The address actually in use when it isn't `baseURL`: the saved Wi-Fi address that answered when the
    /// main one didn't (see followConnection). Kept until that stops answering in turn, or another Vision.
    private var route: URL?
    private var activeBase: URL? { route ?? baseURL }

    /// The Home Screen widgets ask the computer themselves (Glance.swift): they get the addresses and the key
    /// from here, through the keychain group the app shares with its extensions.
    private func sharePairing() {
        SharedPairing.save(isConfigured ? glancePairing : nil)
        var machines: [String: SharedPairing.Pairing] = [:]
        for saved in savedConnections {
            guard let machine = saved.machine, let key = Keychain.get("token.\(saved.id)"), !key.isEmpty else { continue }
            machines[machine] = .init(addresses: saved.bases.map(\.absoluteString), token: key)
        }
        SharedPairing.saveMachines(machines)
    }

    var glancePairing: SharedPairing.Pairing { .init(addresses: addresses.map(\.absoluteString), token: token) }

    /// The addresses this Vision answers on: the main one, then its Wi-Fi one if the pairing code had it.
    private var addresses: [URL] {
        let local = currentConnection?.local.flatMap(Self.normalize).flatMap(URL.init(string:))
        return [baseURL, local].compactMap { $0 }.reduce(into: []) { if !$0.contains($1) { $0.append($1) } }
    }

    nonisolated static func normalize(_ address: String) -> String? {
        var s = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty else { return nil }
        if !s.contains("://") { s = "https://" + s }
        while s.hasSuffix("/") { s.removeLast() }
        return s
    }

    private static func sameServer(_ a: String, _ b: String) -> Bool {
        guard let a = normalize(a), let b = normalize(b) else { return false }
        return a.lowercased() == b.lowercased()
    }

    // MARK: - saved connections

    /// The saved entry for the address in use.
    var currentConnection: SavedConnection? {
        savedConnections.first { Self.sameServer($0.url, serverURL) }
    }

    /// Keep the address in use in the saved list: a new one is added, a known one takes the new key.
    /// `name` is what the computer calls itself (the pairing code carries it); a new entry is listed
    /// under it, and a known one takes it only while it still shows its bare address.
    private func rememberCurrent(name: String? = nil) {
        guard isConfigured else { return }
        let host = baseURL?.host() ?? serverURL
        let name = name?.trimmingCharacters(in: .whitespacesAndNewlines)
        let given = (name?.isEmpty ?? true) ? nil : name
        if let i = savedConnections.firstIndex(where: { Self.sameServer($0.url, serverURL) }) {
            if let given, savedConnections[i].name == (URL(string: savedConnections[i].url)?.host() ?? savedConnections[i].url) {
                savedConnections[i].name = given
            }
            savedConnections[i].url = serverURL
            Keychain.set(token, for: "token.\(savedConnections[i].id)")
        } else {
            let saved = SavedConnection(id: UUID(), url: serverURL, name: given ?? host)
            Keychain.set(token, for: "token.\(saved.id)")
            if !savedConnections.isEmpty { addedComputer = true }
            savedConnections.append(saved)
        }
    }

    /// Point the app at an address and key, saving them. Another Vision's chats replace this one's.
    func use(url: String, token newToken: String, name: String? = nil) {
        let url = url.trimmingCharacters(in: .whitespacesAndNewlines)
        let otherServer = !Self.sameServer(url, serverURL)
        if otherServer { route = nil; pendingRemoteSession = nil; pendingFind = nil; away = nil; standIns = [] }
        guard otherServer || newToken != token else {
            rememberCurrent(name: name)
            if connection != .online { connect() }
            return
        }
        // One Conductor for both computers: its chat is there too, so it stays as it is, as over a dropped connection.
        let next = savedConnections.first { Self.sameServer($0.url, url) }
        let shared = otherServer && next.map(sharesConductor(with:)) ?? false
        // The computer left keeps this phone on its notifications (every paired one does) and its chats stay
        // listed, as another computer's, until the next look at it.
        if otherServer, let left = currentConnection {
            let kept = chats.filter { $0.source != "phone" && $0.project.isEmpty && !$0.conductor }.map { $0.elsewhere(on: left) }
            otherChats = otherChats.filter { $0.machine != left.id } + kept
        }
        if otherServer, let left = currentConnection {
            heldDrafts[left.id] = (nextModel, nextEffort, nextAccounts, machineFolder)
            if !shared, let state = conductor.state, let chat = chats.first(where: { $0.id == state.chat }) { heldConductors[left.id] = (state, chat) }
            shelved[left.id] = transcripts.filter { id, list in
                !list.isEmpty && !phoneRecords.contains { $0.id == id }
            }.mapValues { list in
                // A turn in flight is fetched whole on the way back: its half-written bubble doesn't wait there.
                Array(list.suffix(80)).filter { !$0.streaming && !$0.queued }
            }
        }
        let leftReach = currentConnection.map { reach(of: $0.id) }
        disconnect()
        if otherServer, let left = currentConnection, let leftReach {
            if !keptRows.isEmpty { kept[left.id]?["chats"] = Array(keptRows.values) }
            keptRows = [:]
            relook(left.id) { $0.reach = leftReach }   // until the first look at it from outside
        }
        serverURL = url
        token = newToken
        if otherServer {
            clearServerState(keepingConductor: shared)
            // (Conductor's chat is read again too: it may have gone on while the phone was between the two.)
            loadedHistory = loadedHistory.filter { id, _ in phoneRecords.contains { $0.id == id } }
            if shared { conductor.move(to: next?.machine) }
        }
        rememberCurrent(name: name)
        if otherServer, let now = currentConnection, let kept = shelved.removeValue(forKey: now.id) {
            transcripts.merge(kept) { mine, _ in mine }
        }
        if otherServer, let now = currentConnection, let held = heldDrafts.removeValue(forKey: now.id) {
            nextModel = held.model
            nextEffort = held.effort
            nextAccounts = held.accounts
            machineFolder = held.folder
        }
        if otherServer, let now = currentConnection, let held = heldConductors.removeValue(forKey: now.id), !shared {
            chats.append(held.chat)
            take(conductor: held.state)
        }
        if let now = currentConnection {
            // Its chats as last seen stand in until it says hello: the drawer keeps its rows where they were, and a
            // chat opened from one of them is on screen at once.
            if otherServer { chats += otherChats.filter { $0.machine == now.id }.map { $0.landed() } }
            otherChats.removeAll { $0.machine == now.id }
        }
        connect()
        if otherServer { Task { await refreshLinks() } }
    }

    /// Add an address and key to the saved list without switching to it; with nothing paired yet it is used straight away.
    /// `name` is what it calls itself, when the pairing code says.
    func save(url: String, token newToken: String, name: String? = nil) {
        let url = url.trimmingCharacters(in: .whitespacesAndNewlines)
        guard isConfigured, !Self.sameServer(url, serverURL) else { use(url: url, token: newToken, name: name); return }
        if let i = savedConnections.firstIndex(where: { Self.sameServer($0.url, url) }) {
            savedConnections[i].url = url
            Keychain.set(newToken, for: "token.\(savedConnections[i].id)")
        } else {
            let given = name?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            let saved = SavedConnection(id: UUID(), url: url, name: given.isEmpty ? URL(string: url)?.host() ?? url : given)
            Keychain.set(newToken, for: "token.\(saved.id)")
            savedConnections.append(saved)
            addedComputer = true
        }
        // The new one sends its notifications here too, and its chats join the list.
        if let hex = UserDefaults.standard.string(forKey: "pushToken") { registerPush(token: hex) }
        Task { await refreshLinks() }
    }

    func switchTo(_ saved: SavedConnection) {
        guard saved.id != currentConnection?.id else { return }
        pendingRemoteSession = nil
        use(url: saved.url, token: Keychain.get("token.\(saved.id)") ?? "")
    }

    func rename(_ saved: SavedConnection, to name: String) {
        guard let i = savedConnections.firstIndex(where: { $0.id == saved.id }) else { return }
        let name = name.trimmingCharacters(in: .whitespacesAndNewlines)
        savedConnections[i].name = name.isEmpty ? (URL(string: saved.url)?.host() ?? saved.url) : name
    }

    /// Delete a saved Vision; the one in use is unpaired.
    func remove(_ saved: SavedConnection) {
        if saved.id == currentConnection?.id {
            forget()
            // Another one takes over, so the rest stay a tap away.
            if let next = savedConnections.first(where: { reach(of: $0.id) == .online }) ?? savedConnections.first { switchTo(next) }
            return
        }
        unregisterPush(from: Self.normalize(saved.url).flatMap(URL.init(string:)), bearer: Keychain.get("token.\(saved.id)") ?? "")
        Keychain.delete("token.\(saved.id)")
        savedConnections.removeAll { $0.id == saved.id }
        shelved[saved.id] = nil
        heldDrafts[saved.id] = nil
        heldConductors[saved.id] = nil
        otherChats.removeAll { $0.machine == saved.id }
        if away?.machine == saved.id { away = nil }
        drop(saved.id)
    }

    /// Change how a paired computer is reached: its address, the one on its Wi-Fi ("" for none), and a new access key
    /// (nil keeps the one it has). Why not, when that can't be.
    func change(_ id: UUID, url: String, local: String, token newToken: String?) -> String? {
        guard let i = savedConnections.firstIndex(where: { $0.id == id }) else { return nil }
        let url = url.trimmingCharacters(in: .whitespacesAndNewlines), local = local.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let whole = Self.normalize(url), URL(string: whole)?.host() != nil else { return "That doesn't look like an address." }
        if let other = savedConnections.first(where: { $0.id != id && Self.sameServer($0.url, url) }) {
            return "\(other.name) is on that address already."
        }
        let inUse = id == currentConnection?.id
        let key = newToken.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.flatMap { $0.isEmpty ? nil : $0 }
        if let key { Keychain.set(key, for: "token.\(id)") }
        savedConnections[i].url = url
        savedConnections[i].local = local.isEmpty || Self.sameServer(local, url) ? nil : local
        answersAt[id] = nil
        if inUse {
            // The same computer under another address or key: its chats stay, and only the connection is made again.
            disconnect()
            route = nil
            serverURL = url
            if let key { token = key }
            connect()
        } else {
            sharePairing()
            Task { await look(at: id) }
        }
        return nil
    }

    /// Nothing is kept of a computer that was removed.
    private func drop(_ id: UUID) {
        looks[id] = nil
        lastSeen[id] = nil
        kept[id] = nil
        answersAt[id] = nil
        desks[id] = nil
        keepLooks()
    }

    /// The Conductor on screen is that computer's too. (One not reached since computers had ids goes by its name.)
    private func sharesConductor(with saved: SavedConnection) -> Bool {
        guard let state = conductor.state else { return false }
        return saved.machine.map { state.works(on: $0) } ?? state.computers.contains { $0.name == saved.name }
    }

    /// Everything that belongs to the Vision in use, dropped when the app points somewhere else. `keepingConductor`: the
    /// next computer has the same one, so its chat stays, and stays on screen.
    private func clearServerState(keepingConductor: Bool = false) {
        let kept = keepingConductor ? conductorChat : nil
        let onScreen = kept != nil && onConductor
        chats.removeAll { $0.source != "phone" && $0.id != kept }
        transcripts = transcripts.filter { id, _ in id == kept || phoneRecords.contains { $0.id == id } }
        draft = nil
        if !onScreen {
            activeChatID = nil
            pendingQuestions = nil
        }
        machineFolder = nil
        questionsByChat = questionsByChat.filter { $0.key == kept }
        nextModel = nil
        nextEffort = nil
        nextAccounts = [:]
        startAccounts = [:]
        severalAccounts = []
        modelProviders = [:]
        startModel = ""
        ringKey = nil
        rewriting = nil
        branching = nil
        canCompact = false
        voiceLoading = nil
        usage = nil
        usageFetchedAt = nil
        usageSeenAt = [:]
        usageReads.removeAll()
        lastLiveUsage.removeAll()
        usageRefreshing = false
        usageError = nil
        usageFailed = [:]
        liveAgents = liveAgents.filter { $0.key == kept }
        crewAgents = crewAgents.filter { $0.key == kept }
        if kept == nil { take(conductor: nil) }
        providers = []
        for cache in [uploadCache, replyImageCache, thumbCache] { cache.removeAllObjects() }
        replyImageSizes.removeAll()
        UserDefaults.standard.removeObject(forKey: "replyImageSizes")
    }

    /// A pairing code as `vision serve` prints it: {"url": "...", "token": "...", "name": "..."} (the name, the computer's
    /// own, is missing from an older Vision's code). `local`: the Wi-Fi address it also answers on, published through
    /// Tailscale or a tunnel; `machine`: which computer it is.
    private static func read(_ payload: String) -> (url: String, token: String, name: String?, local: String?, machine: String?)? {
        guard let data = payload.data(using: .utf8),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let url = obj["url"] as? String, let tok = obj["token"] as? String, !url.isEmpty, !tok.isEmpty
        else { return nil }
        let local = (obj["local"] as? String).flatMap { $0.isEmpty || sameServer($0, url) ? nil : $0 }
        return (url, tok, obj["name"] as? String, local, (obj["machine"] as? String).flatMap { $0.isEmpty ? nil : $0 })
    }

    /// Apply a scanned pairing code, and go on with that computer.
    @discardableResult
    func pair(with payload: String) -> Bool {
        guard let code = Self.read(payload) else { return false }
        use(url: code.url, token: code.token, name: code.name)
        if let i = savedConnections.firstIndex(where: { Self.sameServer($0.url, code.url) }) { note(code.local, code.machine, at: i) }
        return true
    }

    /// Add the computer a scanned pairing code is of, without leaving the one in use. One that is here already, by its id
    /// or an address, takes the code's address and key rather than being listed twice. Nil: that wasn't a pairing code.
    func add(with payload: String) -> UUID? {
        guard let code = Self.read(payload) else { return nil }
        let addresses = [code.url, code.local].compactMap { $0 }
        if let known = savedConnections.first(where: { saved in
            (code.machine != nil && saved.machine == code.machine)
                || [saved.url, saved.local].compactMap { $0 }.contains { mine in addresses.contains { Self.sameServer($0, mine) } }
        }) {
            _ = change(known.id, url: code.url, local: code.local ?? "", token: code.token)
            if let i = savedConnections.firstIndex(where: { $0.id == known.id }) { note(code.local, code.machine, at: i) }
            return known.id
        }
        save(url: code.url, token: code.token, name: code.name)
        guard let i = savedConnections.firstIndex(where: { Self.sameServer($0.url, code.url) }) else { return nil }
        note(code.local, code.machine, at: i)
        return savedConnections[i].id
    }

    /// A computer's own pairing code once more, for a new key or address. Why not, when it is another's or none at all.
    func pairAgain(_ id: UUID, with payload: String) -> String? {
        guard let code = Self.read(payload) else { return PairingSheet.notACode }
        guard let i = savedConnections.firstIndex(where: { $0.id == id }) else { return nil }
        if let machine = code.machine, let mine = savedConnections[i].machine, machine != mine {
            return "That is the code of another computer\(code.name.map { ", \($0)" } ?? "")."
        }
        if let problem = change(id, url: code.url, local: code.local ?? "", token: code.token) { return problem }
        note(code.local, code.machine, at: i)
        return nil
    }

    private func note(_ local: String?, _ machine: String?, at i: Int) {
        if savedConnections[i].local != local {
            savedConnections[i].local = local
            if savedConnections[i].id == currentConnection?.id { route = nil }
        }
        if let machine { savedConnections[i].machine = machine }
    }

    // MARK: - connection

    func connect() {
        guard isConfigured else { return }
        startLinks()   // the other paired computers' chats, for the drawer
        wantConnection = true
        reconnectAttempt = 0
        guard socket == nil else { return }
        openSocket()
    }

    /// Close the socket cleanly when iOS is about to suspend us, so the
    /// inevitable teardown isn't mistaken for a dropped connection.
    /// `wantConnection` stays true; `connect()` picks up again on `.active`.
    func suspend() {
        stopLinks()
        keepLooks()
        reconnectTask?.cancel()
        pingTask?.cancel()
        usageTask?.cancel()
        socket?.cancel(with: .goingAway, reason: nil)
        socket = nil
        connection = .offline
    }

    /// Unpair: drop the connection and forget its address and token. The chats live on the machine,
    /// so pairing again brings them back.
    func forget() {
        unregisterPush(from: activeBase, bearer: token)
        disconnect()
        route = nil
        if let saved = currentConnection {
            Keychain.delete("token.\(saved.id)")
            savedConnections.removeAll { $0.id == saved.id }
            drop(saved.id)
        }
        keptRows = [:]
        standIns = []
        serverURL = ""
        token = ""
        clearServerState()
    }

    func disconnect() {
        wantConnection = false
        reconnectTask?.cancel()
        pingTask?.cancel()
        usageTask?.cancel()
        socket?.cancel(with: .normalClosure, reason: nil)
        socket = nil
        pendingSend = nil
        connection = .offline
    }

    private var socketURL: URL? {
        guard let base = activeBase, var parts = URLComponents(url: base, resolvingAgainstBaseURL: false) else { return nil }
        parts.scheme = base.scheme == "http" ? "ws" : "wss"
        parts.path = base.path + "/ws"
        return parts.url
    }

    /// `routed`: where the socket really goes, when that was just asked (below).
    private func openSocket(routed: URL? = nil) {
        guard let url = socketURL else { return }
        connection = .connecting
        guard let routed = routed ?? Proven.known(url, token: token) else {
            // Not HTTPS, and not proved lately to be the paired computer: asked first, and the key is sent only on a yes,
            // to that computer's own HTTPS port. On a no it stays "connecting", where followConnection looks for another
            // address and says what is wrong.
            let key = token
            provingTask?.cancel()
            provingTask = Task { [weak self] in
                let way = await Proven.route(url, token: key)
                guard let self, !Task.isCancelled, self.wantConnection, self.socket == nil, self.socketURL == url, self.token == key else { return }
                if let way { self.openSocket(routed: way) } else { self.scheduleReconnect() }
            }
            return
        }
        var request = URLRequest(url: routed)
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        request.timeoutInterval = 60
        let task = session.webSocketTask(with: request)
        socket = task
        task.resume()
        receive(on: task)
        startPinging(task)
    }

    private func receive(on task: URLSessionWebSocketTask) {
        task.receive { [weak self] result in
            Task { @MainActor in
                guard let self, self.socket === task else { return }
                switch result {
                case .success(let message):
                    if case .string(let text) = message, let data = text.data(using: .utf8),
                       let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                        self.handle(obj)
                    }
                    self.receive(on: task)
                case .failure(let error):
                    self.socketDropped(task, error)
                }
            }
        }
    }

    private func startPinging(_ task: URLSessionWebSocketTask) {
        pingTask?.cancel()
        pingTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(20))
                guard let self, self.socket === task else { return }
                task.sendPing { error in
                    if let error {
                        Task { @MainActor in self.socketDropped(task, error) }
                    }
                }
            }
        }
    }

    private func socketDropped(_ task: URLSessionWebSocketTask, _ error: Error) {
        guard socket === task else { return }
        socket = nil
        pingTask?.cancel()
        for chat in chats where chat.busy {
            withStreaming(chat.id) { $0.status = "connection lost — Vision carries on; reconnecting…" }
        }
        let reason = task.closeReason.map { String(decoding: $0, as: UTF8.self) }
        if task.closeCode.rawValue == 4401 || reason == "bad token" {
            connection = .failed("The access key was rejected — pair again in Settings")
            wantConnection = false
            return
        }
        connection = wantConnection ? .connecting : .offline
        scheduleReconnect()
    }

    /// Still connecting after a few seconds: look at the server directly, with a short timeout, and say why
    /// it isn't answering; again every little while until it connects. Anything but connecting ends it.
    private func followConnection() {
        guard connection == .connecting else {
            diagnoseTask?.cancel()
            diagnoseTask = nil
            trouble = nil
            return
        }
        guard diagnoseTask == nil else { return }
        diagnoseTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(8))
            while !Task.isCancelled {
                guard let self, self.connection == .connecting else { return }
                var why = await self.reachProblem(self.activeBase)
                if why != nil, let other = await self.answeringAddress() {
                    self.reroute(to: other)   // e.g. home with Tailscale off: its Wi-Fi address answers
                    why = nil
                }
                guard !Task.isCancelled, self.connection == .connecting else { return }
                self.trouble = why
                try? await Task.sleep(for: .seconds(15))
            }
        }
    }

    /// One quick request to the server at `base`: nil if it answers (the socket is about to make it), else what's wrong.
    private func reachProblem(_ base: URL?) async -> String? {
        guard var req = try? request("health", base: base) else { return nil }
        req.timeoutInterval = 6
        do {
            _ = try await perform(req)
            return nil
        } catch {
            return Self.reachAdvice(error, host: base?.host())
        }
    }

    /// Another of this Vision's addresses that answers right now, if any.
    private func answeringAddress() async -> URL? {
        for address in addresses where address != activeBase {
            if await reachProblem(address) == nil { return address }
        }
        return nil
    }

    /// Talk to this Vision at `address` from now on, starting a fresh socket there straight away.
    private func reroute(to address: URL) {
        route = address == baseURL ? nil : address
        reconnectTask?.cancel()
        pingTask?.cancel()
        socket?.cancel(with: .goingAway, reason: nil)
        socket = nil
        openSocket()
    }

    /// The usual explanation, plus, for a home-network address the phone can't reach, why that is.
    static func reachAdvice(_ error: Error, host: String?) -> String {
        let why = SettingsView.explain(error)
        let unreachable: Set<URLError.Code> = [.cannotConnectToHost, .timedOut, .networkConnectionLost, .cannotFindHost]
        guard let host, isHomeNetwork(host), let code = (error as? URLError)?.code, unreachable.contains(code) else {
            return why
        }
        return why + " \(host) is a home-network address, so the phone has to be on the same Wi-Fi as that computer."
            + " To reach Vision from anywhere, set up Tailscale on both (see Remote in Vision's README)."
    }

    /// A private network address (10.x, 172.16-31.x, 192.168.x, 169.254.x, fd00::/8, fe80::/10) or a .local name.
    static func isHomeNetwork(_ host: String) -> Bool {
        let h = host.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        if h.hasSuffix(".local") { return true }
        if h.contains(":") { return h.hasPrefix("fd") || h.hasPrefix("fe8") || h.hasPrefix("fe9") || h.hasPrefix("fea") || h.hasPrefix("feb") }
        let parts = h.split(separator: ".").compactMap { Int($0) }
        guard parts.count == 4 else { return false }
        switch (parts[0], parts[1]) {
        case (10, _), (192, 168), (169, 254): return true
        case (172, 16...31): return true
        default: return false
        }
    }

    private func scheduleReconnect() {
        guard wantConnection else { return }
        reconnectTask?.cancel()
        let delay = min(15.0, pow(2.0, Double(reconnectAttempt)))
        reconnectAttempt += 1
        reconnectTask = Task { [weak self] in
            try? await Task.sleep(for: .seconds(delay))
            guard let self, !Task.isCancelled, self.wantConnection, self.socket == nil else { return }
            self.openSocket()
        }
    }

    // MARK: - outgoing frames

    private func sendFrame(_ obj: [String: Any]) {
        guard let socket, let data = try? JSONSerialization.data(withJSONObject: obj), let text = String(data: data, encoding: .utf8) else {
            toast = "Not connected to Vision"
            return
        }
        socket.send(.string(text)) { [weak self] error in
            if let error {
                Task { @MainActor in self?.socketDropped(socket, error) }
            }
        }
    }

    private func sendFrame(_ obj: [String: Any], chat: String?) {
        var obj = obj
        if let chat { obj["chat"] = chat }
        sendFrame(obj)
    }

    /// `voice` (spoken) and a call being up (`talk`) select the conversational model; playback alone
    /// never changes input routing.
    func send(_ text: String, voice: Bool = false, images: [String] = [], thumbnails: [UIImage] = [], now: Bool = false) {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty || !images.isEmpty else { return }
        if text.lowercased() == "/restart" && images.isEmpty {
            // Not a message: the machine restarts Vision once every reply has finished (a toast says so).
            sendFrame(["type": "restart"])
            return
        }
        if let chat = active, chat.source == "phone" {
            sendPhone(text, in: chat.id, voice: voice)
            return
        }
        if active == nil, let model = phoneDraftModel {
            sendPhone(text, in: openPhoneChat(model: model), voice: voice)
            return
        }
        guard let chat = active else {
            // Nothing open (a draft, or the last chat was closed): this first message opens one.
            pendingSend = (text, voice, images, thumbnails)
            openChat(in: draft?.folder)
            return
        }
        // A message sent during a reply is queued by the machine.  Keep current speech playing;
        // stopping it here would make a follow-up look like an interruption.
        if !chat.busy { player.stop() }
        // `images` carries every uploaded path; photos and videos get thumbnails, other files are chips.
        var message = Message(role: .user, text: text, images: thumbnails,
                              imagePaths: images.filter(Message.isMedia),
                              files: images.filter { !Message.isMedia($0) })
        // Sent mid-reply it waits for that reply to end (Send now puts it in straight away); a `start`
        // or `steered` frame takes the mark off.
        message.queued = chat.busy
        message.attached = images
        transcripts[chat.id, default: []].append(message)
        // A typed follow-up queued during a call waits for its turn in text; only the call speaks.
        let speak = voice || (inCall && !message.queued)
        var frame: [String: Any] = ["type": "message", "text": text, "speak": speak, "voice": voice, "talk": inCall]
        if !images.isEmpty { frame["images"] = images }
        if now { frame["now"] = true }
        sendFrame(frame, chat: chat.id)
    }

    /// A queued message out of the queue, here and on the machine; `edit` puts its text back in the composer.
    func unqueue(_ message: Message, edit: Bool = false) {
        guard message.queued, let chat = active else { return }
        var frame: [String: Any] = ["type": "unqueue", "text": message.text]
        let paths = message.attached.isEmpty ? message.imagePaths + message.files : message.attached
        if !paths.isEmpty { frame["images"] = paths }
        if edit { frame["keep"] = true }  // its uploads come back with it, so the machine keeps them
        sendFrame(frame, chat: chat.id)
        leftQueue[chat.id, default: []].append(message)
        transcripts[chat.id]?.removeAll { $0.id == message.id }
        if edit { editDraft = EditDraft(text: message.text, attachments: reattach(message, paths: paths)) }
    }

    // MARK: a sent message again

    /// Whether one of your sent messages can be reworded: a chat on the computer, not one on this phone, a scout's or
    /// Conductor's (there is only one of it, so nothing can carry on from the middle in a new chat).
    var canRewrite: Bool {
        connection == .online && !onConductor && active.map { $0.source != "phone" && $0.project.isEmpty } ?? false
    }

    /// Edit on a sent message: its words go to the composer, and the next send opens a new chat from there.
    func rewrite(_ message: Message) {
        guard canRewrite, let chat = active else { return }
        rewriting = Rewrite(chat: chat.id, message: message)
        let paths = message.attached.isEmpty ? message.imagePaths + message.files : message.attached
        editDraft = EditDraft(text: message.text, attachments: reattach(message, paths: paths))
    }

    func cancelRewrite() { rewriting = nil }

    /// Send the reworded message: a new chat with this one's conversation up to it; this one stays as it was.
    /// The machine finds the message by its row in its own history and its exact words there, so those are asked for.
    func resend(_ text: String, images: [String] = [], thumbnails: [UIImage] = []) async {
        guard let rewrite = rewriting else { return }
        rewriting = nil
        var message = Message(role: .user, text: text, images: thumbnails, imagePaths: images.filter(Message.isMedia),
                              files: images.filter { !Message.isMedia($0) })
        message.attached = images
        let list = (transcripts[rewrite.chat] ?? []).filter { !$0.queued }
        let place = list.firstIndex { $0.id == rewrite.message.id }
        // How many of your messages from the end it is: the same words may have been sent twice.
        let after = place.map { list[($0 + 1)...].filter { $0.sameTurn(as: rewrite.message) }.count } ?? 0
        do {
            let data = try await perform(request("history", query: ["limit": "200", "chat": rewrite.chat]))
            let rows = try JSONDecoder().decode([HistoryItem].self, from: data)
            let same = rows.indices.filter { rows[$0].role == "user" && Message.fromServer(role: .user, text: rows[$0].text).sameTurn(as: rewrite.message) }
            guard let at = same.dropLast(min(after, max(0, same.count - 1))).last else {
                toast = "That message is no longer in this chat."
                rewriting = rewrite
                editDraft = EditDraft(text: text, attachments: reattach(message, paths: images))
                return
            }
            branching = (rewrite, place.map { Array(list[..<$0]) } ?? [], message)
            var frame: [String: Any] = ["type": "branch", "at": at, "was": rows[at].text, "text": text]
            if !images.isEmpty { frame["images"] = images }
            sendFrame(frame, chat: rewrite.chat)
        } catch {
            toast = "Couldn't send it: \(SettingsView.explain(error))"
            rewriting = rewrite
            editDraft = EditDraft(text: text, attachments: reattach(message, paths: images))
        }
    }

    /// Retry under a reply: the message it answered, sent again in the same chat.
    func retry(_ reply: Message) {
        guard canTalk else { return }
        guard !busy else { toast = replying ? "Vision is still replying." : "Its agents are still working."; return }
        let list = messages
        let end = list.firstIndex { $0.id == reply.id } ?? list.endIndex
        guard let asked = list[..<end].last(where: { $0.role == .user }) else { return }
        send(asked.text, images: asked.attached.isEmpty ? asked.imagePaths + asked.files : asked.attached, thumbnails: asked.images)
    }

    /// The user's own title for a chat, the same on every app; the machine's `chat` frame confirms it.
    func rename(_ id: String, _ title: String) {
        let title = title.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        guard !title.isEmpty, let i = chats.firstIndex(where: { $0.id == id }), chats[i].title != title else { return }
        chats[i].title = title
        if let i = phoneRecords.firstIndex(where: { $0.id == id }) {
            phoneRecords[i].title = title
            PhoneChatStore.save(phoneRecords)
            return
        }
        sendFrame(["type": "rename", "title": title], chat: id)
    }

    /// Sum up the open chat's conversation so far, which makes room in its context. Why it couldn't comes back as a toast.
    func compact() {
        guard let chat = active, chat.source == "server" else { return }
        sendFrame(["type": "compact"], chat: chat.id)
    }

    /// A queued message's photos and files as composer attachments again, pointing at the uploads the
    /// machine already has; a photo whose thumbnail isn't here yet gets the cached one or a placeholder.
    private func reattach(_ message: Message, paths: [String]) -> [Attachment] {
        var media = 0
        return paths.map { path in
            guard Message.isMedia(path) else {
                return Attachment(image: UIImage(), file: URL(fileURLWithPath: path), uploaded: path)
            }
            defer { media += 1 }
            let image = media < message.images.count ? message.images[media]
                : uploadCache.object(forKey: path as NSString) ?? UIImage(systemName: "photo") ?? UIImage()
            return Attachment(image: image, uploaded: path)
        }
    }

    /// A queued message into the running reply now; Claude takes it at its next step. A model that
    /// can't take one mid-reply leaves it queued (the machine says so).
    func sendNow(_ message: Message) {
        guard message.queued, let chat = active else { return }
        var frame: [String: Any] = ["type": "steer", "text": message.text]
        let paths = message.attached.isEmpty ? message.imagePaths + message.files : message.attached
        if !paths.isEmpty { frame["images"] = paths }
        sendFrame(frame, chat: chat.id)
        leftQueue[chat.id, default: []].append(message)
    }

    /// A call hung up: the machine stops speaking that chat's reply to us, so a call started again
    /// straight after doesn't pick up the rest of it. The reply itself carries on in text, and other
    /// chats keep talking to whoever is on a call with them. With no chat known, every reply goes quiet.
    func hush(chat: String?) {
        guard socket != nil else { return }
        sendFrame(["type": "hush"], chat: chat ?? activeChatID)
    }

    func cancel() {
        player.stop()
        if let chat = active, chat.source == "phone" {
            phoneReplies[chat.id]?.cancel()
            return
        }
        sendFrame(["type": "cancel"], chat: activeChatID)
    }

    /// Shell mode: run `command` in the open chat's folder on the computer. Its row comes back as `shell` frames,
    /// and what it printed goes to the model with the next message.
    func runShell(_ command: String) {
        let command = command.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !command.isEmpty, let chat = active, chat.source != "phone" else { return }
        sendFrame(["type": "shell", "text": command], chat: chat.id)
    }

    /// Stop the open chat's running shell-mode command.
    func stopShell() {
        sendFrame(["type": "shell_stop"], chat: activeChatID)
    }

    var shellRunning: Bool { active?.shellRunning ?? false }

    /// End the open chat's `/goal`; the reply under way finishes.
    func clearGoal() {
        sendFrame(["type": "message", "text": "/goal clear"], chat: activeChatID)
    }

    /// "New chat": the empty screen, with nothing opened on the machine until the first message. `folder`: the
    /// machine folder it should work in (from the picker), remembered for later chats once it opens there; nil
    /// keeps the folder a draft already has, else the one last picked on this machine, else the machine's own.
    func startNewChat(in folder: String? = nil) {
        player.stop()
        away = nil
        pendingSend = nil
        pendingQuestions = nil
        landing = nil
        // A model picked for a new chat that was never sent goes with it: a fresh one starts on the default.
        // Only a folder picked for the new chat already on screen keeps its pick.
        if folder == nil || active != nil { dropNextPick() }
        draft = Draft(folder: folder.flatMap { $0.isEmpty ? nil : $0 } ?? draft?.folder)
        // Away from the machine (or never paired), a new chat is one on the phone, if it has a model ready.
        if connection != .online { phoneDraftModel = PhoneModels.shared.defaultModel?.id }
        else { phoneDraftModel = nil }
        if machineFolder == nil {
            Task { if let listing = try? await fetchFolders() { machineFolder = listing.label } }
        }
    }

    private func dropNextPick() {
        nextModel = nil
        nextEffort = nil
        nextAccounts = [:]
    }

    /// Open a fresh chat on the machine, for the message waiting in `pendingSend`; the reply (`opened`) makes it
    /// the active one and sends that message. `folder`: the one picked for it; nil opens it in the folder last
    /// picked on this machine, or the machine's own if none was.
    private func openChat(in folder: String?) {
        wantsNewChat = true
        pickedFolder = folder
        let workdir = folder ?? lastFolder
        newChatInLastFolder = folder == nil && workdir != nil
        var frame: [String: Any] = ["type": "new"]
        if let nextModel { frame["model"] = nextModel }
        if let nextEffort { frame["effort"] = nextEffort }
        if let provider = modelProviders[nextModel ?? startModel], let account = nextAccounts[provider] { frame["account"] = account }
        if let workdir { frame["workdir"] = workdir }
        sendFrame(frame)
    }

    /// The folder last picked for a new chat, kept per machine: a path on one means nothing on another.
    private var lastFolder: String? {
        get { (UserDefaults.standard.dictionary(forKey: "lastFolders") as? [String: String])?[serverURL] }
        set {
            var all = UserDefaults.standard.dictionary(forKey: "lastFolders") as? [String: String] ?? [:]
            all[serverURL] = newValue
            UserDefaults.standard.set(all, forKey: "lastFolders")
        }
    }

    /// Open a project's chat: the one already open is switched to here; otherwise the machine opens it in the
    /// project's folder and its reply (`opened`) makes it the active one.
    func openProject(_ project: ProjectInfo) {
        if !project.chat.isEmpty, chats.contains(where: { $0.id == project.chat }) {
            select(chat: project.chat)
            return
        }
        pendingSend = nil
        away = nil
        wantsNewChat = true
        sendFrame(["type": "new", "project": project.id])
    }

    /// What one sentence would make (POST /scouts/draft): the goal, when it runs, and a name and look. Nothing is saved.
    func draftScout(_ text: String) async throws -> ScoutDraft {
        let data = try await perform(request("scouts/draft", method: "POST", json: ["text": text]))
        guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw ClientError.badResponse }
        return ScoutDraft(json)
    }

    /// A new scout from one sentence (POST /scouts): the machine reads the goal and schedule out of the words.
    /// Its chat opens once it's made.
    /// `scout`: only what was picked by hand (name, hue, trait); the rest is the machine's suggestion.
    func createScout(text: String, folder: String?, leash: String, scout: [String: Any] = [:]) async throws {
        var body: [String: Any] = ["text": text, "settings": ["leash": leash]]
        if !scout.isEmpty { body["scout"] = scout }
        if let folder, !folder.isEmpty { body["workdir"] = folder }
        let data = try await perform(request("scouts", method: "POST", json: body))
        guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any], let project = ProjectInfo(json) else {
            throw ClientError.badResponse
        }
        upsert(project)
        openProject(project)
    }

    /// Every scout's finished work to review, newest first (GET /needs).
    func fetchNeeds() async throws -> [NeedItem] {
        let data = try await perform(request("needs"))
        guard let list = try JSONSerialization.jsonObject(with: data) as? [[String: Any]] else { throw ClientError.badResponse }
        return list.compactMap(NeedItem.init)
    }

    /// Archive a project: it leaves the list and its chat carries on as an ordinary one. Nothing is deleted.
    func archiveProject(_ id: String) async throws {
        _ = try await perform(request("projects/\(id)", method: "DELETE"))
        projects.removeAll { $0.id == id }
    }

    /// The retired ones, latest first: GET /projects?all=true has them beside the live ones.
    func fetchRetired() async throws -> [ProjectInfo] {
        let data = try await perform(request("projects", query: ["all": "true"]))
        guard let list = try JSONSerialization.jsonObject(with: data) as? [[String: Any]] else { throw ClientError.badResponse }
        return list.compactMap(ProjectInfo.init).filter { $0.status == "archived" }
    }

    /// Delete a retired scout for good. Answers a line for each worktree left behind, with work that's nowhere else.
    func deleteProject(_ id: String) async throws -> [String] {
        let data = try await perform(request("projects/\(id)/delete", method: "POST", json: [:]))
        return (try JSONSerialization.jsonObject(with: data) as? [String: Any])?["kept"] as? [String] ?? []
    }

    private func upsert(_ project: ProjectInfo) {
        if let i = projects.firstIndex(where: { $0.id == project.id }) {
            projects[i] = project
        } else {
            projects.insert(project, at: 0)
        }
    }

    // MARK: project threads

    /// How many of a project's threads are in each state: counted here once its list is fetched (frames keep
    /// it live), else as the machine last summed them up on the project.
    func threadCounts(_ project: ProjectInfo) -> [String: Int] {
        guard threadsLoaded.contains(project.id), let list = threads[project.id] else { return project.threads ?? [:] }
        return list.reduce(into: [:]) { $0[$1.state, default: 0] += 1 }
    }

    /// A project's threads, full (with their runs), oldest first.
    @discardableResult
    func fetchThreads(project: String) async throws -> [ProjectThread] {
        let list = try await JSONDecoder().decode([ProjectThread].self, from: perform(request("projects/\(project)/threads")))
        threads[project] = list
        threadsLoaded.insert(project)
        return list
    }

    /// The same, for when the list opens or the socket comes back: a failure leaves what is shown.
    func refreshThreads(project: String) async {
        _ = try? await fetchThreads(project: project)
    }

    /// One thread, full.
    @discardableResult
    func fetchThread(project: String, id: String) async throws -> ProjectThread {
        try await threadCall("projects/\(project)/threads/\(id)", method: "GET")
    }

    /// Set a new thread going on the project. `edits`: false keeps it read-only.
    @discardableResult
    func startThread(project: String, objective: String, title: String = "", edits: Bool = true) async throws -> ProjectThread {
        var body: [String: Any] = ["objective": objective, "edits": edits]
        if !title.isEmpty { body["title"] = title }
        return try await threadCall("projects/\(project)/threads", json: body)
    }

    /// Steer a working thread, answer a waiting one, or give a stopped one more to do. A closed one stays
    /// closed: a new thread carries it on, and that is what comes back. From the user directly, so the
    /// project's chat hears of it too.
    @discardableResult
    func tellThread(project: String, id: String, text: String) async throws -> ProjectThread {
        try await threadCall("projects/\(project)/threads/\(id)/message", json: ["text": text])
    }

    /// Merge a finished thread's branch into the project's folder and close it. A 409 says why it couldn't
    /// (uncommitted changes, a conflict); everything is then left as it was.
    @discardableResult
    func landThread(project: String, id: String) async throws -> ProjectThread {
        try await threadCall("projects/\(project)/threads/\(id)/land", json: [:])
    }

    /// What landing a thread would bring in; `path` adds that one file's patch.
    func threadDiff(project: String, id: String, path: String = "") async throws -> ThreadDiff {
        let query = path.isEmpty ? [:] : ["path": path]
        return try await JSONDecoder().decode(ThreadDiff.self, from: perform(request("projects/\(project)/threads/\(id)/diff", query: query)))
    }

    /// A thread's conversation as its provider keeps it, in plain words (empty when it can't be read).
    func threadHistory(project: String, id: String) async throws -> [ThreadMessage] {
        struct Body: Decodable { let messages: [ThreadMessage] }
        return try await JSONDecoder().decode(Body.self, from: perform(request("projects/\(project)/threads/\(id)/history"))).messages
    }

    // MARK: projects: settings, pausing, memory

    /// Change a project: any of goal, title, instructions, and settings (only the keys given change).
    @discardableResult
    func saveProject(_ id: String, goal: String? = nil, brief: String? = nil, title: String? = nil, instructions: String? = nil,
                     settings: [String: Any]? = nil) async throws -> ProjectInfo {
        var body: [String: Any] = ["id": id]
        if let goal { body["goal"] = goal }
        if let brief { body["brief"] = brief }
        if let title { body["title"] = title }
        if let instructions { body["instructions"] = instructions }
        if let settings { body["settings"] = settings }
        return try await projectCall("projects", json: body)
    }

    // MARK: scouts

    /// The scout's name, colour or look.
    @discardableResult
    func saveScout(_ id: String, _ look: ScoutLook) async throws -> ProjectInfo {
        let project = try await projectCall("projects", json: ["id": id, "scout": look.json])
        upsert(project)
        return project
    }

    /// Whether Run now has something to do: the scout is neither working (its chat or a thread) nor paused.
    func canRun(_ project: ProjectInfo) -> Bool {
        let counts = threadCounts(project)
        return !project.isPaused && project.checkin?.running == nil
            && counts["working", default: 0] + counts["landing", default: 0] == 0
            && !chats.contains { $0.id == project.chat && $0.busy }
    }

    /// Run now: set an idle scout to work on its goal. What it does shows in its chat.
    func runScout(_ id: String) async throws {
        _ = try await perform(request("projects/\(id)/checkin", method: "POST", json: [:]))
    }

    /// Pause a project (its threads stop where they are, nothing new starts) or resume it.
    @discardableResult
    func setProjectPaused(_ id: String, _ paused: Bool) async throws -> ProjectInfo {
        try await projectCall("projects/\(id)/\(paused ? "pause" : "resume")", json: [:])
    }

    private func projectCall(_ path: String, json: [String: Any]) async throws -> ProjectInfo {
        let data = try await perform(request(path, method: "POST", json: json))
        guard let object = try JSONSerialization.jsonObject(with: data) as? [String: Any], let project = ProjectInfo(object) else {
            throw ClientError.badResponse
        }
        upsert(project)
        return project
    }

    /// The project memory, oldest first: what its threads decided and what the user asked it to keep.
    func projectMemory(_ id: String) async throws -> [String] {
        struct Body: Decodable { let facts: [String] }
        return try await JSONDecoder().decode(Body.self, from: perform(request("projects/\(id)/memory"))).facts
    }

    func rememberInProject(_ id: String, fact: String) async throws -> [String] {
        struct Body: Decodable { let facts: [String] }
        return try await JSONDecoder().decode(Body.self, from: perform(request("projects/\(id)/memory", method: "POST", json: ["fact": fact]))).facts
    }

    /// Take out the fact at `index` (0 = the oldest).
    func forgetInProject(_ id: String, index: Int) async throws -> [String] {
        struct Body: Decodable { let facts: [String] }
        return try await JSONDecoder().decode(Body.self, from: perform(request("projects/\(id)/memory/\(index + 1)", method: "DELETE"))).facts
    }

    @discardableResult
    func stopThread(project: String, id: String) async throws -> ProjectThread {
        try await threadCall("projects/\(project)/threads/\(id)/stop", json: [:])
    }

    /// Close a thread: it is done with, and leaves the strip.
    @discardableResult
    func resolveThread(project: String, id: String) async throws -> ProjectThread {
        try await threadCall("projects/\(project)/threads/\(id)/resolve", json: [:])
    }

    private func threadCall(_ path: String, method: String = "POST", json: [String: Any]? = nil) async throws -> ProjectThread {
        let thread = try await JSONDecoder().decode(ProjectThread.self, from: perform(request(path, method: method, json: json)))
        upsert(thread)   // its `thread` frame may still be on the way
        return thread
    }

    /// A thread in, new or changed. A frame carries no runs, so the runs a full view brought are kept.
    private func upsert(_ thread: ProjectThread) {
        var list = threads[thread.project] ?? []
        if let i = list.firstIndex(where: { $0.id == thread.id }) {
            var fresh = thread
            if fresh.runs == nil { fresh.runs = list[i].runs }
            list[i] = fresh
        } else {
            list.append(thread)
        }
        threads[thread.project] = list
    }

    /// A folder on the machine and its subfolders; "" is where the picker starts (the default folder,
    /// with the recent ones).
    func fetchFolders(path: String = "") async throws -> FolderListing {
        let query = path.isEmpty ? [:] : ["path": path]
        return try await JSONDecoder().decode(FolderListing.self, from: perform(request("folders", query: query)))
    }

    /// The same of another paired computer.
    func fetchFolders(path: String = "", on id: UUID) async throws -> FolderListing {
        try await JSONDecoder().decode(FolderListing.self, from: ask(id, "folders", query: path.isEmpty ? [:] : ["path": path]))
    }

    private var pendingRemoteSession: (machine: UUID, session: String, provider: String)?

    /// Open a saved conversation on its own computer, switching there before resuming if needed.
    func resume(sessionID id: String, provider: String, on machine: UUID?) {
        guard let machine, machine != currentConnection?.id else {
            resume(sessionID: id, provider: provider)
            return
        }
        guard let saved = savedConnections.first(where: { $0.id == machine }) else { return }
        switchTo(saved)
        pendingRemoteSession = (machine, id, provider)
    }

    /// Bring an earlier conversation up as its own chat (or jump to it if it is already open).
    func resume(sessionID id: String, provider: String? = nil) {
        pendingSend = nil
        away = nil
        wantsNewChat = true
        var frame: [String: Any] = ["type": "resume", "session_id": id]
        if let provider, !provider.isEmpty { frame["provider"] = provider }
        sendFrame(frame)
    }

    private var pendingSearch: (session: String, provider: String, words: String, ref: String?)?
    /// A search hit in an open chat of another computer: found in it once that computer has said hello.
    private var pendingFind: (chat: String, ref: String?, words: String)?
    private var searchNavigation = UUID()

    func resumeSearch(sessionID: String, provider: String, words: String, ref: String?) {
        pendingSearch = (sessionID, provider, words, ref)
        resume(sessionID: sessionID, provider: provider)
    }

    /// Called just before the chat on screen changes, with nothing changed yet: the chat screen pictures the
    /// transcript going, to cross-fade from.
    var willSwitchChat: (() -> Void)?

    func select(chat id: String) {
        away = nil
        guard id != activeChatID || draft != nil else { return }
        searchNavigation = UUID()
        willSwitchChat?()
        player.stop()   // only the chat on screen is heard
        landing = nil
        draft = nil
        activeChatID = id
        pendingQuestions = questionsByChat[id]
        if transcripts[id] == nil, !phoneRecords.contains(where: { $0.id == id }) { Task { await fetchHistory(chat: id) } }
    }

    func close(chat id: String) {
        if phoneRecords.contains(where: { $0.id == id }) {
            closePhone(id)
            return
        }
        sendFrame(["type": "close"], chat: id)
    }

    /// Search the open and saved conversations of every computer that is on, or of one, all at once. `failed`: those that
    /// couldn't say.
    func searchChats(_ query: String, model: String = "", on only: UUID? = nil) async -> (hits: [FoundHit], failed: [UUID]) {
        let params = model.isEmpty ? ["q": query] : ["q": query, "model": model]
        let asked = savedConnections.map(\.id).filter { (only == nil || $0 == only) && !reach(of: $0).isAway }
        var found: [UUID: [SearchHit]] = [:]
        await withTaskGroup(of: (UUID, [SearchHit]?).self) { group in
            for id in asked {
                group.addTask {
                    guard let data = try? await self.ask(id, "search", query: params) else { return (id, nil) }
                    return (id, try? JSONDecoder().decode([SearchHit].self, from: data))
                }
            }
            for await (id, hits) in group { found[id] = hits }
        }
        // Each computer's best first, and theirs in turn: none has to be read through to get to another's.
        var hits: [FoundHit] = []
        for i in 0..<(found.values.map(\.count).max() ?? 0) {
            for id in asked { if let list = found[id], list.indices.contains(i) { hits.append(FoundHit(hit: list[i], machine: id)) } }
        }
        return (hits, asked.filter { found[$0] == nil })
    }

    /// Open what a search found, on whichever computer it is, at the words it was found by.
    func open(found: FoundHit, words: String) {
        let hit = found.hit
        if found.machine == currentConnection?.id, connection == .online {
            if chats.contains(where: { $0.id == hit.chat }) {
                select(chat: hit.chat)
                Task { await openSearchResult(chat: hit.chat, ref: hit.ref, words: words) }
            } else if let session = hit.session_id, let provider = hit.provider {
                resumeSearch(sessionID: session, provider: provider, words: words, ref: hit.ref)
            }
        } else if !hit.chat.isEmpty {
            open(chat: hit.chat, on: found.machine)
            pendingFind = (hit.chat, hit.ref, words)
        } else if let session = hit.session_id, let provider = hit.provider {
            resume(sessionID: session, provider: provider, on: found.machine)
            pendingSearch = (session, provider, words, hit.ref)
        }
    }

    @Published var findMessage: UUID?

    func openSearchResult(chat: String, ref: String?, words: String, sessionID: String? = nil, provider: String? = nil) async {
        let generation = UUID()
        searchNavigation = generation
        guard let ref else { findInChat = words; return } // older server
        do {
            var body: [String: Any] = ["chat": chat, "ref": ref]
            if let sessionID, let provider { body["session_id"] = sessionID; body["provider"] = provider }
            let data = try await perform(request("search/context", method: "POST", json: body))
            struct Context: Decodable { let rows: [HistoryItem]; let target: Int; let start: Int? }
            let context = try JSONDecoder().decode(Context.self, from: data)
            guard activeChatID == chat, searchNavigation == generation, context.rows.indices.contains(context.target) else { return }
            // Fetch before insertion, so a pending ordinary history load cannot immediately replace this window.
            await fetchHistory(chat: chat)
            guard activeChatID == chat, searchNavigation == generation else { return }
            let existing = transcripts[chat] ?? []
            let history = context.rows.map { item in
                item.news ?? Message.fromServer(role: item.role == "user" ? .user : item.role == "note" ? .note : .assistant, text: item.text)
            }
            let target = history[context.target]
            let existingTarget = existing.last(where: { $0.sameTurn(as: target) })
            let additions = history.enumerated().filter { _, row in !existing.contains(where: { $0.sameTurn(as: row) }) }
            if !additions.isEmpty {
                historyGeneration[chat, default: 0] += 1
                if let historyID = chats.first(where: { $0.id == chat })?.historyID {
                    let previous = searchHistory[chat].flatMap { $0.historyID == historyID ? $0.messages : nil } ?? []
                    let added = additions.map { (index: (context.start ?? 0) + $0.offset, message: $0.element) }
                    let ordered = (previous + added).sorted { $0.index < $1.index }
                    searchHistory[chat] = (historyID, ordered)
                    let previousIDs = Set(previous.map { $0.message.id })
                    transcripts[chat] = ordered.map { $0.message } + existing.filter { !previousIDs.contains($0.id) }
                } else {
                    transcripts[chat] = additions.map { $0.element } + existing
                }
                loadImages(chat: chat)
            }
            findMessage = existingTarget?.id ?? target.id
        } catch {
            guard activeChatID == chat, searchNavigation == generation else { return }
            toast = "Could not open that search result."
        }
    }

    /// The words a search hit was opened for: the chat scrolls its newest message holding them into view, once.
    @Published var findInChat = ""

    /// Pin a chat to the top of the list, or unpin it. The machine keeps it, so every app shows the same; the
    /// row moves at once and the machine's `chat` frame confirms it.
    func setPinned(_ id: String, _ on: Bool) {
        if let i = chats.firstIndex(where: { $0.id == id }) { chats[i].pinned = on }
        if let i = phoneRecords.firstIndex(where: { $0.id == id }) {
            phoneRecords[i].pinned = on
            PhoneChatStore.save(phoneRecords)
            return
        }
        sendFrame(["type": "pin", "pinned": on], chat: id)
    }

    /// The chat on screen, if the machine still lists it.
    var activeChat: ChatInfo? { chats.first { $0.id == activeChatID } }

    /// Open the chat on screen in a terminal window on the machine (`vision --join`); the machine keeps
    /// running it, the window mirrors it. A terminal chat is already one, so there is nothing to open.
    func openOnMachine() {
        guard let chat = activeChat, chat.source != "terminal", chat.source != "phone" else { return }
        sendFrame(["type": "open_terminal"], chat: chat.id)
    }

    func switchModel(_ id: String, effort: String? = nil) {
        if let model = PhoneModel.named(id) {
            if let chat = active { setPhoneModel(model, in: chat.id) } else { phoneDraftModel = model.id }
            return
        }
        guard active != nil else {
            // No chat open: held for the one the next message opens.
            phoneDraftModel = nil
            nextModel = id
            if let effort { nextEffort = effort }
            return
        }
        var frame: [String: Any] = ["type": "model", "model": id]
        if let effort { frame["effort"] = effort }
        sendFrame(frame, chat: activeChatID)
    }

    // MARK: accounts (vision/accounts.py)

    /// The account a provider runs on for the chat on screen: the chat's own, else the new chat's pick, else where
    /// new chats start. Nil when it isn't known, or there is none to name.
    func account(for provider: String) -> String? {
        if let chat = active, chat.provider == provider { return chat.account?.id }
        return (active == nil ? nextAccounts[provider] : nil) ?? startAccounts[provider]
    }

    /// The same for a provider's tab in the model sheet, as it is shown there.
    func account(of tab: ModelCatalogue.Tab) -> BrainAccount? {
        guard let provider = tab.provider else { return nil }
        if let chat = active { return chat.provider == provider ? chat.account ?? tab.account : tab.account }
        return tab.accounts?.first { $0.id == nextAccounts[provider] } ?? tab.account
    }

    /// A chat picks among its own provider's accounts (another provider's come with a switch to it), a new chat
    /// among any. A chat open in a terminal switches there.
    func canPickAccount(of tab: ModelCatalogue.Tab) -> Bool {
        guard connection == .online, tab.accounts != nil else { return false }
        return active.map { $0.provider == tab.provider && $0.source == "server" } ?? true
    }

    /// Run the chat on screen, or the new one, on another account. The chat's own shows once the computer has moved it.
    func pickAccount(_ id: String, of provider: String) {
        if let chat = active { sendFrame(["type": "account", "account": id], chat: chat.id) }
        else { nextAccounts[provider] = id }
    }

    /// What a catalogue says of the accounts and of whose each model is.
    private func note(_ catalogue: ModelCatalogue, defaults: Bool = false) -> ModelCatalogue {
        for tab in catalogue.tabs {
            guard let provider = tab.provider else { continue }
            for model in tab.models { modelProviders[model.id] = provider }
        }
        if defaults { startModel = catalogue.current }
        var starts: [String: String] = [:]
        for tab in catalogue.tabs {
            if let provider = tab.provider, let first = tab.accounts?.first(where: { $0.isDefault == true }) { starts[provider] = first.id }
        }
        let several = Set(catalogue.tabs.filter { ($0.accounts?.count ?? 0) > 1 }.compactMap(\.provider))
        if starts != startAccounts { startAccounts = starts }
        if several != severalAccounts { severalAccounts = several }
        return catalogue
    }

    /// Auto or plan for the chat on screen, as /mode in the terminal. The machine's next summary of the
    /// chat confirms it; until then the button shows what it was.
    func setMode(_ mode: String) {
        guard let chat = active?.id else { return }
        sendFrame(["type": "mode", "mode": mode], chat: chat)
    }

    func answer(_ answers: [String: String]?) {
        // `active`, as the form is shown for it: with no chat picked yet that is the fallback one.
        guard let chat = active?.id else { return }
        pendingQuestions = nil
        questionsByChat[chat] = nil
        sendFrame(["type": "answer", "answers": answers ?? NSNull()], chat: chat)
    }

    /// Something the computer's model wants done on this iPhone (`vision phone …`). The answer goes over HTTP, with time
    /// asked of iOS to send it: opening another app puts this one in the background, which closes the socket.
    private func doPhoneAction(_ ev: [String: Any]) {
        guard let id = ev["id"] as? String, let action = ev["action"] as? String else { return }
        let args = ev["args"] as? [String: Any] ?? [:]
        let time = UIApplication.shared.beginBackgroundTask(withName: "Phone action")
        Task {
            var answer: [String: Any] = ["id": id]
            do {
                answer["text"] = try await PhoneRemote.run(action, args)
                answer["ok"] = true
            } catch {
                answer["text"] = error.localizedDescription
                answer["ok"] = false
            }
            if let req = try? request("phone/result", method: "POST", json: answer) { _ = try? await perform(req) }
            UIApplication.shared.endBackgroundTask(time)
        }
    }

    // MARK: - incoming frames

    private func handle(_ ev: [String: Any]) {
        let kind = ev["type"] as? String ?? ""
        // Text still dripping lands before anything that follows it. (Conductor's list comes at any moment, about other work.)
        if kind != "delta" && kind != "conductor" { flushDeltas() }
        switch kind {
        case "hello":
            reconnectAttempt = 0
            connection = .online
            applyHello(ev)
            // Said over HTTPS (or to a computer that proved itself), so it is the computer's own word: from now on no
            // address of its is trusted that can't prove it, and this phone asks for a key of its own.
            if ev["prove"] as? Bool == true { Proven.proves(token) }
            if ev["devices"] as? Bool == true { takeOwnKey() }
            if let pending = pendingRemoteSession {
                pendingRemoteSession = nil
                if currentConnection?.id == pending.machine {
                    resume(sessionID: pending.session, provider: pending.provider)
                }
            }
            fetchProviders()
            enablePush()
            ThreadsLiveActivity.shared.reregister { [weak self] kind, token, machine in self?.registerActivity(kind: kind, token: token, machine: machine) }
            return
        case "chat":
            applyChat(ev)
            return
        case "conductor":
            let old = conductorChat
            take(conductor: ConductorState.from(ev))
            if let old, old != conductorChat { Task { await followConductor(from: old) } }
            return
        case "chat_closed":
            // Conductor's own is never closed, only put aside for another computer's: its list says which comes instead.
            guard let id = ev["chat"] as? String, id != conductorChat else { return }
            // `moved_to`: the machine closed a duplicate of a conversation a terminal has open; follow it there.
            remove(chat: id, movedTo: ev["moved_to"] as? String)
            return
        case "error":
            pendingSearch = nil
            let text = ev["text"] as? String ?? "error"
            if let failed = branching {
                // The reworded message's chat couldn't open: the words go back where they were being edited.
                branching = nil
                rewriting = failed.rewrite
                let paths = failed.message.attached
                editDraft = EditDraft(text: failed.message.text, attachments: reattach(failed.message, paths: paths))
            }
            // These are the texts of `usable_folder` in vision/server.py: reword them there and this stops matching.
            let folderGone = ["no such folder", "not a folder", "Vision can't open"].contains(where: text.hasPrefix)
            if wantsNewChat && folderGone { pickedFolder = nil; draft?.folder = nil }   // a folder that failed is not remembered
            if wantsNewChat && newChatInLastFolder && folderGone {
                // The remembered folder has gone from the machine: forget it and open the chat in the
                // machine's own folder, for the message still waiting in `pendingSend`.
                lastFolder = nil
                openChat(in: nil)
                return
            }
            toast = text
            return
        case "toast":
            toast = ev["text"] as? String
            return
        case "accounts":
            // One was added, removed or made the default, here or from another app.
            accountsVersion += 1
            if let text = ev["text"] as? String, !text.isEmpty { toast = text }
            Task { _ = try? await fetchDefaults() }
            return
        case "phone_action":
            doPhoneAction(ev)
            return
        case "voice_power":
            // Switched in Settings here, on another phone, or with /voice on|off in a terminal.
            voiceOn = ev["on"] as? Bool ?? true
            return
        case "voice_warm":
            voiceWarm = ev["on"] as? Bool ?? true
            return
        case "voice_loading":
            voiceLoading = Self.loadingLine(ev)
            if ev["stage"] as? String == "failed", inCall {
                toast = "\(ev["part"] as? String == "ears" ? "Speech recognition" : "The voice") didn't load: \(ev["error"] as? String ?? "unknown error")"
            }
            return
        case "voice_setup":
            // Someone is setting the voice up, here or in another app. One that ended says too little: ask.
            guard let id = currentConnection?.id else { return }
            if let data = try? JSONSerialization.data(withJSONObject: ev),
               let setup = try? JSONDecoder().decode(VoiceSetup.self, from: data), setup.underway {
                desk(id).take(setup)
            } else {
                Task { await desk(id).readSetup() }
            }
            return
        case "update":
            // The machine's look at its git remote changed its answer while we were connected.
            applyUpdate(ev["update"] as? String)
            return
        case "server_update":
            if let id = currentConnection?.id { relook(id) { $0.serverUpdate = ServerUpdate(ev) } }
            return
        case "pong":
            return
        case "scheduled":
            scheduledVersion += 1
            return
        case "project":
            if let snapshot = ev["project"] as? [String: Any], let project = ProjectInfo(snapshot) { upsert(project) }
            return
        case "project_removed":
            if let id = ev["project"] as? String { projects.removeAll { $0.id == id } }
            return
        case "checkin":
            // A scout's scheduled run began or ended; what it says is in its chat like any reply.
            if let pid = ev["project"] as? String, let i = projects.firstIndex(where: { $0.id == pid }) {
                var checkin = projects[i].checkin ?? ScoutCheckins([:])
                checkin.running = ev["state"] as? String == "started" ? ev["started"] as? Double : nil
                projects[i].checkin = checkin
            }
            return
        case "activity":
            return
        case "threads_live":
            applyCard(ev["state"])
            return
        case "thread":
            if var snapshot = ev["thread"] as? [String: Any] {
                if snapshot["project"] == nil, let project = ev["project"] { snapshot["project"] = project }
                if let thread = ProjectThread(snapshot) { upsert(thread) }
            }
            return
        default:
            break
        }
        guard let chat = ev["chat"] as? String, !closedChats.contains(chat) else { return }
        let onScreen = chat == active?.id
        switch kind {
        case "start":
            setBusy(chat, true)
            setBackground(chat, "")
            liveAgents[chat] = nil
            leftQueue[chat] = nil
            streamed[chat] = 0
            splitAt[chat] = 0
            var turn = Message.fromServer(role: .user, text: ev["text"] as? String ?? "")
            var list = transcripts[chat] ?? []
            if let note = ev["note"] as? String {
                // Not the user's words: a project's threads reporting back. One line, as the history shows it.
                list.append(Message(role: .note, text: note))
            } else if let i = list.firstIndex(where: { $0.queued && $0.sameTurn(as: turn) }) {
                // Its turn has come: it stops being queued and sits right above its reply.
                turn = list.remove(at: i)
                turn.queued = false
                list.append(turn)
            } else if let i = list.lastIndex(where: { $0.role != .note }), list[i].sameTurn(as: turn) {
                // Sent from here. A model or effort switch is said in a note just before the turn starts,
                // after the bubble went up: the bubble moves under it, to sit right above its reply.
                turn = list.remove(at: i)
                list.append(turn)
            } else {
                list.append(turn)   // the turn was started from another client
            }
            list.append(Self.liveReply(since: Date()))
            Message.joinNews(&list)   // the bubble that went up before the turn may have stood between two
            transcripts[chat] = list
            loadImages(chat: chat)
        case "delta":
            guard let delta = ev["text"] as? String else { return }
            streamed[chat, default: 0] += delta.unicodeScalars.count
            pendingDeltas[chat, default: ""] += delta
            if drip == nil { drip = FrameTicker { [weak self] dt in self?.dripDeltas(dt) } }
        case "steered":
            // A message went into the running reply (Send now, here or elsewhere): it sits where it went
            // in, and the rest of the reply follows it in a bubble of its own, as the terminal shows it.
            let sent = Message.fromServer(role: .user, text: ev["text"] as? String ?? "")
            guard var list = transcripts[chat], let idx = list.lastIndex(where: { $0.streaming }) else { return }
            // Each part times itself: the one before the message keeps what it took as its footer, and
            // the reply to the message counts from now, as the terminal shows it.
            let ended = list[idx].pausedAt ?? Date()
            list[idx].durationMs = list[idx].startedAt.map { Int(ended.timeIntervalSince($0) * 1000) }
            list[idx].pausedAt = nil
            list[idx].held = false
            list[idx].streaming = false
            list[idx].status = ""
            var user = list.firstIndex(where: { $0.queued && $0.sameTurn(as: sent) }).map { list.remove(at: $0) } ?? sent
            user.queued = false
            let waiting = list.filter(\.queued)     // still queued: they stay at the bottom
            list.removeAll(where: \.queued)
            // What jobs said meanwhile stands after the reply, all of it: as the machine has it once it is over.
            let news = list[min(idx + 1, list.endIndex)...].filter { !$0.updates.isEmpty }
            list.removeAll { row in news.contains { $0.id == row.id } }
            list.append(user)
            list.append(Self.liveReply(since: Date()))
            transcripts[chat] = list + news + waiting
            splitAt[chat] = streamed[chat] ?? 0
            loadImages(chat: chat)
        case "status":
            let tool = ev["tool"] as? String ?? ""
            let label = ev["label"] as? String ?? (tool.isEmpty ? "working…" : "using \(tool)…")
            withStreaming(chat) { $0.status = label }
        case "background":
            setBackground(chat, ev["label"] as? String ?? "")
        case "crew":
            guard let raw = ev["agent"] as? [String: Any], let id = raw["id"] as? String else { return }
            var agents = crewAgents[chat] ?? []
            agents.removeAll { $0.id == id }
            if let agent = ChatCrewAgent(raw) { agents.append(agent) }
            crewAgents[chat] = agents
            return
        case "agent":
            guard let id = ev["id"] as? String else { return }
            noteAgent(ev, id: id, chat: chat)
            // A row that started before a message was sent into the reply lives in the bubble above it.
            if var list = transcripts[chat], let (m, i) = agentRow(id, in: list) {
                list[m].agents[i].apply(ev)
                transcripts[chat] = list
                return
            }
            withStreaming(chat) { m in
                var row = AgentRow(id: id, at: m.text.unicodeScalars.count)
                row.apply(ev)
                m.agents.append(row)
            }
        case "tool":
            guard let id = ev["id"] as? String else { return }
            // Completion can arrive after a steered message split the reply. Keep it on its starting bubble.
            if var list = transcripts[chat], let (m, i) = toolRow(id, in: list) {
                list[m].tools[i].apply(ev)
                transcripts[chat] = list
                return
            }
            withStreaming(chat) { m in
                let globalAt = ev["at"] as? Int
                let at = globalAt.map { $0 - (splitAt[chat] ?? 0) } ?? m.text.unicodeScalars.count
                var row = ToolRow(id: id, at: min(max(0, at), m.text.unicodeScalars.count))
                row.apply(ev)
                m.tools.append(row)
            }
        case "audio":
            if onScreen, let b64 = ev["wav"] as? String, let wav = Data(base64Encoded: b64) {
                // Only a live call talks: a reply to something said on a call that has since hung up
                // stays silent.
                audioSink?(wav)
            }
        case "question":
            if let form = questionForm(ev["questions"]) {
                if questionsByChat[chat]?.questions != form.questions {
                    questionsByChat[chat] = form
                    if onScreen { pendingQuestions = form }
                }
                withStreaming(chat) { m in if m.pausedAt == nil { m.pausedAt = .now } }
            }
        case "answered":
            questionsByChat[chat] = nil
            if onScreen { pendingQuestions = nil }
            withStreaming(chat) { m in
                Self.resumeTimer(&m)   // the wait doesn't count
                if let form = AnsweredForm(ev, at: m.text.unicodeScalars.count) { m.answered.append(form) }
                m.status = "working…"
            }
        case "done":
            // After a split the last bubble holds only what came after the last message sent in.
            var text = ev["text"] as? String
            if let full = text, let cut = splitAt[chat], cut > 0 { text = Self.dropCodePoints(full, cut) }
            splitAt[chat] = 0
            finishStreaming(chat, text: text, error: ev["error"] as? String ?? "", durationMs: ev["duration_ms"] as? Int)
            if let cards = Self.cards(ev["cards"]) { putCards(cards, chat: chat) }
            let stillBusy = ev["busy"] as? Bool ?? false
            if let seen = ev["usage"] as? [String: Any] { takeUsage(seen) }
            setBusy(chat, stillBusy)
            questionsByChat[chat] = nil
            if onScreen { pendingQuestions = nil }
            if let idx = chats.firstIndex(where: { $0.id == chat }) {
                chats[idx].sessionID = ev["session_id"] as? String ?? chats[idx].sessionID
                chats[idx].historyID = ev["history_id"] as? String ?? chats[idx].historyID
            }
            if !stillBusy { Task { await fetchHistory(chat: chat) } }
        case "note":
            if let update = JobUpdate.from(ev["update"]) {
                // How a job of Conductor's goes: quiet lines at the end of its chat.
                var list = transcripts[chat] ?? []
                Message.add([update], to: &list)
                transcripts[chat] = list
            } else if let text = ev["text"] as? String {
                var note = Message(role: .note, text: text)
                // A scout's thread showing its work so far: the picture is drawn under the line.
                if let picture = ev["picture"] as? String, !picture.isEmpty { note.picture = picture }
                transcripts[chat, default: []].append(note)
            }
        case "shell":
            // A shell-mode command: one frame when it starts, one with what it printed when it ends
            // (shell_output frames in between say what it has printed so far).
            let command = ev["text"] as? String ?? ""
            var list = transcripts[chat] ?? []
            if ev["running"] as? Bool ?? false {
                var row = Message(role: .shell, text: command)
                row.shellRunning = true
                list.append(row)
            } else if let i = list.lastIndex(where: { $0.role == .shell && $0.shellRunning && $0.text == command }) {
                list[i].shellRunning = false
                list[i].shellOutput = ev["output"] as? String ?? ""
                list[i].shellCode = ev["code"] as? Int
            } else {
                var row = Message(role: .shell, text: command)
                row.shellOutput = ev["output"] as? String ?? ""
                row.shellCode = ev["code"] as? Int
                list.append(row)
            }
            transcripts[chat] = list
        case "shell_output":
            // What a running command has printed so far (the end of it): shown under "running…" until it ends.
            let command = ev["text"] as? String ?? ""
            if let i = transcripts[chat]?.lastIndex(where: { $0.role == .shell && $0.shellRunning && $0.text == command }) {
                transcripts[chat]?[i].shellOutput = ev["output"] as? String ?? ""
            }
        default:
            break
        }
    }

    /// Settings' notice from the protocol numbers and what the machine says to run for an update. A
    /// mismatch that breaks things is toasted once per Vision and pair of numbers, kept across launches,
    /// so an old machine isn't announced every time the app opens; an update that is merely out, once a
    /// day per Vision while it waits. Settings keeps saying it.
    private func applyUpdate(_ how: String?) {
        guard let id = currentConnection?.id else { return }
        relook(id) { $0.update = how }
        let theirs = looks[id]?.protocolNumber
        if let drift = looks[id]?.staleness {
            let waiting = "\(serverURL) update "
            var key = "\(serverURL) \(theirs ?? 1) \(Self.protocolVersion)"
            if !drift.breaks { key = waiting + Date().formatted(.iso8601.year().month().day()) }
            var told = UserDefaults.standard.stringArray(forKey: "stalenessToasted") ?? []
            if !told.contains(key) {
                toast = drift.toast(on: hasOtherMachines ? currentConnection?.name : nil)
                if !drift.breaks { told.removeAll { $0.hasPrefix(waiting) } }  // yesterday's
                told.append(key)
                UserDefaults.standard.set(told, forKey: "stalenessToasted")
            }
        }
    }

    /// A `voice_loading` frame in words, while something loads; nil once it has, or couldn't.
    private static func loadingLine(_ ev: [String: Any]) -> String? {
        guard let stage = ev["stage"] as? String, stage == "loading" || stage == "warming" else { return nil }
        let what = ev["part"] as? String == "ears" ? "speech recognition" : "voice"
        let name = ev["name"] as? String ?? ""
        return "\(stage == "warming" ? "Warming up" : "Loading") \(what)\(name.isEmpty ? "" : " (\(name))")…"
    }

    private func applyHello(_ ev: [String: Any]) {
        WidgetCenter.shared.reloadAllTimelines()   // the app is in use: the widgets catch up (the app going away does it again)
        canContinue = ev["continue"] as? Bool ?? false
        rememberCurrent(name: ev["name"] as? String)   // one listed by its bare address takes the computer's own name
        if let machine = ev["machine"] as? String, !machine.isEmpty,
           let i = savedConnections.firstIndex(where: { Self.sameServer($0.url, serverURL) }), savedConnections[i].machine != machine {
            savedConnections[i].machine = machine
        }
        canShell = ev["shell"] as? Bool ?? false
        canGoal = ev["goal"] as? Bool ?? false
        canReadAloud = ev["read_aloud"] as? Bool ?? false
        canSwitchVoice = ev["voice_on"] is Bool
        voiceOn = ev["voice_on"] as? Bool ?? true
        voiceWarm = ev["voice_warm"] as? Bool
        canSayVoiceMode = ev["voice_mode"] as? Bool ?? false
        voiceModeSent = false  // a new connection: a call still open says so again
        syncVoiceMode()
        canCompact = ev["compact"] as? Bool ?? false
        voiceLoading = (ev["voice_loading"] as? [String: Any]).flatMap(Self.loadingLine)
        if let id = currentConnection?.id {
            standIns = []
            take(ev, of: id)
            let keeps = ComputerLook.kept(ev)
            kept[id] = keeps
            keptRows = [:]
            for row in keeps["chats"] as? [[String: Any]] ?? [] { if let chat = row["chat"] as? String { keptRows[chat] = row } }
            keepLooks()
            // A setup we were following may have ended, and the computer restarted, while we were away.
            if let desk = desks[id], desk.setup != nil { Task { await desk.readSetup() } }
        }
        applyUpdate(ev["update"] as? String)
        if ev["phone_actions"] as? Bool ?? false { sendFrame(["type": "phone_can", "can": PhoneRemote.can]) }
        applyCard(ev["threads_live"])
        // (By the chat itself: a list naming another one can come ahead of this.)
        let conductorWas = active?.conductor ?? false ? activeChatID : nil
        take(conductor: ConductorState.from(ev["conductor"]))
        let snapshots = ev["chats"] as? [[String: Any]] ?? []
        let list = snapshots.compactMap(ChatInfo.init) + chats.filter { $0.source == "phone" }
        chats = list
        // A draft begun while this computer was still saying hello (picked on the new-chat screen) asked for its
        // folder too early: asked again now, or the folder chip never showed.
        if draft != nil, machineFolder == nil {
            Task { if let listing = try? await fetchFolders() { machineFolder = listing.label } }
        }
        projects = (ev["projects"] as? [[String: Any]] ?? []).compactMap(ProjectInfo.init)
        // Threads may have moved on while the socket was down: the counts are the project's again until
        // a list is fetched, which the one on screen does straight away (ChatView).
        threadsLoaded = []
        threads = threads.filter { id, _ in projects.contains { $0.id == id } }
        let ids = Set(list.map(\.id))
        closedChats.subtract(ids)   // open again: Conductor's own, once this computer was unlinked
        transcripts = transcripts.filter { ids.contains($0.key) }
        crewAgents = crewAgents.filter { ids.contains($0.key) }
        // A form answered elsewhere (the machine, another phone) while we were away is gone.
        let waiting = Set(list.filter(\.waiting).map(\.id))
        questionsByChat = questionsByChat.filter { waiting.contains($0.key) }
        if let want = pendingHistory {
            // Opened from another computer's row or notification: it is the one on screen now this one has said hello.
            pendingHistory = nil
            let find = pendingFind?.chat == want ? pendingFind : nil
            pendingFind = nil
            if ids.contains(want) {
                activeChatID = want
                Task {
                    await fetchHistory(chat: want)
                    if let find, activeChatID == want { await openSearchResult(chat: want, ref: find.ref, words: find.words) }
                }
            } else if landing == want {
                landing = nil   // closed over there since it was listed
            }
        }
        if let conductorWas, activeChatID == conductorWas, !ids.contains(conductorWas), let now = conductorChat, ids.contains(now) {
            activeChatID = now   // this computer was linked to another's, or let go
        }
        if activeChatID.map({ !ids.contains($0) }) ?? true {
            activeChatID = lastChat?.id
        }
        for snapshot in snapshots {
            guard let chat = ChatInfo(snapshot) else { continue }
            syncQuestions(for: chat, from: snapshot)
            applyCrew(snapshot["crew"], chat: chat.id)
            reconcile(chat)
            if chat.busy {
                applyAgents(snapshot["agents"], chat: chat.id)
                applyTools(snapshot["tools"], chat: chat.id)
            }
        }
        pendingQuestions = active.flatMap { questionsByChat[$0.id] }
    }

    /// A chat's snapshot from the machine: new, changed, or the reply to our own new/resume.
    private func applyChat(_ ev: [String: Any]) {
        guard let info = ChatInfo(ev), info.conductor || !closedChats.contains(info.id) else { return }
        keptRows[info.id] = ComputerLook.row(ev)
        if let idx = chats.firstIndex(where: { $0.id == info.id }) {
            chats[idx] = info
        } else {
            chats.append(info)
        }
        // Nothing was open and a chat appeared (a terminal, a scheduled run): it is the one on screen,
        // so say so, rather than leave stop, model and answers aimed at no chat. Not while a chat of our
        // own is on its way (`new` sent, `opened` not back): adopting a stranger then would make our
        // chat's arrival look like a switch away, which ends a call started on the empty screen.
        if activeChatID == nil && !wantsNewChat && draft == nil && info.id != conductorChat { activeChatID = info.id }
        syncQuestions(for: info, from: ev)
        applyCrew(ev["crew"], chat: info.id)
        let opened = ev["opened"] as? Bool ?? false
        if opened, let sent = branching, !wantsNewChat {
            // The chat a reworded message opened: shown at once with the turns before it and the message, which the
            // machine is about to run (its `start` takes this bubble as its own).
            branching = nil
            draft = nil
            player.stop()
            transcripts[info.id] = sent.earlier + [sent.message]
            activeChatID = info.id
            pendingQuestions = nil
        }
        if opened && wantsNewChat {
            wantsNewChat = false
            newChatInLastFolder = false
            draft = nil
            if let pickedFolder { lastFolder = pickedFolder }
            pickedFolder = nil
            nextModel = nil      // spent on this chat
            nextEffort = nil
            nextAccounts = [:]
            player.stop()
            // A call begun on the draft goes with the chat its first words opened. The draft keeps the
            // chat it was started from as `activeChatID`, so without this the arrival reads as a switch
            // away from that one and hangs the call up before its first reply is heard.
            if inCall && activeChatID != info.id { callMovedTo = info.id }
            activeChatID = info.id
            if let pending = pendingSearch {
                pendingSearch = nil
                Task { await self.openSearchResult(chat: info.id, ref: pending.ref, words: pending.words,
                                                   sessionID: pending.session, provider: pending.provider) }
            }
            pendingQuestions = questionsByChat[info.id]
            if let queued = pendingSend {
                pendingSend = nil
                send(queued.text, voice: queued.voice, images: queued.images, thumbnails: queued.thumbnails)
            }
        }
        reconcile(info)
        if info.busy {
            applyAgents(ev["agents"], chat: info.id)
            applyTools(ev["tools"], chat: info.id)
        }
        if info.id == active?.id { pendingQuestions = questionsByChat[info.id] }
    }

    private func applyCrew(_ raw: Any?, chat: String) {
        guard let rows = raw as? [[String: Any]] else { return }
        crewAgents[chat] = rows.compactMap(ChatCrewAgent.init)
    }

    private func questionForm(_ raw: Any?) -> QuestionForm? {
        guard let raw, let data = try? JSONSerialization.data(withJSONObject: raw),
              let questions = try? JSONDecoder().decode([Question].self, from: data), !questions.isEmpty
        else { return nil }
        return QuestionForm(questions: questions)
    }

    private func syncQuestions(for chat: ChatInfo, from snapshot: [String: Any]) {
        if !chat.waiting {
            questionsByChat[chat.id] = nil
        } else if let form = questionForm(snapshot["questions"]) {
            if questionsByChat[chat.id]?.questions != form.questions {
                questionsByChat[chat.id] = form
            }
        }
    }

    /// Bring the local transcript in line with the machine's view of a chat (after connect or a change).
    private func reconcile(_ chat: ChatInfo) {
        var list = transcripts[chat.id] ?? []
        if chat.busy {
            // Mid-reply (or reconnected mid-reply): rebuild the streaming bubble from what the machine has so far.
            let turn = Message.fromServer(role: .user, text: chat.userText)
            // A live bubble whose turn is not the one running: that reply ended and another began while
            // we were away (suspended, a dropped socket), so neither its `done` nor the next `start` landed.
            let stale = list.lastIndex(where: { $0.streaming }).map { idx in
                !chat.userText.isEmpty && !list[..<idx].contains { $0.role == .user && !$0.queued && $0.sameTurn(as: turn) }
            } ?? false
            if stale, let idx = list.lastIndex(where: { $0.streaming }) {
                // Close it as it stands; history brings its finished text in under the new turn.
                list[idx].streaming = false
                list[idx].status = ""
                streamed[chat.id] = 0
                splitAt[chat.id] = 0
                loadedHistory[chat.id] = nil
            }
            if !stale, let idx = list.lastIndex(where: { $0.streaming }) {
                // The live bubble already belongs to this turn. After Send now, userText still
                // names the original prompt, so comparing it with the latest user bubble would
                // briefly append that prompt a second time.
                // partial is the whole reply; this bubble holds only the text after Send now.
                if !chat.partial.isEmpty {
                    list[idx].text = Self.dropCodePoints(chat.partial, splitAt[chat.id] ?? 0)
                }
                list[idx].status = !list[idx].text.isEmpty ? "" : list[idx].status.isEmpty ? "working…" : list[idx].status
                if list[idx].startedAt == nil { list[idx].startedAt = chat.replyBegan }
                // The machine's elapsed time leaves out time spent waiting on a question, and holds still during one.
                let still = chat.waiting || !chat.background.isEmpty
                if still, list[idx].pausedAt == nil {
                    list[idx].startedAt = chat.replyBegan
                    list[idx].pausedAt = .now
                } else if !still, list[idx].pausedAt != nil {
                    list[idx].startedAt = chat.replyBegan
                    list[idx].pausedAt = nil
                }
                list[idx].held = !chat.background.isEmpty
            } else {
                if let i = list.firstIndex(where: { $0.queued && $0.sameTurn(as: turn) }) {
                    // Queued here and started while we were away: its turn has come, as `start` would have it.
                    var sent = list.remove(at: i)
                    sent.queued = false
                    list.append(sent)
                } else if !chat.userText.isEmpty, !(list.last(where: { $0.role == .user })?.sameTurn(as: turn) ?? false) {
                    list.append(turn)
                }
                let waiting = list.filter(\.queued)     // still queued: they stay at the bottom
                list.removeAll(where: \.queued)
                var reply = Self.liveReply(text: chat.partial, since: chat.replyBegan)
                if !chat.background.isEmpty { Self.hold(&reply, true) }
                list.append(reply)
                list += waiting
            }
            if weaveSteers(into: &list, of: chat) { splitAt[chat.id] = chat.steers.last?.at ?? 0 }
            transcripts[chat.id] = list
            syncQueued(chat)
            streamed[chat.id] = max(streamed[chat.id] ?? 0, chat.partial.unicodeScalars.count)
            loadImages(chat: chat.id)
            // A cold launch mid-reply has only the in-flight turn: pull the earlier turns in underneath it.
            if chat.historyID != loadedHistory[chat.id] { Task { await fetchHistory(chat: chat.id) } }
        } else {
            liveAgents[chat.id] = nil
            // The turn ended while we were away (suspended, or a dropped socket), so the `done` frame never
            // landed: the bubble would spin for ever. Close it here and pull the finished reply in.
            let stale = list.contains { $0.streaming }
            if stale { finishStreaming(chat.id, text: chat.partial.isEmpty ? nil : chat.partial, error: "") }
            syncQueued(chat)   // idle: nothing waits on the machine, so a bubble it had listed is gone
            if stale || transcripts[chat.id]?.isEmpty ?? true || chat.historyID != loadedHistory[chat.id] {
                loadedHistory[chat.id] = nil
                Task { await fetchHistory(chat: chat.id) }
            }
        }
    }

    /// Messages the running reply took in while this phone wasn't listening: no `steered` frame came for them, and
    /// they have left the queue. The turn is laid out again from the machine's account of it, each message where it
    /// went in. False when nothing was missing. The turn's agent and tool rows follow from the same snapshot.
    private func weaveSteers(into list: inout [Message], of chat: ChatInfo) -> Bool {
        guard !chat.steers.isEmpty, let live = list.lastIndex(where: { $0.streaming }) else { return false }
        let sent = chat.steers.map { Message.fromServer(role: .user, text: $0.text) }
        let turn = Message.fromServer(role: .user, text: chat.userText)
        let mine = list[..<live].indices.filter { list[$0].role == .user && !list[$0].queued }
        // Where the turn begins: its own message, with nothing of the user's after it but messages it took in.
        let start = mine.firstIndex { i in
            guard list[i].sameTurn(as: turn) else { return false }
            var rest = sent[...]
            for j in mine where j > i {
                guard let k = rest.firstIndex(where: { $0.sameTurn(as: list[j]) }) else { return false }
                rest = rest[(k + 1)...]
            }
            return true
        }
        guard let start, mine.count - start - 1 < sent.count else { return false }
        let begin = mine[start] + 1
        let old = Array(list[begin...live])
        var bubbles = old.filter { $0.role == .assistant }
        let last = bubbles.removeLast()
        // Question forms settled so far, by where in the whole reply they sit.
        var forms: [(at: Int, form: AnsweredForm)] = []
        var said = 0
        for bubble in bubbles + [last] {
            forms += bubble.answered.map { (said + $0.at, $0) }
            said += bubble.text.unicodeScalars.count
        }
        let starts = [0] + chat.steers.map(\.at)
        let scalars = Array(chat.partial.unicodeScalars)
        var laid: [Message] = []
        for (k, from) in starts.enumerated() {
            let final = k == starts.count - 1
            let to = final ? scalars.count : starts[k + 1]
            var words = String.UnicodeScalarView()
            words.append(contentsOf: scalars[min(from, scalars.count)..<min(max(from, to), scalars.count)])
            var part = final ? last : Message(id: k < bubbles.count ? bubbles[k].id : UUID(), role: .assistant, text: "")
            part.text = String(words)
            part.agents = []
            part.tools = []
            part.answered = forms.filter { $0.at >= from && (final || $0.at < to) }.map { AnsweredForm($0.form, at: $0.at - from) }
            if final {
                part.startedAt = chat.replyBegan
                laid += old.filter { $0.role != .user && $0.role != .assistant }   // notes and shell rows in between
                laid.append(part)
            } else {
                part.durationMs = chat.steers[k].ms
                laid.append(part)
                // The bubble sent from here if it is still about, with its photos; else as the machine has it.
                if let i = old.firstIndex(where: { $0.role == .user && $0.sameTurn(as: sent[k]) }), !laid.contains(where: { $0.id == old[i].id }) {
                    laid.append(old[i])
                } else if let i = list.indices.first(where: { $0 > live && list[$0].queued && list[$0].sameTurn(as: sent[k]) }) {
                    var mine = list.remove(at: i)
                    mine.queued = false
                    laid.append(mine)
                } else {
                    laid.append(sent[k])
                }
            }
        }
        list.replaceSubrange(begin...live, with: laid)
        return true
    }

    /// Which bubble of the running turn a row belongs in (`before`: how many rows each message sent into the reply
    /// came after), and how far into that bubble. The live one when the turn wasn't split, or not as the machine has it.
    private func place(row index: Int, at: Int, before: [Int], starts: [Int], in list: [Message], live: Int) -> (Int, Int) {
        let bubbles = Array(list[...live].indices.filter { list[$0].role == .assistant }.suffix(before.count + 1))
        guard bubbles.count == before.count + 1 else { return (live, at) }
        let k = before.filter { $0 <= index }.count
        return (bubbles[k], max(0, at - (k == 0 ? 0 : starts[k - 1])))
    }

    private func remove(chat id: String, movedTo: String? = nil) {
        closedChats.insert(id)
        keptRows[id] = nil
        chats.removeAll { $0.id == id }
        transcripts[id] = nil
        liveAgents[id] = nil
        crewAgents[id] = nil
        questionsByChat[id] = nil
        loadedHistory[id] = nil
        if activeChatID == id {
            player.stop()
            if let movedTo, chats.contains(where: { $0.id == movedTo }) {
                select(chat: movedTo)
            } else {
                activeChatID = lastChat?.id
                pendingQuestions = active.flatMap { questionsByChat[$0.id] }
            }
        }
    }

    private func setBusy(_ chat: String, _ value: Bool) {
        if let idx = chats.firstIndex(where: { $0.id == chat }) {
            chats[idx].busy = value
            if !value { chats[idx].waiting = false; chats[idx].background = "" }
        }
        if !value { liveAgents[chat] = nil }
    }

    /// The reply is finished and only background work is left (`label`), or the model is at work again (""): the
    /// bubble's timer holds still meanwhile, and it is drawn as the finished reply it is.
    private func setBackground(_ chat: String, _ label: String) {
        if let idx = chats.firstIndex(where: { $0.id == chat }), chats[idx].background != label { chats[idx].background = label }
        if !label.isEmpty { flushDeltas() }
        withStreaming(chat) { Self.hold(&$0, !label.isEmpty) }
    }

    private static func hold(_ m: inout Message, _ on: Bool) {
        guard m.held != on else { return }
        m.held = on
        if on { m.pausedAt = m.pausedAt ?? .now; m.status = "" } else { resumeTimer(&m) }
    }

    /// The timer carries on from where it stopped.
    private static func resumeTimer(_ m: inout Message) {
        if let paused = m.pausedAt { m.startedAt = m.startedAt?.addingTimeInterval(Date().timeIntervalSince(paused)) }
        m.pausedAt = nil
    }

    private func noteAgent(_ frame: [String: Any], id: String, chat: String) {
        var rows = liveAgents[chat] ?? []
        if let i = rows.firstIndex(where: { $0.id == id }) {
            rows[i].apply(frame)
        } else {
            var row = AgentRow(id: id, at: frame["at"] as? Int ?? 0)
            row.apply(frame)
            rows.append(row)
        }
        liveAgents[chat] = rows
    }

    /// Stop one of the open chat's running agents; the reply and the other agents carry on.
    func stopAgent(_ id: String, chat: String) {
        sendFrame(["type": "stop_agent", "id": id], chat: chat)
    }

    /// Stop a chat's turn: the reply if it is still being written, and every agent under it.
    func stopAll(chat: String) {
        sendFrame(["type": "cancel"], chat: chat)
    }

    private var streamed: [String: Int] = [:]  // chat id → characters of the running reply so far
    /// The chat on screen has had words of its running reply.  Before that, all it can have said is the
    /// "Hmm." filler.
    var replyStarted: Bool {
        guard let chat = active else { return false }
        if chat.source == "phone" { return messages.last.map { $0.streaming && !$0.text.isEmpty } ?? false }
        return (streamed[chat.id] ?? 0) > 0
    }
    private var splitAt: [String: Int] = [:]   // …and where the last message sent into it split it
    /// Streamed text not drawn yet.  The model's words reach the machine in bursts (a handful of chunks at once, then
    /// a pause of a third of a second), so each burst is let out a few characters a frame and the reply flows.
    private var pendingDeltas: [String: String] = [:]
    private var drip: FrameTicker?

    private static func dropCodePoints(_ text: String, _ count: Int) -> String {
        let scalars = text.unicodeScalars
        let cut = scalars.index(scalars.startIndex, offsetBy: min(max(0, count), scalars.count))
        return String(text[cut...])
    }

    private func dripDeltas(_ dt: Double) {
        let share = min(1, dt / 0.2)   // the backlog drains with a fifth-of-a-second time constant
        for (chat, text) in pendingDeltas {
            let n = max(1, Int((Double(text.count) * share).rounded(.up)))
            let out = String(text.prefix(n))
            pendingDeltas[chat] = n < text.count ? String(text.dropFirst(n)) : nil
            withStreaming(chat) { $0.text += out; $0.status = "" }
        }
        if pendingDeltas.isEmpty { drip?.stop(); drip = nil }
    }

    private func flushDeltas() {
        drip?.stop()
        drip = nil
        let pending = pendingDeltas
        pendingDeltas = [:]
        for (chat, text) in pending { withStreaming(chat) { $0.text += text; $0.status = "" } }
    }
    /// Where an agent row already sits: (message index, row index).
    private func agentRow(_ id: String, in list: [Message]) -> (Int, Int)? {
        for m in list.indices.reversed() where list[m].role == .assistant {
            if let i = list[m].agents.firstIndex(where: { $0.id == id }) { return (m, i) }
        }
        return nil
    }

    private func toolRow(_ id: String, in list: [Message]) -> (Int, Int)? {
        for m in list.indices.reversed() where list[m].role == .assistant {
            if let i = list[m].tools.firstIndex(where: { $0.id == id }) { return (m, i) }
        }
        return nil
    }

    /// A chat snapshot mid-reply carries the reply's agent rows (with where each started and when):
    /// a phone that reconnects, or opens a chat another device started, shows them with real timers.
    private func applyAgents(_ raw: Any?, chat: String) {
        guard let frames = raw as? [[String: Any]], !frames.isEmpty else { return }
        for frame in frames { if let id = frame["id"] as? String { noteAgent(frame, id: id, chat: chat) } }
        guard var list = transcripts[chat], let idx = list.lastIndex(where: { $0.streaming }) else { return }
        let steers = chats.first { $0.id == chat }?.steers ?? []
        for (n, frame) in frames.enumerated() {
            guard let id = frame["id"] as? String else { continue }
            if let (m, i) = agentRow(id, in: list) {
                list[m].agents[i].apply(frame)
            } else {
                let (m, at) = place(row: n, at: frame["at"] as? Int ?? Int.max, before: steers.map(\.agents), starts: steers.map(\.at), in: list, live: idx)
                var row = AgentRow(id: id, at: min(max(0, at), list[m].text.unicodeScalars.count))
                row.apply(frame)
                list[m].agents.append(row)
                list[m].agents.sort { $0.at < $1.at }
            }
        }
        transcripts[chat] = list
    }

    /// Rebuild calls already in progress when this phone joins or reconnects mid-reply.
    private func applyTools(_ raw: Any?, chat: String) {
        guard let frames = raw as? [[String: Any]], !frames.isEmpty, var list = transcripts[chat],
              let idx = list.lastIndex(where: { $0.streaming }) else { return }
        let steers = chats.first { $0.id == chat }?.steers ?? []
        for (n, frame) in frames.enumerated() {
            guard let id = frame["id"] as? String else { continue }
            if let (m, i) = toolRow(id, in: list) {
                list[m].tools[i].apply(frame)
            } else {
                let (m, at) = place(row: n, at: frame["at"] as? Int ?? Int.max, before: steers.map(\.tools), starts: steers.map(\.at), in: list, live: idx)
                // An older Vision says nothing of `steers`: what this phone saw split off is all there is to go by.
                let local = steers.isEmpty && at != .max ? at - (splitAt[chat] ?? 0) : at
                var row = ToolRow(id: id, at: min(max(0, local), list[m].text.unicodeScalars.count))
                row.apply(frame)
                list[m].tools.append(row)
                list[m].tools.sort { $0.at < $1.at }
            }
        }
        transcripts[chat] = list
    }

    private func withStreaming(_ chat: String, _ change: (inout Message) -> Void) {
        guard var list = transcripts[chat], let idx = list.lastIndex(where: { $0.streaming }) else { return }
        change(&list[idx])
        transcripts[chat] = list
    }

    /// The bubble a reply streams into: `since` is when its turn began, which its timer counts from.
    private static func liveReply(text: String = "", since: Date?) -> Message {
        var reply = Message(role: .assistant, text: text, status: text.isEmpty ? "working…" : "", streaming: true)
        reply.startedAt = since
        return reply
    }

    private func finishStreaming(_ chat: String, text: String?, error: String, durationMs: Int? = nil) {
        var list = transcripts[chat] ?? []
        guard let idx = list.lastIndex(where: { $0.streaming }) else {
            if !error.isEmpty { list.append(Message(role: .note, text: error)); transcripts[chat] = list }
            return
        }
        if let text, !text.isEmpty { list[idx].text = text }
        if !error.isEmpty {
            if error == "cancelled" {
                list[idx].text += (list[idx].text.isEmpty ? "" : "\n\n") + "(cancelled)"
            } else {
                let body = list[idx].text.trimmingCharacters(in: .whitespacesAndNewlines)
                let note = "Vision could not answer: \(error)"
                if body != error && body != note && !body.hasSuffix(note) {
                    list[idx].text += (list[idx].text.isEmpty ? "" : "\n\n") + note
                }
                list[idx].isError = true
            }
        }
        list[idx].status = ""
        list[idx].held = false
        list[idx].streaming = false
        // The machine's figure when it gave one (an older Vision did not): else what this phone counted.
        let ended = list[idx].pausedAt ?? Date()
        list[idx].durationMs = durationMs ?? list[idx].startedAt.map { Int(ended.timeIntervalSince($0) * 1000) }
        list[idx].pausedAt = nil
        transcripts[chat] = list
    }

    private var historyGeneration: [String: Int] = [:]
    private var loadedHistory: [String: String] = [:]   // chat id → history_id the transcript was loaded from
    private var searchHistory: [String: (historyID: String, messages: [(index: Int, message: Message)])] = [:]
    /// The chat's transcript is the machine's, not just the one kept from last time (a chat on this phone always is).
    func historyLanded(_ id: String?) -> Bool {
        guard let id else { return true }
        return loadedHistory[id] != nil || phoneRecords.contains { $0.id == id }
    }
    private var leftQueue: [String: [Message]] = [:]     // chat id → queued messages removed or sent now here since its last turn began

    // MARK: - HTTP

    private func request(_ path: String, query: [String: String] = [:], method: String = "GET", json: [String: Any]? = nil,
                         base: URL? = nil, bearer: String? = nil) throws -> URLRequest {
        let token = bearer ?? token
        guard let base = base ?? activeBase, !token.isEmpty, var parts = URLComponents(url: base, resolvingAgainstBaseURL: false) else {
            throw ClientError.notConfigured
        }
        parts.path = base.path + "/" + path
        if !query.isEmpty { parts.queryItems = query.map { URLQueryItem(name: $0.key, value: $0.value) } }
        guard let url = parts.url else { throw ClientError.notConfigured }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.timeoutInterval = 60
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let json {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: json)
        }
        return req
    }

    /// The request as it is really sent. To an address that isn't HTTPS the key goes only once whatever answers there
    /// has proved it is the paired computer, and then to that computer's own HTTPS port (Proven). One that can't prove
    /// it is as good as not there: the next address is tried.
    private func proven(_ req: URLRequest) async throws -> URLRequest {
        guard let url = req.url, let auth = req.value(forHTTPHeaderField: "Authorization") else { return req }
        guard let routed = await Proven.route(url, token: String(auth.dropFirst("Bearer ".count))) else { throw URLError(.cannotConnectToHost) }
        var req = req
        req.url = routed
        return req
    }

    /// A key of this phone's own in place of the pairing key (POST /devices), asked for once: one phone's key can then be
    /// taken away without the others pairing again, and the pairing key changed without this phone noticing.
    private func takeOwnKey() {
        guard !takingOwnKey, !token.isEmpty, !token.hasPrefix("vd_"), let mine = currentConnection?.id else { return }
        takingOwnKey = true
        let pairingKey = token
        Task { [weak self] in
            guard let self else { return }
            defer { self.takingOwnKey = false }
            guard let req = try? self.request("devices", method: "POST", json: ["name": UIDevice.current.name, "kind": "iphone"]),
                  let data = try? await self.perform(req), let said = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                  let key = said["key"] as? String, key.hasPrefix("vd_"), let made = said["id"] as? String else { return }
            var kept = self.token == pairingKey && self.currentConnection?.id == mine
            if kept {
                Keychain.set(key, for: "token.\(mine)")
                kept = Keychain.get("token.\(mine)") == key
            }
            guard kept else {
                // Not kept (another computer is in use by now, or the keychain wouldn't take it): given back, or the
                // next launch would ask for one more, and the computer's list would fill with keys nobody holds.
                if let back = try? self.request("devices/\(made)", method: "DELETE", bearer: pairingKey) { _ = try? await self.perform(back) }
                return
            }
            Proven.proves(key)   // the same computer: what it proved under the pairing key holds for this one
            self.token = key     // (kept, and shared with the widgets)
        }
    }

    private func perform(_ req: URLRequest) async throws -> Data {
        let req = try await proven(req)
        let (data, response) = try await session.data(for: req)
        guard let http = response as? HTTPURLResponse else { throw ClientError.badResponse }
        guard (200..<300).contains(http.statusCode) else {
            let detail = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"]
            throw ClientError.http(http.statusCode, detail.map { "\($0)" } ?? "")
        }
        return data
    }

    func health() async throws -> Hello {
        try await JSONDecoder().decode(Hello.self, from: perform(request("health")))
    }

    /// A finished reply as the pieces to read it aloud in: speakable sentences, code and markdown left out.
    func readAloudPieces(_ text: String) async throws -> [String] {
        let reply = try await JSONSerialization.jsonObject(with: perform(request("speak/pieces", method: "POST", json: ["text": text])))
        return (reply as? [String: Any])?["pieces"] as? [String] ?? []
    }

    /// One piece in Vision's voice, as a WAV.  Throws when the voice is off on the computer (503) or can't load.
    func speakWav(_ piece: String, wait: TimeInterval = 30) async throws -> Data {
        var req = try request("speak", method: "POST", json: ["text": piece, "spoken": true])
        req.timeoutInterval = wait   // the first piece may wait for the voice to load; past this the phone's own takes over
        return try await perform(req)
    }

    /// Upload a WAV recording; the machine's Whisper returns the words.
    func transcribe(_ file: URL) async throws -> String {
        try await transcribe(wav: Data(contentsOf: file), preview: false)
    }

    /// The live words while you talk: the utterance so far, not logged by the machine. Throws when the
    /// machine's Whisper isn't on the GPU, so the phone's own preview takes over.
    func previewWords(_ wav: Data, wait: TimeInterval = 8) async throws -> String {
        try await transcribe(wav: wav, preview: true, wait: wait)
    }

    func transcribe(wav: Data, preview: Bool = false, wait: TimeInterval = 60) async throws -> String {
        let boundary = "vision-\(UUID().uuidString)"
        var body = Data()
        body.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech.wav\"\r\nContent-Type: audio/wav\r\n\r\n".utf8))
        body.append(wav)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        var req = try request("transcribe", query: preview ? ["preview": "1"] : [:], method: "POST")
        req.timeoutInterval = wait
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        let reply = try await JSONDecoder().decode([String: String].self, from: perform(req))
        return reply["text"] ?? ""
    }

    /// Upload a photo; the machine saves it and returns the path the brain will read it from.
    func upload(_ jpeg: Data) async throws -> String {
        let boundary = "vision-\(UUID().uuidString)"
        var body = Data()
        body.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"photo.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n".utf8))
        body.append(jpeg)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        var req = try request("upload", method: "POST")
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        let reply = try await JSONDecoder().decode([String: String].self, from: perform(req))
        guard let path = reply["path"] else { throw ClientError.badResponse }
        return path
    }

    /// Upload a video clip. The machine cuts it into frames and transcribes its sound before answering,
    /// so this waits longer than a photo.
    func uploadVideo(_ file: URL) async throws -> String {
        try await uploadFile(file, name: "video.mp4", type: "video/mp4")
    }

    /// Upload a file from disk under its own name; the body streams from disk rather than memory.
    func uploadFile(_ file: URL, name: String, type: String = "application/octet-stream") async throws -> String {
        let boundary = "vision-\(UUID().uuidString)"
        let body = FileManager.default.temporaryDirectory.appendingPathComponent("upload-\(UUID().uuidString)")
        FileManager.default.createFile(atPath: body.path, contents: nil)
        defer { try? FileManager.default.removeItem(at: body) }
        let out = try FileHandle(forWritingTo: body)
        let quoted = name.replacingOccurrences(of: "\"", with: "'").replacingOccurrences(of: "\r", with: "").replacingOccurrences(of: "\n", with: "")
        try out.write(contentsOf: Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(quoted)\"\r\nContent-Type: \(type)\r\n\r\n".utf8))
        let input = try FileHandle(forReadingFrom: file)
        while let chunk = try input.read(upToCount: 1 << 20), !chunk.isEmpty { try out.write(contentsOf: chunk) }
        try input.close()
        try out.write(contentsOf: Data("\r\n--\(boundary)--\r\n".utf8))
        try out.close()
        var req = try request("upload", method: "POST")
        req.timeoutInterval = 300
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req = try await proven(req)
        let (data, response) = try await session.upload(for: req, fromFile: body)
        guard let http = response as? HTTPURLResponse else { throw ClientError.badResponse }
        guard (200..<300).contains(http.statusCode) else {
            let detail = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["detail"]
            throw ClientError.http(http.statusCode, detail.map { "\($0)" } ?? "")
        }
        guard let path = try JSONDecoder().decode([String: String].self, from: data)["path"] else { throw ClientError.badResponse }
        return path
    }

    /// A picture a reply shows (`![caption](/abs/path.png)`), fetched from the machine by its path there.
    func replyImage(path: String) async -> UIImage? {
        if let cached = replyImageCache.object(forKey: path as NSString) { return cached }
        guard let req = try? request("image", query: ["path": path]), let data = try? await perform(req),
              let image = UIImage(data: data) else { return nil }
        replyImageCache.setObject(image, forKey: path as NSString, cost: cacheCost(image))
        if replyImageSizes[path] != image.size {
            if replyImageSizes.count >= 500 { replyImageSizes.removeAll() }   // kept small; a size lost is learned again
            replyImageSizes[path] = image.size
            UserDefaults.standard.set(replyImageSizes.mapValues { [Double($0.width), Double($0.height)] }, forKey: "replyImageSizes")
        }
        return image
    }

    /// A reply picture already in memory, so its bubble draws it in the very first frame.
    func cachedReplyImage(path: String) -> UIImage? {
        replyImageCache.object(forKey: path as NSString)
    }

    /// A reply picture's size, once it has been fetched before.
    func replyImageSize(path: String) -> CGSize? {
        replyImageSizes[path]
    }

    /// A video sent earlier, streamed from the machine (by its path there) for the in-app player.
    func videoAsset(path: String) -> AVURLAsset? {
        guard let asked = try? request("videos/\((path as NSString).lastPathComponent)").url, let url = Proven.known(asked, token: token) else { return nil }
        guard Proven.pin(url.host() ?? "", url.port ?? 443) != nil else {
            return AVURLAsset(url: url, options: ["AVURLAssetHTTPHeaderFieldsKey": ["Authorization": "Bearer \(token)"]])
        }
        // The computer's own HTTPS port: the player can't check its certificate by fingerprint, so the bytes are
        // fetched here, through the session that does, and handed to it.
        return PinnedVideo.asset(url, bearer: token, session: session)
    }

    /// The machine's queue for a chat is the one that counts: a message queued elsewhere (the machine, another
    /// phone, or before the app was reopened) shows up, and one taken out elsewhere goes. One sent from here that
    /// the machine hasn't listed yet is still on its way, so it stays.
    private func syncQueued(_ chat: ChatInfo) {
        guard var list = transcripts[chat.id] else { return }
        let theirs = chat.queued.map { text -> Message in
            var m = Message.fromServer(role: .user, text: text)
            m.queued = true
            m.queueSeen = true
            return m
        }
        let left = leftQueue[chat.id] ?? []
        var changed = false
        for i in list.indices.reversed() where list[i].queued {
            if theirs.contains(where: { $0.sameTurn(as: list[i]) }) {
                if !list[i].queueSeen { list[i].queueSeen = true; changed = true }
            } else if list[i].queueSeen {
                list.remove(at: i)   // listed before, gone now: removed or sent in from elsewhere
                changed = true
            }
        }
        for m in theirs where !list.contains(where: { $0.queued && $0.sameTurn(as: m) }) && !left.contains(where: { $0.sameTurn(as: m) }) {
            list.append(m)
            changed = true
        }
        if changed { transcripts[chat.id] = list }
    }

    /// Recover a chat's typed and spoken turns from the machine, including after a reconnect.
    func fetchHistory(chat id: String) async {
        // Whatever came back, the chat opened from another computer's row has had its look.
        defer { if landing == id, connection == .online { landing = nil } }
        guard let wanted = chats.first(where: { $0.id == id })?.historyID else { return }
        let generation = historyGeneration[id, default: 0]
        guard let req = try? request("history", query: ["limit": "60", "chat": id]), let data = try? await perform(req),
              let items = try? JSONDecoder().decode([HistoryItem].self, from: data) else { return }
        guard let now = chats.first(where: { $0.id == id }), now.historyID == wanted,
              generation == historyGeneration[id, default: 0] else { return }
        let current = transcripts[id] ?? []
        // The part of the transcript history must not touch: the turn in flight (its user bubble onward)
        // while busy, otherwise just the trailing notes.
        let inFlight = Message.fromServer(role: .user, text: now.userText)
        let tailStart: Int
        if now.busy {
            let userStart = current.lastIndex { !now.userText.isEmpty && $0.sameTurn(as: inFlight) }
            tailStart = userStart ?? current.lastIndex { $0.streaming } ?? current.endIndex
        } else {
            tailStart = current.endIndex - current.reversed().prefix(while: { $0.role == .note }).count
        }
        var tail = Array(current[tailStart...])
        // What jobs said during the reply under way: it stands after that reply, which isn't among the rows yet.
        let late = items.filter { $0.late ?? false }.flatMap { $0.updates ?? [] }
        var fresh = items.filter { !($0.late ?? false) }.map { item -> Message in
            // "note": a project's threads reporting back, a line rather than anyone's bubble.
            if item.role == "shell" {
                var row = Message(role: .shell, text: item.text)
                row.shellOutput = item.output ?? ""
                row.shellCode = item.code
                row.shellRunning = item.running ?? false
                return row
            }
            if let news = item.news { return news }
            var m = Message.fromServer(role: item.role == "user" ? .user : item.role == "note" ? .note : .assistant, text: item.text)
            if item.role == "note", let picture = item.picture, !picture.isEmpty { m.picture = picture }
            if let error = item.error, !error.isEmpty {
                m.text += (m.text.isEmpty ? "" : "\n\n") + "Vision could not answer: \(error)"
                m.isError = true
            }
            m.agents = (item.agents ?? []).map(AgentRow.init)
            m.tools = (item.tools ?? []).map(ToolRow.init)
            m.durationMs = item.duration_ms
            m.cards = (item.cards ?? []).filter { !$0.id.isEmpty }
            return m
        }
        Message.oneCardEach(&fresh)
        if now.busy, !now.userText.isEmpty, let i = fresh.lastIndex(where: { $0.sameTurn(as: inFlight) }) {
            // The session log may already hold the in-flight turn; the streaming bubble owns it until done.
            fresh.removeSubrange(i...)
        }
        // Keep the ids (and photos) of bubbles that are already on screen so the view (and its pinned turn) doesn't reset.
        // Notes are matched past on both sides: the machine keeps a thread report's, but not the screen's own.
        let shown = current[..<tailStart].filter { $0.role != .note }
        let spoken = fresh.indices.filter { fresh[$0].role != .note }
        var matched = 0
        for (i, j) in zip(spoken.reversed(), shown.indices.reversed()) {
            guard fresh[i].sameTurn(as: shown[j]) else { break }
            let restoredAgents = fresh[i].agents
            let restoredTools = fresh[i].tools
            let restoredCards = fresh[i].cards
            let took = fresh[i].durationMs ?? shown[j].durationMs   // the machine forgets it on a restart; the screen keeps it
            let shell = fresh[i]
            fresh[i] = Message(id: shown[j].id, role: fresh[i].role, text: fresh[i].text, images: shown[j].images, imagePaths: fresh[i].imagePaths, files: fresh[i].files)
            fresh[i].shellOutput = shell.shellOutput
            fresh[i].shellCode = shell.shellCode
            fresh[i].shellRunning = shell.shellRunning
            fresh[i].answered = shown[j].answered
            fresh[i].agents = restoredAgents.isEmpty ? shown[j].agents : restoredAgents
            fresh[i].tools = restoredTools.isEmpty ? shown[j].tools : restoredTools
            fresh[i].durationMs = took
            fresh[i].cards = restoredCards
            matched += 1
        }
        // The machine agrees with what is on screen: leave the list alone.  Swapping it for the (limit-trimmed,
        // note-free) copy would change the content above the pinned turn and shift the transcript.
        if !now.busy, matched >= 2 {
            var updated = current
            for message in spoken.suffix(matched).map({ fresh[$0] }) where message.role == .assistant {
                if let i = updated.firstIndex(where: { $0.id == message.id }) {
                    updated[i].agents = message.agents
                    updated[i].tools = message.tools
                    updated[i].durationMs = message.durationMs
                    updated[i].cards = message.cards
                }
            }
            // A thread's preview shown while this phone was away: the machine has it and the screen doesn't, and
            // no reply came with it to bring it in. It goes in after the row it follows there, behind any notes
            // already under that row, so previews stay in the order they were shown.
            var have = Set(updated.compactMap(\.picture))
            var after: UUID?
            for row in fresh {
                guard row.role == .note else { after = row.id; continue }
                guard let picture = row.picture, !have.contains(picture),
                      let anchor = after, var at = updated.firstIndex(where: { $0.id == anchor }) else { continue }
                at += 1
                while at < updated.endIndex, updated[at].role == .note { at += 1 }
                updated.insert(row, at: at)
                have.insert(picture)
            }
            Message.takeNews(from: fresh, into: &updated)
            let heard = Set(updated.flatMap(\.updates).map(\.key))   // (the reply it came during may have ended just now)
            let unheard = late.filter { !heard.contains($0.key) }
            if !unheard.isEmpty { Message.add(unheard, to: &updated) }
            Message.oneCardEach(&updated)
            if updated != current { transcripts[id] = updated }
            loadedHistory[id] = wanted
            return
        }
        // Keep historical search results and avoid duplicating previews.
        let fetched = Set(fresh.compactMap(\.picture))
        let retained = searchHistory[id].flatMap { $0.historyID == wanted ? $0.messages.map { $0.message } : nil } ?? []
        let older = retained.filter { row in !fresh.contains(where: { $0.sameTurn(as: row) }) && !tail.contains(where: { $0.sameTurn(as: row) }) }
        // Of what jobs said, the machine's rows hold all but what came since they were read. A message keeps its id, and so
        // its place on screen.
        let told = Set(fresh.flatMap(\.updates).map(\.key))
        var ids: Set<UUID> = []
        for i in fresh.indices where !fresh[i].updates.isEmpty {
            guard let here = current.first(where: { !ids.contains($0.id) && $0.shares(fresh[i].updates) }) else { continue }
            ids.insert(here.id)
            fresh[i] = Message(news: fresh[i].updates, id: here.id)
        }
        tail = tail.compactMap { row in
            guard !row.updates.isEmpty else { return row }
            let since = row.updates.filter { !told.contains($0.key) }
            return since.isEmpty ? nil : Message(news: since, id: ids.contains(row.id) ? UUID() : row.id)
        }
        if !late.isEmpty { Message.add(late, to: &tail) }
        var all = older + fresh + tail.filter { $0.picture.map { !fetched.contains($0) } ?? true }
        Message.joinNews(&all)
        transcripts[id] = all
        loadedHistory[id] = wanted
        loadImages(chat: id)
    }

    /// Photos the machine knows about but the phone hasn't got (a reloaded transcript, a turn sent from
    /// another client): fetch them by name and drop them into their bubbles.
    private func loadImages(chat id: String) {
        for message in transcripts[id] ?? [] where message.role == .user && message.images.count < message.imagePaths.count && !loadingImages.contains(message.id) {
            let paths = message.imagePaths
            loadingImages.insert(message.id)
            Task {
                defer { loadingImages.remove(message.id) }
                var images: [UIImage] = []
                for path in paths {
                    if let cached = uploadCache.object(forKey: path as NSString) { images.append(cached); continue }
                    let name = (path as NSString).lastPathComponent
                    guard let req = try? request("uploads/\(name)"), let data = try? await perform(req), let image = UIImage(data: data) else {
                        images.append(UIImage(systemName: "photo") ?? UIImage())
                        continue
                    }
                    let preview = await image.byPreparingThumbnail(ofSize: CGSize(width: 1024, height: 1024)) ?? image
                    uploadCache.setObject(preview, forKey: path as NSString, cost: cacheCost(preview))
                    images.append(preview)
                }
                guard var list = transcripts[id], let idx = list.firstIndex(where: { $0.id == message.id }) else { return }
                list[idx].images = images
                transcripts[id] = list
            }
        }
    }

    func fetchModels() async throws -> ModelCatalogue {
        var query: [String: String] = [:]
        if let id = active?.id {
            query["chat"] = id
        } else {
            // No chat open: the catalogue for the pick held for the next one, with that model's levels. With none,
            // the defaults: asked about no chat and no pick, "models" answers for the latest chat instead.
            if nextModel == nil && nextEffort == nil { return try await fetchDefaults() }
            if let nextModel { query["model"] = nextModel }
            if let nextEffort { query["effort"] = nextEffort }
        }
        return note(try await JSONDecoder().decode(ModelCatalogue.self, from: perform(request("models", query: query))))
    }

    /// The model and effort new chats start on (config.toml on the machine), with every model to choose from.
    func fetchDefaults() async throws -> ModelCatalogue {
        note(try await JSONDecoder().decode(ModelCatalogue.self, from: perform(request("defaults"))), defaults: true)
    }

    /// Every model to choose from, with the given model's effort levels (the default model's when empty).
    func fetchCatalogue(model: String) async throws -> ModelCatalogue {
        let query = model.isEmpty ? [:] : ["model": model]
        return try await JSONDecoder().decode(ModelCatalogue.self, from: perform(request("models", query: query)))
    }

    /// The defaults for new chats one computer has (its desk read or changed them). The one in use is where the next new
    /// chat starts, so its screen follows; this phone's own last-picked folder gives way to a folder chosen in Settings.
    func took(_ catalogue: ModelCatalogue, of id: UUID, folder: Bool) {
        guard id == currentConnection?.id else { return }
        _ = note(catalogue, defaults: true)
        if folder {
            lastFolder = nil
            machineFolder = catalogue.folder
        }
    }

    /// What a switch turned in Settings came to, ahead of the computer's own word.
    func took(voiceOn on: Bool, of id: UUID) {
        if id == currentConnection?.id { voiceOn = on }
        relook(id) { $0.voiceOn = on }
    }

    func took(voiceWarm on: Bool, of id: UUID) {
        if id == currentConnection?.id { voiceWarm = on }
        relook(id) { $0.voiceWarm = on }
    }

    func took(serverUpdate update: ServerUpdate?, of id: UUID) {
        // A frame may have said more by now: this answer only stands in until the first.
        if looks[id]?.serverUpdate?.underway != true { relook(id) { $0.serverUpdate = update } }
    }

    /// The machine's providers, drawn its way (a server added there gets its own icon and tint).
    func fetchProviders() {
        let machine = currentConnection?.id
        Task { [weak self] in
            guard let self else { return }
            defer {
                if machine == currentConnection?.id, connection == .online { keepUsageFresh() }
            }
            // Which account each provider's usage is asked for, ahead of the asking.
            _ = try? await fetchDefaults()
            if let list = try? await JSONDecoder().decode(ProviderList.self, from: perform(request("providers"))) {
                await MainActor.run {
                    guard machine == self.currentConnection?.id else { return }
                    ProviderStyle.take(list.providers)
                    self.providers = list.providers
                }
            }
        }
    }

    func fetchSessions() async throws -> [SessionRow] {
        try await JSONDecoder().decode([SessionRow].self, from: perform(request("sessions")))
    }

    /// Saved conversations on a paired computer, using its own credentials and fallback address.
    func fetchSessions(on saved: SavedConnection) async throws -> [SessionRow] {
        try await JSONDecoder().decode([SessionRow].self, from: ask(saved, "sessions").data)
    }

    /// Subscription usage for every provider, or one. The machine answers a slow read with its last good figures,
    /// marked `pending`; `wait` asks for the new ones.
    /// `account`: that one's, for a provider that has several.
    func fetchUsage(_ provider: String = "all", account: String? = nil, wait: Bool = false) async throws -> UsageReport {
        var query: [String: String] = ["provider": provider]
        if let account { query["account"] = account }
        if wait { query["wait"] = "true" }
        if let id = activeChatID { query["chat"] = id }
        return try await JSONDecoder().decode(UsageReport.self, from: perform(request("usage", query: query)))
    }

    /// Each account of a provider has limits of its own: where its figures are kept.
    private func usageKey(_ provider: String, _ account: String?) -> String {
        account.map { "\(provider)@\($0)" } ?? provider
    }

    /// …for the account the chat on screen runs on.
    func usageKey(_ provider: String) -> String { usageKey(provider, account(for: provider)) }

    /// A provider's figures for the account the chat on screen runs on; nil until they are read, never another's.
    func usageRow(_ provider: String) -> UsageReport.Provider? {
        usage?.index(provider, account(for: provider)).flatMap { usage?.providers[$0] }
    }

    /// What a reply said of its own provider's limits as it ended: the ring and the sheet move at once.
    private func takeUsage(_ seen: [String: Any]) {
        let windows = (seen["windows"] as? [[String: Any]] ?? []).compactMap { w in
            (w["label"] as? String).map {
                UsageReport.Window(label: $0, usedPercent: (w["used_percent"] as? NSNumber)?.doubleValue,
                                   resetsAt: (w["resets_at"] as? NSNumber)?.doubleValue, resets: w["resets"] as? String)
            }
        }
        guard let name = seen["provider"] as? String, !windows.isEmpty else { return }
        if usage == nil { usage = UsageReport(providers: [], at: Date().timeIntervalSince1970) }
        let account = (seen["account"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        if usage?.index(name, account) == nil {
            usage?.providers.append(.init(provider: name, label: ProviderStyle.title(name), plan: nil,
                                          account: account.map { BrainAccount(id: $0) }, windows: [], notes: [], at: nil))
        }
        if usage?.take(seen: windows, of: name, account: account) == true {
            let key = usageKey(name, account)
            usageSeenAt[key] = Date()
            lastLiveUsage[key] = usageSeenAt[key]
            usageFailed[key] = nil
            saveUsage()
        }
    }

    func refreshUsageForRing(_ name: String?) async {
        guard let name else { return }
        let key = usageKey(name)
        let moved = ringKey != nil && ringKey != key
        ringKey = key
        guard let at = usageSeenAt[key] else {
            // The first read comes on connecting; another account's, when a chat on it comes up.
            if moved, account(for: name) != nil { await Task { await self.readUsage(name) }.value }
            return
        }
        // Going between chats on two accounts reads neither again while its figures are fresh: Claude refuses frequent reads.
        if moved, at.timeIntervalSinceNow > -120 { return }
        let wait = 15 + at.timeIntervalSinceNow
        if lastLiveUsage[key] == at && wait > 10 { return } // a reply just supplied its limits
        if wait > 0 { try? await Task.sleep(for: .seconds(wait)) }
        guard !Task.isCancelled, usageSeenAt[key] == at else { return }
        await Task { await self.readUsage(name) }.value
    }

    private func readUsage(_ name: String) async {
        let account = account(for: name), key = usageKey(name, account)
        guard !usageReads.contains("all"), usageReads.insert(key).inserted else { return }
        let machine = currentConnection?.id
        let started = Date()
        defer { if machine == currentConnection?.id { usageReads.remove(key) } }
        do {
            var part = try await fetchUsage(name, account: account)
            guard machine == currentConnection?.id else { return }
            put(part, askedAt: started, account: account)
            if part.providers.contains(where: { $0.pending == true }) {
                // Those were the last good figures, shown meanwhile: now the new ones.
                part = try await fetchUsage(name, account: account, wait: true)
                guard machine == currentConnection?.id else { return }
                put(part, askedAt: started, account: account)
            }
        } catch {
            guard machine == currentConnection?.id, !Self.wasCancelled(error) else { return }
            usageError = error.localizedDescription
            for failed in name == "all" ? usageProviders.map({ usageKey($0) }) : [key] { usageFailed[failed] = error.localizedDescription }
        }
    }

    private static func wasCancelled(_ error: Error) -> Bool {
        error is CancellationError || (error as? URLError)?.code == .cancelled
    }

    /// Rows the machine read, in place of the ones shown. One that could not be read never blanks a card that has
    /// figures: they stay, marked with when they are from, and it is asked again soon.
    private func put(_ part: UsageReport, askedAt started: Date, account asked: String?) {
        if usage == nil { usage = UsageReport(providers: [], at: part.at) }
        for var row in part.providers {
            if row.account == nil { row.account = asked.map { BrainAccount(id: $0) } }
            let account = row.account?.id, key = usageKey(row.provider, account)
            usageFailed[key] = nil
            if let index = usage?.index(row.provider, account) {
                if let why = row.error, let old = usage?.providers[index], old.error == nil, !old.windows.isEmpty {
                    usageFailed[key] = why
                    if old.source != "snapshot" {
                        usage?.providers[index].source = "snapshot"
                        usage?.providers[index].at = usageSeenAt[key]?.timeIntervalSince1970
                    }
                    continue
                }
                let newer = (usageSeenAt[key] ?? .distantPast) > started
                let live = newer ? usage?.providers[index].windows : nil
                usage?.providers[index] = row
                if let live { _ = usage?.take(seen: live, of: row.provider, account: account) }
            } else {
                usage?.providers.append(row)
            }
            // Asked-at for figures still on their way, so the ones that follow count as newer.
            usageSeenAt[key] = row.pending == true ? max(started, usageSeenAt[key] ?? started) : Date()
        }
        saveUsage()
    }

    /// The report is kept on the phone for each computer, so the ring and the Usage sheet open on the last figures.
    private func saveUsage() {
        guard let id = currentConnection?.id, let usage, let data = try? JSONEncoder().encode(usage) else { return }
        UserDefaults.standard.set(data, forKey: "usage.\(id.uuidString)")
        UserDefaults.standard.set(Date().timeIntervalSince1970, forKey: "usageAt.\(id.uuidString)")
    }

    private func restoreUsage() {
        guard usage == nil, let id = currentConnection?.id,
              let data = UserDefaults.standard.data(forKey: "usage.\(id.uuidString)"),
              var kept = try? JSONDecoder().decode(UsageReport.self, from: data) else { return }
        let at = UserDefaults.standard.double(forKey: "usageAt.\(id.uuidString)")
        guard Date().timeIntervalSince1970 - at < 24 * 3600 else { return }   // a day on, it says nothing
        kept.providers.removeAll { $0.windows.isEmpty }
        for i in kept.providers.indices where kept.providers[i].source == "live" {
            kept.providers[i].source = "snapshot"
            kept.providers[i].at = at
        }
        usage = kept
    }

    func refreshUsage() async {
        guard !usageRefreshing else { return }
        let machine = currentConnection?.id
        usageRefreshing = true
        usageError = nil
        let names = providers.filter { $0.has_usage == true }.map(\.name)
        let began = Date()
        await withTaskGroup(of: Void.self) { group in
            for name in names.isEmpty ? ["all"] : names {
                group.addTask { await self.readUsage(name) }
            }
        }
        guard machine == currentConnection?.id else { return }
        if usageSeenAt.values.contains(where: { $0 >= began }) { usageFetchedAt = Date() }
        usageRefreshing = false
    }

    /// Spend one of a provider's banked resets (`id`'s, else the provider's pick). The fresh usage row it comes back with replaces the old one.
    func useBankedReset(_ provider: String, id: String? = nil) async throws -> UsageReport.ResetResult {
        var body: [String: Any] = ["provider": provider]
        let account = account(for: provider)   // whose reset the card shows
        if let account { body["account"] = account }
        if let id { body["id"] = id }
        if let id = activeChatID { body["chat"] = id }
        let result = try await JSONDecoder().decode(UsageReport.ResetResult.self,
                                                    from: perform(request("usage/reset", method: "POST", json: body)))
        if let i = usage?.index(provider, account) {
            var row = result.provider
            if row.account == nil { row.account = account.map { BrainAccount(id: $0) } }
            usage?.providers[i] = row
            saveUsage()
            usageSeenAt[usageKey(provider, account)] = Date()
            usageFetchedAt = Date()
        }
        return result
    }

    // MARK: - Library

    /// The Library, or one project's (what was sent in its chat, what its threads made, its replies' pictures).
    func fetchLibrary(project: String? = nil) async throws -> [LibraryItem] {
        let query = project.map { ["project": $0] } ?? [:]
        return try await JSONDecoder().decode([LibraryItem].self, from: perform(request("library", query: query)))
    }

    /// Delete a Library item from the machine, and forget any copy of it this session holds. From a project's
    /// Library, a thread's file only leaves the list (it belongs to the repo); something sent from here goes.
    func deleteLibraryItem(path: String, project: String? = nil) async throws {
        var query = ["path": path]
        if let project { query["project"] = project }
        _ = try await perform(request("library", query: query, method: "DELETE"))
        replyImageCache.removeObject(forKey: path as NSString)
        thumbCache.removeAllObjects()
    }

    /// A Library file fetched to this phone, under its own name, to open or save (GET /library/file).
    func libraryFile(_ item: LibraryItem, project: String? = nil) async throws -> URL {
        var query = ["path": item.path]
        if let project { query["project"] = project }
        let data = try await perform(request("library/file", query: query))
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("library-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let url = folder.appendingPathComponent(item.name.isEmpty ? (item.path as NSString).lastPathComponent : item.name)
        try data.write(to: url)
        return url
    }

    /// Delete several Library items in one go; the paths the machine actually deleted.
    func deleteLibraryItems(paths: [String]) async throws -> [String] {
        struct Deleted: Decodable { let deleted: [String] }
        let data = try await perform(request("library/delete", method: "POST", json: ["paths": paths]))
        let done = try JSONDecoder().decode(Deleted.self, from: data).deleted
        for path in done { replyImageCache.removeObject(forKey: path as NSString) }
        thumbCache.removeAllObjects()
        return done
    }

    /// A small picture of a library item (a video's first frame), cached for the session.
    func thumbnail(path: String, size: Int = 360) async -> UIImage? {
        let key = "\(size):\(path)"
        if let cached = thumbCache.object(forKey: key as NSString) { return cached }
        guard let req = try? request("thumb", query: ["path": path, "size": "\(size)"]), let data = try? await perform(req),
              let image = UIImage(data: data) else { return nil }
        thumbCache.setObject(image, forKey: key as NSString, cost: cacheCost(image))
        return image
    }

    // MARK: - Notifications

    /// Ask for permission (once; iOS remembers the answer) and for the device token. AppDelegate hands
    /// the token to `registerPush`, on every launch and every time the machine is reached again.
    private func enablePush() {
        #if DEBUG
        if CommandLine.arguments.contains("--no-push") { return }   // simulator screenshots: no permission alert on top
        #endif
        Task {
            let center = UNUserNotificationCenter.current()
            guard (try? await center.requestAuthorization(options: [.alert, .sound])) == true else { return }
            UIApplication.shared.registerForRemoteNotifications()
        }
    }

    /// Tell the machine where reminders and scheduled replies go: this phone's token and the app's bundle id.
    func registerPush(token hex: String) {
        guard isConfigured else { return }
        // The key goes to the machine over the paired connection and nowhere else; notifications come back sealed with it.
        var body: [String: Any] = ["token": hex, "key": PushKey.base64(PushKey.loadOrCreate()), "name": UIDevice.current.name]
        #if DEBUG
        body["sandbox"] = true   // a development build's token; the machine tries the other host if this is wrong
        #endif
        UserDefaults.standard.set(hex, forKey: "pushToken")
        let known = body
        // Every paired computer, not only the one in use: a reminder from any of them reaches this phone. Each gets
        // this phone's notification settings, with whether that computer is muted (Settings › Notifications).
        let prefs = NotificationPrefs.current
        var targets: [(bases: [URL], bearer: String, id: UUID?)] = activeBase.map { [([$0], token, currentConnection?.id)] } ?? []
        for saved in savedConnections where saved.id != currentConnection?.id {
            if let bearer = Keychain.get("token.\(saved.id)"), !bearer.isEmpty { targets.append((saved.bases, bearer, saved.id)) }
        }
        Task {
            // A build that comes with a relay (PushRelay) names it, so the machine needs no key to reach this phone.
            var sent = known
            if let relay = await PushRelay.shared.grant(kind: "device", token: hex) { sent["relay"] = relay }
            for target in targets {
                var body = sent
                body["prefs"] = prefs.forComputer(target.id)
                for base in target.bases {   // its main address, then its Wi-Fi one
                    guard let req = try? request("push/register", method: "POST", json: body, base: base, bearer: target.bearer) else { continue }
                    if (try? await perform(req)) != nil { break }
                }
            }
        }
    }

    /// The notification settings changed: every paired computer gets them again, with this phone's registration.
    /// Changes made in quick succession (a toggle flicked, a time dragged) go once, when they settle.
    func sendNotificationPrefs() {
        prefsResend?.cancel()
        prefsResend = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(800))
            guard !Task.isCancelled, let self, let hex = UserDefaults.standard.string(forKey: "pushToken") else { return }
            self.registerPush(token: hex)
        }
    }

    /// A test notification from the computer in use to every phone it knows (POST /push/test).
    func testPush() async throws -> (devices: Int, failed: [String]) {
        struct Answer: Decodable { let devices: Int; let failed: [String] }
        let answer = try JSONDecoder().decode(Answer.self, from: await perform(request("push/test", method: "POST", json: [:])))
        return (answer.devices, answer.failed)
    }

    /// Take this phone off a machine's notifications as the app leaves it (unpaired or deleted), so a phone once
    /// paired with someone else's computer stops getting their reminders. Switching to another keeps it on them.
    private func unregisterPush(from base: URL?, bearer: String) {
        guard let hex = UserDefaults.standard.string(forKey: "pushToken"), let base,
              let req = try? request("push/register/\(hex)", method: "DELETE", base: base, bearer: bearer) else { return }
        Task { _ = try? await perform(req) }
    }

    /// The chats' Lock Screen card as the machine in use sends it (vision/liveactivity.py); nothing when absent.
    private func applyCard(_ value: Any?) {
        guard let dict = value as? [String: Any], let data = try? JSONSerialization.data(withJSONObject: dict),
              let state = try? JSONDecoder().decode(VisionThreadsAttributes.ContentState.self, from: data) else { return }
        ThreadsLiveActivity.shared.apply(state, machine: currentConnection?.machine,
                                         onScreen: UIApplication.shared.applicationState == .active ? activeChatID : nil)
    }

    /// Hand the machine a token for the chats' card: "start" lets it start one, "card" changes and ends one.
    /// The push key rides along, so the words on the card come sealed for this phone. A card goes to the computer
    /// that started it (`machine`), which needn't be the one in use.
    func registerActivity(kind: String, token: String, machine: String? = nil) {
        // The card turned off in Settings › Notifications: the computer gets no token to start one with.
        guard isConfigured, kind != "start" || NotificationPrefs.current.liveCard else { return }
        var bases: [URL?] = [nil]
        var bearer: String?
        if let machine, machine != currentConnection?.machine {
            guard let saved = savedConnections.first(where: { $0.machine == machine }),
                  let key = Keychain.get("token.\(saved.id)"), !key.isEmpty else { return }
            (bases, bearer) = (saved.bases, key)
        }
        var body: [String: Any] = ["kind": kind, "token": token, "key": PushKey.base64(PushKey.loadOrCreate())]
        #if DEBUG
        body["sandbox"] = true
        #endif
        let known = body
        Task {
            var sent = known
            if let relay = await PushRelay.shared.grant(kind: kind, token: token) { sent["relay"] = relay }
            for base in bases {   // its main address, then its Wi-Fi one
                guard let req = try? request("push/activity", method: "POST", json: sent, base: base, bearer: bearer) else { continue }
                if (try? await perform(req)) != nil { break }
            }
        }
    }

    /// Settings › Notifications turned the card on or off: the computer in use gets the token to start one, or forgets it.
    func liveCardChanged(_ on: Bool) {
        if !on { ThreadsLiveActivity.shared.endAll() }
        guard let token = ThreadsLiveActivity.shared.startToken else { return }
        if on { registerActivity(kind: "start", token: token); return }
        guard let req = try? request("push/activity/\(token)", method: "DELETE") else { return }
        Task { _ = try? await perform(req) }
    }

    /// A tapped notification names the chat it came from, and (a newer Vision) the computer: one that isn't in use is
    /// switched to first. On a cold launch the chat list is not here yet: `applyHello` keeps the id as long as the
    /// machine still lists it.
    func open(notifiedChat id: String, machine: String? = nil) {
        conductor.sheet = nil   // Activity would be left over the chat
        if let machine, !hasConductor(id, of: machine), switchFor(machine: machine) {
            activeChatID = id
            pendingHistory = id
            return
        }
        if chats.contains(where: { $0.id == id }) {
            select(chat: id)
            Task { await fetchHistory(chat: id) }   // the reminder landed while the app was shut
        } else {
            activeChatID = id
        }
    }

    /// A project thread's notification tapped: the project's chat comes up and the thread opens over it
    /// (ThreadStrip takes `shownThread` once that chat is on screen).
    func open(notifiedProject project: String, thread: String, chat: String, sheet: Bool = false, machine: String? = nil) {
        // `sheet`: the scout's own sheet even with no thread to open (a request to approve, say).
        let switched = machine.map { switchFor(machine: $0) } ?? false
        shownThread = thread.isEmpty && !sheet ? nil : ShownThread(project: project, thread: thread)
        if switched {
            if !chat.isEmpty { activeChatID = chat; pendingHistory = chat }   // the projects come with its hello
            return
        }
        if let p = projects.first(where: { $0.id == project }) {
            openProject(p)
        } else if !chat.isEmpty {
            open(notifiedChat: chat)   // cold start: the projects arrive with hello, the chat is picked from it
        }
    }

    /// While connected: refresh when the report is missing or older than `usageInterval`, then wait out
    /// the rest of the interval. Coming back from the background only fetches if it has gone stale.
    /// The providers that couldn't be read for the account in use: another account's failure waits for its chat.
    private var failedNow: [String] { usageProviders.filter { usageFailed[usageKey($0)] != nil } }

    private func keepUsageFresh() {
        restoreUsage()
        usageTask?.cancel()
        usageTask = Task { [weak self] in
            var retry: TimeInterval = 30
            while !Task.isCancelled {
                guard let self else { return }
                for name in self.failedNow { await self.readUsage(name) }
                let age = self.usageFetchedAt.map { -$0.timeIntervalSinceNow } ?? .infinity
                if age >= Self.usageInterval {
                    await self.refreshUsage()
                }
                var wait = Self.usageInterval - (self.usageFetchedAt.map { -$0.timeIntervalSinceNow } ?? 0)
                // A provider that couldn't be read is asked again in half a minute, then ever less often.
                retry = self.failedNow.isEmpty ? 30 : min(retry * 2, Self.usageInterval)
                if !self.failedNow.isEmpty { wait = min(wait, retry / 2) }
                try? await Task.sleep(for: .seconds(max(wait, 30)))
            }
        }
    }
}


// MARK: - phone chats

extension VisionClient {
    private static func phoneInfo(_ record: PhoneChatRecord, busy: Bool = false) -> ChatInfo {
        let model = PhoneModel.named(record.model)
        var info = ChatInfo(["chat": record.id, "source": "phone", "title": record.title, "provider": "iPhone",
                             "model": model?.label ?? record.model, "model_id": record.model,
                             "created": record.created, "updated": record.updated])!
        info.pinned = record.pinned
        info.busy = busy
        return info
    }

    private static func messages(_ record: PhoneChatRecord) -> [Message] {
        record.turns.map { turn in
            var message = Message(role: turn.role == "user" ? .user : turn.role == "note" ? .note : .assistant, text: turn.text)
            message.durationMs = turn.durationMs
            message.isError = turn.error ?? false
            message.tools = (turn.tools ?? []).map { saved in
                var row = ToolRow(id: saved.id, at: saved.at)
                row.name = saved.name
                row.detail = saved.detail
                row.output = saved.output
                row.isError = saved.error
                row.done = true
                return row
            }
            return message
        }
    }

    fileprivate func loadPhoneChats() {
        PhoneRunner.shared.onTool = { [weak self] chat, event in self?.phoneTool(event, in: chat) }
        phoneRecords = PhoneChatStore.load()
        for record in phoneRecords {
            chats.append(Self.phoneInfo(record))
            transcripts[record.id] = Self.messages(record)
        }
    }

    /// A new chat on the phone with `model`, on screen at once; returns its id.
    fileprivate func openPhoneChat(model: String) -> String {
        let now = Date().timeIntervalSince1970
        let record = PhoneChatRecord(id: "phone-" + UUID().uuidString, title: "", model: model, created: now, updated: now, pinned: false, turns: [])
        phoneRecords.append(record)
        chats.append(Self.phoneInfo(record))
        transcripts[record.id] = []
        if inCall { callMovedTo = record.id }
        draft = nil
        pendingQuestions = nil
        phoneDraftModel = nil
        activeChatID = record.id
        PhoneChatStore.save(phoneRecords)
        return record.id
    }

    fileprivate func setPhoneModel(_ model: PhoneModel, in chat: String) {
        guard let i = phoneRecords.firstIndex(where: { $0.id == chat }), phoneRecords[i].model != model.id else { return }
        phoneRecords[i].model = model.id
        PhoneRunner.shared.forget(chat: chat)
        if let c = chats.firstIndex(where: { $0.id == chat }) {
            chats[c].model = model.label
            chats[c].modelID = model.id
        }
        PhoneChatStore.save(phoneRecords)
    }

    fileprivate func closePhone(_ id: String) {
        phoneReplies[id]?.cancel()
        phoneReplies[id] = nil
        PhoneRunner.shared.forget(chat: id)
        phoneRecords.removeAll { $0.id == id }
        PhoneChatStore.save(phoneRecords)
        chats.removeAll { $0.id == id }
        transcripts[id] = nil
        if activeChatID == id { activeChatID = lastChat?.id }
    }

    /// A message to the phone's own model, and its reply streamed in as it is written.
    fileprivate func sendPhone(_ text: String, in id: String, voice: Bool = false) {
        guard let r = phoneRecords.firstIndex(where: { $0.id == id }) else { return }
        if let running = phoneReplies[id] {
            // Said during a call while a reply is still being written: that reply stops and this one follows.
            guard voice else { toast = "Wait for the reply, or stop it"; return }
            running.cancel()
            Task { [weak self] in
                await running.value
                self?.sendPhone(text, in: id, voice: true)
            }
            return
        }
        guard let model = PhoneModel.named(phoneRecords[r].model), PhoneModels.shared.isReady(model) else {
            toast = "That model isn't on this iPhone. Download it in Settings."
            return
        }
        player.stop()
        let history = phoneRecords[r].turns.compactMap { turn -> PhoneTurn? in
            guard turn.role != "note", !(turn.error ?? false) else { return nil }
            return PhoneTurn(user: turn.role == "user", text: turn.text)
        }
        let now = Date()
        phoneRecords[r].turns.append(.init(role: "user", text: text))
        phoneRecords[r].updated = now.timeIntervalSince1970
        if phoneRecords[r].title.isEmpty { phoneRecords[r].title = Self.phoneTitle(text) }
        PhoneChatStore.save(phoneRecords)
        if let c = chats.firstIndex(where: { $0.id == id }) {
            chats[c] = Self.phoneInfo(phoneRecords[r], busy: true)
        }
        var reply = Self.liveReply(since: now)
        reply.status = PhoneRunner.shared.isLoaded(model) ? "thinking…" : "loading \(model.label)…"
        transcripts[id, default: []].append(Message(role: .user, text: text))
        transcripts[id, default: []].append(reply)

        phoneReplies[id] = Task { [weak self] in
            var raw = ""
            var shown = Date.distantPast
            var failure: String?
            var cutter = SentenceCutter()   // during a call, the reply is read out a sentence at a time
            do {
                for try await piece in PhoneRunner.shared.reply(chat: id, model: model, history: history, prompt: text) {
                    raw += piece
                    // A token at a time would redraw the transcript a hundred times a second: twenty is plenty.
                    if Date().timeIntervalSince(shown) > 0.05 {
                        shown = Date()
                        let seen = ThinkStrip.visible(raw)
                        self?.withStreaming(id) { $0.text = seen.text; $0.status = seen.thinking || seen.text.isEmpty ? "thinking…" : "" }
                        if let say = self?.phoneSay, self?.activeChatID == id, !seen.thinking {
                            cutter.take(seen.text, final: false).forEach(say)
                        }
                    }
                }
                if let say = self?.phoneSay, self?.activeChatID == id {
                    cutter.take(ThinkStrip.visible(raw).text, final: true).forEach(say)
                }
            } catch is CancellationError {
                failure = "cancelled"
            } catch {
                failure = Task.isCancelled ? "cancelled" : error.localizedDescription
            }
            self?.endPhoneReply(id, raw: raw, failure: failure)
        }
    }

    /// A tool the phone's model called (or that came back): its row in the running reply, where the reply had got to.
    private func phoneTool(_ event: PhoneToolEvent, in chat: String) {
        withStreaming(chat) { reply in
            if let i = reply.tools.firstIndex(where: { $0.id == event.id }) {
                reply.tools[i].done = event.done
                reply.tools[i].output = event.output
                reply.tools[i].isError = event.isError
            } else {
                var row = ToolRow(id: event.id, at: reply.text.unicodeScalars.count)
                row.name = event.name
                row.detail = event.detail
                reply.tools.append(row)
            }
            if !event.done { reply.status = "" }   // the row says what it is doing
        }
    }

    private func endPhoneReply(_ id: String, raw: String, failure: String?) {
        phoneReplies[id] = nil
        let text = ThinkStrip.visible(raw).text
        finishStreaming(id, text: text, error: failure ?? "")
        // A call cut off by Stop is over too.
        if var list = transcripts[id], let last = list.indices.last, list[last].tools.contains(where: { !$0.done }) {
            for i in list[last].tools.indices where !list[last].tools[i].done {
                list[last].tools[i].done = true
                list[last].tools[i].isError = true
            }
            transcripts[id] = list
        }
        guard let r = phoneRecords.firstIndex(where: { $0.id == id }) else { return }
        let done = transcripts[id]?.last
        var turn = PhoneChatRecord.Turn(role: "assistant", text: done?.text ?? text, durationMs: done?.durationMs)
        let calls = (done?.tools ?? []).map {
            PhoneChatRecord.Turn.Tool(id: $0.id, at: $0.at, name: $0.name, detail: $0.detail, output: String($0.output.prefix(4000)), error: $0.isError || !$0.done)
        }
        if !calls.isEmpty { turn.tools = calls }
        if failure != nil && failure != "cancelled" { turn.error = true }
        if !turn.text.isEmpty { phoneRecords[r].turns.append(turn) }
        phoneRecords[r].updated = Date().timeIntervalSince1970
        PhoneChatStore.save(phoneRecords)
        if let c = chats.firstIndex(where: { $0.id == id }) { chats[c] = Self.phoneInfo(phoneRecords[r]) }
    }

    /// A chat's name from its first message: the first line, cut at a word near 40 characters.
    private static func phoneTitle(_ text: String) -> String {
        let line = text.split(whereSeparator: \.isNewline).first.map(String.init) ?? text
        guard line.count > 40 else { return line }
        let cut = line.prefix(40)
        return (cut.lastIndex(of: " ").map { String(cut[..<$0]) } ?? String(cut)) + "…"
    }
}

/// Calls back once a screen frame (at most 60 a second) with the time since the last one, until stopped.
@MainActor
private final class FrameTicker: NSObject {
    private var link: CADisplayLink?
    private let tick: (Double) -> Void

    init(_ tick: @escaping (Double) -> Void) {
        self.tick = tick
        super.init()
        let link = CADisplayLink(target: self, selector: #selector(step))
        link.preferredFrameRateRange = CAFrameRateRange(minimum: 30, maximum: 60, preferred: 60)
        link.add(to: .main, forMode: .common)
        self.link = link
    }

    @objc private func step(_ link: CADisplayLink) {
        tick(link.targetTimestamp - link.timestamp)
    }

    func stop() {
        link?.invalidate()   // the link holds this ticker; letting go of it ends the loop
        link = nil
    }
}

// MARK: - other computers (light links)

/// Every paired computer besides the one in use, kept in view lightly: while the app is open their open chats are
/// looked at (GET /chats) every `linkInterval`, so the drawer lists them beside this one's, labelled. Opening one
/// switches to its computer, as a notification from it does. Nothing else of theirs is held: one computer is in use.
extension VisionClient {
    static let linkInterval: Duration = .seconds(20)

    /// Look now and every `linkInterval` while the app is on screen (`connect` starts it, `suspend` stops it).
    /// Already looking: nothing changes.
    func startLinks() {
        guard linksTask == nil else { return }
        linksTask = Task { [weak self] in
            while !Task.isCancelled {
                await self?.refreshLinks()
                try? await Task.sleep(for: Self.linkInterval)
            }
        }
    }

    func stopLinks() {
        linksTask?.cancel()
        linksTask = nil
    }

    var hasOtherMachines: Bool { savedConnections.contains { $0.id != currentConnection?.id } }

    /// The other paired computers, for Continue on….
    var otherMachines: [SavedConnection] { savedConnections.filter { $0.id != currentConnection?.id } }

    /// Those of them Conductor doesn't work on, each once: a second address of a computer isn't another one, so each has to
    /// have said which it is. None with a Vision from before this, which can't be linked.
    var apartFromConductor: [SavedConnection] {
        guard let state = conductor.state, let home = state.home else { return [] }
        var seen: Set<String> = [home.machine]
        return otherMachines.filter { saved in
            guard let machine = saved.machine, !state.works(on: machine) else { return false }
            return seen.insert(machine).inserted
        }
    }

    /// The Conductors of the computers that have one of their own, apart from the one in use's: each once, by the computer
    /// it lives on. (One that is off has nothing to tell of its own.)
    var otherConductors: [(saved: SavedConnection, state: ConductorState)] {
        var seen = Set([conductor.state?.home?.machine ?? currentConnection?.machine].compactMap { $0 })
        var out: [(saved: SavedConnection, state: ConductorState)] = []
        for atHome in [true, false] {
            for saved in otherMachines where !reach(of: saved.id).isAway {
                guard let state = looks[saved.id]?.conductor, !state.chat.isEmpty else { continue }
                if let machine = saved.machine, conductor.state?.works(on: machine) == true { continue }
                let home = state.home?.machine ?? saved.machine ?? saved.id.uuidString
                guard (home == saved.machine) == atHome, seen.insert(home).inserted else { continue }
                out.append((saved, state))
            }
        }
        return out
    }

    /// One look at each other computer, all at once: one that is off doesn't hold up the rest.
    func refreshLinks() async {
        let others = otherMachines.map(\.id)
        if otherChats.contains(where: { $0.machine.map { !others.contains($0) } ?? true }) {
            otherChats.removeAll { $0.machine.map { !others.contains($0) } ?? true }
        }
        await withTaskGroup(of: Void.self) { group in
            for id in others { group.addTask { await self.look(at: id) } }
        }
    }

    /// Ask a computer how it is and take what it says: its state, its open chats, its Conductor. One that doesn't answer
    /// keeps its rows, dimmed. (Of the one in use only what hello leaves out is news.)
    func look(at id: UUID) async {
        guard let saved = savedConnections.first(where: { $0.id == id }) else { return }
        if id == currentConnection?.id, connection != .online { return }
        do {
            let data = try await ask(saved, "health", query: ["rows": "1"]).data
            guard let said = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { throw ClientError.badResponse }
            guard savedConnections.contains(where: { $0.id == id }) else { return }
            take(said, of: id)
        } catch {
            guard !Task.isCancelled, (error as? URLError)?.code != .cancelled, id != currentConnection?.id,
                  savedConnections.contains(where: { $0.id == id }) else { return }
            relook(id) { look in
                look.why = Self.reachAdvice(error, host: (answersAt[id] ?? saved.bases.first)?.host())
                if case ClientError.http(401, _) = error {
                    look.reach = .refused
                } else if look.serverUpdate?.underway == true, let seen = lastSeen[id], -seen.timeIntervalSinceNow < 180 {
                    look.reach = .connecting   // it is restarting into its update
                } else {
                    look.reach = .offline
                }
            }
        }
    }

    /// What a computer said of itself, by /health or hello.
    private func take(_ said: [String: Any], of id: UUID) {
        let inUse = id == currentConnection?.id
        let was = looks[id]?.serverUpdate
        relook(id) { look in
            look.take(said)
            look.reach = .online
            look.why = nil
        }
        lastSeen[id] = Date()
        if was?.state == "restarting", let now = looks[id], now.serverUpdate?.underway != true, now.staleness == nil {
            toast = "Vision on \(hasOtherMachines ? savedConnections.first { $0.id == id }?.name ?? "it" : "your computer") is up to date."
        }
        guard !inUse, let i = savedConnections.firstIndex(where: { $0.id == id }) else { return }
        kept[id] = ComputerLook.kept(said)
        // (Conductor has a row of its own, a scout's chat is the scout's.)
        let rows = (said["chats"] as? [[String: Any]] ?? []).compactMap(ChatInfo.init)
            .filter { $0.source != "phone" && $0.project.isEmpty && !$0.conductor }.map { $0.elsewhere(on: savedConnections[i]) }
        if rows != otherChats.filter({ $0.machine == id }) { otherChats = otherChats.filter { $0.machine != id } + rows }
        if let machine = said["machine"] as? String, !machine.isEmpty, savedConnections[i].machine != machine {
            savedConnections[i].machine = machine
        }
    }

    /// Change what is known of a computer. (Said only when it did change: every view of the client draws again.)
    private func relook(_ id: UUID, _ change: (inout ComputerLook) -> Void) {
        var look = looks[id] ?? ComputerLook()
        change(&look)
        if looks[id] != look { looks[id] = look }
    }

    /// A paired computer as it is now: the one in use by its connection, another by the last look at it.
    func look(of id: UUID) -> ComputerLook {
        var look = looks[id] ?? ComputerLook()
        guard id == currentConnection?.id else { return look }
        switch connection {
        case .online:
            look.reach = .online
            look.voiceOn = canSwitchVoice ? voiceOn : nil
            look.voiceWarm = voiceWarm
        case .failed: look.reach = .refused
        case .connecting, .offline:
            if let trouble { look.reach = .offline; look.why = trouble }
            // Just coming back to the app, or into use: as good as online, until it turns out otherwise.
            else if look.reach != .online || -(lastSeen[id]?.timeIntervalSinceNow ?? -.infinity) > 60 { look.reach = .connecting }
        }
        return look
    }

    func reach(of id: UUID) -> Reach { look(of: id).reach }

    /// "today at 7:49 PM"; nil for one that hasn't answered yet.
    func lastSeenWords(_ id: UUID) -> String? { lastSeen[id].map { ComputerWords.when($0) } }

    func symbol(of saved: SavedConnection) -> String { ComputerWords.symbol(kind: looks[saved.id]?.kind ?? "", name: saved.name) }

    /// A computer's settings (Computers.swift), the same one each time.
    func desk(_ id: UUID) -> ComputerDesk {
        if let desk = desks[id] { return desk }
        let desk = ComputerDesk(id: id, client: self)
        desks[id] = desk
        return desk
    }

    /// Look for a computer that is off, now rather than at the next look.
    func tryAgain(_ id: UUID) async {
        guard id == currentConnection?.id else { await look(at: id); return }
        guard isConfigured, connection != .online else { return }
        reconnectTask?.cancel()
        pingTask?.cancel()
        socket?.cancel(with: .goingAway, reason: nil)
        socket = nil
        wantConnection = true
        reconnectAttempt = 0
        openSocket()
        for _ in 0..<16 where connection == .connecting { try? await Task.sleep(for: .milliseconds(500)) }
    }

    // MARK: kept for when they can't be reached

    private static let looksFile = URL.applicationSupportDirectory.appending(path: "computers.json")

    private func keepLooks() {
        if let id = currentConnection?.id, !keptRows.isEmpty { kept[id]?["chats"] = Array(keptRows.values) }
        var all: [String: Any] = [:]
        for (id, said) in kept { all[id.uuidString] = ["seen": (lastSeen[id] ?? .distantPast).timeIntervalSince1970, "said": said] }
        guard JSONSerialization.isValidJSONObject(all), let data = try? JSONSerialization.data(withJSONObject: all) else { return }
        try? FileManager.default.createDirectory(at: .applicationSupportDirectory, withIntermediateDirectories: true)
        try? data.write(to: Self.looksFile, options: .atomic)
    }

    /// As last time: each computer's kind and chats are there at once, and stay while it is off.
    private func loadLooks() {
        #if DEBUG
        // A UI test pairs afresh, and starts with nothing of the one before it (unless it says so).
        if CommandLine.arguments.contains("--pair"), !CommandLine.arguments.contains("--keep-looks") { return }
        #endif
        guard let data = try? Data(contentsOf: Self.looksFile),
              let all = (try? JSONSerialization.jsonObject(with: data)) as? [String: [String: Any]] else { return }
        for saved in savedConnections {
            guard let entry = all[saved.id.uuidString], let said = entry["said"] as? [String: Any] else { continue }
            kept[saved.id] = said
            if let seen = entry["seen"] as? Double, seen > 0 { lastSeen[saved.id] = Date(timeIntervalSince1970: seen) }
            var look = ComputerLook()
            look.take(said)
            looks[saved.id] = look
            let rows = (said["chats"] as? [[String: Any]] ?? []).compactMap(ChatInfo.init)
                .filter { $0.source != "phone" && $0.project.isEmpty && !$0.conductor }.map { $0.elsewhere(on: saved) }
            if saved.id == currentConnection?.id { standIns = rows } else { otherChats += rows }
        }
    }

    // MARK: a chat on one that is off

    /// What stands in place of the chat on screen while its computer is off: one picked from the list, or the one that was on
    /// screen when nothing of it is here to read.
    var awayOnScreen: AwayChat? {
        if let away { return away }
        guard draft == nil, let here = currentConnection, reach(of: here.id).isAway else { return nil }
        if let row = standIns.first(where: { $0.machineChat == activeChatID }) {
            return AwayChat(chat: row.machineChat, machine: here.id, title: row.title)
        }
        if let want = pendingHistory, !chats.contains(where: { $0.id == want }) { return AwayChat(chat: want, machine: here.id, title: "") }
        guard let chat = active, chat.source != "phone", transcripts[chat.id]?.isEmpty ?? true else { return nil }
        return AwayChat(chat: chat.id, machine: here.id, title: chat.title)
    }

    /// Say that this chat's computer is off, and look for it every few seconds: the chat opens once it is back.
    private func show(away chat: AwayChat) {
        willSwitchChat?()
        player.stop()
        away = chat
        awayTask?.cancel()
        awayTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(4))
                guard let self, !Task.isCancelled else { return }
                await self.look(at: chat.machine)
                guard !Task.isCancelled, self.away == chat else { return }
                if self.reach(of: chat.machine) == .online, let saved = self.savedConnections.first(where: { $0.id == chat.machine }) {
                    self.open(chat: chat.chat, on: saved)
                    return
                }
            }
        }
    }

    /// Where a new chat can be had while the computer in use is off: another that is on.
    var spareComputer: SavedConnection? {
        if let here = currentConnection, !reach(of: here.id).isAway { return here }
        return otherMachines.first { reach(of: $0.id) == .online }
    }

    /// A new chat on the computer in use, or while that one is off on another that is on. (With none, on this iPhone.)
    func startNewChatWhereItCan() {
        if let spare = spareComputer, spare.id != currentConnection?.id { startNewChat(on: spare) } else { startNewChat() }
    }

    // MARK: a row of another computer's

    /// Ask a row's own computer. Nil when it can't be had.
    private func askElsewhere(_ row: ChatInfo, _ path: String, query: [String: String] = [:], method: String = "GET",
                              json: [String: Any]? = nil) async -> Data? {
        guard let id = row.machine else { return nil }
        return try? await ask(id, path, query: query, method: method, json: json, patience: 8)
    }

    /// The long-press preview of another computer's row: its last turns, read from that computer.
    func fetchOtherHistory(_ row: ChatInfo) async {
        guard row.isElsewhere,
              let data = await askElsewhere(row, "history", query: ["limit": "20", "chat": row.machineChat]),
              let items = try? JSONDecoder().decode([HistoryItem].self, from: data) else { return }
        otherTranscripts[row.id] = items.compactMap { item in
            switch item.role {
            case "user": return Message.fromServer(role: .user, text: item.text)
            case "assistant": return Message.fromServer(role: .assistant, text: item.text)
            default: return nil
            }
        }
    }

    /// Pin or unpin another computer's chat there: the row moves at once, the next look confirms it.
    func setPinned(elsewhere row: ChatInfo, _ on: Bool) {
        if let i = otherChats.firstIndex(where: { $0.id == row.id }) { otherChats[i].pinned = on }
        Task { _ = await askElsewhere(row, "chats/\(row.machineChat)/pin", method: "POST", json: ["pinned": on]) }
    }

    /// Close another computer's chat there (a terminal one quits). The row goes at once; a Vision too old for it
    /// keeps the chat, and the next look brings the row back.
    func close(elsewhere row: ChatInfo) {
        otherChats.removeAll { $0.id == row.id }
        otherTranscripts[row.id] = nil
        Task { _ = await askElsewhere(row, "chats/\(row.machineChat)/close", method: "POST") }
    }

    /// Open another computer's row: that computer comes into use, then the chat once it has said hello. While it is off, a
    /// page says so in the chat's place.
    func open(elsewhere row: ChatInfo) {
        guard let id = row.machine, let saved = savedConnections.first(where: { $0.id == id }) else { return }
        if id != currentConnection?.id, reach(of: id).isAway {
            show(away: AwayChat(chat: row.machineChat, machine: id, title: row.title))
            return
        }
        open(chat: row.machineChat, on: saved)
    }

    /// A chat on whichever computer it is.
    func open(chat: String, on id: UUID) {
        if id == currentConnection?.id, connection == .online { select(chat: chat); return }
        guard let saved = savedConnections.first(where: { $0.id == id }) else { return }
        open(chat: chat, on: saved)
    }

    private func open(chat: String, on saved: SavedConnection) {
        willSwitchChat?()   // the chat on screen fades into this one, as between two chats of one computer
        player.stop()
        away = nil
        draft = nil
        switchTo(saved)
        activeChatID = chat
        pendingHistory = chat
        landing = chat
    }

    /// Ask a paired computer itself: the one in use the way it is reached now, another over each of its addresses until one
    /// answers, the last that did first.
    private func ask(_ saved: SavedConnection, _ path: String, query: [String: String] = [:], method: String = "GET",
                     json: [String: Any]? = nil, patience: TimeInterval = 8) async throws -> (data: Data, base: URL) {
        let bearer = Keychain.get("token.\(saved.id)") ?? ""
        var bases = saved.bases
        let first = saved.id == currentConnection?.id ? activeBase : answersAt[saved.id]
        if let first, let i = bases.firstIndex(of: first) { bases.insert(bases.remove(at: i), at: 0) }
        var last: Error = ClientError.notConfigured
        for base in bases {
            do {
                var req = try request(path, query: query, method: method, json: json, base: base, bearer: bearer)
                req.timeoutInterval = patience
                let data = try await perform(req)
                answersAt[saved.id] = base
                return (data, base)
            } catch ClientError.http(let code, let detail) {
                throw ClientError.http(code, detail)   // it answered: the next address would say the same
            } catch {
                last = error
                // Heard, perhaps, where it was heard before: a change isn't asked for twice.
                if method != "GET", base == first, (error as? URLError)?.code == .timedOut { break }
            }
        }
        throw last
    }

    /// The same by its saved id, for what its settings pages ask.
    func ask(_ id: UUID, _ path: String, query: [String: String] = [:], method: String = "GET", json: [String: Any]? = nil,
             patience: TimeInterval = 20) async throws -> Data {
        guard let saved = savedConnections.first(where: { $0.id == id }) else { throw ClientError.notConfigured }
        return try await ask(saved, path, query: query, method: method, json: json, patience: patience).data
    }

    /// Switch to the paired computer with this machine id, when it isn't the one in use. False: nothing to switch
    /// (it is in use, or unknown here, as from a Vision before machine ids: then the chat is looked for here).
    func switchFor(machine: String) -> Bool {
        guard !machine.isEmpty, currentConnection?.machine != machine,
              let saved = savedConnections.first(where: { $0.machine == machine }) else { return false }
        switchTo(saved)
        return true
    }

    /// Carry a chat of the computer in use on on `target`, working in `folder` there: its conversation goes over as
    /// rows (POST /chats/continue there), the chat here gets a note saying where it went, and `target` comes into use
    /// with the new chat on screen. Nil when done, else what went wrong.
    func continueChat(_ chat: ChatInfo, on target: SavedConnection, folder: String) async -> String? {
        guard let bearer = Keychain.get("token.\(target.id)"), !bearer.isEmpty else { return "\(target.name) isn't paired any more" }
        guard let req = try? request("history", query: ["limit": "200", "chat": chat.id]), let data = try? await perform(req),
              let history = (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]] else {
            return "Couldn't read this chat from \(currentConnection?.name ?? "this computer")"
        }
        let rows: [[String: String]] = history.compactMap { row in
            guard let role = row["role"] as? String, ["user", "assistant", "note"].contains(role),
                  let text = row["text"] as? String, !text.isEmpty else { return nil }
            return ["role": role, "text": text]
        }
        var body: [String: Any] = ["title": chat.title, "rows": rows, "from": currentConnection?.name ?? "",
                                   "from_folder": chat.folder, "workdir": folder]
        if !chat.modelID.isEmpty { body["model"] = chat.modelID }
        if !chat.effort.isEmpty { body["effort"] = chat.effort }
        var made: String?
        var why = "\(target.name) can't be reached"
        for base in target.bases {
            guard var post = try? request("chats/continue", method: "POST", json: body, base: base, bearer: bearer) else { continue }
            post.timeoutInterval = 30
            do {
                let reply = try await perform(post)
                made = ((try? JSONSerialization.jsonObject(with: reply)) as? [String: Any])?["chat"] as? String
                break
            } catch ClientError.http(404, _) {
                why = "Update Vision on \(target.name) first"
                break
            } catch ClientError.http(_, let detail) {
                why = detail.isEmpty ? "\(target.name) refused it" : detail
                break
            } catch {
                continue   // the next address
            }
        }
        guard let made else { return why }
        if let note = try? request("chats/\(chat.id)/note", method: "POST", json: ["text": "Continued on \(target.name)"]) {
            _ = try? await perform(note)
        }
        switchTo(target)
        activeChatID = made
        pendingHistory = made
        return nil
    }
}

extension VisionClient {
    /// A fresh chat on another paired computer: it comes into use with a new draft on screen.
    func startNewChat(on saved: SavedConnection, in folder: String? = nil) {
        switchTo(saved)
        startNewChat(in: folder)
        dropNextPick()   // one kept from when that computer was last in use
        // It is still saying hello, which startNewChat reads as away: this chat is for that computer, not the phone.
        phoneDraftModel = nil
    }
}

// MARK: - Conductor

/// Conductor as the computer in use has it: what it says about itself, and what its views ask of it. It can be one for
/// several computers: everything is asked of the one in use all the same, which passes it on. What a button is doing and
/// why it couldn't land on the thing it is about (ConductorModel), so a card in the chat and the same thing in Activity
/// say the same.
extension VisionClient {
    /// The computer's list, from its hello or its `conductor` frame; nil where there is none.
    private func take(conductor new: ConductorState?) {
        if conductorChat != new?.chat { conductorChat = new?.chat }
        guard let new else {
            if conductor.state != nil { conductor.reset() }
            if answering != nil { answering = nil }
            return
        }
        let back = conductor.state?.unreachable != nil && new.unreachable == nil
        let (ended, over) = conductor.apply(new)
        if let asked = answering, new.item(asked.id)?.state != .question { answering = nil }   // answered elsewhere
        // Settled or closed, here or on another device: its card's last words come with the history.
        // So do those of a job that has stopped, for the card under the reply that started it.
        let unsettled = transcripts[new.chat]?.contains { $0.cards.contains {
            !$0.isSettled && (ended.contains($0.id) || ($0.started > 0 && over.contains($0.id)))
        } } ?? false
        // And all of it may have to wait for the computer it lives on.
        if back || unsettled { Task { await fetchHistory(chat: new.chat) } }
    }

    /// Conductor's chat is another one from now on: the computer in use was linked to another's, or let go. Whoever was
    /// reading it goes on reading it there.
    private func followConductor(from old: String) async {
        guard let now = conductorChat else { return }
        if !chats.contains(where: { $0.id == now }), let req = try? request("chats"), let data = try? await perform(req),
           let rows = (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]],
           let row = rows.first(where: { $0["chat"] as? String == now }) {
            applyChat(row)
        }
        guard conductorChat == now, chats.contains(where: { $0.id == now }) else { return }
        if activeChatID == old {
            activeChatID = now
            pendingQuestions = questionsByChat[now]
        }
        remove(chat: old)
    }

    /// That chat is Conductor's, which the computer in use has as well as the one named, and can reach.
    private func hasConductor(_ chat: String, of machine: String) -> Bool {
        guard chat == conductorChat, let state = conductor.state else { return false }
        return state.works(on: machine) && state.works(on: currentConnection?.machine) && state.unreachable == nil && trouble == nil
    }

    private static func cards(_ raw: Any?) -> [ConductorItem]? {
        guard let rows = raw as? [[String: Any]], !rows.isEmpty, let data = try? JSONSerialization.data(withJSONObject: rows) else { return nil }
        return (try? JSONDecoder().decode([ConductorItem].self, from: data))?.filter { !$0.id.isEmpty }
    }

    /// The cards a reply finished with, under it.
    private func putCards(_ cards: [ConductorItem], chat: String) {
        guard var list = transcripts[chat], let i = list.lastIndex(where: { $0.role == .assistant }) else { return }
        list[i].cards = cards
        Message.oneCardEach(&list)
        transcripts[chat] = list
    }

    /// Its chat on screen (the row on top of the drawer).
    func openConductor() {
        guard let id = conductorChat else { return }
        select(chat: id)
    }

    /// The chat something of another chat's is about, on screen in place of Activity. One of another computer's brings
    /// that computer into use first.
    func openChat(of item: ConductorItem) {
        if !item.machine.isEmpty, item.chat != conductorChat, item.machine != currentConnection?.machine {
            guard let saved = paired(item.machine, name: item.computer) else {
                let name = item.computer.isEmpty ? "another computer" : item.computer
                conductor.sheet = nil   // the words are said over the chat
                toast = "That chat is on \(name). Add \(name) in Settings to open it here."
                return
            }
            conductor.sheet = nil
            open(chat: item.chat, on: saved)
            return
        }
        guard chats.contains(where: { $0.id == item.chat }) else {
            toast = "That chat is closed."
            return
        }
        open(notifiedChat: item.chat)
    }

    /// The paired computer with this machine id. (One this phone hasn't reached since computers had ids goes by its name.)
    func paired(_ machine: String, name: String) -> SavedConnection? {
        savedConnections.first { $0.machine == machine } ?? savedConnections.first { $0.machine == nil && $0.name == name }
    }

    /// One of its buttons: `doing` stands in for the buttons meanwhile, `settled` for the card once it's done.
    @discardableResult
    private func act(_ id: String, _ doing: String, settled: String? = nil, patience: TimeInterval = 60,
                     _ path: String, method: String = "POST", json: [String: Any]? = [:]) async -> Bool {
        guard conductor.begin(id, doing) else { return false }
        do {
            var req = try request(path, method: method, json: json)
            req.timeoutInterval = patience
            _ = try await perform(req)
            conductor.finish(id, settled: settled)
            UINotificationFeedbackGenerator().notificationOccurred(.success)
            return true
        } catch {
            if error is URLError, conductor.state?.item(id)?.isMerging == true {
                conductor.finish(id, settled: nil)   // it is at it, whatever became of its answer: the list says how it ends
                return false
            }
            conductor.refuse(id, ConductorWords.explain(error))
            UINotificationFeedbackGenerator().notificationOccurred(.error)
            return false
        }
    }

    /// Bring a worker's branch into the folder it came from. (A pull request's checks can take their time.)
    @discardableResult
    func merge(_ job: ConductorJobRef) async -> Bool {
        await act(job.item, "Merging…", settled: "Merged", patience: 180, "chats/\(job.chat)/agents/\(job.agent)/merge")
    }

    /// Set a worker that got stuck going again.
    @discardableResult
    func tryAgain(_ job: ConductorJobRef) async -> Bool {
        await act(job.item, "Starting again…", settled: "Trying again", "chats/\(job.chat)/agents/\(job.agent)/tell", json: ["text": "Try that again."])
    }

    /// Conductor passes on what it asked itself. A question that is a worker's own (its item is the job) goes to that worker.
    @discardableResult
    func answer(_ question: ConductorItem, _ text: String) async -> Bool {
        let path = question.kind == .job ? "chats/\(question.chat)/agents/\(question.agent)/tell" : "conductor/questions/\(question.ownID)/answer"
        return await act(question.id, "Sending your answer…", settled: "Answered: \(text)", path, json: ["text": text])
    }

    /// The question no longer matters, or for a worker's own the job doesn't: what it had done stays on its branch.
    @discardableResult
    func dismiss(_ question: ConductorItem) async -> Bool {
        if question.kind == .job {
            return await act(question.id, "Closing…", settled: "Closed", "chats/\(question.chat)/agents/\(question.agent)/close")
        }
        return await act(question.id, "Closing…", settled: "Put aside", "conductor/questions/\(question.ownID)/dismiss")
    }

    /// Not yet (or back again): it moves at once, and goes back with the reason when the computer won't have it.
    func putOff(_ item: ConductorItem, _ on: Bool) {
        conductor.putOff(item.id, on)
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
        Task {
            do {
                _ = try await perform(request("conductor/later", method: "POST", json: ["id": item.id, "on": on]))
            } catch {
                conductor.putOff(item.id, !on)
                conductor.refuse(item.id, ConductorWords.explain(error))
            }
        }
    }

    /// How much its jobs say in the chat on the way. Shown at once, and back with the reason when the computer won't have it.
    func setUpdates(_ level: UpdatesLevel) async -> String? {
        guard let was = conductor.state?.updates, was != level else { return nil }
        conductor.hear(level)
        do {
            _ = try await perform(request("conductor/updates", method: "POST", json: ["level": level.rawValue]))
            return nil
        } catch {
            conductor.hear(was)
            return ConductorWords.explain(error)
        }
    }

    /// Stop a watch, or take a reminder or a scheduled prompt off the list.
    func cancel(_ item: ConductorItem) async {
        let path = item.kind == .watch ? "watches/\(item.ownID)" : "scheduled/\(item.ownID)"
        await act(item.id, item.kind == .watch ? "Stopping…" : "Cancelling…", path, method: "DELETE", json: nil)
    }

    /// Run a scheduled prompt now, whatever its time.
    func runNow(_ item: ConductorItem) async {
        await act(item.id, "Starting…", "scheduled/\(item.ownID)/run")
    }

    /// Answer a question in words: the composer takes it, and its next send is the answer.
    func startAnswering(_ question: ConductorItem) {
        let covered = conductor.sheet != nil
        conductor.sheet = nil
        openConductor()
        answering = question
        Task {
            // From Activity: the keyboard only comes up once the sheet has gone.
            if covered { try? await Task.sleep(for: .milliseconds(450)) }
            if answering?.id == question.id { editDraft = EditDraft(text: "", attachments: []) }
        }
    }

    func cancelAnswer() { answering = nil }

    /// Send what was typed as the answer. The words come back to the composer when they couldn't be sent. An answer with
    /// pictures or files goes as a message saying what it answers, as the answer itself takes only words.
    func sendAnswer(_ text: String, images: [String] = [], thumbnails: [UIImage] = []) {
        guard let question = answering else { return }
        answering = nil
        guard images.isEmpty else {
            send("About “\(question.text.isEmpty ? question.headline : question.text)”\n\n\(text)", images: images, thumbnails: thumbnails)
            return
        }
        Task {
            guard await !answer(question, text) else { return }
            toast = conductor.refused[question.id] ?? "Couldn't send your answer."
            guard onConductor, conductor.state?.item(question.id)?.state == .question else { return }
            answering = question
            editDraft = EditDraft(text: text, attachments: [])
        }
    }

    // A worker's page.

    func fetchJob(_ job: ConductorJobRef) async throws -> ConductorJob {
        try JSONDecoder().decode(ConductorJob.self, from: await perform(request("chats/\(job.chat)/agents/\(job.agent)")))
    }

    /// What its worker said and did: the newest rows, those `before` one, or what is new `since` a state of it.
    func session(_ job: ConductorJobRef, since: Int? = nil, before: Int? = nil, limit: Int, brief: Bool) async throws -> WorkLog.Page {
        var query = ["limit": "\(limit)"]
        if let since { query["since"] = "\(since)" }
        if let before { query["before"] = "\(before)" }
        if brief { query["brief"] = "1" }
        let data = try await perform(request("chats/\(job.chat)/agents/\(job.agent)/session", query: query))
        guard let raw = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw ClientError.badResponse }
        return WorkLog.Page(raw)
    }

    /// Tell a worker something: one at work takes it in, one that has stopped goes on with it. Answers with the worker
    /// that has it now, which is a new one when the old one's work was already merged.
    func tell(_ job: ConductorJobRef, _ text: String) async throws -> ConductorJob {
        try JSONDecoder().decode(ConductorJob.self, from: await perform(
            request("chats/\(job.chat)/agents/\(job.agent)/tell", method: "POST", json: ["text": text])))
    }

    func stop(_ job: ConductorJobRef) async throws -> ConductorJob {
        try JSONDecoder().decode(ConductorJob.self, from: await perform(
            request("chats/\(job.chat)/agents/\(job.agent)/stop", method: "POST", json: [:])))
    }

    /// What merging it would bring in; with a path, that file's lines too.
    func changes(_ job: ConductorJobRef, path: String = "") async throws -> WorkDiff {
        try JSONDecoder().decode(WorkDiff.self, from: await perform(
            request("chats/\(job.chat)/agents/\(job.agent)/diff", query: path.isEmpty ? [:] : ["path": path])))
    }

    /// The folders it knows, for the empty chat's examples.
    func fetchPlaces() async -> [ConductorPlace] {
        guard let req = try? request("conductor/places"), let data = try? await perform(req) else { return [] }
        return (try? JSONDecoder().decode([ConductorPlace].self, from: data)) ?? []
    }

    // One for several computers.

    /// Have the Conductor on `lives` work on `others` too. Each is asked first whether it can: what stands in the way is
    /// said before anything has changed. The linking itself is the business of the computer Conductor is to live on, which
    /// need not be the one in use, with the key this phone has for the other.
    func linkConductor(on lives: SavedConnection, to others: [SavedConnection]) async {
        guard !others.isEmpty, conductor.linking?.isWorking != true else { return }
        let names = others.map(\.name).formatted(.list(type: .and))
        conductor.linking = .working("Linking \(names)…")
        var joined: [String] = []
        do {
            let base = try await readyForConductor(lives)
            for other in others {
                // One the phone can't reach may still be in reach of the other computer, which tries for itself.
                do { _ = try await readyForConductor(other, asHelper: true) } catch is URLError {}
                var body: [String: Any] = ["token": Keychain.get("token.\(other.id)") ?? ""]
                let said = (try? await ask(other, "pairing")).flatMap { (try? JSONSerialization.jsonObject(with: $0.data)) as? [String: Any] }
                let known = other.bases.map(\.absoluteString) + [said?["url"], said?["local"]].compactMap { ($0 as? String).flatMap(Self.normalize) }
                body["urls"] = known.filter { !Self.isLoopback($0) }.reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
                // Named as it is here, unless that is only its bare address.
                let bare = other.name == URL(string: other.url)?.host() || other.name == other.url
                if let name = bare ? said?["name"] as? String : other.name { body["name"] = name }
                var req = try request("conductor/computers", method: "POST", json: body, base: base, bearer: Keychain.get("token.\(lives.id)"))
                req.timeoutInterval = 75   // the computer tries each address in turn, and then waits for the other to join
                let reply = try JSONDecoder().decode(ConductorLinked.self, from: await perform(req))
                joined.append(reply.added?.words(name: other.name) ?? "\(other.name) has joined")
                take(computers: reply.computers)
            }
            conductor.linking = .done(joined)
            UINotificationFeedbackGenerator().notificationOccurred(.success)
        } catch {
            conductor.linking = .failed(Self.whyNotLinked(error, lives.name), again: true)
            UINotificationFeedbackGenerator().notificationOccurred(.error)
        }
    }

    /// Let a computer go: it has its own Conductor back. The one in use sees to it, or when Conductor can't be reached from
    /// there the computer itself.
    func unlinkConductor(_ computer: ConductorState.Computer) async {
        guard conductor.linking?.isWorking != true else { return }
        conductor.linking = .working("Unlinking \(computer.name)…")
        let path = "conductor/computers/\(computer.machine)"
        do {
            let data = try await perform(request(path, method: "DELETE"))
            take(computers: try JSONDecoder().decode(ConductorLinked.self, from: data).computers)
        } catch {
            // A refusal is an answer, and says why: only silence from Conductor's computer leaves it to the other one.
            var refused = false
            if case ClientError.http(let code, _) = error { refused = code != 503 }
            guard !refused, let saved = paired(computer.machine, name: computer.name), saved.id != currentConnection?.id,
                  (try? await ask(saved, path, method: "DELETE", patience: 20)) != nil else {
                conductor.linking = .failed(Self.whyNotLinked(error, currentConnection?.name ?? "The computer"), again: false)
                UINotificationFeedbackGenerator().notificationOccurred(.error)
                return
            }
            let left = (conductor.state?.computers ?? []).filter { $0.machine != computer.machine }
            take(computers: left.count > 1 ? left : [])
        }
        conductor.linking = nil
        UserDefaults.standard.set(true, forKey: "conductorOfferDone")   // nothing to offer someone who just undid it
        UINotificationFeedbackGenerator().notificationOccurred(.success)
    }

    private struct ConductorLinked: Decodable {
        let computers: [ConductorState.Computer]
        let added: ConductorAdded?
    }

    /// What linking left, where it is about the computer in use; its own list follows.
    private func take(computers: [ConductorState.Computer]) {
        let machine = currentConnection?.machine
        guard computers.isEmpty || computers.contains(where: { $0.machine == machine }) else { return }
        conductor.take(computers: computers, on: machine)
    }

    /// A sentence of the app's own about why a computer can't be linked.
    private struct NotLinked: Error { let why: String }

    /// Whether a computer's Vision can share its Conductor, and the address it said so at. Throws why not.
    @discardableResult
    private func readyForConductor(_ saved: SavedConnection, asHelper: Bool = false) async throws -> URL {
        let found: (data: Data, base: URL)
        do {
            found = try await ask(saved, "conductor")
        } catch ClientError.http(404, let detail) {
            if detail.localizedCaseInsensitiveContains("turned off") { throw NotLinked(why: "Conductor is turned off on \(saved.name). Turn it on there first.") }
            if detail.isEmpty || detail.lowercased() == "not found" { throw NotLinked(why: "Update Vision on \(saved.name) first.") }
            throw NotLinked(why: ConductorWords.sentence(detail))
        } catch ClientError.http(401, _) {
            throw NotLinked(why: "\(saved.name) didn't take this phone's key. Pair with it again first.")
        }
        guard let state = try? JSONDecoder().decode(ConductorState.self, from: found.data), let home = state.home else {
            throw NotLinked(why: "Update Vision on \(saved.name) first.")
        }
        // Asked of it, the linking goes to the computer its Conductor lives on: not what was agreed to, unless that is the one on show.
        let known = conductor.state?.isShared == true && conductor.state?.home?.machine == home.machine
        if !asHelper, !home.here, !known { throw NotLinked(why: "\(saved.name) shares the Conductor on \(home.name) already. Unlink it there first.") }
        return found.base
    }

    private static func whyNotLinked(_ error: Error, _ name: String) -> String {
        if let error = error as? NotLinked { return error.why }
        if case ClientError.http(409, let detail) = error, !detail.isEmpty { return detail }   // a sentence already, for the user
        if (error as? URLError)?.code == .timedOut { return "\(name) didn't answer in time. Try again in a moment." }
        if error is URLError { return "\(name) can't be reached right now." }
        return ConductorWords.explain(error)
    }

    /// An address that only ever means the computer it is used on.
    private static func isLoopback(_ address: String) -> Bool {
        guard let host = URL(string: address)?.host()?.lowercased() else { return true }
        return host == "localhost" || host == "::1" || host == "0.0.0.0" || host.hasPrefix("127.")
    }
}

/// A video from a computer's own HTTPS port, for the player. AVPlayer fetches an https address itself and would turn
/// the self-made certificate away, with no way to be told its fingerprint. So it is given an address of a scheme it
/// doesn't know, asks here for the bytes, and they are fetched through the session that checks the fingerprint (Pinned),
/// a piece at a time so that a long clip is never held whole.
final class PinnedVideo: NSObject, AVAssetResourceLoaderDelegate, @unchecked Sendable {
    private static var held = 0
    private static let piece: Int64 = 2 << 20
    private let url: URL, bearer: String, session: URLSession
    private let lock = NSLock()
    private var tasks: [ObjectIdentifier: Task<Void, Never>] = [:]

    private init(url: URL, bearer: String, session: URLSession) {
        (self.url, self.bearer, self.session) = (url, bearer, session)
    }

    static func asset(_ url: URL, bearer: String, session: URLSession) -> AVURLAsset? {
        guard var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return nil }
        parts.scheme = "vision-pinned"
        guard let stand = parts.url else { return nil }
        let asset = AVURLAsset(url: stand)
        let loader = PinnedVideo(url: url, bearer: bearer, session: session)
        asset.resourceLoader.setDelegate(loader, queue: DispatchQueue(label: "vision.pinned-video"))
        objc_setAssociatedObject(asset, &held, loader, .OBJC_ASSOCIATION_RETAIN_NONATOMIC)   // an asset holds its loader weakly
        return asset
    }

    func resourceLoader(_ resourceLoader: AVAssetResourceLoader, shouldWaitForLoadingOfRequestedResource request: AVAssetResourceLoadingRequest) -> Bool {
        let task = Task { await self.load(request) }
        lock.lock(); tasks[ObjectIdentifier(request)] = task; lock.unlock()
        return true
    }

    func resourceLoader(_ resourceLoader: AVAssetResourceLoader, didCancel request: AVAssetResourceLoadingRequest) {
        lock.lock(); let task = tasks.removeValue(forKey: ObjectIdentifier(request)); lock.unlock()
        task?.cancel()
    }

    private func forget(_ request: AVAssetResourceLoadingRequest) {
        lock.lock(); tasks[ObjectIdentifier(request)] = nil; lock.unlock()
    }

    private func load(_ request: AVAssetResourceLoadingRequest) async {
        defer { forget(request) }
        let wanted = request.dataRequest
        var at = wanted?.currentOffset ?? 0
        let all = wanted?.requestsAllDataToEndOfResource ?? false
        var end = wanted.map { $0.requestedOffset + Int64($0.requestedLength) } ?? 2   // no data asked for: two bytes say what it is
        do {
            repeat {
                let last = (all ? at + Self.piece : min(end, at + Self.piece)) - 1
                var req = URLRequest(url: url)
                req.setValue("Bearer \(bearer)", forHTTPHeaderField: "Authorization")
                req.setValue("bytes=\(at)-\(last)", forHTTPHeaderField: "Range")
                let (data, response) = try await session.data(for: req)
                guard let http = response as? HTTPURLResponse, http.statusCode == 206, !data.isEmpty,
                      let size = (http.value(forHTTPHeaderField: "Content-Range")?.split(separator: "/").last).flatMap({ Int64($0) }) else {
                    throw URLError(.badServerResponse)
                }
                if let info = request.contentInformationRequest {
                    info.contentType = (http.mimeType.flatMap { UTType(mimeType: $0) } ?? .mpeg4Movie).identifier
                    info.contentLength = size
                    info.isByteRangeAccessSupported = true
                }
                if Task.isCancelled || request.isCancelled { return }
                wanted?.respond(with: data)
                at += Int64(data.count)
                if all { end = size }
                end = min(end, size)
            } while wanted != nil && at < end
            request.finishLoading()
        } catch {
            if !request.isCancelled { request.finishLoading(with: error) }
        }
    }
}
