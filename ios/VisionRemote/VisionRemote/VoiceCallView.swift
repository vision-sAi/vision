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
                        .contentTransition(.symbolEffect(.replace))
                        .frame(width: 48, height: 48)
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .modifier(ComposerGlass(interactive: true, radius: 24))
                .animation(.snappy(duration: 0.25), value: call.engine.onSpeaker)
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
                .contentTransition(.symbolEffect(.replace))
                .frame(width: 64, height: 64)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .animation(.snappy(duration: 0.25), value: muted)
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

// MARK: - the light round the screen

/// A call's light round the edge of the screen: the accent, swelling with your voice, and the call button's blue while
/// Vision talks, swelling with its own. Muted it is barely there; under Reduce Motion it holds still.
///
/// Four pictures, painted once as the call starts, that Core Animation only fades and nudges: nothing is blurred or
/// masked while it runs, and no SwiftUI view is redrawn for it (it hears the voices from the engine itself).
struct CallGlow: UIViewRepresentable {
    let engine: VoiceEngine
    let accent: Color
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let voice = UIColor(red: 0x2f / 255, green: 0xc6 / 255, blue: 0xe8 / 255, alpha: 1)

    func makeUIView(context: Context) -> GlowView { GlowView(engine: engine, yours: UIColor(accent), visions: Self.voice) }
    func updateUIView(_ view: GlowView, context: Context) { view.still = reduceMotion }
    static func dismantleUIView(_ view: GlowView, coordinator: ()) { view.end() }

    final class GlowView: UIView {
        private let engine: VoiceEngine
        /// Each voice's light in two pictures, bright on opposite sides of the screen, fading in turn so it drifts.
        private let yours = Light(), visions = Light()
        private let colors: [UIColor]
        private var painted = CGSize.zero
        private var watching: Set<AnyCancellable> = []
        private var clock: CADisplayLink?
        private var strength = 0.0
        var still = false { didSet { if still != oldValue { drift(); show() } } }

        private final class Light: CALayer {
            let sides = [CALayer(), CALayer()]
        }

        init(engine: VoiceEngine, yours: UIColor, visions: UIColor) {
            self.engine = engine
            colors = [yours, visions]
            super.init(frame: .zero)
            isUserInteractionEnabled = false
            accessibilityElementsHidden = true
            clipsToBounds = true
            for light in [self.yours, self.visions] {
                light.opacity = 0
                light.sides.forEach(light.addSublayer)
                layer.addSublayer(light)
            }
            // `receive(on:)`: a published value is announced before it is set.
            engine.$level.map { _ in }.merge(with: engine.$speaking.map { _ in }, engine.$muted.map { _ in })
                .receive(on: RunLoop.main).sink { [weak self] in self?.show() }.store(in: &watching)
            registerForTraitChanges([UITraitUserInterfaceStyle.self]) { (view: GlowView, _: UITraitCollection) in
                view.painted = .zero
                view.setNeedsLayout()
            }
        }

        required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

        override func layoutSubviews() {
            super.layoutSubviews()
            guard bounds.width > 0, bounds.size != painted else { return }
            painted = bounds.size
            let size = bounds.size, radius = DisplayCorner.radius
            let tones = colors.map { $0.resolvedColor(with: traitCollection).cgColor }
            // Off the main thread: the blurs are wide, and the dock is springing up meanwhile. The light comes up after.
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                let pictures = tones.map { tone in [0, CGFloat.pi].map { Self.paint(size, radius: radius, tone, from: $0) } }
                DispatchQueue.main.async {
                    guard let self, self.painted == size else { return }
                    CATransaction.begin()
                    CATransaction.setDisableActions(true)
                    for (light, sides) in zip([self.yours, self.visions], pictures) {
                        // Not by its frame, which would be measured through the scale it may already hang back at.
                        light.bounds = CGRect(origin: .zero, size: size)
                        light.position = CGPoint(x: size.width / 2, y: size.height / 2)
                        for (side, picture) in zip(light.sides, sides) {
                            side.frame = light.bounds
                            side.contents = picture
                        }
                    }
                    CATransaction.commit()
                    self.drift()
                    self.show()
                }
            }
        }

