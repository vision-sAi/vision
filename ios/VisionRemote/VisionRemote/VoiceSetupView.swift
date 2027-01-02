import SwiftUI

/// What GET /voice/setup and the `voice_setup` frames say (vision/voicesetup.py): whether the computer has its
/// voice, could have it, or is being given it.
struct VoiceSetup: Decodable, Equatable {
    var state: String            // ready, offered, unavailable, installing, restarting or failed
    var hardware: String?        // offered, failed: what the voice would run on
    var download: String?
    var warnings: [String]?
    var reason: String?          // unavailable
    var error: String?           // failed
    var step: String?            // installing: packages, models, voice, ears
    var detail: String?
    var fetched: Double?         // bytes of the speech models so far
    var elapsed_s: Double?

    /// On its way in: the computer is installing it, or restarting to start using it.
    var underway: Bool { state == "installing" || state == "restarting" }

    static let steps: [(id: String, label: String)] = [
        ("packages", "Installing the voice's packages"),
        ("models", "Downloading the speech models"),
        ("voice", "Making Vision's voice"),
        ("ears", "Getting speech recognition ready"),
    ]

    /// One line for the row in Settings.
    var summary: String {
        switch state {
        case "installing": return Self.steps.first { $0.id == step }?.label ?? "Setting up"
        case "restarting": return "Vision is restarting"
        case "failed": return "Didn't finish"
        case "unavailable": return "Not on this computer"
        case "ready": return "Ready"
        default: return "Talk to Vision and hear it answer"
        }
    }
}

/// Settings › Set up voice: what `vision voice setup` does on the computer, started and followed from here. The
/// computer does all of it, so the page can be left, or the app closed, meanwhile. It ends with a line to hear.
struct VoiceSetupView: View {
    @EnvironmentObject private var client: VisionClient
    /// The computer to give a voice.
    @ObservedObject var desk: ComputerDesk
    @State private var asking = false   // a start or a stop is on its way to the computer

    private var computer: String { desk.name }

    var body: some View {
        Form {
            if let setup = desk.setup {
                switch setup.state {
                case "ready": SoundCheck(desk: desk)
                case "installing", "restarting": progress(setup)
                default: offer(setup)
                }
            } else {
                ProgressView().frame(maxWidth: .infinity)
            }
        }
        .navigationTitle("Voice")
        .navigationBarTitleDisplayMode(.inline)
        .task { await desk.follow() }   // (the page under this one is paused meanwhile)
    }

    /// Not set up: what it runs on, how big it is, and the button; or why it can't be.
    @ViewBuilder
    private func offer(_ setup: VoiceSetup) -> some View {
        Section {
            VStack(alignment: .leading, spacing: 6) {
                Text("Talk to Vision and hear it answer").themeFont(.headline)
                Text(setup.state == "unavailable" ? setup.reason ?? "It can't be set up on this computer."
                     : "Speech runs on \(computer)\(setup.hardware.map { ": \($0)" } ?? "").\(setup.download.map { " Setting it up downloads \($0) there, nothing on this phone." } ?? "")")
                    .themeFont(.subheadline)
                    .foregroundStyle(.secondary)
            }
            .fixedSize(horizontal: false, vertical: true)
            .padding(.vertical, 4)
            if setup.state == "failed" {
                note("The voice didn't finish installing: \(setup.error ?? "")", "xmark.octagon.fill", .red)
            }
            ForEach(setup.warnings ?? [], id: \.self) { note($0, "exclamationmark.triangle.fill", .orange) }
        }
        if setup.state != "unavailable" {
            Section {
                Button {
                    ask { try await desk.startVoiceSetup() }
                } label: {
                    Text(setup.state == "failed" ? "Try again" : "Set up voice")
                        .fontWeight(.semibold)
                        .frame(maxWidth: .infinity)
                }
                .disabled(asking || desk.reach != .online)
                .accessibilityIdentifier("voiceSetupStart")
            } footer: {
                Text("It can take a while. You can leave this page or close the app: the computer carries on.")
            }
        }
    }

    private func note(_ text: String, _ symbol: String, _ tint: Color) -> some View {
        Label {
            Text(text)
                .themeFont(.footnote)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        } icon: {
            Image(systemName: symbol).foregroundStyle(tint)
        }
    }

