import SwiftUI

/// The transcript before a chat has anything in it: Vision's scout, and nothing else.
///
/// It carries the state this screen used to spell out — asleep while the machine is away, thinking
/// while we look for it, an error face when it turned us down — so there is nothing to read and
/// nothing to tidy away once the first message lands.  The exceptions: "Set up Vision" before pairing,
/// and a project's title, and the line under the greeting naming the computer and folder a fresh chat works in.
/// Conductor's chat has a screen of its own instead (ConductorWelcome).
struct EmptyChatView: View {
    @EnvironmentObject private var client: VisionClient
    var onSetUp: () -> Void
    /// Tapping the computer-and-folder line: the folder picker, with the computers on top when several are paired.
    var onPlace: () -> Void = {}

    var body: some View {
        if client.onConductor {
            // Conductor's says what it is for. Not until its history is read: a chat with messages in it would flash this first.
            if client.historyLanded(client.activeChatID) { ConductorWelcome().transition(.opacity) }
        } else {
            scout
        }
    }

    private var scout: some View {
        VStack(spacing: 16) {
            VisionFace(mood: mood, width: 99, pettable: true)
            if let line = greeting {
                // A fresh chat says something, not just a face.
                Text(line)
                    .themeFont(size: 20, weight: .semibold)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 36)
                    .padding(.bottom, -6)
                    .transition(.opacity)
            }
            if client.onPhone {
                // A chat with the phone's own model: no computer, no folder, works anywhere.
                Label(phoneModelName.map { "\($0) on this iPhone" } ?? "On this iPhone", systemImage: "iphone")
                    .themeFont(.footnote)
                    .foregroundStyle(.secondary)
                    .frame(minHeight: 36)
                    .accessibilityLabel("Runs on this iPhone, offline")
            } else if !client.isConfigured {
                Button("Set up Vision", action: onSetUp)
                    .themeFont(.footnote)
                    .foregroundStyle(.tint)
                    .buttonStyle(.plain)
            } else if let chat = opening {
                // Opened from another computer's row: its title holds the screen while that computer says hello.
                VStack(spacing: 6) {
                    Text(chat.title.isEmpty ? "New chat" : chat.title)
                        .themeFont(.headline)
                        .multilineTextAlignment(.center)
                        .lineLimit(2)
                    Text("Opening on \(client.currentConnection?.name ?? "the other computer")…")
                        .themeFont(.footnote)
                        .foregroundStyle(.secondary)
                }
                .padding(.horizontal, 36)
                .accessibilityElement(children: .combine)
            } else if client.connection != .online {
                EmptyView()   // the scout's face says it isn't connected
            } else if let project = client.activeProject {
                // A project's fresh chat says whose it is and what for; its folder is the project's, so no picker.
                VStack(spacing: 6) {
                    Text(project.title)
                        .themeFont(.headline)
                        .multilineTextAlignment(.center)
                    if project.goal != project.title {
                        Text(project.goal)
                            .themeFont(.footnote)
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                            .lineLimit(4)
                    }
                    if let folder = client.active?.folder, !folder.isEmpty {
                        Label(folder, systemImage: "folder")
                            .themeFont(.footnote)
                            .foregroundStyle(.tertiary)
                            .lineLimit(1)
                            .truncationMode(.head)
                            .padding(.top, 2)
                    }
                }
                .padding(.horizontal, 36)
                .accessibilityElement(children: .combine)
            }
            // Where a fresh chat runs and works, one plain line under the greeting; it hides itself where that's settled.
            PlaceChip(onTap: onPlace)
        }
        .frame(maxWidth: .infinity)
        // No animation on the switch itself: the chat's scroll view is a new one per chat, and animating across
        // that drew the old screen fading out over the new one, a second scout a few points off the first.
        .sensoryFeedback(.selection, trigger: client.currentConnection?.id)
    }

    /// The chat being opened from another computer's row, while it is still on its way.
    private var opening: ChatInfo? { client.openingChat }

    /// The line under the scout on a fresh chat (not a project's, which says its own title, nor while opening one).
    private var greeting: String? {
        guard client.isConfigured || client.onPhone, opening == nil, client.activeProject == nil,
              client.draft != nil || client.active == nil else { return nil }
        if !client.onPhone, client.connection != .online, client.connection != .connecting { return nil }
        return Self.greetings[Self.greetingPick % Self.greetings.count]
    }

    private static let greetings = ["What are we on?", "What's next?", "Where were we?", "What can I do?"]
    /// One pick per launch, so the line holds still between chats rather than changing on every new one.
    private static let greetingPick = Int.random(in: 0..<100)

    private var phoneModelName: String? {
        (client.active?.modelID ?? client.phoneDraftModel).flatMap(PhoneModel.named)?.label
    }

    private var mood: VisionFaceMood {
        if client.onPhone { return .idle }
        guard client.isConfigured else { return .asleep }
        if opening != nil { return .thinking }
        switch client.connection {
        case .online: return .idle
        case .connecting: return .thinking
        case .offline: return .asleep
        case .failed: return .error
        }
    }
}

