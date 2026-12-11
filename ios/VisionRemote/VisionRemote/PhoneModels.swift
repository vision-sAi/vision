import Foundation
import SwiftUI
import MLX
import MLXLLM
import MLXLMCommon
import Tokenizers
#if canImport(FoundationModels)
import FoundationModels
#endif

// Models that run on the iPhone itself: Apple's built-in one (Apple Intelligence, iOS 26) and MLX models
// downloaded from Hugging Face. A chat with one ("On iPhone") never touches `vision serve`: it works with no
// pairing and no signal, and lives in the app (PhoneChatStore). VisionClient routes those chats here.

/// One model the phone can run.
struct PhoneModel: Identifiable, Hashable, Codable {
    let id: String          // "apple", or the Hugging Face repo of an MLX model
    let label: String
    let blurb: String
    let bytes: Int64        // the download (0 for Apple's, which comes with iOS)
    let ramGB: Double       // the phone memory it wants to run well

    static let appleID = "apple"
    var isApple: Bool { id == Self.appleID }

    /// The ones Vision suggests, then the ones added by hand (Settings > Add a model), oldest first.
    static var catalogue: [PhoneModel] { suggested + added }

    var isAdded: Bool { added.contains { $0.id == id } }

    /// Models added from Hugging Face by hand, kept across launches.
    static var added: [PhoneModel] {
        get {
            guard let data = UserDefaults.standard.data(forKey: "addedPhoneModels") else { return [] }
            return (try? JSONDecoder().decode([PhoneModel].self, from: data)) ?? []
        }
        set { UserDefaults.standard.set(try? JSONEncoder().encode(newValue), forKey: "addedPhoneModels") }
    }

    private var added: [PhoneModel] { Self.added }

    static let suggested: [PhoneModel] = [
        PhoneModel(id: appleID, label: "Apple Intelligence", blurb: "Built into iOS. No download.", bytes: 0, ramGB: 0),
        PhoneModel(id: "mlx-community/Llama-3.2-1B-Instruct-4bit", label: "Llama 3.2 1B",
                   blurb: "Tiny and quick. Fine for short questions.", bytes: 712_000_000, ramGB: 4),
        PhoneModel(id: "mlx-community/Qwen3.5-2B-4bit", label: "Qwen 3.5 2B",
                   blurb: "Fast all-rounder. The one to start with.", bytes: 1_750_000_000, ramGB: 6),
        PhoneModel(id: "mlx-community/Llama-3.2-3B-Instruct-4bit", label: "Llama 3.2 3B",
                   blurb: "Good writer, plain answers.", bytes: 1_820_000_000, ramGB: 6),
        PhoneModel(id: "mlx-community/Qwen3.5-4B-4bit", label: "Qwen 3.5 4B",
                   blurb: "The smartest here. Slower, wants a Pro phone.", bytes: 3_060_000_000, ramGB: 8),
        PhoneModel(id: "mlx-community/gemma-4-e2b-it-4bit", label: "Gemma 4 E2B",
                   blurb: "Google's small model. Strong at languages.", bytes: 3_580_000_000, ramGB: 8),
    ]

    static func named(_ id: String) -> PhoneModel? { catalogue.first { $0.id == id } }

    var sizeText: String {
        bytes == 0 ? "Built in" : ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
    }
}

/// What the phone has: which models are downloaded, which are downloading, and whether Apple's is there.
@MainActor
final class PhoneModels: ObservableObject {
    static let shared = PhoneModels()

    enum AppleState: Equatable {
        case ready
        case unavailable(String)   // why, in a few words
    }

    @Published private(set) var installed: Set<String> = []
    /// Downloads under way, by model: how far along (0…1).
    @Published private(set) var progress: [String: Double] = [:]
    @Published private(set) var failed: [String: String] = [:]
    @Published private(set) var apple: AppleState = .unavailable("Needs iOS 26")
    /// The model a new phone chat starts on (Settings), kept across launches.
    @Published var preferred: String {
        didSet { UserDefaults.standard.set(preferred, forKey: "phoneModel") }
    }

    private var tasks: [String: Task<Void, Never>] = [:]

    private init() {
        preferred = UserDefaults.standard.string(forKey: "phoneModel") ?? PhoneModel.appleID
        refresh()
    }

    /// The models ready to talk to now, in catalogue order.
    var ready: [PhoneModel] { PhoneModel.catalogue.filter(isReady) }

    func isReady(_ model: PhoneModel) -> Bool {
        model.isApple ? apple == .ready : installed.contains(model.id)
    }

    /// The model a new phone chat gets: the preferred one if it is ready, else the first that is.
    var defaultModel: PhoneModel? {
        PhoneModel.named(preferred).flatMap { isReady($0) ? $0 : nil } ?? ready.first
    }

    var anyReady: Bool { !ready.isEmpty }

    /// Whether this phone can run MLX models at all: the simulator has no GPU for them.
    static var mlxSupported: Bool {
        #if targetEnvironment(simulator)
        false
        #else
        true
        #endif
    }

    static var phoneRAMGB: Double { Double(ProcessInfo.processInfo.physicalMemory) / 1_073_741_824 }

