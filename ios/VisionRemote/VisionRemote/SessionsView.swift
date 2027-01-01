import SwiftUI

/// Bottom sheet: every saved conversation, newest first under Today / Yesterday / … headers, with
/// search and a provider filter. Tapping one opens it as its own chat (or jumps to the chat that
/// already has it).
struct SessionsView: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.dismiss) private var dismiss
    @State private var rows: [SessionRow]?
    @State private var error: String?
    @State private var filter = ""          // "" = every provider
    @State private var query = ""
    @State private var machineFilter: UUID?
    @State private var unavailable: [SavedConnection] = []   // computers that didn't answer
    @State private var waiting: Set<UUID> = []               // computers still being asked

    /// The conversations on the picked computer, or on all of them: what the provider chips count.
    private var onMachine: [SessionRow] {
        (rows ?? []).filter { machineFilter == nil || $0.historyMachine == machineFilter }
    }

    /// The picked provider keeps its chip on a computer that has none of it, so it can still be switched off.
    private var providers: [String] {
        ProviderStyle.sorted(onMachine.map(\.provider) + (filter.isEmpty ? [] : [filter]))
    }

    /// The picked computer hasn't answered yet, and there is nothing of it to show meanwhile.
    private var asking: Bool { onMachine.isEmpty && machineFilter.map(waiting.contains) == true }

    /// The picked computer, when it didn't answer and there is nothing of it to show.
    private var unreached: SavedConnection? {
        onMachine.isEmpty && !asking ? unavailable.first { $0.id == machineFilter } : nil
    }

    private var shown: [SessionRow] {
        var list = onMachine.filter { filter.isEmpty || $0.provider == filter }
        let q = query.trimmingCharacters(in: .whitespaces)
        if !q.isEmpty { list = list.filter { $0.displayTitle.localizedCaseInsensitiveContains(q) } }
        // Newest first across every provider; a machine that sends no timestamps is sorted by its age text.
        return list.enumerated()
            .sorted { a, b in
                let (x, y) = (a.element.sortKey, b.element.sortKey)
                return x != y ? x > y : a.offset < b.offset
            }
            .map(\.element)
    }

    var body: some View {
        NavigationStack {
            content
                .navigationTitle("Conversations")
                .navigationBarTitleDisplayMode(.inline)
                .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search conversations")
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button { dismiss() } label: { Image(systemName: "xmark") }
                            .accessibilityLabel("Close")
                    }
                }
        }
        .presentationBackground(Color(.secondarySystemBackground))   // the model sheet's colour
        .task(id: client.savedConnections.map(\.id)) { await load() }
    }

    @ViewBuilder private var content: some View {
        if let rows, rows.isEmpty, client.savedConnections.count <= 1, unavailable.isEmpty {
            ContentUnavailableView("No earlier conversations", systemImage: "bubble.left.and.bubble.right",
                                   description: Text("Chats you have with Vision, here or on the computer, show up in this list."))
        } else if rows == nil, let error {
            ContentUnavailableView {
                Label("Couldn't load conversations", systemImage: "wifi.exclamationmark")
            } description: {
                Text(error)
            } actions: {
                Button("Try again") { Task { await load() } }.buttonStyle(.bordered)
            }
        } else {
            // Laid out like Usage: a solid backdrop, each date's conversations on one rounded card.
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    if rows != nil, client.savedConnections.count > 1 {
                        machineChips.padding(.bottom, 6)
                    }
                    if machineFilter == nil, !unavailable.isEmpty {
                        Text("Could not load: " + unavailable.map(\.name).joined(separator: ", "))
                            .themeFont(.caption).foregroundStyle(.secondary)
                            .padding(.horizontal, 20).padding(.bottom, 6)
                    }
                    if rows != nil, providers.count > 1 {
                        filterChips.padding(.bottom, 6)
                    }
                    if rows == nil {
                        groupCard(title: "Today", rows: (0..<7).map { _ in nil })
                            .redacted(reason: .placeholder)
                    } else if let unreached {
                        // In the list, not over it: an overlay that takes taps would cover the chips.
                        ContentUnavailableView {
                            Label("Couldn't reach \(unreached.name)", systemImage: "wifi.exclamationmark")
                        } description: {
                            Text("It may be asleep or offline.")
                        } actions: {
                            Button("Try again") { Task { await load() } }.buttonStyle(.bordered)
                        }
                        .padding(.top, 60)
                    } else {
                        ForEach(groups, id: \.title) { group in
                            groupCard(title: group.title, rows: group.rows)
                        }
                    }
                }
                .padding(.top, 4)
                .padding(.bottom, 28)
                .animation(.smooth, value: filter)
            }
            .background(Color(.secondarySystemBackground))
            .overlay {
                if rows != nil, shown.isEmpty, unreached == nil {
                    if asking {
                        ProgressView().accessibilityLabel("Loading conversations").allowsHitTesting(false)
                    } else if query.isEmpty {
                        ContentUnavailableView("Nothing here yet", systemImage: ProviderStyle.icon(filter))
                            .allowsHitTesting(false)
                    } else {
                        ContentUnavailableView.search(text: query).allowsHitTesting(false)
                    }
                }
            }
            .refreshable { await load() }
        }
    }

    private func load() async {
        let connections = client.savedConnections
        let current = client.currentConnection?.id
        guard !connections.isEmpty else {
            do { rows = try await client.fetchSessions(); error = nil }
            catch { if rows == nil { self.error = error.localizedDescription } }
            return
        }
        waiting = Set(connections.map(\.id))
        defer { if !Task.isCancelled { waiting = [] } }   // a cancelled load has another after it, with its own
        var collected: [SessionRow] = []
        var failed: [SavedConnection] = []
        await withTaskGroup(of: (SavedConnection, [SessionRow]?).self) { group in
            for machine in connections {
                group.addTask { @MainActor in
                    let sessions = try? await client.fetchSessions(on: machine)
                    return (machine, sessions)
                }
            }
            for await (machine, result) in group {
                guard !Task.isCancelled, current == client.currentConnection?.id,
                      connections.map(\.id) == client.savedConnections.map(\.id) else { return }
                waiting.remove(machine.id)
                guard let result else {
                    failed.append(machine)
                    unavailable = Self.byName(failed)
                    continue
                }
                collected += result.map { row in
                    var tagged = row
                    tagged.historyMachine = machine.id
                    tagged.historyMachineName = machine.name
                    return tagged
                }
                rows = collected
                error = nil
                unavailable = Self.byName(failed)
            }
        }
        // Ignore a refresh started before a machine switch or a pairing change.
        guard !Task.isCancelled, current == client.currentConnection?.id, connections.map(\.id) == client.savedConnections.map(\.id) else { return }
        if failed.count == connections.count {
            if rows == nil { error = "Couldn't reach any paired computers." }
        } else {
            rows = collected
            error = nil
        }
        unavailable = Self.byName(failed)
    }

    private static func byName(_ machines: [SavedConnection]) -> [SavedConnection] {
        machines.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }

    // MARK: - filter

    private var machineChips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                machineChip(id: nil, label: "All machines")
                ForEach(client.savedConnections) { machine in
                    machineChip(id: machine.id, label: machine.name)
                }
            }.padding(.horizontal, 20)
        }
        .scrollClipDisabled()
    }

    private func machineChip(id: UUID?, label: String) -> some View {
        let selected = machineFilter == id
        return Button { withAnimation(.snappy(duration: 0.25)) { machineFilter = id } } label: {
            Label(label, systemImage: "desktopcomputer")
                .themeFont(.footnote, weight: .semibold)
                .padding(.horizontal, 12).frame(height: 32)
                .foregroundStyle(selected ? AnyShapeStyle(Color(.systemBackground)) : AnyShapeStyle(.primary))
                .background(selected ? AnyShapeStyle(Color(.label)) : AnyShapeStyle(Color(.tertiarySystemBackground)), in: Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(id.map { "history-machine-\($0.uuidString)" } ?? "history-all-machines")
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    private var filterChips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                chip(id: "", label: "All", count: onMachine.count)
                ForEach(providers, id: \.self) { p in
                    chip(id: p, label: ProviderStyle.title(p), count: onMachine.filter { $0.provider == p }.count)
                }
            }
            .padding(.horizontal, 20)
        }
        .scrollClipDisabled()
    }

    private func chip(id: String, label: String, count: Int) -> some View {
        let selected = filter == id
        return Button {
            withAnimation(.snappy(duration: 0.25)) { filter = id }
        } label: {
            HStack(spacing: 6) {
                if !id.isEmpty {
                    Image(systemName: ProviderStyle.icon(id))
                        .themeFont(.caption, weight: .bold)
                        .foregroundStyle(selected ? AnyShapeStyle(Color(.systemBackground)) : AnyShapeStyle(ProviderStyle.tint(id)))
                }
                Text(label).themeFont(.footnote, weight: .semibold)
                Text("\(count)")
                    .themeFont(.caption, weight: .semibold, digits: true)
                    .foregroundStyle(selected ? AnyShapeStyle(Color(.systemBackground).opacity(0.7)) : AnyShapeStyle(.secondary))
            }
            .padding(.horizontal, 12)
            .frame(height: 32)
            .foregroundStyle(selected ? AnyShapeStyle(Color(.systemBackground)) : AnyShapeStyle(.primary))
            .background(selected ? AnyShapeStyle(Color(.label)) : AnyShapeStyle(Color(.tertiarySystemBackground)),
                        in: Capsule())
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    // MARK: - date groups

    private struct DateGroup { let title: String; let rows: [SessionRow] }

    /// Today, Yesterday, Previous 7 days, Previous 30 days, then one per month. An older machine
    /// that sends no timestamps gets one unlabelled group in its own order.
    private var groups: [DateGroup] {
        let list = shown
        guard list.allSatisfy({ $0.updated != nil }) else { return list.isEmpty ? [] : [DateGroup(title: "", rows: list)] }
        var out: [DateGroup] = []
        for row in list {
            let title = Self.groupTitle(Date(timeIntervalSince1970: row.updated ?? 0))
            if out.last?.title == title {
                out[out.count - 1] = DateGroup(title: title, rows: out[out.count - 1].rows + [row])
            } else {
                out.append(DateGroup(title: title, rows: [row]))
            }
        }
        return out
    }

    private static func groupTitle(_ date: Date) -> String {
        let cal = Calendar.current
        if cal.isDateInToday(date) { return "Today" }
        if cal.isDateInYesterday(date) { return "Yesterday" }
        let days = cal.dateComponents([.day], from: cal.startOfDay(for: date), to: cal.startOfDay(for: .now)).day ?? 0
        if days < 7 { return "Previous 7 days" }
        if days < 30 { return "Previous 30 days" }
        let sameYear = cal.component(.year, from: date) == cal.component(.year, from: .now)
        return date.formatted(sameYear ? .dateTime.month(.wide) : .dateTime.month(.wide).year())
    }

    /// Time of day for today and yesterday, weekday within the week, date beyond.
    private static func stamp(_ row: SessionRow) -> String {
        guard let t = row.updated else { return row.age }
        let date = Date(timeIntervalSince1970: t)
        let cal = Calendar.current
        if cal.isDateInToday(date) || cal.isDateInYesterday(date) { return date.formatted(date: .omitted, time: .shortened) }
        let days = cal.dateComponents([.day], from: date, to: .now).day ?? 0
        if days < 7 { return date.formatted(.dateTime.weekday(.wide)) }
        return date.formatted(.dateTime.month(.abbreviated).day())
    }

    // MARK: - rows

    /// A date's title, then its conversations on one card with hairlines between them. A nil row is a placeholder.
    private func groupCard(title: String, rows: [SessionRow?]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if !title.isEmpty {
                Text(title)
                    .themeFont(.footnote, weight: .semibold)
                    .foregroundStyle(.secondary)
                    .padding(.leading, 20)
                    .accessibilityAddTraits(.isHeader)
            }
            VStack(spacing: 0) {
                ForEach(rows.indices, id: \.self) { i in
                    if i > 0 { Divider() }
                    if let r = rows[i] { row(r) } else { placeholderRow }
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 2)
            .background(Color(.tertiarySystemBackground), in: RoundedRectangle(cornerRadius: 22, style: .continuous))
            .padding(.horizontal, 16)
        }
        .padding(.top, 14)
    }

    private func row(_ s: SessionRow) -> some View {
        Button {
            client.resume(sessionID: s.id, provider: s.provider, on: s.historyMachine)
            dismiss()
        } label: {
            HStack(spacing: 10) {
                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 5) {
                        if s.hasAttachment {
                            Image(systemName: "photo")
                                .themeFont(.caption, weight: .semibold)
                                .foregroundStyle(.secondary)
                                .accessibilityLabel("Attachment")
                        }
                        Text(s.displayTitle)
                            .themeFont(.subheadline, weight: .semibold)
                            .foregroundStyle(.primary)
                    }
                    .lineLimit(1)
                    // The provider as a small tinted glyph by the model, not a tile on every row.
                    HStack(spacing: 5) {
                        Image(systemName: ProviderStyle.icon(s.provider))
                            .font(.system(size: 9, weight: .bold))
                            .foregroundStyle(ProviderStyle.tint(s.provider))
                            .accessibilityHidden(true)
                        Text(s.modelLabel)
                        if let machine = s.historyMachineName, client.savedConnections.count > 1 {
                            Text("· \(machine)")
                        }
                        Spacer(minLength: 6)
                        // Already open as a chat: a green dot by its time.
                        if s.current {
                            Circle().fill(.green).frame(width: 6, height: 6).accessibilityLabel("Open")
                        }
                        Text(Self.stamp(s)).monospacedDigit()
                    }
                    .themeFont(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                }
            }
            .padding(.vertical, 11)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityHint(s.current ? "Already open, switches to it" : "Opens this conversation")
    }

    private var placeholderRow: some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text("A conversation title that runs").themeFont(.subheadline, weight: .semibold)
                Text("Claude · 2:14 PM").themeFont(.caption)
            }
            Spacer()
        }
        .padding(.vertical, 11)
    }
}
