import SwiftUI

/// Bottom sheet (Settings, and a Next Up widget's tap): what's set to come back to a chat later, reminders and prompts set
/// from that chat ("in an hour, check the deploy"), or with + here, on every computer that is on. A timed job of its own is
/// a scout, on the scout's page. Toggle one off to pause it, swipe to delete, tap to edit.
struct ScheduledView: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.dismiss) private var dismiss
    @State private var tasks: [Coming]?
    @State private var error: String?
    @State private var editing: Coming?

    /// One with the computer that keeps it.
    private struct Coming: Identifiable {
        var task: ScheduledTask
        let machine: UUID
        var id: String { "\(machine)|\(task.id)" }
    }

    var body: some View {
        NavigationStack {
            content
                .navigationTitle("Coming up")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        Button { editing = newReminder } label: { Image(systemName: "plus") }
                            .accessibilityLabel("New reminder")
                            .disabled(newReminder == nil)
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        Button { dismiss() } label: { Image(systemName: "xmark") }
                            .accessibilityLabel("Close")
                    }
                }
        }
        .task(id: on.map(\.id)) { await load() }
        .onChange(of: client.scheduledVersion) { _, _ in Task { await load() } }
        .sheet(item: $editing) { coming in
            ScheduledEditor(task: coming.task, machine: coming.machine, computers: on, chat: serverChat) { saved, machine in
                Task { await save(saved, on: machine) }
            } onDelete: {
                Task { await delete(coming) }
            } onRun: {
                Task {
                    do { try await client.desk(coming.machine).runScheduled(coming.task.id); dismiss() } catch { client.toast = error.localizedDescription }
                }
            }
            .presentationDetents([.large])
        }
    }

    /// The computers that are on: the ones asked, and the ones something new can be set on.
    private var on: [SavedConnection] { client.savedConnections.filter { client.reach(of: $0.id) == .online } }
    private var off: [SavedConnection] { client.savedConnections.filter { client.reach(of: $0.id).isAway } }

    /// The chat on screen, when it's one the computer in use runs: a prompt set here is sent in it.
    private var serverChat: ChatInfo? { client.active.flatMap { $0.source == "server" ? $0 : nil } }

    /// What + starts from: a reminder an hour from now, on the computer in use if it is on.
    private var newReminder: Coming? {
        guard let place = on.first(where: { $0.id == client.currentConnection?.id }) ?? on.first else { return nil }
        let soon = Date().addingTimeInterval(3600)
        let at = Calendar.current.dateComponents([.hour, .minute], from: soon)
        return Coming(task: ScheduledTask(repeatRule: "once", time: String(format: "%02d:%02d", at.hour ?? 9, at.minute ?? 0),
                                          date: ScheduledTask.dayFormat.string(from: soon), kind: "reminder"), machine: place.id)
    }

    @ViewBuilder private var content: some View {
        if let tasks, tasks.isEmpty {
            ContentUnavailableView {
                Label("Nothing coming up", systemImage: "clock")
            } description: {
                Text(["Ask in a chat (\"remind me at six\", \"in an hour, check the deploy\") and it shows here. For a job that runs every day or week, send a scout.",
                      missing].compactMap { $0 }.joined(separator: "\n\n"))
            } actions: {
                Button("New reminder") { editing = newReminder }.buttonStyle(.bordered).disabled(newReminder == nil)
            }
        } else if tasks == nil, error != nil || on.isEmpty {
            ContentUnavailableView {
                Label("Couldn't load what's coming up", systemImage: "wifi.exclamationmark")
            } description: {
                Text(error ?? missing ?? "Your computer can't be reached.")
            } actions: {
                Button("Try again") {
                    Task {
                        if let id = client.currentConnection?.id { await client.tryAgain(id) }
                        await client.refreshLinks()
                        await load()
                    }
                }
                .buttonStyle(.bordered)
            }
        } else if let tasks {
            List {
                Section {
                    ForEach(tasks) { coming in
                        row(coming)
                            .contentShape(Rectangle())
                            .onTapGesture { editing = coming }
                            .swipeActions(edge: .trailing) {
                                Button(role: .destructive) { Task { await delete(coming) } } label: { Label("Delete", systemImage: "trash") }
                            }
                    }
                } footer: {
                    Text(["Each runs while Vision is on, by the clock of the computer it's set on.", missing].compactMap { $0 }.joined(separator: " "))
                }
            }
            .listStyle(.insetGrouped)
            .refreshable { await client.refreshLinks(); await load() }
        } else {
            ProgressView()
        }
    }

    /// What isn't in the list, as its computer is off.
    private var missing: String? {
        guard client.hasOtherMachines, !off.isEmpty else { return nil }
        return "\(off.map(\.name).formatted(.list(type: .and))) \(off.count == 1 ? "is" : "are") offline, so what's set there isn't shown."
    }

    private func row(_ coming: Coming) -> some View {
        let task = coming.task
        let machine = client.hasOtherMachines ? client.savedConnections.first { $0.id == coming.machine }?.name : nil
        let next = task.enabled ? task.nextRun.map { "Next \(Date(timeIntervalSince1970: $0).formatted(.relative(presentation: .named)))" } : nil
        return HStack(spacing: 14) {
            Image(systemName: task.isReminder ? "bell" : "clock")
                .font(.system(size: 17, weight: .medium))
                .foregroundStyle(task.enabled ? Color.primary : Color.secondary)
                .frame(width: 36, height: 36)
                .background(Circle().fill(Color(.secondarySystemFill)))
            VStack(alignment: .leading, spacing: 3) {
                Text(task.title.isEmpty ? task.prompt : task.title)
                    .themeFont(.body, weight: .medium)
                    .lineLimit(1)
                Text([task.isReminder ? "Reminder" : nil, task.summary].compactMap { $0 }.joined(separator: " · "))
                    .themeFont(.footnote).foregroundStyle(.secondary)
                if next != nil || machine != nil {
                    Text([next, machine].compactMap { $0 }.joined(separator: " · "))
                        .themeFont(.footnote).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 8)
            Toggle("", isOn: Binding(get: { task.enabled }, set: { on in
                var t = task
                t.enabled = on
                Task { await save(t, on: coming.machine) }
            }))
            .labelsHidden()
        }
        .padding(.vertical, 4)
    }

    /// Every computer that is on, all at once, in the order they come due. One that can't say keeps what was there.
    private func load() async {
        var found: [UUID: [ScheduledTask]] = [:]
        var problem: String?
        await withTaskGroup(of: (UUID, Result<[ScheduledTask], Error>).self) { group in
            for id in on.map(\.id) {
                group.addTask {
                    do { return (id, .success(try await client.desk(id).fetchScheduled())) } catch { return (id, .failure(error)) }
                }
            }
            for await (id, result) in group {
                switch result {
                case .success(let list): found[id] = list
                case .failure(let error): problem = SettingsView.explain(error)
                }
            }
        }
        guard !Task.isCancelled else { return }
        error = problem
        guard !found.isEmpty else { return }
        let here = Set(on.map(\.id))
        let kept = (tasks ?? []).filter { here.contains($0.machine) && found[$0.machine] == nil }
        let fresh = found.flatMap { id, list in list.filter { !$0.isScoutRun }.map { Coming(task: $0, machine: id) } }   // a scout keeps its own
        withAnimation(.snappy(duration: 0.25)) {
            tasks = (kept + fresh).sorted { a, b in
                let (x, y) = (a.task.enabled ? a.task.nextRun ?? .infinity : .infinity, b.task.enabled ? b.task.nextRun ?? .infinity : .infinity)
                return x != y ? x < y : a.id < b.id
            }
        }
    }

    private func save(_ task: ScheduledTask, on machine: UUID) async {
        do {
            _ = try await client.desk(machine).saveScheduled(task)
            await load()
        } catch {
            client.toast = error.localizedDescription
        }
    }

    private func delete(_ coming: Coming) async {
        do {
            try await client.desk(coming.machine).deleteScheduled(coming.task.id)
            await load()
        } catch {
            client.toast = error.localizedDescription
        }
    }
}