    func refresh() {
        installed = Set(PhoneModel.catalogue.filter { !$0.isApple && FileManager.default.fileExists(atPath: Self.doneMark($0.id).path) }.map(\.id))
        apple = Self.appleState()
        #if DEBUG
        // `--phone-demo`: as a phone with Qwen 3.5 2B downloaded and Llama 3.2 3B on its way (simulator screenshots).
        if CommandLine.arguments.contains("--phone-demo") {
            installed.insert("mlx-community/Qwen3.5-2B-4bit")
            progress["mlx-community/Llama-3.2-3B-Instruct-4bit"] = 0.42
        }
        #endif
    }

    private static func appleState() -> AppleState {
        #if canImport(FoundationModels)
        if #available(iOS 26.0, *) {
            switch SystemLanguageModel.default.availability {
            case .available: return .ready
            case .unavailable(.deviceNotEligible): return .unavailable("This iPhone can't run it")
            case .unavailable(.appleIntelligenceNotEnabled): return .unavailable("Turn on Apple Intelligence in Settings")
            case .unavailable(.modelNotReady): return .unavailable("Still downloading in iOS")
            case .unavailable: return .unavailable("Not available")
            }
        }
        #endif
        return .unavailable("Needs iOS 26")
    }

    // MARK: files

    static var root: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return base.appendingPathComponent("PhoneModels", isDirectory: true)
    }

    static func folder(_ id: String) -> URL {
        root.appendingPathComponent(id.replacingOccurrences(of: "/", with: "--"), isDirectory: true)
    }

    private static func doneMark(_ id: String) -> URL { folder(id).appendingPathComponent(".complete") }

    // MARK: downloads

    func download(_ model: PhoneModel) {
        guard !model.isApple, tasks[model.id] == nil else { return }
        failed[model.id] = nil
        progress[model.id] = 0
        tasks[model.id] = Task { [weak self] in
            do {
                try await HubFetch.snapshot(model.id, into: Self.folder(model.id)) { fraction in
                    Task { @MainActor in
                        if self?.tasks[model.id] != nil { self?.progress[model.id] = fraction }
                    }
                }
                try Data().write(to: Self.doneMark(model.id))
                self?.finish(model.id, error: nil)
            } catch is CancellationError {
                self?.finish(model.id, error: nil)
            } catch let error as URLError where error.code == .cancelled {
                self?.finish(model.id, error: nil)
            } catch {
                self?.finish(model.id, error: error.localizedDescription)
            }
        }
    }

    private func finish(_ id: String, error: String?) {
        tasks[id] = nil
        progress[id] = nil
        failed[id] = error
        refresh()
    }

    /// Add a model from Hugging Face by its repo ("mlx-community/Phi-4-mini-instruct-4bit") or its page's
    /// link, after checking it is an MLX text model this app can run; then download it. Throws a sentence
    /// saying what is wrong with it.
    @discardableResult
    func add(_ input: String) async throws -> PhoneModel {
        let repo = try ModelCheck.repo(from: input)
        if let known = PhoneModel.named(repo) {
            if !isReady(known) { download(known) }
            return known
        }
        let model = try await ModelCheck.inspect(repo)
        PhoneModel.added.append(model)
        objectWillChange.send()
        download(model)
        return model
    }

    /// Take an added model off the list, and its files off the phone.
    func remove(_ model: PhoneModel) {
        delete(model)
        PhoneModel.added.removeAll { $0.id == model.id }
        if preferred == model.id { preferred = PhoneModel.appleID }
        objectWillChange.send()
    }

    func cancel(_ model: PhoneModel) {
        tasks[model.id]?.cancel()
    }

    func delete(_ model: PhoneModel) {
        cancel(model)
        PhoneRunner.shared.unload(model.id)
        try? FileManager.default.removeItem(at: Self.folder(model.id))
        refresh()
    }

    /// Space the downloaded models take.
    var usedBytes: Int64 {
        guard let walk = FileManager.default.enumerator(at: Self.root, includingPropertiesForKeys: [.fileSizeKey]) else { return 0 }
        var total: Int64 = 0
        for case let url as URL in walk {
            total += Int64((try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0)
        }
        return total
    }
}

/// Downloads a model repo from Hugging Face, file by file, into a folder. A file already there at its full
/// size is kept, so a download cut off (the app sent away, the signal lost) picks up where it stopped.
enum HubFetch {
    private struct Entry: Decodable {
        let type: String
        let path: String
        let size: Int64?
    }

    static func snapshot(_ repo: String, into folder: URL, progress: @escaping @Sendable (Double) -> Void) async throws {
        let list = URL(string: "https://huggingface.co/api/models/\(repo)/tree/main?recursive=true")!
        let (data, response) = try await URLSession.shared.data(from: list)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw PhoneError.download("Hugging Face didn't list the model") }
        let files = try JSONDecoder().decode([Entry].self, from: data)
            .filter { $0.type == "file" && !$0.path.hasSuffix(".md") && !$0.path.hasPrefix(".") }
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var dir = folder
        var values = URLResourceValues()
        values.isExcludedFromBackup = true   // gigabytes that can be fetched again: kept out of iCloud backups
        try? dir.setResourceValues(values)