        // Core Animation drops animations when the view leaves the window, so they are put back.
        override func didMoveToWindow() {
            super.didMoveToWindow()
            drift()
            show()
        }

        func end() {
            watching = []
            clock?.invalidate()
            clock = nil
        }

        /// The light going round: one side of the screen comes up as the other goes down.
        private func drift() {
            for light in [yours, visions] {
                for (side, place) in zip(light.sides, [0.0, 1.0]) {
                    side.removeAnimation(forKey: "drift")
                    side.opacity = 0.7
                    guard !still, window != nil else { continue }
                    let fade = CABasicAnimation(keyPath: "opacity")
                    (fade.fromValue, fade.toValue) = (1 - place * 0.75, 0.25 + place * 0.75)
                    (fade.duration, fade.autoreverses, fade.repeatCount) = (3.5, true, .infinity)
                    fade.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
                    fade.isRemovedOnCompletion = false
                    side.add(fade, forKey: "drift")
                }
            }
        }

        private func show() {
            guard window != nil else { return }
            let speaking = now.speaking, muted = now.muted, loud = now.loud
            var strength = speaking ? 0.4 + 0.6 * min(1, loud * 1.3) : muted ? 0.12 : 0.34 + 0.66 * min(1, loud * 1.5)
            if still { strength = speaking ? 0.45 : muted ? 0.12 : 0.35 }
            // Up with the voice, down after it.
            let rising = strength > self.strength
            self.strength = strength
            CATransaction.begin()
            CATransaction.setAnimationDuration(still ? 0.4 : rising ? 0.12 : 0.4)
            CATransaction.setAnimationTimingFunction(CAMediaTimingFunction(name: .easeOut))
            yours.opacity = Float(speaking ? 0 : strength)
            visions.opacity = Float(speaking ? strength : 0)
            if !still, bounds.width > 0 {
                // Quiet, it hangs back past the edge; a voice brings it in.
                let back = 12 * (1 - strength)
                let out = CATransform3DMakeScale(1 + 2 * back / bounds.width, 1 + 2 * back / bounds.height, 1)
                yours.transform = out
                visions.transform = out
            }
            CATransaction.commit()
            // Vision's voice is read off the player as it plays: a look at it every so often, only while it talks.
            let wanted = speaking && !still || rehearsing
            if wanted, clock == nil {
                let clock = CADisplayLink(target: Beat(self), selector: #selector(Beat.tick))
                clock.preferredFrameRateRange = CAFrameRateRange(minimum: 12, maximum: 20, preferred: 15)
                clock.add(to: .main, forMode: .common)
                self.clock = clock
            } else if !wanted {
                clock?.invalidate()
                clock = nil
            }
        }

        /// A display link holds on to its target, so it gets this instead of the view.
        private final class Beat: NSObject {
            weak var view: GlowView?
            init(_ view: GlowView) { self.view = view }
            @objc func tick(_ clock: CADisplayLink) { if let view { view.show() } else { clock.invalidate() } }
        }

        #if DEBUG
        /// Motion hook (`--call-voices`): three seconds of you, three of Vision, two muted, all made up, for a
        /// simulator with no voices.
        private let rehearsing = CommandLine.arguments.contains("--call-voices")
        #else
        private let rehearsing = false
        #endif

        private var now: (speaking: Bool, muted: Bool, loud: Double) {
            guard rehearsing else { return (engine.speaking, engine.muted, engine.speaking ? engine.spokenLevel : engine.level) }
            let t = CACurrentMediaTime(), at = t.truncatingRemainder(dividingBy: 8)
            return (at >= 3 && at < 6, at >= 6, max(0, sin(t * 7) * sin(t * 2.3)) * 0.8)
        }

        /// The light as a picture: three glows in from the screen's own outline, the widest the faintest, brightest at
        /// `angle` and a third of that across from it.
        nonisolated private static func paint(_ size: CGSize, radius: CGFloat, _ color: CGColor, from angle: CGFloat) -> CGImage? {
            let format = UIGraphicsImageRendererFormat()
            format.scale = 1   // all of it blur: nothing a sharper picture would add
            let box = CGRect(origin: .zero, size: size)
            return UIGraphicsImageRenderer(size: size, format: format).image { renderer in
                let ctx = renderer.cgContext
                let frame = CGMutablePath()
                frame.addRect(box.insetBy(dx: -120, dy: -120))
                frame.addPath(UIBezierPath(roundedRect: box, cornerRadius: radius).cgPath)
                ctx.setFillColor(color)
                for (blur, alpha) in [(64, 0.55), (26, 0.5), (8, 0.55)] as [(CGFloat, CGFloat)] {
                    ctx.setShadow(offset: .zero, blur: blur, color: color.copy(alpha: alpha))
                    ctx.addPath(frame)
                    ctx.fillPath(using: .evenOdd)
                }
                ctx.setShadow(offset: .zero, blur: 0, color: nil)
                ctx.setBlendMode(.destinationIn)
                let shades = [1, 0.3, 0.55, 0.3, 1].map { UIColor.black.withAlphaComponent($0).cgColor }
                if let round = CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: shades as CFArray, locations: [0, 0.3, 0.5, 0.7, 1]) {
                    CGContextDrawConicGradient(ctx, round, CGPoint(x: box.midX, y: box.midY), angle - .pi / 3)
                }
            }.cgImage
        }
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

/// The composer's microphone: the words appear in the message as you say them, to read over and send. As on the
/// desktop (mic.ts): what was said since the last pause goes to the computer's Whisper over and over, each answer
/// taking the last one's place, and at a pause that stretch is worked out once more for good and the next begins, so a
/// long dictation stays as quick as a short one. Without a GPU there (409) the words come a phrase at a time. In a
/// phone chat, or with This iPhone picked in Settings, the phone's own recogniser does the same.
@MainActor
final class Dictation: ObservableObject {
    enum State: Equatable { case idle, recording, transcribing }