/// Add or edit one task: what to ask, and when.
private struct ScheduledEditor: View {
    @Environment(\.dismiss) private var dismiss
    @EnvironmentObject private var client: VisionClient
    @State var task: ScheduledTask
    /// The computer that keeps it; a new one's can be picked.
    @State var machine: UUID
    let computers: [SavedConnection]
    /// Where a new prompt would be sent; nil with no chat open on the computer, when only a reminder can be made.
    let chat: ChatInfo?
    let onSave: (ScheduledTask, UUID) -> Void
    let onDelete: () -> Void
    let onRun: () -> Void
    @State private var when = Date()
    @FocusState private var promptFocused: Bool

    private var isNew: Bool { task.id.isEmpty }
    /// A prompt goes to the chat on screen, so only its own computer can send it.
    private var canAsk: Bool { chat != nil && machine == client.currentConnection?.id }

    var body: some View {
        NavigationStack {
            Form {
                if isNew, canAsk {
                    Picker("Kind", selection: Binding(get: { task.isReminder }, set: { task.kind = $0 ? "reminder" : "task" })) {
                        Text("Remind me").tag(true)
                        Text("Ask Vision").tag(false)
                    }
                    .pickerStyle(.segmented)
                    .listRowBackground(Color.clear)
                    .listRowInsets(EdgeInsets())
                }
                Section {
                    if !isNew { TextField("Name (optional)", text: $task.title) }
                    TextField(task.isReminder ? "Remind me to…" : "What should Vision do?", text: $task.prompt, axis: .vertical)
                        .lineLimit(isNew ? 2...10 : 4...10)
                        .focused($promptFocused)
                        .accessibilityIdentifier("scheduled-prompt")
                } footer: {
                    Text(task.isReminder ? (isNew ? "Comes back to you as a notification." : "Sent back to you as it is: a notification and a note in its chat.")
                         : isNew ? "Sent as a message in “\(chat?.title ?? "")”." : "Sent as a message in the chat it was set from.")
                }
                Section {
                    Picker("Repeat", selection: $task.repeatRule) {
                        Text("Once").tag("once")
                        Text("Every day").tag("daily")
                        Text("Weekdays").tag("weekdays")
                        Text("Every week").tag("weekly")
                    }
                    if task.repeatRule == "once" {
                        DatePicker("When", selection: $when, in: Date()..., displayedComponents: [.date, .hourAndMinute])
                    } else {
                        DatePicker("Time", selection: $when, displayedComponents: .hourAndMinute)
                    }
                    if task.repeatRule == "weekly" {
                        Picker("Day", selection: Binding(get: { task.weekday ?? 0 }, set: { task.weekday = $0 })) {
                            ForEach(0..<7, id: \.self) { i in
                                Text(Calendar.current.standaloneWeekdaySymbols[(i + 1) % 7]).tag(i)
                            }
                        }
                    }
                }
                if isNew, computers.count > 1 {
                    Section {
                        Picker("Computer", selection: $machine) {
                            ForEach(computers) { computer in Text(computer.name).tag(computer.id) }
                        }
                        .onChange(of: machine) { _, _ in if !canAsk { task.kind = "reminder" } }
                        .accessibilityIdentifier("scheduled-computer")
                    }
                }
                if !isNew {
                    Section {
                        Button { onRun(); dismiss() } label: { Label("Run now", systemImage: "play") }
                        Button(role: .destructive) { onDelete(); dismiss() } label: { Label("Delete", systemImage: "trash") }
                    }
                }
            }
            .navigationTitle(!isNew ? "Edit" : task.isReminder ? "New reminder" : "New prompt")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        var t = task
                        apply(when, to: &t)
                        t.enabled = true
                        if isNew, !t.isReminder { t.chat = chat?.id }
                        onSave(t, machine)
                        dismiss()
                    }
                    .fontWeight(.semibold)
                    .disabled(task.prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
            .onAppear {
                when = initialDate()
                if isNew { promptFocused = true }
            }
        }
    }

    private func initialDate() -> Date {
        let cal = Calendar.current
        let parts = task.time.split(separator: ":").compactMap { Int($0) }
        var day = Date()
        if let date = task.date, let d = ScheduledTask.dayFormat.date(from: date) { day = d }
        let d = cal.date(bySettingHour: parts.first ?? 9, minute: parts.count > 1 ? parts[1] : 0, second: 0, of: day) ?? Date()
        if isNew && task.repeatRule == "once" && d < Date() { return cal.date(byAdding: .day, value: 1, to: d) ?? d }
        return d
    }

    private func apply(_ date: Date, to t: inout ScheduledTask) {
        let c = Calendar.current.dateComponents([.hour, .minute], from: date)
        t.time = String(format: "%02d:%02d", c.hour ?? 9, c.minute ?? 0)
        t.date = t.repeatRule == "once" ? ScheduledTask.dayFormat.string(from: date) : nil
        if t.repeatRule == "weekly" && t.weekday == nil { t.weekday = 0 }
    }
}