        let total = max(1, files.reduce(Int64(0)) { $0 + ($1.size ?? 0) })
        var done: Int64 = 0
        for file in files {
            try Task.checkCancellation()
            let target = folder.appendingPathComponent(file.path)
            let size = file.size ?? 0
            if let have = try? target.resourceValues(forKeys: [.fileSizeKey]).fileSize, Int64(have) == size, size > 0 {
                done += size
                progress(Double(done) / Double(total))
                continue
            }
            try FileManager.default.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
            let url = URL(string: "https://huggingface.co/\(repo)/resolve/main/\(file.path)")!
            let base = done
            let temp = try await FileDownload.run(url) { written in
                progress(Double(base + written) / Double(total))
            }
            try? FileManager.default.removeItem(at: target)
            try FileManager.default.moveItem(at: temp, to: target)
            done += size
            progress(Double(done) / Double(total))
        }
    }
}

/// One file over URLSession with byte-level progress; cancelling the Swift task cancels the transfer.
private final class FileDownload: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
    private var continuation: CheckedContinuation<URL, Error>?
    private let onBytes: @Sendable (Int64) -> Void
    private let lock = NSLock()

    private init(onBytes: @escaping @Sendable (Int64) -> Void) { self.onBytes = onBytes }

    static func run(_ url: URL, onBytes: @escaping @Sendable (Int64) -> Void) async throws -> URL {
        let delegate = FileDownload(onBytes: onBytes)
        let session = URLSession(configuration: .default, delegate: delegate, delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        let task = session.downloadTask(with: url)
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                delegate.lock.withLock { delegate.continuation = continuation }
                task.resume()
            }
        } onCancel: {
            task.cancel()
        }
    }

    private func resume(_ result: Result<URL, Error>) {
        let continuation = lock.withLock { () -> CheckedContinuation<URL, Error>? in
            defer { self.continuation = nil }
            return self.continuation
        }
        continuation?.resume(with: result)
    }

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didWriteData bytesWritten: Int64,
                    totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
        onBytes(totalBytesWritten)
    }

    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        guard let status = (downloadTask.response as? HTTPURLResponse)?.statusCode, status == 200 else {
            resume(.failure(PhoneError.download("The download was refused")))
            return
        }
        // The file is gone once this returns: move it somewhere of our own first.
        let kept = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        do {
            try FileManager.default.moveItem(at: location, to: kept)
            resume(.success(kept))
        } catch {
            resume(.failure(error))
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        if let error { resume(.failure(error)) }
    }
}

/// Whether a Hugging Face repo is a model the phone can run: MLX weights, a tokenizer, and an architecture
/// MLX Swift knows for text.
enum ModelCheck {
    private struct Entry: Decodable {
        let type: String
        let path: String
        let size: Int64?
    }

    /// "org/name" from what was typed or pasted: the repo itself, or a huggingface.co link to it.
    static func repo(from input: String) throws -> String {
        var text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        if let scheme = text.range(of: "://") { text = String(text[scheme.upperBound...]) }
        if let query = text.firstIndex(where: { "?#".contains($0) }) { text = String(text[..<query]) }
        var parts = text.split(separator: "/").map(String.init)
        if let host = parts.first?.lowercased(), ["huggingface.co", "www.huggingface.co", "hf.co"].contains(host) { parts.removeFirst() }
        let allowed = { (part: String) in !part.isEmpty && part.allSatisfy { $0.isLetter || $0.isNumber || "-_.".contains($0) } }
        guard parts.count >= 2, allowed(parts[0]), allowed(parts[1]) else {
            throw PhoneError.unavailable("That isn't a Hugging Face model. Paste its name, like mlx-community/Qwen3-4B-4bit, or its link.")
        }
        return parts[0] + "/" + parts[1]   // a link to a file or a branch inside it still names the repo
    }