    @Published private(set) var state: State = .idle
    /// 0…1, the microphone's loudness, for the bars while recording.
    @Published private(set) var level: Double = 0
    @Published private(set) var started: Date?
    /// The computer is still loading its Whisper: no words yet.
    @Published private(set) var gettingReady = false

    /// Speech between two pauses. `closed`: it has ended, its next words are final.
    private final class Stretch {
        var blocks: [DictationMic.Block] = []
        var voiced = 0.0, quiet = 0.0
        /// How much of it the last request held.
        var asked = 0, askedVoiced = 0.0
        var text = ""
        var closed = false
        var seconds: Double { Double(blocks.count) * DictationMic.blockSeconds }
        var wav: Data { VoiceEngine.wavData(blocks.reduce(into: Data()) { $0.append($1.samples) }) }
    }

    private static let firstWords = 0.2    // this much voice before the first look at it
    private static let pause = 0.6         // quiet this long is a place to end a stretch…
    private static let stretch = 6.0       // …once it is this long (without previews, at every pause)
    private static let breath = 0.3        // and once it is `long`, where each look at it takes longer, a breath will do
    private static let long = 9.0
    private static let longest = 18.0      // talked through without a pause: ended at its quietest moment
    private static let forgotten = 120.0   // nothing said for this long: left on by mistake

    private var mic: DictationMic?
    private var client: VisionClient?
    private var words: LiveWords?
    /// This dictation; moving on drops whatever is still on its way for the last.
    private var run = 0
    private var opening = false
    private var stretches: [Stretch] = []   // the ones whose words aren't final yet, the one being spoken last
    private var floor = -55.0               // the room's noise, in dB
    private var phrases = false             // no previews: the words come at each pause

