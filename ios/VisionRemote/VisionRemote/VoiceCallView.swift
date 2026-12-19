import AVFoundation
import Combine
import SwiftUI
import UIKit

/// Live voice mode's dock, in the composer's place while a call runs, as in the Claude app: what it's doing and the
/// words it's hearing, a big microphone (a tap mutes) breathing with your voice, and under it "+", the model, the
/// speaker and ✕ to hang up. The call lives in the chat itself: what you say and what Vision says stream into the
/// transcript as ordinary turns.
struct VoiceDock<Attach: View, Model: View>: View {
    @ObservedObject var call: VoiceCall
    var onEnd: () -> Void
    @ViewBuilder var attach: () -> Attach
    @ViewBuilder var model: () -> Model

    var body: some View {
        VStack(spacing: 14) {
            Text(call.engine.interimTranscript.isEmpty ? call.dockCaption : call.engine.interimTranscript)
                .font(.footnote)
                .foregroundStyle(call.engine.interimTranscript.isEmpty ? Color.secondary.opacity(0.8) : Color.primary)
                .multilineTextAlignment(.center)
                .lineLimit(3)
                .frame(minHeight: 18)   // a blank caption keeps its line: the mic doesn't jump
                .padding(.horizontal, 24)
                .contentTransition(.opacity)
                .animation(.easeInOut(duration: 0.2), value: call.dockCaption)
            micButton
            HStack(spacing: 10) {
                attach()
                    .frame(width: 48, height: 48)
                    .modifier(ComposerGlass(interactive: true, radius: 24))
                model()
                    .padding(.horizontal, 14)
                    .frame(height: 48)
                    .modifier(ComposerGlass(interactive: true, radius: 24))
                Spacer(minLength: 0)
                Button { call.engine.onSpeaker.toggle() } label: {
                    Image(systemName: call.engine.onSpeaker ? "speaker.wave.2" : "iphone")
                        .font(.system(size: 18, weight: .medium))
                        .foregroundStyle(Color.primary)
                        .frame(width: 48, height: 48)
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .modifier(ComposerGlass(interactive: true, radius: 24))
                .accessibilityLabel(call.engine.onSpeaker ? "Speaker on, switch to the earpiece" : "Earpiece, switch to the speaker")
                Button(action: onEnd) {
                    Image(systemName: "xmark")
                        .font(.system(size: 19, weight: .medium))
                        .foregroundStyle(Color.black)
                        .frame(width: 48, height: 48)
                        .background(Circle().fill(Color.white))
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("End voice chat")
            }
        }
        .padding(.top, 8)
        .padding(.bottom, 4)
    }

    /// The microphone: glass, ringed by a halo that swells with your voice (and breathes while Vision talks).
    private var micButton: some View {
        let muted = call.engine.muted
        return Button { call.engine.muted.toggle() } label: {
            Image(systemName: muted ? "mic.slash" : "mic")
                .font(.system(size: 24, weight: .regular))
                .foregroundStyle(muted ? Color.red : Color.primary)
                .frame(width: 64, height: 64)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .modifier(ComposerGlass(interactive: true, radius: 32))
        .background {
            TimelineView(.animation(paused: !call.engine.speaking)) { context in
                let breath = call.engine.speaking
                    ? 0.12 + 0.08 * sin(context.date.timeIntervalSinceReferenceDate * 3.2) : 0
                let swell = muted ? 0 : min(1, call.engine.level * 1.6) * 0.45 + breath
                ZStack {
                    // One halo, only while there is sound: at rest the mic sits plain.
                    Circle().fill(Color.accentColor.opacity(0.12)).scaleEffect(1 + swell * 0.8)
                }
                .frame(width: 64, height: 64)
                .animation(.easeOut(duration: 0.12), value: swell)
            }
            .allowsHitTesting(false)
        }
        .accessibilityLabel(muted ? "Unmute" : "Mute")
    }
}

// MARK: - the call itself

/// The loop behind live voice mode: listen → finish the preview → send → speak → listen.
/// It owns the audio engine; the chat screen's own player is handed the microphone back on the way out.
@MainActor
final class VoiceCall: ObservableObject {
    enum Phase: Equatable { case starting, listening, transcribing, missed, waiting, speaking, failed(String) }

    @Published private(set) var phase: Phase = .starting

    let engine = VoiceEngine()

    private weak var client: VisionClient?
    /// Each UI start gets an identity so a permission request from an old chat cannot affect a newer call.
    private var sessionID: UUID?
    private var busy = false
    private var speakingWatch: AnyCancellable?
    /// Vision's sentences arrive one at a time; a gap between two of them is not the end of the reply.
    private var settle: Task<Void, Never>?
    /// Watches for a microphone that never delivers (see `start`).
    private var watchdog: Task<Void, Never>?
    private var audioRecovery: Task<Void, Never>?
    private var waitingForAudio = false
    /// The engine is its own observable; the screen watches this object, so pass its changes on.
    private var relay: AnyCancellable?
    /// The Dynamic Island / Lock Screen view of the call, so it carries on with the app in the background.
    private let liveActivity = CallLiveActivity()
    private var activityWatch: AnyCancellable?
    /// A call with a phone chat: listened to and spoken on the phone, the computer not involved.
    private var onPhone = false
    private let phoneVoice = PhoneVoice()
    /// Sentences waiting to be rendered and played, in order; bumped to drop them (Vision cut off, call ended).
    private var phoneSpeech: Task<Void, Never>?
    private var phoneSpeechGeneration = 0

    init() {
        relay = engine.objectWillChange.sink { [weak self] in self?.objectWillChange.send() }
        engine.onAudioEvent = { [weak self] event in self?.audioEvent(event) }
    }

    var mood: VisionFaceMood {
        if engine.muted && phase == .listening { return .idle }
        switch phase {
        case .starting: return .idle
        case .listening: return .listening
        case .transcribing, .waiting: return .thinking
        case .missed: return .idle
        case .speaking: return .speaking
        case .failed: return .error
        }
    }

    var caption: String {
        if engine.muted && (phase == .listening || phase == .starting) { return "muted" }
        switch phase {
        case .starting: return "starting"
        // The mic is open the whole call; "listening" only while it actually hears you.
        case .listening:
            let state = engine.hearing ? "listening" : "ready"
            return engine.echoCancelled ? state : state + " · half duplex"
        case .transcribing: return "hearing you out"
        case .missed: return "didn't catch that"
        case .waiting: return "thinking"
        case .speaking: return "speaking"
        case .failed(let why): return why
        }
    }

    /// The voice dock's line over the microphone.
    var dockCaption: String {
        // The computer is still getting the voice or its ears ready: said, rather than a quiet that looks broken.
        if let loading = client?.voiceLoading, !onPhone, !engine.muted {
            switch phase {
            case .listening, .transcribing, .waiting: return loading
            default: break
            }
        }
        switch phase {
        case .starting: return "Starting…"
        case .listening: return engine.muted ? "Muted" : engine.hearing ? "Listening…" : ""   // quiet until there is something to say
        case .transcribing: return "Hearing you out…"
        case .missed: return "Didn't catch that"
        case .waiting: return "Thinking…"
        case .speaking: return "Speaking…"
        case .failed(let why): return why.prefix(1).uppercased() + why.dropFirst()
        }
    }

    /// The composer's placeholder during a call: where it is, and that typing works too.
    var prompt: String {
        switch phase {
        case .starting: return "Starting…"
        case .listening: return engine.muted ? "Muted, type instead" : engine.hearing ? "Listening…" : "Talk or type"
        case .transcribing: return "Hearing you out…"
        case .missed: return "Didn't catch that"
        case .waiting: return "Thinking…"
        case .speaking: return "Speaking…"
        case .failed(let why): return why
        }
    }

    func start(client: VisionClient, sessionID: UUID) async {
        guard self.client == nil else { return }
        self.client = client
        self.sessionID = sessionID
        phase = .starting
        engine.muted = false
        engine.onSpeaker = true
        UIApplication.shared.isIdleTimerDisabled = true
        guard await VoiceEngine.requestPermission() else {
            phase = .failed("microphone is off — enable it in Settings")
            return
        }
        onPhone = client.onPhone
        if onPhone {
            guard PhoneSpeech.canListen else {
                phase = .failed("this iPhone can't recognise speech offline in your language")
                return
            }
            guard await PhoneSpeech.requestPermission() else {
                phase = .failed("speech recognition is off: enable it in Settings")
                return
            }
        }
        guard self.client === client, self.sessionID == sessionID else { return }
        engine.onUtterance = { [weak self] url in self?.utterance(url) }
        if onPhone {
            engine.machinePreview = nil   // no live preview: the words come once the phone has heard you out
            client.phoneSay = { [weak self] sentence in self?.say(sentence) }
        } else {
            engine.machinePreview = { [weak client] wav in
                guard let client else { throw CancellationError() }
                return try await client.previewWords(wav)
            }
        }
        engine.onBargeIn = { [weak self] in self?.bargedIn() }
        // Vision's voice comes through the engine from here on, so the canceller knows about it.
        client.audioSink = { [weak self] wav in self?.engine.enqueue(wav) }
        client.stopCallSpeech = { [weak self] in self?.stopSpeechFromSystem() }
        speakingWatch = engine.$speaking.sink { [weak self] speaking in
            Task { @MainActor in self?.speakingChanged(speaking) }
        }
        do {
            try engine.start()
            busy = client.busy
            phase = .listening
            watchForSilentInput()
        } catch {
            phase = .failed(error.localizedDescription)
        }
        CallRemote.toggleMute = { [weak self] in self?.engine.muted.toggle() }
        liveActivity.start(activityState)
        // Both publish before the value lands; hop to the next main-queue turn to read the new state.
        activityWatch = Publishers.Merge3($phase.map { _ in () }, engine.$muted.map { _ in () },
                                          engine.$hearing.map { _ in () })
            .receive(on: DispatchQueue.main)
            .sink { [weak self] in
                guard let self else { return }
                self.liveActivity.update(self.activityState)
            }
    }

    private var activityState: VisionCallAttributes.ContentState {
        let mood: VisionCallAttributes.Mood
        if engine.muted && (phase == .listening || phase == .starting) {
            mood = .muted
        } else if phase == .listening && engine.hearing {
            return .init(mood: .hearing, caption: "Hearing you", muted: false)
        } else {
            switch phase {
            case .starting, .missed: mood = .starting
            case .listening: mood = .listening
            case .transcribing, .waiting: mood = .thinking
            case .speaking: mood = .speaking
            case .failed: mood = .error
            }
        }
        let caption: String
        switch phase {
        case .listening where !engine.echoCancelled && !engine.muted: caption = "Ready"
        default: caption = self.caption.prefix(1).uppercased() + self.caption.dropFirst()
        }
        return .init(mood: mood, caption: caption, muted: engine.muted)
    }

    /// `chat`: the chat this call was speaking for, which the machine stops sending speech; the chat on
    /// screen when it is not given (a switch away passes the one just left).
    func stop(sessionID: UUID? = nil, chat: String? = nil) {
        guard sessionID == nil || self.sessionID == sessionID else { return }
        speakingWatch = nil
        activityWatch = nil
        liveActivity.end()
        CallRemote.toggleMute = nil
        watchdog?.cancel()
        audioRecovery?.cancel()
        waitingForAudio = false
        settle?.cancel()
        client?.audioSink = nil
        client?.stopCallSpeech = nil
        client?.phoneSay = nil
        dropPhoneSpeech()
        onPhone = false
        client?.hush(chat: chat)
        engine.machinePreview = nil
        engine.stop()
        // Hung up while an utterance was still being transcribed: its task returns without
        // unpausing, and a paused engine would leave the next call deaf.
        engine.paused = false
        UIApplication.shared.isIdleTimerDisabled = false
        client = nil
        self.sessionID = nil
    }

    private func watchForSilentInput() {
        watchdog?.cancel()
        watchdog = Task { [weak self] in
            // The voice-processing unit can start without delivering microphone buffers.
            try? await Task.sleep(for: .milliseconds(1500))
            guard let self, !Task.isCancelled else { return }
            if !self.engine.fallBackToPlainInput() && !self.engine.isRunning {
                self.phase = .failed("microphone stopped")
            }
        }
    }

    private func audioEvent(_ event: VoiceEngine.AudioEvent) {
        guard client != nil else { return }
        switch event {
        case .interrupted:
            watchdog?.cancel()
            audioRecovery?.cancel()
            waitingForAudio = true
            phase = .failed("audio interrupted")
        case .interruptionEnded:
            guard waitingForAudio else { return }
            waitingForAudio = false
            recoverAudio(after: .milliseconds(100))
        case .configurationChanged:
            watchdog?.cancel()
            guard !waitingForAudio else { return }
            // A route or voice-processing change may briefly stop AVAudioEngine.
            // Give iOS time to finish switching before reopening the input.
            recoverAudio(after: .milliseconds(250))
        }
    }

    private func recoverAudio(after delay: Duration) {
        audioRecovery?.cancel()
        // Only a call that had stopped says "Starting…" again. The voice-processing unit changes the route as
        // every call begins, and saying it twice made the dock's line blink: Starting, nothing, Starting, nothing.
        if case .failed = phase { phase = .starting }
        let currentSession = sessionID
        audioRecovery = Task { [weak self] in
            try? await Task.sleep(for: delay)
            guard let self, !Task.isCancelled, self.sessionID == currentSession,
                  self.client != nil else { return }
            for attempt in 0..<3 {
                do {
                    try self.engine.start()
                    self.phase = self.busy ? .waiting : .listening
                    self.watchForSilentInput()
                    return
                } catch {
                    guard attempt < 2 else {
                        self.phase = .failed(error.localizedDescription)
                        return
                    }
                    try? await Task.sleep(for: .milliseconds(250 * (attempt + 1)))
                    guard !Task.isCancelled, self.sessionID == currentSession else { return }
                }
            }
        }
    }

    /// You talked over Vision, and kept going once the engine paused her (so it wasn't her own echo).
    /// That means stop — both the speaker and, if she is still generating, the turn itself.  Over only
    /// the filler, before the reply has said a word, the filler stops and the turn carries on: what
    /// you're saying queues behind it.
    private func bargedIn() {
        guard engine.speaking else { return }
        settle?.cancel()
        dropPhoneSpeech()
        engine.stopSpeaking()
        if busy, client?.replyStarted == true { client?.cancel() }
        phase = .listening
    }

    /// A sentence of a phone chat's reply: rendered in the phone's voice and played after the ones before it.
    private func say(_ sentence: String) {
        let generation = phoneSpeechGeneration
        let previous = phoneSpeech
        phoneSpeech = Task { [weak self] in
            await previous?.value
            guard let self, generation == self.phoneSpeechGeneration, self.client != nil else { return }
            guard let buffer = await self.phoneVoice.render(sentence),
                  generation == self.phoneSpeechGeneration, self.client != nil else { return }
            self.engine.enqueue(buffer: buffer)
        }
    }

    private func dropPhoneSpeech() {
        phoneSpeechGeneration += 1
        phoneSpeech?.cancel()
        phoneSpeech = nil
    }

    private func stopSpeechFromSystem() {
        settle?.cancel()
        dropPhoneSpeech()
        engine.stopSpeaking()
        if busy { client?.cancel() }
        phase = busy ? .waiting : .listening
    }

    /// An utterance finished. The machine's Whisper decides the words sent (it also draws the live
    /// preview); if its final pass fails, the last preview it drew is sent instead.
    /// An empty final result means nothing was said, so the preview is not sent then.
    private func utterance(_ url: URL) {
        guard let client, phase != .transcribing else {
            try? FileManager.default.removeItem(at: url)
            return
        }
        engine.paused = true
        phase = .transcribing
        Task {
            let preview = engine.interimTranscript.trimmingCharacters(in: .whitespacesAndNewlines)
            if !preview.isEmpty { engine.freezeTranscript(preview) }
            var heardBack = await words(of: url, from: client)
            guard self.client === client else {
                try? FileManager.default.removeItem(at: url)
                return
            }
            if case .failure = heardBack, !preview.isEmpty { heardBack = .success(preview) }
            try? FileManager.default.removeItem(at: url)
            guard self.client === client else { return }
            engine.finishTranscript()
            engine.paused = false   // listening again before anything else is decided
            switch heardBack {
            case .success(let text) where !text.trimmingCharacters(in: .whitespaces).isEmpty:
                client.send(text, voice: true)
                busy = true
                phase = .waiting
            case .success:
                // Whisper returned nothing: say so rather than dropping silently back to listening.
                phase = .missed
                try? await Task.sleep(for: .seconds(1.2))
                if phase == .missed { phase = .listening }
            case .failure(let error):
                // A failed transcription is not a failed call.
                phase = .failed(error.localizedDescription)
                try? await Task.sleep(for: .seconds(1.8))
                if case .failed = phase { phase = .listening }
            }
        }
    }

    private func words(of url: URL, from client: VisionClient) async -> Result<String, Error> {
        if onPhone {
            do { return .success(try await PhoneSpeech.transcribe(url)) } catch { return .failure(error) }
        }
        do { return .success(try await client.transcribe(url)) } catch { return .failure(error) }
    }

    private func speakingChanged(_ speaking: Bool) {
        settle?.cancel()
        if speaking {
            phase = .speaking
            return
        }
        guard phase == .speaking else { return }
        // Between two sentences of one reply the speaker falls quiet for a moment; only treat it as
        // the end of her turn if it stays quiet.
        settle = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(600))
            guard !Task.isCancelled, let self, !self.engine.speaking, self.phase == .speaking else { return }
            self.phase = self.busy ? .waiting : .listening
        }
    }

    func busyChanged(_ value: Bool) {
        busy = value
        guard !value else { return }
        if phase == .waiting, !engine.speaking { phase = .listening }
    }
}

// MARK: - dictation

/// The composer's microphone: records what you say, then puts the words in the composer to read over and send, the
/// Claude app's dictation. The words come from the computer's Whisper, or the phone's own recogniser in a phone chat.
@MainActor
final class Dictation: ObservableObject {
    enum State: Equatable { case idle, recording, transcribing }