    static func inspect(_ repo: String) async throws -> PhoneModel {
        let list = URL(string: "https://huggingface.co/api/models/\(repo)/tree/main?recursive=true")!
        let (data, response) = try await URLSession.shared.data(from: list)
        switch (response as? HTTPURLResponse)?.statusCode ?? 0 {
        case 200: break
        // Hugging Face answers 401 for a name it doesn't have too, so as not to say which private ones exist.
        case 401, 403, 404: throw PhoneError.unavailable("Hugging Face has no open model called \(repo). Check the name: private ones can't be downloaded.")
        default: throw PhoneError.unavailable("Hugging Face didn't answer. Try again in a moment.")
        }
        let files = try JSONDecoder().decode([Entry].self, from: data).filter { $0.type == "file" }
        let names = Set(files.map { ($0.path as NSString).lastPathComponent })
        if names.contains(where: { $0.lowercased().hasSuffix(".gguf") }) && !names.contains(where: { $0.hasSuffix(".safetensors") }) {
            throw PhoneError.unavailable("That's a GGUF model (for llama.cpp). Vision needs the MLX version: search for it from mlx-community.")
        }
        guard names.contains("config.json"), names.contains(where: { $0.hasSuffix(".safetensors") }) else {
            throw PhoneError.unavailable("That isn't an MLX model. Look for one from mlx-community.")
        }
        guard names.contains("tokenizer.json") || names.contains("tokenizer_config.json") else {
            throw PhoneError.unavailable("That model has no tokenizer, so Vision can't read or write its text.")
        }
        // The architecture, from its config: MLX Swift has to know it.
        let configURL = URL(string: "https://huggingface.co/\(repo)/resolve/main/config.json")!
        let (config, configResponse) = try await URLSession.shared.data(from: configURL)
        if [401, 403].contains((configResponse as? HTTPURLResponse)?.statusCode ?? 0) {
            throw PhoneError.unavailable("\(repo) is gated: its owner wants a sign-in first. Look for a copy from mlx-community instead.")
        }
        let json = (try? JSONSerialization.jsonObject(with: config)) as? [String: Any] ?? [:]
        guard let type = json["model_type"] as? String else {
            throw PhoneError.unavailable("That model's config doesn't say what kind of model it is.")
        }
        guard await LLMTypeRegistry.shared.contains(type) else {
            throw PhoneError.unavailable("Vision can't run \(type) models yet. If it's a vision or speech model, look for a text one.")
        }
        let bytes = files.filter { !$0.path.hasSuffix(".md") && !$0.path.hasPrefix(".") }.reduce(Int64(0)) { $0 + ($1.size ?? 0) }
        let name = repo.split(separator: "/").last.map(String.init) ?? repo
        // Weights plus room to think in: about a third again, and a couple of gigabytes for the app and iOS.
        let ram = (Double(bytes) * 1.3 / 1_073_741_824 + 2).rounded(.up)
        return PhoneModel(id: repo, label: name, blurb: "Added by you, from \(repo.split(separator: "/").first ?? "").",
                          bytes: bytes, ramGB: ram)
    }
}

enum PhoneError: LocalizedError {
    case download(String)
    case unavailable(String)

    var errorDescription: String? {
        switch self {
        case .download(let why), .unavailable(let why): why
        }
    }
}

/// A turn of a phone chat, as the models are given it.
struct PhoneTurn: Codable, Hashable {
    var user: Bool
    var text: String
}

/// Runs replies on the phone. One MLX model is held in memory at a time (they are gigabytes); each chat keeps
/// its session, so a follow-up doesn't read the whole conversation again.
@MainActor
final class PhoneRunner {
    static let shared = PhoneRunner()

    private var container: ModelContainer?
    private var loadedID: String?
    private var loading: Task<ModelContainer, Error>?
    private var mlxSessions: [String: (model: String, turns: Int, session: ChatSession)] = [:]
    private var appleSessions: [String: (turns: Int, session: AnyObject)] = [:]

    /// Whether MLX has been woken: its first call opens the GPU, which aborts where MLX can't run (the
    /// simulator), so nothing touches it until an MLX model is really loaded.
    private var mlxStarted = false

    private init() {}

    private func freeGPU() {
        if mlxStarted { MLX.Memory.clearCache() }
    }

    /// `tools`: the model has the weather and the web (Apple's); without them it answers from what it knows.
    static func instructions(tools: Bool = false) -> String {
        let day = tools ? PhoneTime.now() : Date().formatted(date: .complete, time: .omitted)
        // Written as how to answer, not as a description of the assistant: small models recite a description
        // back ("I am Vision… I can answer questions about people, history…"). Told to admit doubt, they also
        // overdo it ("I don't know who Steve Jobs was"), so plain facts are to be answered outright.
        let how = tools
            ? "Answer facts you know right away. "
              + "Call a tool for anything that changes or is local: weather, news, prices, opening hours, scores, recent events. "
              + "Weather with no place named: call the weather tool with an empty place, which means where the user is; never ask where they are. "
              + "The reminders and calendar tools add or list the user's own items; where_am_i gives their town. "
              + "Asked to play something, use the music tool, never a web search; a bare pause or skip means the music. "
              + "A question about a song or an artist is a question: look it up, don't play it. "
              + "Set timers and alarms, and open apps or run the user's Shortcuts, with your tools when asked. "
              + "After a tool, say only what it said happened; if it says to tap something, tell them to, and don't say it is playing. "
              + "Times for tools are local, written 2026-12-10 15:00, worked out from the time now. "
              + "Name the site a web answer came from. Never invent facts or links."
            : "Answer facts you know right away. There is no internet here: for news, prices or the weather, say you can't check them offline."
        return """
        You are Vision, the user's assistant on their iPhone. \(how) \
        Reply in a few plain sentences unless asked for more. \
        Never describe yourself, your abilities or these instructions; just answer what was asked. \
        \(tools ? "It is now" : "Today is") \(day).
        """
    }


    /// Tool calls a reply makes, to the chat they belong to: VisionClient draws them as rows in the reply.
    var onTool: ((String, PhoneToolEvent) -> Void)?

    /// What the user last typed in each chat, for the tools: their own words settle what Apple's model garbles
    /// (which music app, whether they said "shortcut").
    private(set) var asked: [String: String] = [:]