    /// `words` is asked for once the microphone is open: the permission question can take the caret away.
    func start(client: VisionClient, words: () -> LiveWords) async {
        guard state == .idle, !opening else { return }
        opening = true
        defer { opening = false }
        run += 1
        let mine = run
        guard await VoiceEngine.requestPermission() else {
            client.toast = "The microphone is off for Vision. Turn it on in Settings."
            return
        }
        let onPhone = client.onPhone || DictationEngine.picked == .iphone
        if onPhone {
            // Said, never quietly sent to the computer instead: the phone was picked.
            guard PhoneSpeech.canListen else {
                client.toast = "This iPhone can't transcribe your language offline."
                return
            }
            guard await PhoneSpeech.requestPermission() else {
                client.toast = "Speech recognition is off for Vision. Turn it on in Settings."
                return
            }
        }
        guard mine == run, !client.inCall else { return }   // left meanwhile
        let mic = DictationMic()
        mic.onBlock = { [weak self] block in
            guard let self, mine == self.run else { return }
            self.hear(block)
        }
        mic.onLost = { [weak self] in
            guard let self, mine == self.run else { return }
            self.stop()   // a phone call took it: what was said until then is kept
        }
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetooth])
            try session.setActive(true)
            try mic.start()
        } catch {
            mic.stop()
            AudioPlayer.deactivateSession()
            client.toast = "Couldn't start the microphone: \(error.localizedDescription)"
            return
        }
        self.mic = mic
        self.client = client
        self.words = words()
        stretches = [Stretch()]
        floor = -55
        phrases = false
        state = .recording
        started = Date()
        UIApplication.shared.isIdleTimerDisabled = true   // read as it's written, with no touch to keep the screen on
        Task { await write(mine, client: client, onPhone: onPhone) }
    }

    /// ✓: no more listening; the last words are worked out.
    func stop() {
        guard state == .recording else { return }
        release()
        if let last = stretches.last {
            // Silence after a pause has no words in it. With no voice noticed at all, a quiet microphone gets its chance.
            if last.voiced > 0 || (stretches.count == 1 && words?.wrote == false) { last.closed = true } else { stretches.removeLast() }
        }
        state = .transcribing
    }

    /// ✕: every dictated word goes again.
    func cancel() {
        guard state != .idle else { run += 1; return }
        words?.takeBack()
        end()
    }

    /// The composer is about to show something else: the words so far stay where they are. A microphone still opening
    /// carries on (the app's chat arriving just after a tap at launch): its words go where the composer is by then.
    func leave() {
        guard state != .idle else { return }
        end()
    }

    private func end() {
        run += 1
        release()
        stretches = []
        words = nil
        client = nil
        gettingReady = false
        state = .idle
    }

    private func release() {
        guard let mic else { return }
        mic.stop()
        self.mic = nil
        level = 0
        started = nil
        UIApplication.shared.isIdleTimerDisabled = false
        AudioPlayer.deactivateSession()
    }

    /// A block from the microphone: add it to the stretch being spoken, and end that at a pause.
    private func hear(_ heard: DictationMic.Block) {
        guard state == .recording, let now = stretches.last else { return }
        let seconds = DictationMic.blockSeconds, db = heard.db
        level = level * 0.6 + max(0, min(1, (db + 50) / 50)) * 0.4
        // The room's noise is what it falls back to between words: quick to follow down, slow to rise.
        floor = min(-35, max(-75, db < floor ? floor + (db - floor) * 0.3 : floor + seconds))
        var block = heard
        block.loud = db > max(floor + 9, -52)
        now.blocks.append(block)
        if block.loud { now.voiced += seconds; now.quiet = 0 } else { now.quiet += seconds }
        if now.quiet >= Self.forgotten { stop(); return }
        if now.voiced == 0 {   // nothing said yet: only the last moment is worth keeping, for the start of a word
            let spare = now.blocks.count - Int(1 / seconds)
            if spare > 0 { now.blocks.removeFirst(spare) }
        } else if now.quiet >= (now.seconds >= Self.long ? Self.breath : Self.pause), phrases || now.seconds >= Self.stretch {
            now.closed = true
            stretches.append(Stretch())
        } else if now.seconds >= Self.longest {
            let tail = now.blocks.indices.suffix(Int(5 / seconds))
            let cut = tail.min { now.blocks[$0].db < now.blocks[$1].db } ?? now.blocks.count - 1
            let next = Self.stretch(of: now.blocks[cut...])
            now.blocks.removeSubrange(cut...)
            now.closed = true
            stretches.append(next)
        }
    }

    private static func stretch(of blocks: ArraySlice<DictationMic.Block>) -> Stretch {
        let s = Stretch()
        s.blocks = Array(blocks)
        s.voiced = Double(blocks.filter(\.loud).count) * DictationMic.blockSeconds
        return s
    }

    /// Turns what is heard into words in the message until the dictation ends, one request at a time.
    private func write(_ mine: Int, client: VisionClient, onPhone: Bool) async {
        if !onPhone {
            // A blink of silence first: it loads Whisper if it isn't loaded, and says at once if there will be no words.
            let slow = Task { [weak self] in
                try? await Task.sleep(for: .seconds(1.2))
                if let self, !Task.isCancelled, mine == self.run { self.gettingReady = true }
            }
            var refused: Error?
            do {
                _ = try await client.previewWords(VoiceEngine.wavData(Data(count: 3200)), wait: 60)
            } catch ClientError.http(let code, let detail) {
                if code == 409 { phrases = true }
                if code == 401 || code == 503 { refused = ClientError.http(code, detail) }
            } catch {}   // a bad moment on the network: the words get tries of their own
            slow.cancel()
            guard mine == run else { return }
            gettingReady = false
            if let refused { return fail(refused) }
        }
        var missed = 0
        while let s = stretches.first {
            if !s.closed, phrases || s.voiced < Self.firstWords || s.voiced - s.askedVoiced < 0.08 {
                try? await Task.sleep(for: .milliseconds(40))
                guard mine == run else { return }
                continue
            }
            let final = s.closed
            s.asked = s.blocks.count
            s.askedVoiced = s.voiced
            var text = ""
            do {
                if !s.blocks.isEmpty { text = try await ask(s.wav, client: client, onPhone: onPhone, preview: !final) }
                guard mine == run else { return }
                missed = 0
            } catch {
                guard mine == run else { return }
                missed += 1
                if final, missed > 2 { return fail(error) }
                if !final, missed > 1 { phrases = true; missed = 0 }   // too slow a line for previews: at the pauses, then
                try? await Task.sleep(for: .milliseconds(400))
                guard mine == run else { return }
                continue
            }
            if words?.typedOver() == true {
                // Those words are the user's now. What was said after them is still to come.
                let rest = Self.stretch(of: s.blocks.dropFirst(s.asked))
                rest.closed = s.closed
                stretches[0] = rest
                continue
            }
            text = text.trimmingCharacters(in: .whitespacesAndNewlines)
            if !final {
                // Cut off mid-sentence, Whisper closes it with a full stop or dots that the next words take away again.
                while let last = text.last, last.isWhitespace || ".…-".contains(last) { text.removeLast() }
            }
            if final || !text.isEmpty { s.text = text }
            words?.show(stretches.map(\.text).filter { !$0.isEmpty }.joined(separator: " "))
            if final {
                words?.settle(s.text)
                stretches.removeFirst()
            }
        }
        let silent = words?.wrote != true
        end()
        if silent { client.toast = "Didn't catch anything." }
    }

    private func ask(_ wav: Data, client: VisionClient, onPhone: Bool, preview: Bool) async throws -> String {
        guard onPhone else { return try await preview ? client.previewWords(wav) : client.transcribe(wav: wav) }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("dictation-\(UUID().uuidString).wav")
        defer { try? FileManager.default.removeItem(at: url) }
        try wav.write(to: url)
        return try await PhoneSpeech.transcribe(url)
    }

    /// The words already in the message stay.
    private func fail(_ why: Error) {
        let client = self.client
        end()
        client?.toast = "Couldn't write that down: \(why.localizedDescription)"
    }
}

