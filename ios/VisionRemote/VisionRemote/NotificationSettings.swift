import ActivityKit
import SwiftUI
import UserNotifications

/// What this phone wants to be told (Settings › Notifications). Kept here and sent with the push registration to
/// every paired computer, which filters what it sends (vision/push.py `prefs`); the Lock Screen card is the phone's own.
struct NotificationPrefs: Codable, Equatable {
    /// The kinds a computer sends (push.KINDS), in the order the page lists them.
    static let kinds: [(id: String, title: String, detail: String)] = [
        ("reminder", "Reminders", "What you asked to be reminded of"),
        ("scheduled", "Scheduled tasks", "A task's reply, when it runs"),
        ("ask", "Chats waiting on you", "Run this? and questions, with Allow and Deny"),
        ("conductor", "Conductor", "Its work is done, stuck, or needs an answer from you"),
        ("watch", "Watchers and goals", "Something you're watching changed, or a goal ended"),
        ("scout", "Scouts", "Their reports and requests (each scout's own setting still applies)"),
        ("reply", "Long replies", "A reply that took 20 seconds or more, while Vision is closed"),
    ]

    var kinds: [String: Bool] = ["reply": false]
    /// Seconds a chat waits before you're told; nil: the computer's own setting (a minute unless changed there).
    var askAfter: Int?
    var preview = true
    var urgent = false
    var quietOn = false
    var quietStart = "22:00"
    var quietEnd = "07:00"
    var quietHold = false
    var quietAsks = true
    /// The chats' card on the Lock Screen and in the Dynamic Island.
    var liveCard = true
    /// Computers (SavedConnection ids) whose notifications this phone doesn't want.
    var muted: Set<UUID> = []

    func wants(_ kind: String) -> Bool { kinds[kind] ?? (kind != "reply") }

    private static let key = "notificationPrefs"

    static var current: NotificationPrefs {
        get {
            guard let data = UserDefaults.standard.data(forKey: key),
                  let prefs = try? JSONDecoder().decode(NotificationPrefs.self, from: data) else { return NotificationPrefs() }
            return prefs
        }
        set { UserDefaults.standard.set(try? JSONEncoder().encode(newValue), forKey: key) }
    }

    /// As one computer gets them (vision/push.py `prefs`).
    func forComputer(_ id: UUID?) -> [String: Any] {
        var out: [String: Any] = [
            "kinds": Dictionary(uniqueKeysWithValues: Self.kinds.map { ($0.id, wants($0.id)) }),
            "preview": preview, "urgent": urgent, "muted": id.map { muted.contains($0) } ?? false,
            "quiet": ["on": quietOn, "start": quietStart, "end": quietEnd, "mode": quietHold ? "hold" : "silent", "asks": quietAsks],
            "tz": TimeZone.current.identifier,
        ]
        if let askAfter { out["ask_after"] = askAfter }
        return out
    }
}

struct NotificationsView: View {
    @EnvironmentObject private var client: VisionClient
    @State private var prefs = NotificationPrefs.current
    @State private var allowed: UNAuthorizationStatus?
    @State private var timeSensitive: UNNotificationSetting?
    @State private var testing = false
    @State private var testResult: String?
    @Environment(\.scenePhase) private var phase

    private static let delays: [(label: String, seconds: Int?)] = [
        ("The computer's setting", nil), ("Right away", 0), ("After 30 seconds", 30), ("After a minute", 60),
        ("After 5 minutes", 300), ("After 15 minutes", 900),
    ]

    var body: some View {
        ScrollViewReader { proxy in
            Form {
                statusSection
                kindsSection
                quietSection.id("quiet")
                lockScreenSection
                computersSection.id("computers")
            }
            #if DEBUG
            .task {   // `--notifications-at quiet|computers`: scrolled there (simulator screenshots)
                if let i = CommandLine.arguments.firstIndex(of: "--notifications-at"), i + 1 < CommandLine.arguments.count {
                    try? await Task.sleep(for: .seconds(1))
                    proxy.scrollTo(CommandLine.arguments[i + 1], anchor: .top)
                }
            }
            #endif
        }
        .navigationTitle("Notifications")
        .navigationBarTitleDisplayMode(.inline)
        .task { await readStatus() }
        .onChange(of: phase) { _, now in if now == .active { Task { await readStatus() } } }   // back from iOS Settings
        .onChange(of: prefs) { old, value in
            NotificationPrefs.current = value
            client.sendNotificationPrefs()
            if old.liveCard != value.liveCard { client.liveCardChanged(value.liveCard) }
        }
    }

    // MARK: sections

    private var statusSection: some View {
        Section {
            HStack {
                Label(statusTitle, systemImage: allowed == .denied ? "bell.slash" : "bell.badge")
                    .foregroundStyle(allowed == .denied ? Color.red : Color.primary)
                Spacer()
                if allowed == .denied || allowed == .notDetermined {
                    Button("Turn on") { openSystemSettings() }
                }
            }
            Button {
                Task { await sendTest() }
            } label: {
                HStack {
                    Text("Send a test notification")
                    Spacer()
                    if testing { ProgressView() }
                }
            }
            .disabled(testing || client.connection != .online)
        } footer: {
            Text(testResult ?? "It comes from \(client.currentConnection?.name ?? "the computer in use"). Lock the phone or leave Vision to see it: Vision doesn't show its own while it's open.")
        }
    }