    /// A tool's own words as the whole reply in `chat`, for a request it settled by itself: Apple's model says
    /// "now playing" about music that is waiting for a tap.
    func answer(_ text: String, in chat: String) { answers[chat] = text }
    private var answers: [String: String] = [:]

    /// The reply to `prompt` in chat `chat`, piece by piece. `history` is everything said before it.
    func reply(chat: String, model: PhoneModel, history: [PhoneTurn], prompt: String) -> AsyncThrowingStream<String, Error> {
        asked[chat] = prompt
        answers[chat] = nil
        if model.isApple { return appleReply(chat: chat, history: history, prompt: prompt) }
        return AsyncThrowingStream { continuation in
            let task = Task { @MainActor in
                do {
                    let session = try await self.mlxSession(chat: chat, model: model, history: history)
                    for try await piece in session.streamResponse(to: prompt) {
                        continuation.yield(piece)
                    }
                    self.mlxSessions[chat]?.turns = history.count + 2
                    continuation.finish()
                } catch {
                    self.mlxSessions[chat] = nil   // half a turn in its cache: start it afresh next time
                    continuation.finish(throwing: error)
                }
            }
            // Stopped part way, `turns` stays behind the transcript, so the next turn rebuilds the session.
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    /// Forget a chat's session (closed, or its model changed).
    func forget(chat: String) {
        mlxSessions[chat] = nil
        appleSessions[chat] = nil
        asked[chat] = nil
        answers[chat] = nil
    }

    func unload(_ id: String) {
        guard loadedID == id else { return }
        mlxSessions = mlxSessions.filter { $0.value.model != id }
        container = nil
        loadedID = nil
        freeGPU()
    }

    /// Whether the model is in memory already (else the first reply waits for it to load).
    func isLoaded(_ model: PhoneModel) -> Bool { model.isApple || loadedID == model.id }

    private func mlxSession(chat: String, model: PhoneModel, history: [PhoneTurn]) async throws -> ChatSession {
        guard PhoneModels.mlxSupported else { throw PhoneError.unavailable("Downloaded models run on a real iPhone, not the simulator") }
        let container = try await load(model)
        if let kept = mlxSessions[chat], kept.model == model.id, kept.turns == history.count {
            return kept.session
        }
        let past = history.map { $0.user ? Chat.Message.user($0.text) : Chat.Message.assistant($0.text) }
        let session = ChatSession(container, instructions: Self.instructions(), history: past,
                                  generateParameters: GenerateParameters(maxTokens: 2048, temperature: 0.7, topP: 0.9),
                                  additionalContext: ["enable_thinking": false])   // Qwen: answer straight away
        mlxSessions[chat] = (model.id, history.count, session)
        return session
    }

    private func load(_ model: PhoneModel) async throws -> ModelContainer {
        if loadedID == model.id, let container { return container }
        if loadedID != model.id {
            loading?.cancel()
            loading = nil
            // Only one fits: let the old one go before the new one is read in.
            mlxSessions = [:]
            container = nil
            loadedID = nil
            freeGPU()
        }
        if let loading { return try await loading.value }
        if !mlxStarted {
            mlxStarted = true
            // MLX keeps freed GPU buffers for reuse; on a phone that cache is what gets the app killed.
            MLX.Memory.cacheLimit = 32 * 1024 * 1024
        }
        let folder = PhoneModels.folder(model.id)
        let task = Task { try await loadModelContainer(from: folder, using: PhoneTokenizers()) }
        loading = task
        defer { if loadedID == nil || loadedID == model.id { loading = nil } }
        let loaded = try await task.value
        container = loaded
        loadedID = model.id
        return loaded
    }

    // MARK: Apple Intelligence

    private func appleReply(chat: String, history: [PhoneTurn], prompt: String) -> AsyncThrowingStream<String, Error> {
        #if canImport(FoundationModels)
        if #available(iOS 26.0, *) {
            return AsyncThrowingStream { continuation in
                let task = Task { @MainActor in
                    do {
                        try await self.appleStream(chat: chat, history: history, prompt: prompt, continuation: continuation)
                        continuation.finish()
                    } catch {
                        self.appleSessions[chat] = nil
                        continuation.finish(throwing: Self.plain(error))
                    }
                }
                continuation.onTermination = { _ in task.cancel() }
            }
        }
        #endif
        return AsyncThrowingStream { $0.finish(throwing: PhoneError.unavailable("Apple Intelligence needs iOS 26")) }
    }

    /// Apple's errors read "error -1" on their own: say what happened instead.
    private static func plain(_ error: Error) -> Error {
        #if canImport(FoundationModels)
        if #available(iOS 26.0, *), let failure = error as? LanguageModelSession.GenerationError {
            switch failure {
            case .guardrailViolation: return PhoneError.unavailable("Apple's model won't answer that (its safety filter).")
            case .unsupportedLanguageOrLocale: return PhoneError.unavailable("Apple's model doesn't speak this language yet.")
            case .assetsUnavailable: return PhoneError.unavailable("Apple's model isn't ready on this iPhone yet.")
            case .rateLimited: return PhoneError.unavailable("Apple's model is busy. Try again in a moment.")
            case .exceededContextWindowSize: return PhoneError.unavailable("This chat is too long for Apple's model. Start a new one.")
            default: return PhoneError.unavailable("Apple's model couldn't answer (\(String(describing: failure))).")
            }
        }
        #endif
        let ns = error as NSError
        if ns.domain.hasSuffix("GenerationError") {
            // Bridged without its case: typically a part of Apple's model (its safety check) failed to load.
            return PhoneError.unavailable("Apple's model couldn't start. Try again in a moment, or pick another model.")
        }
        return error
    }