extension VisionClient {
    /// The chat being opened from another computer's row, while it is still on its way.
    var openingChat: ChatInfo? {
        guard let chat = active, landing == chat.id, connection == .connecting || connection == .online else { return nil }
        return chat
    }
}

/// The computer a fresh chat runs on and the folder it works in, as one pill in the composer's row beside the
/// model: "● Laptop | ~". A tap opens the folder picker (with the computers along its top when there are several).
/// Only while the chat is empty: once something is said, where it runs is settled.
struct PlaceChip: View {
    @EnvironmentObject private var client: VisionClient
    /// Tapping it: the folder picker, with the computers on top when several are paired.
    var onTap: () -> Void

    var body: some View {
        if showsMachinePicker {
            // Between two computers, or on the phone's own model, there is no folder to name yet.
            chip(folder: client.onPhone || client.connection != .online ? nil : folder)
        } else if client.isConfigured, !client.onPhone, client.connection == .online,
                  client.activeProject == nil, client.openingChat == nil, let folder {
            chip(folder: folder)
        }
    }

    /// With more than one computer paired, a fresh chat says which one it will run on, and a tap picks another.
    private var showsMachinePicker: Bool {
        client.isConfigured && client.hasOtherMachines && client.activeProject == nil && client.openingChat == nil
            && (client.draft != nil || client.active == nil)
    }

    private var folder: String? {
        (client.active.map(\.folder) ?? client.nextFolder).flatMap { $0.isEmpty ? nil : $0 }
    }

    /// One plain line under the greeting, the way Control Center names who has the location: "● Laptop · 📁 src ›".
    /// No pill: it reads as part of the greeting, and a tap opens the picker.
    private func chip(folder: String?) -> some View {
        Button(action: onTap) {
            HStack(spacing: 6) {
                if client.onPhone {
                    // A draft on the phone's own model: the line offers the computers to take it to.
                    Image(systemName: "desktopcomputer")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(.secondary)
                    Text("Run on a computer")
                } else if client.hasOtherMachines {
                    // The computer's state at a glance: green answering, amber saying hello, grey away.
                    Circle()
                        .fill(statusColor)
                        .frame(width: 7, height: 7)
                        .shadow(color: statusColor.opacity(0.7), radius: 3)
                        .accessibilityHidden(true)
                    Text(client.currentConnection?.name ?? "This computer")
                        .layoutPriority(1)
                    if folder != nil {
                        Text("·").foregroundStyle(.tertiary)
                    }
                }
                if let folder, !client.onPhone {
                    Image(systemName: "folder")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(.secondary)
                    Text(Self.shortName(folder))
                        .foregroundStyle(.secondary)
                }
                Image(systemName: "chevron.right")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(.tertiary)
                    .accessibilityHidden(true)
            }
            .lineLimit(1)
            .themeFont(.subheadline, weight: .medium)
            .foregroundStyle(.primary)
            .padding(.horizontal, 14)
            .frame(minHeight: 36)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressScaleStyle())
        .padding(.horizontal, 24)
        .accessibilityLabel((client.onPhone ? "Run on a computer" : "On \(client.currentConnection?.name ?? "this computer")")
                            + (folder.map { ", working in \($0)" } ?? ""))
        .accessibilityHint("Picks another computer or folder for this chat")
    }

    /// "C:\Users\dom\src" → "src"; "~" stays "~".
    static func shortName(_ path: String) -> String {
        let parts = path.split(whereSeparator: { $0 == "/" || $0 == "\\" })
        return parts.last.map(String.init) ?? path
    }

    private var statusColor: Color {
        switch client.connection {
        case .online: return .green
        case .connecting: return .orange
        case .offline, .failed: return .gray
        }
    }
}