/// The microphone as short blocks of 16 kHz mono sound, handed over on the main queue as they are heard.
private final class DictationMic {
    struct Block {
        let samples: Data   // 16-bit
        let db: Double
        var loud = false
    }

    static let blockSeconds = 0.04
    private static let blockBytes = 640 * 2

    /// Both set before `start`, called on the main queue.
    var onBlock: (Block) -> Void = { _ in }
    var onLost: () -> Void = {}

    private let engine = AVAudioEngine()
    private var observers: [NSObjectProtocol] = []
    private var stopped = false
    #if targetEnvironment(simulator)
    private var pretend: Timer?
    #endif

    func start() throws {
        #if targetEnvironment(simulator)
        if startPretend() { return }
        #endif
        try open()
        let centre = NotificationCenter.default
        observers.append(centre.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
            let type = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
            if type == AVAudioSession.InterruptionType.began.rawValue { self?.onLost() }
        })
        // Headphones in or out: the microphone changes, and the engine has stopped.
        observers.append(centre.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) { [weak self] _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                guard let self, !self.stopped else { return }
                do { try self.open() } catch { self.onLost() }
            }
        })
    }

    private func open() throws {
        let input = engine.inputNode
        input.removeTap(onBus: 0)
        let hardware = input.outputFormat(forBus: 0)
        guard hardware.sampleRate > 0, hardware.channelCount > 0,
              let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000, channels: 1, interleaved: true),
              let converter = AVAudioConverter(from: hardware, to: format) else { throw VoiceEngineError.noInput }
        var pending = Data()   // only ever touched by the tap
        input.installTap(onBus: 0, bufferSize: 2048, format: hardware) { [weak self] buffer, _ in
            let room = AVAudioFrameCount(Double(buffer.frameLength) * 16_000 / hardware.sampleRate) + 32
            guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: room) else { return }
            var given = false
            converter.convert(to: out, error: nil) { _, status in
                status.pointee = given ? .noDataNow : .haveData
                defer { given = true }
                return given ? nil : buffer
            }
            guard out.frameLength > 0, let samples = out.int16ChannelData else { return }
            pending.append(Data(bytes: samples[0], count: Int(out.frameLength) * 2))
            while pending.count >= Self.blockBytes {
                let piece = Data(pending.prefix(Self.blockBytes))
                pending = Data(pending.dropFirst(Self.blockBytes))
                self?.give(piece)
            }
        }
        engine.prepare()
        try engine.start()
    }

    private func give(_ samples: Data) {
        let sum = samples.withUnsafeBytes { raw in
            raw.bindMemory(to: Int16.self).reduce(0.0) { $0 + pow(Double($1) / 32768, 2) }
        }
        let db = 20 * log10(max(1e-8, sqrt(sum / Double(samples.count / 2))))
        DispatchQueue.main.async { [weak self] in
            guard let self, !self.stopped else { return }
            self.onBlock(Block(samples: samples, db: db))
        }
    }

    func stop() {
        stopped = true
        observers.forEach(NotificationCenter.default.removeObserver)
        observers = []
        #if targetEnvironment(simulator)
        if let pretend { pretend.invalidate(); return }
        #endif
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
    }

    #if targetEnvironment(simulator)
    /// A Mac with no microphone (a mini) hears nothing. With `--no-mic` a UI test gets a steady tone, and with
    /// `--mic-file <16 kHz mono 16-bit WAV>` that recording, both at the speed of speech.
    private func startPretend() -> Bool {
        let arguments = CommandLine.arguments
        var sound = Data()
        if let flag = arguments.firstIndex(of: "--mic-file"), flag + 1 < arguments.count,
           let file = try? AVAudioFile(forReading: URL(fileURLWithPath: arguments[flag + 1]), commonFormat: .pcmFormatInt16, interleaved: true),
           let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length)),
           (try? file.read(into: buffer)) != nil, let samples = buffer.int16ChannelData {
            sound = Data(bytes: samples[0], count: Int(buffer.frameLength) * 2)
        } else if !arguments.contains("--no-mic") { return false }
        let tone = (0..<640).map { Int16(6000 * sin(Double($0) * 2 * .pi / 40)) }.withUnsafeBufferPointer { Data(buffer: $0) }
        let fromFile = !sound.isEmpty
        var at = 0
        pretend = Timer.scheduledTimer(withTimeInterval: Self.blockSeconds, repeats: true) { [weak self] _ in
            guard fromFile else { self?.give(tone); return }
            let end = at + Self.blockBytes
            self?.give(end <= sound.count ? sound.subdata(in: at..<end) : Data(count: Self.blockBytes))
            at = end
        }
        return true
    }
    #endif
}

/// While dictating: a few bars moving with your voice and the seconds so far, in the composer's row.
struct DictationMeter: View {
    @ObservedObject var dictation: Dictation

    var body: some View {
        HStack(spacing: 8) {
            if dictation.state == .transcribing {
                ProgressView().controlSize(.small)
                Text("Finishing…").font(.footnote).foregroundStyle(.secondary)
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
                if dictation.gettingReady {
                    Text("Getting ready…").font(.footnote).foregroundStyle(.secondary)
                } else if let started = dictation.started {
                    Text(started, style: .timer)
                        .font(.footnote.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
            }
        }
        .fixedSize()
    }
}