    /// Its steps, the one running with what has arrived and how long it has been.
    @ViewBuilder
    private func progress(_ setup: VoiceSetup) -> some View {
        let restarting = setup.state == "restarting"
        let at = restarting ? VoiceSetup.steps.count : VoiceSetup.steps.firstIndex { $0.id == setup.step } ?? 0
        Section {
            ForEach(Array(VoiceSetup.steps.enumerated()), id: \.element.id) { i, step in
                Label {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(step.label).foregroundStyle(i <= at ? .primary : .secondary)
                        if i == at {
                            Text(doing(setup))
                                .themeFont(.footnote, digits: true)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                    }
                } icon: {
                    if i < at {
                        Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                    } else if i == at {
                        ProgressView()
                    } else {
                        Image(systemName: "circle").foregroundStyle(.tertiary)
                    }
                }
                .accessibilityElement(children: .combine)
                .accessibilityValue(i < at ? "Done" : i == at ? "In progress" : "Not started")
            }
            if restarting {
                Label { Text("Restarting Vision") } icon: { ProgressView() }
            }
        } header: {
            Text("Setting up on \(computer)")
        } footer: {
            if restarting {
                Text("It's in. Vision restarts once every reply has finished, and this phone reconnects by itself.")
            } else if let since = desk.setupSince {
                Text("\(Text(since, style: .timer)) so far. You can leave this page or close the app: the computer carries on.")
            }
        }
        if !restarting {
            Section {
                Button(role: .destructive) {
                    ask { try await desk.stopVoiceSetup() }
                } label: {
                    Text("Stop").frame(maxWidth: .infinity)
                }
                .disabled(asking || desk.reach != .online)
                .accessibilityIdentifier("voiceSetupStop")
            } footer: {
                Text("What it has downloaded is kept for next time.")
            }
        }
    }

    private func doing(_ setup: VoiceSetup) -> String {
        if let fetched = setup.fetched, fetched > 5e7 {
            return "\((fetched / 1e9).formatted(.number.precision(.fractionLength(1)))) GB of speech models so far"
        }
        return setup.detail.flatMap { $0.isEmpty ? nil : $0 } ?? "Starting…"
    }

    private func ask(_ work: @escaping () async throws -> Void) {
        asking = true
        Task {
            defer { asking = false }
            do { try await work() } catch { client.toast = SettingsView.explain(error) }
        }
    }
}

/// A line in the new voice, made by the computer and played by this phone, and whether it was heard.
private struct SoundCheck: View {
    private enum Stage { case ask, making, playing, heard, yes, no, failed(String) }

    @EnvironmentObject private var client: VisionClient
    @ObservedObject var desk: ComputerDesk
    @State private var stage = Stage.ask
    @State private var work: Task<Void, Never>?

    var body: some View {
        Section {
            VStack(alignment: .leading, spacing: 6) {
                Text(title).themeFont(.headline)
                Text(hint).themeFont(.subheadline).foregroundStyle(.secondary)
            }
            .fixedSize(horizontal: false, vertical: true)
            .padding(.vertical, 4)
            if case .heard = stage {
                Button("Yes") { stage = .yes }
                Button("No") { stage = .no }
            } else {
                Button(action: play) {
                    HStack {
                        Text(played ? "Play again" : "Play")
                        Spacer()
                        if busy { ProgressView() }
                    }
                }
                .disabled(busy || desk.reach != .online || !voiceOn)
                .accessibilityIdentifier("soundCheck")
            }
        }
        .onReceive(client.player.$isPlaying.dropFirst()) { playing in
            if !playing, case .playing = stage { stage = .heard }
        }
        .onDisappear {
            work?.cancel()
            if case .playing = stage { client.player.stop() }
        }
    }

    private var voiceOn: Bool { desk.look.voiceOn ?? true }

    private var busy: Bool {
        switch stage {
        case .making, .playing: return true
        default: return false
        }
    }

    private var played: Bool {
        switch stage {
        case .yes, .no, .failed: return true
        default: return false
        }
    }

    private var title: String {
        switch stage {
        case .heard: return "Did you hear Vision?"
        case .yes: return "You're set"
        default: return "Your voice is ready"
        }
    }

    private var hint: String {
        switch stage {
        case .ask: return voiceOn ? "Vision says a line through this phone." : "The voice is switched off in Settings."
        case .making: return "The first line can take half a minute, while the voice loads."
        case .playing: return "Playing…"
        case .heard: return "It played through this phone."
        case .yes: return "The waveform button in a chat starts a call."
        case .no: return "Turn this phone's volume up, check it isn't playing to headphones or a speaker, then play it again."
        case .failed(let why): return "It couldn't be played: \(why)"
        }
    }

    private func play() {
        client.player.stop()
        stage = .making
        work = Task {
            do {
                let wav = try await desk.speak("Hello. This is Vision. If you can hear me, the voice is working.", wait: 180)
                guard !Task.isCancelled else { return }
                stage = .playing
                client.player.enqueue(wav)
                if !client.player.isPlaying { stage = .failed("this phone couldn't play it.") }
            } catch {
                guard !Task.isCancelled else { return }
                stage = .failed(SettingsView.explain(error))
            }
        }
    }
}