    @Published private(set) var state: State = .idle
    /// 0…1, the microphone's loudness, for the bars while recording.
    @Published private(set) var level: Double = 0
    @Published private(set) var started: Date?

    private var recorder: AVAudioRecorder?
    private var meter: Timer?

    /// Starts recording; the reason it couldn't otherwise.
    func start() async -> String? {
        guard state == .idle else { return nil }
        guard await VoiceEngine.requestPermission() else { return "The microphone is off for Vision. Turn it on in Settings." }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("dictation-\(UUID().uuidString).wav")
        let settings: [String: Any] = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 16_000,
                                       AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 16,
                                       AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false]
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetooth])
            try session.setActive(true)
            let recorder = try AVAudioRecorder(url: url, settings: settings)
            recorder.isMeteringEnabled = true
            var recording = recorder.record()
            #if targetEnvironment(simulator)
            // A Mac with no microphone (a mini) records nothing; a UI test carries on with the empty file.
            if CommandLine.arguments.contains("--no-mic") { recording = true }
            #endif
            guard recording else { throw CocoaError(.fileWriteUnknown) }
            self.recorder = recorder
        } catch {
            AudioPlayer.deactivateSession()
            return "Couldn't start the microphone: \(error.localizedDescription)"
        }
        state = .recording
        started = Date()
        meter = Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.sample() }
        }
        return nil
    }

    private func sample() {
        guard let recorder, recorder.isRecording else { return }
        recorder.updateMeters()
        let db = Double(recorder.averagePower(forChannel: 0))   // -160…0
        let target = max(0, min(1, (db + 50) / 50))
        level = level * 0.6 + target * 0.4
    }

    /// Stops and returns the words heard (empty when nothing was).
    func finish(client: VisionClient) async throws -> String {
        guard state == .recording, let recorder else { return "" }
        let url = recorder.url
        stopRecording()
        state = .transcribing
        defer {
            state = .idle
            try? FileManager.default.removeItem(at: url)
        }
        if client.onPhone {
            guard await PhoneSpeech.requestPermission() else { throw PhoneError.unavailable("Speech recognition is off for Vision. Turn it on in Settings.") }
            return try await PhoneSpeech.transcribe(url).trimmingCharacters(in: .whitespacesAndNewlines)
        }
        return try await client.transcribe(url).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Throws the recording away.
    func cancel() {
        guard state == .recording, let recorder else { return }
        let url = recorder.url
        stopRecording()
        try? FileManager.default.removeItem(at: url)
        state = .idle
    }

    private func stopRecording() {
        meter?.invalidate()
        meter = nil
        recorder?.stop()
        recorder = nil
        level = 0
        started = nil
        AudioPlayer.deactivateSession()
    }
}

/// While dictating: a few bars moving with your voice and the seconds so far, in the composer's row.
struct DictationMeter: View {
    @ObservedObject var dictation: Dictation

    var body: some View {
        HStack(spacing: 8) {
            if dictation.state == .transcribing {
                ProgressView().controlSize(.small)
                Text("Writing it down…").font(.footnote).foregroundStyle(.secondary)
            } else {
                HStack(spacing: 3) {
                    ForEach(0..<5, id: \.self) { i in
                        let shape = [0.55, 0.85, 1.0, 0.8, 0.6][i]
                        Capsule()
                            .fill(Color.red)
                            .frame(width: 3, height: 4 + 16 * dictation.level * shape)
                    }
                }
                .frame(height: 20)
                .animation(.easeOut(duration: 0.08), value: dictation.level)
                if let started = dictation.started {
                    Text(started, style: .timer)
                        .font(.footnote.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
            }
        }
        .fixedSize()
    }
}