    private var statusTitle: String {
        switch allowed {
        case .denied: "Off in iOS Settings"
        case .notDetermined: "Not set up yet"
        case .none: "Checking…"
        default: "On"
        }
    }

    private var kindsSection: some View {
        Section {
            // (Conductor's only where there is one: an older Vision has none.)
            ForEach(NotificationPrefs.kinds.filter { $0.id != "conductor" || client.conductorChat != nil }, id: \.id) { kind in
                Toggle(isOn: Binding(get: { prefs.wants(kind.id) }, set: { prefs.kinds[kind.id] = $0 })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(kind.title)
                        Text(kind.detail).font(.footnote).foregroundStyle(.secondary)
                    }
                }
                if kind.id == "ask" && prefs.wants("ask") {
                    Picker("Tell me", selection: $prefs.askAfter) {
                        ForEach(Self.delays, id: \.label) { Text($0.label).tag($0.seconds) }
                    }
                    Toggle(isOn: $prefs.urgent) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Break through Focus")
                            Text(timeSensitiveNote).font(.footnote).foregroundStyle(.secondary)
                        }
                    }
                }
            }
            Toggle(isOn: $prefs.preview) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Show what it says")
                    Text(prefs.preview ? "The words show on the Lock Screen." : "Only \"Vision\" and what kind it is. Allow and Deny go too: open the chat to answer.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
        } header: {
            Text("Tell me about")
        }
    }

    private var timeSensitiveNote: String {
        timeSensitive == .disabled ? "Time Sensitive is off for Vision in iOS Settings." : "As Time Sensitive, so a waiting chat reaches you in a Focus."
    }

    private var quietSection: some View {
        Section {
            Toggle("Quiet hours", isOn: $prefs.quietOn)
            if prefs.quietOn {
                DatePicker("From", selection: clock(\.quietStart), displayedComponents: .hourAndMinute)
                DatePicker("Until", selection: clock(\.quietEnd), displayedComponents: .hourAndMinute)
                Picker("Meanwhile", selection: $prefs.quietHold) {
                    Text("Deliver silently").tag(false)
                    Text("Hold until they end").tag(true)
                }
                Toggle("Let waiting chats through", isOn: $prefs.quietAsks)
            }
        } footer: {
            if prefs.quietOn {
                Text(prefs.quietHold
                     ? "Held ones arrive when quiet hours end: a few on their own, the rest in one."
                     : "They arrive without a sound or lighting the screen, and wait in Notification Center.")
            }
        }
    }

    private var lockScreenSection: some View {
        Section {
            Toggle(isOn: $prefs.liveCard) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Chats on the Lock Screen")
                    Text("A live card while a chat works, then its reply").font(.footnote).foregroundStyle(.secondary)
                }
            }
        }
    }

    @ViewBuilder private var computersSection: some View {
        let computers = client.savedConnections
        if computers.count > 1 {
            Section {
                ForEach(computers) { saved in
                    Toggle(isOn: Binding(get: { !prefs.muted.contains(saved.id) },
                                         set: { if $0 { prefs.muted.remove(saved.id) } else { prefs.muted.insert(saved.id) } })) {
                        HStack(spacing: 6) {
                            Text(saved.name)
                            if saved.id == client.currentConnection?.id {
                                Text("in use").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            } header: {
                Text("From")
            } footer: {
                Text("A computer turned off here sends nothing to this phone.")
            }
        }
    }

    // MARK: helpers

    /// "HH:MM" in the prefs as a time of day for a DatePicker.
    private func clock(_ path: WritableKeyPath<NotificationPrefs, String>) -> Binding<Date> {
        Binding {
            let parts = prefs[keyPath: path].split(separator: ":").compactMap { Int($0) }
            return Calendar.current.date(bySettingHour: parts.first ?? 0, minute: parts.count > 1 ? parts[1] : 0, second: 0, of: Date()) ?? Date()
        } set: { date in
            let c = Calendar.current.dateComponents([.hour, .minute], from: date)
            prefs[keyPath: path] = String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
        }
    }

    private func readStatus() async {
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        allowed = settings.authorizationStatus
        timeSensitive = settings.timeSensitiveSetting
    }

    private func openSystemSettings() {
        if allowed == .notDetermined {
            Task {
                _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
                UIApplication.shared.registerForRemoteNotifications()
                await readStatus()
            }
        } else if let url = URL(string: UIApplication.openNotificationSettingsURLString) {
            UIApplication.shared.open(url)
        }
    }

    private func sendTest() async {
        testing = true
        defer { testing = false }
        do {
            let (devices, failed) = try await client.testPush()
            testResult = devices == 0 ? "The computer has no phone to send to yet. Reopen Vision once so this phone signs up."
                : failed.isEmpty ? "Sent. If it doesn't show, check iOS Settings › Notifications › Vision."
                : "Some didn't go: \(failed.joined(separator: "; "))"
        } catch {
            testResult = "Couldn't send it: \(error.localizedDescription)"
        }
    }
}