/// The first thing an unpaired phone shows, over the empty chat: what this app is, the one thing to
/// do on the computer, and the scan. Pairing is checked right here, so a code that can't be reached
/// says why on this screen instead of dropping you into a chat that never connects. "Not now" leaves
/// it for the empty chat's "Set up Vision", which brings it back.
struct WelcomeView: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.dismiss) private var dismiss
    @State private var showScanner = false
    @State private var showManual = false
    @State private var checking = false
    @State private var problem: String?
    @State private var connectedTo: String?
    @State private var showPhoneModels = false
    @ObservedObject private var phone = PhoneModels.shared

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                Spacer(minLength: 24)
                VisionFace(mood: mood, width: 121)
                VStack(spacing: 10) {
                    Text("Vision")
                        .themeFont(.largeTitle, weight: .bold)
                    Text("Vision runs on your computer. This is how you chat and talk with it from your phone.")
                        .themeFont(.body)
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                }
                .padding(.top, 28)
                steps
                    .padding(.top, 32)
                Spacer(minLength: 24)
                status
                    .frame(minHeight: 44)
                    .padding(.bottom, 12)
                actions
            }
            .padding(.horizontal, 28)
            .padding(.bottom, 20)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Not now") { dismiss() }
                        .themeFont(.body)
                }
            }
            .navigationDestination(isPresented: $showPhoneModels) {
                PhoneModelsView()
                    .toolbar {
                        // Once a model is ready, straight into a chat with it.
                        if phone.anyReady {
                            ToolbarItem(placement: .topBarTrailing) {
                                Button("Start chat") { useOnPhone() }.fontWeight(.semibold)
                            }
                        }
                    }
            }
            .navigationDestination(isPresented: $showManual) {
                ConnectionEntry(title: "Add Vision", url: "", token: "")
            }
        }
        .sheet(isPresented: $showScanner) {
            PairingSheet(isPresented: $showScanner) { payload in
                guard client.pair(with: payload) else {
                    problem = PairingSheet.notACode
                    return
                }
                verify()
            }
        }
        // The manual page saves and closes itself; check what it saved once it is gone.
        .onChange(of: showManual) { _, shown in
            if !shown && client.isConfigured { verify() }
        }
    }

    private var steps: some View {
        VStack(alignment: .leading, spacing: 14) {
            step(1, Text("On your computer, run ") + Text("vision serve").monospaced().fontWeight(.semibold))
            step(2, Text("Scan the code it shows"))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func step(_ number: Int, _ text: Text) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text("\(number)")
                .themeFont(.footnote, weight: .semibold)
                .foregroundStyle(.secondary)
                .frame(width: 24, height: 24)
                .background(Circle().fill(.quaternary))
            text.themeFont(.body)
        }
    }

    @ViewBuilder
    private var status: some View {
        if let connectedTo {
            Label("Connected to \(connectedTo)", systemImage: "checkmark.circle.fill")
                .themeFont(.body, weight: .medium)
                .foregroundStyle(.green)
        } else if checking {
            HStack(spacing: 8) {
                ProgressView()
                Text("Connecting…").themeFont(.footnote).foregroundStyle(.secondary)
            }
        } else if let problem {
            Text(.init(problem))
                .themeFont(.footnote)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
    }

    @ViewBuilder
    private var actions: some View {
        VStack(spacing: 14) {
            if retrying {
                // Paired, but nothing answered: the same address again first, since the usual cause
                // (the computer asleep, the local-network prompt still up) clears by itself.
                bigButton("Try again", systemImage: "arrow.clockwise") { verify() }
                if PairingScanner.isSupported {
                    Button("Scan a different code") { showScanner = true }
                }
                Button("Continue anyway") { dismiss() }
            } else if PairingScanner.isSupported {
                bigButton("Scan pairing code", systemImage: "qrcode.viewfinder") { showScanner = true }
                Button("Enter address manually") { showManual = true }
            } else {
                // No camera to scan with (the simulator): typing the address is the way in.
                bigButton("Enter address manually", systemImage: "keyboard") { showManual = true }
            }
            if !client.isConfigured {
                // No computer: Vision can still run here, on a model on the phone itself.
                Button {
                    if phone.anyReady { useOnPhone() } else { showPhoneModels = true }
                } label: {
                    Label("Use it on this iPhone instead", systemImage: "iphone")
                }
                .accessibilityHint(phone.anyReady ? "Starts a chat with a model on this iPhone, offline"
                                                  : "Shows the models you can download to this iPhone")
            }
        }
        .themeFont(.body)
        .disabled(checking || connectedTo != nil)
    }

    private func bigButton(_ title: String, systemImage: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Label(title, systemImage: systemImage)
                .themeFont(.body, weight: .semibold)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 6)
        }
        .buttonStyle(.borderedProminent)
        .controlSize(.large)
    }

    /// A chat on the phone's own model, and no more welcome screen at launch: the Settings connection row
    /// pairs a computer later.
    private func useOnPhone() {
        UserDefaults.standard.set(true, forKey: "phoneOnly")
        client.startNewChat()
        dismiss()
    }

    /// Paired with an address that did not answer.
    private var retrying: Bool { client.isConfigured && problem != nil }

    private var mood: VisionFaceMood {
        if connectedTo != nil { return .idle }
        if checking { return .thinking }
        return problem == nil ? .idle : .error
    }

    /// Ask the Vision just paired how it is; a yes shows for a moment, then the chat takes over.
    private func verify() {
        problem = nil
        checking = true
        Task {
            let result = await SettingsView.check(client)
            checking = false
            guard result.passed else {
                problem = result.message
                return
            }
            connectedTo = client.currentConnection?.name ?? "Vision"
            try? await Task.sleep(for: .milliseconds(1500))   // long enough to read before the chat takes over
            dismiss()
        }
    }
}