    #if canImport(FoundationModels)
    @available(iOS 26.0, *)
    private func appleStream(chat: String, history: [PhoneTurn], prompt: String,
                             continuation: AsyncThrowingStream<String, Error>.Continuation) async throws {
        var trimmed = history
        while true {
            let session = appleSession(chat: chat, history: trimmed, fresh: trimmed.count != history.count)
            var sent = ""
            do {
                for try await snapshot in session.streamResponse(to: prompt) {
                    if sent.isEmpty, answers[chat] != nil { break }
                    let full = snapshot.content
                    if full.hasPrefix(sent) {
                        continuation.yield(String(full.dropFirst(sent.count)))
                    }
                    sent = full
                }
                if sent.isEmpty, let answer = answers.removeValue(forKey: chat) {
                    continuation.yield(answer)
                    appleSessions[chat] = nil   // cut off mid-reply: the next turn starts from what was said
                    return
                }
                appleSessions[chat] = (history.count + 2, session)
                return
            } catch LanguageModelSession.GenerationError.exceededContextWindowSize {
                // Apple's model reads about 4,000 tokens: drop the oldest exchanges and try again.
                guard sent.isEmpty, trimmed.count >= 2 else { throw PhoneError.unavailable("This chat is too long for Apple's model. Start a new one.") }
                trimmed.removeFirst(min(4, trimmed.count))
                appleSessions[chat] = nil
            }
        }
    }

    @available(iOS 26.0, *)
    private func appleSession(chat: String, history: [PhoneTurn], fresh: Bool) -> LanguageModelSession {
        if !fresh, let kept = appleSessions[chat], kept.turns == history.count, let session = kept.session as? LanguageModelSession {
            return session
        }
        if history.isEmpty {
            let session = LanguageModelSession(tools: PhoneTools.apple(chat: chat), instructions: Self.instructions(tools: true))
            appleSessions[chat] = (0, session)
            return session
        }
        var entries: [Transcript.Entry] = [
            .instructions(Transcript.Instructions(segments: [.text(Transcript.TextSegment(content: Self.instructions(tools: true)))], toolDefinitions: [])),
        ]
        for turn in history {
            let segment = Transcript.Segment.text(Transcript.TextSegment(content: turn.text))
            entries.append(turn.user ? .prompt(Transcript.Prompt(segments: [segment]))
                                     : .response(Transcript.Response(assetIDs: [], segments: [segment])))
        }
        let session = LanguageModelSession(tools: PhoneTools.apple(chat: chat), transcript: Transcript(entries: entries))
        appleSessions[chat] = (history.count, session)
        return session
    }
    #endif
}

/// swift-transformers' tokenizer, as mlx-swift-lm wants one.
private struct PhoneTokenizers: MLXLMCommon.TokenizerLoader {
    func load(from directory: URL) async throws -> any MLXLMCommon.Tokenizer {
        TokenizerBridge(try await AutoTokenizer.from(modelFolder: directory))
    }
}

private struct TokenizerBridge: MLXLMCommon.Tokenizer {
    let upstream: any Tokenizers.Tokenizer

    init(_ upstream: any Tokenizers.Tokenizer) { self.upstream = upstream }

    func encode(text: String, addSpecialTokens: Bool) -> [Int] { upstream.encode(text: text, addSpecialTokens: addSpecialTokens) }
    func decode(tokenIds: [Int], skipSpecialTokens: Bool) -> String { upstream.decode(tokens: tokenIds, skipSpecialTokens: skipSpecialTokens) }
    func convertTokenToId(_ token: String) -> Int? { upstream.convertTokenToId(token) }
    func convertIdToToken(_ id: Int) -> String? { upstream.convertIdToToken(id) }
    var bosToken: String? { upstream.bosToken }
    var eosToken: String? { upstream.eosToken }
    var unknownToken: String? { upstream.unknownToken }

    func applyChatTemplate(messages: [[String: any Sendable]], tools: [[String: any Sendable]]?,
                           additionalContext: [String: any Sendable]?) throws -> [Int] {
        do {
            return try upstream.applyChatTemplate(messages: messages, tools: tools, additionalContext: additionalContext)
        } catch Tokenizers.TokenizerError.missingChatTemplate {
            throw MLXLMCommon.TokenizerError.missingChatTemplate
        }
    }
}

/// A reply's text as the model wrote it, without a <think>…</think> block some models open with.
enum ThinkStrip {
    static func visible(_ raw: String) -> (text: String, thinking: Bool) {
        var text = raw
        while let open = text.range(of: "<think>") {
            if let close = text.range(of: "</think>", range: open.upperBound..<text.endIndex) {
                text.removeSubrange(open.lowerBound..<close.upperBound)
            } else {
                return (String(text[..<open.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines), true)
            }
        }
        return (text.trimmingCharacters(in: .whitespacesAndNewlines), false)
    }
}

/// Phone chats on disk: one JSON file in Application Support, written after every change.
struct PhoneChatRecord: Codable, Identifiable {
    struct Turn: Codable {
        var role: String          // "user", "assistant" or "note"
        var text: String
        var durationMs: Int?
        var error: Bool?
        var tools: [Tool]?        // the calls a reply made (weather, the web), drawn where they ran

        struct Tool: Codable {
            var id: String
            var at: Int
            var name: String
            var detail: String
            var output: String
            var error: Bool
        }
    }

    let id: String
    var title: String
    var model: String             // a PhoneModel id
    var created: Double
    var updated: Double
    var pinned: Bool
    var turns: [Turn]
}

enum PhoneChatStore {
    private static var file: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("phone-chats.json")
    }

    static func load() -> [PhoneChatRecord] {
        guard let data = try? Data(contentsOf: file) else { return [] }
        return (try? JSONDecoder().decode([PhoneChatRecord].self, from: data)) ?? []
    }

    static func save(_ chats: [PhoneChatRecord]) {
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        if let data = try? JSONEncoder().encode(chats) { try? data.write(to: file, options: [.atomic, .completeFileProtection]) }
    }
}

/// Settings › Models on this iPhone: Apple's model, the downloadable ones, and which a new phone chat uses.
struct PhoneModelsView: View {
    @ObservedObject private var store = PhoneModels.shared
    @State private var deleting: PhoneModel?
    @State private var adding = false

    var body: some View {
        Form {
            Section {
                Text("Chat with a model running on this iPhone. It works with no computer and no signal, and nothing you say leaves the phone. Pick one in a new chat's model menu.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            .listRowBackground(Color.clear)

            Section("Built in") {
                row(PhoneModel.named(PhoneModel.appleID)!)
            }

            Section {
                ForEach(PhoneModel.suggested.filter { !$0.isApple }) { row($0) }
            } header: {
                Text("Download")
            } footer: {
                Text(footer)
            }

            Section {
                ForEach(PhoneModel.added) { model in
                    row(model)
                        .swipeActions { Button("Remove", role: .destructive) { store.remove(model) } }
                }
                Button { adding = true } label: {
                    Label("Add a model", systemImage: "plus")
                }
            } header: {
                Text("Your models")
            } footer: {
                Text("Any MLX text model on Hugging Face: paste its name or link. mlx-community has most of them, already made small enough for a phone (look for 4bit).")
            }

            PhoneMusicSection()
        }
        .navigationTitle("Models on this iPhone")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear { store.refresh() }
        .sheet(isPresented: $adding) { AddPhoneModelSheet() }
        #if DEBUG
        .task { if CommandLine.arguments.contains("--add-model-sheet") { try? await Task.sleep(for: .seconds(1)); adding = true } }
        #endif
        .confirmationDialog(deleting.map { "Delete \($0.label)?" } ?? "", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } }),
                            titleVisibility: .visible) {
            Button("Delete", role: .destructive) { if let model = deleting { store.delete(model) } }
            if let model = deleting, model.isAdded {
                Button("Delete and remove from the list", role: .destructive) { store.remove(model) }
            }
        } message: {
            Text("It frees \(deleting?.sizeText ?? "the space"). Chats that used it stay; download it again to carry on.")
        }
    }

    private var footer: String {
        var parts = ["Downloads come from Hugging Face. Keep Vision open until one finishes."]
        let used = store.usedBytes
        if used > 0 { parts.append("Using \(ByteCountFormatter.string(fromByteCount: used, countStyle: .file)).") }
        if !PhoneModels.mlxSupported && !CommandLine.arguments.contains("--phone-demo") { parts.append("These run on a real iPhone only, not the simulator.") }
        return parts.joined(separator: " ")
    }

    @ViewBuilder private func row(_ model: PhoneModel) -> some View {
        let ready = store.isReady(model)
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 6) {
                    Text(model.label)
                    if ready && store.defaultModel == model {
                        Text("Default")
                            .font(.caption2.weight(.semibold))
                            .padding(.horizontal, 6)
                            .padding(.vertical, 2)
                            .background(Capsule().fill(Color.accentColor.opacity(0.15)))
                            .foregroundStyle(.tint)
                    }
                }
                Text(detail(model))
                    .font(.footnote)
                    .foregroundStyle(store.failed[model.id] != nil ? Color.red : Color.secondary)
                if let fraction = store.progress[model.id] {
                    ProgressView(value: fraction)
                        .padding(.top, 2)
                }
            }
            Spacer(minLength: 8)
            trailing(model, ready: ready)
        }
        .contentShape(Rectangle())
        .onTapGesture { if ready { store.preferred = model.id } }
        .accessibilityElement(children: .combine)
        .accessibilityHint(ready ? "Makes it the model new phone chats use" : "")
    }

    private func detail(_ model: PhoneModel) -> String {
        if let error = store.failed[model.id] { return "Download failed: \(error)" }
        if let fraction = store.progress[model.id] {
            return "Downloading… \(Int(fraction * 100))% of \(model.sizeText)"
        }
        if model.isApple {
            if case .unavailable(let why) = store.apple { return why }
            return model.blurb
        }
        var text = "\(model.blurb) \(model.sizeText)."
        if PhoneModels.phoneRAMGB + 0.5 < model.ramGB { text += " May be too big for this iPhone." }
        return text
    }

    @ViewBuilder private func trailing(_ model: PhoneModel, ready: Bool) -> some View {
        if model.isApple {
            if ready { Image(systemName: "checkmark.circle.fill").foregroundStyle(.green) }
        } else if store.progress[model.id] != nil {
            Button { store.cancel(model) } label: {
                Image(systemName: "xmark.circle.fill").font(.title3).foregroundStyle(.secondary)
            }
            .buttonStyle(.borderless)
            .accessibilityLabel("Stop downloading \(model.label)")
        } else if ready {
            Menu {
                Button("Use for new chats", systemImage: "checkmark") { store.preferred = model.id }
                Button("Delete", systemImage: "trash", role: .destructive) { deleting = model }
            } label: {
                Image(systemName: "ellipsis.circle").font(.title3)
            }
            .accessibilityLabel("\(model.label) options")
        } else {
            Button { store.download(model) } label: {
                Image(systemName: "arrow.down.circle").font(.title3)
            }
            .buttonStyle(.borderless)
            .disabled(!PhoneModels.mlxSupported)
            .accessibilityLabel("Download \(model.label)")
        }
    }
}

/// Add a model: a Hugging Face name or link, checked before anything downloads.
private struct AddPhoneModelSheet: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var store = PhoneModels.shared
    @State private var text = ""
    @State private var checking = false
    @State private var problem: String?
    @FocusState private var focused: Bool

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("mlx-community/Qwen3-4B-4bit", text: $text)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                        .submitLabel(.go)
                        .focused($focused)
                        .onSubmit(check)
                        .accessibilityLabel("Model name or link")
                } footer: {
                    if let problem {
                        Text(problem).foregroundStyle(.red)
                    } else {
                        Text("The model's name on Hugging Face, or its link from Safari. Vision checks it can run it, then downloads it.")
                    }
                }
                if !PhoneModels.mlxSupported {
                    Section { Text("It downloads on a real iPhone only, not the simulator.").font(.footnote).foregroundStyle(.secondary) }
                }
            }
            .navigationTitle("Add a model")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    if checking {
                        ProgressView()
                    } else {
                        Button("Add", action: check)
                            .disabled(text.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
            .onAppear {
                focused = true
                // A Hugging Face link on the clipboard is most likely the one to add.
                if text.isEmpty, UIPasteboard.general.hasURLs, let url = UIPasteboard.general.url,
                   ["huggingface.co", "hf.co"].contains(url.host() ?? "") {
                    text = url.absoluteString
                }
            }
        }
        .presentationDetents([.medium])
    }

    private func check() {
        guard !checking else { return }
        checking = true
        problem = nil
        Task {
            defer { checking = false }
            do {
                try await store.add(text)
                dismiss()
            } catch {
                problem = error.localizedDescription
            }
        }
    }
}

/// Which app plays music when Apple's model is asked to (its music tool).
private struct PhoneMusicSection: View {
    @State private var app = PhoneMusic.app
    @State private var shortcut = PhoneMusic.shortcut

    var body: some View {
        Section {
            Picker("Music app", selection: $app) {
                ForEach(PhoneMusic.App.allCases) { Text($0.label).tag($0) }
            }
            .onChange(of: app) { _, value in PhoneMusic.app = value }
            if app == .shortcut {
                TextField("Shortcut name", text: $shortcut)
                    .textInputAutocapitalization(.words)
                    .autocorrectionDisabled()
                    .onChange(of: shortcut) { _, value in PhoneMusic.shortcut = value.trimmingCharacters(in: .whitespaces) }
            }
        } header: {
            Text("Music")
        } footer: {
            Text(note)
        }
    }

    private var note: String {
        switch app {
        case .auto: "\"Play…\" plays it in Apple Music, and pause and skip work too. Apple's live radio is free; without a subscription, songs outside your library play in YouTube Music."
        case .spotify: "\"Play…\" opens Spotify on a search for it; tap the one to play. Spotify doesn't let other apps start or skip its music."
        case .youtube: "\"Play…\" finds it and starts it in YouTube Music; pause and skip stay in its app. Say \"on Apple Music\" to use that instead, or for its live radio."
        case .shortcut: "\"Play…\" runs this shortcut with what to play as its input, so it plays without a tap. For Amperfy: a new shortcut with Amperfy's search-and-play action, given the Shortcut Input. Pause and skip stay in the music app."
        }
    }
}
