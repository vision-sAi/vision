import SwiftUI

/// The side drawer, laid out like the ChatGPT app's: the title, with several computers a line of them, Conductor's row, a
/// column of plain icon rows (Library, Chat history), the scouts if there are any, then every other chat open on any of
/// the computers. Tap a chat to open it, on whichever computer it is; long-press it for a preview and Close; the floating
/// Chat pill starts a new one and the gear opens Settings. A chat open in a terminal is listed too (terminal icon); it
/// closes from its own window. The chats of a computer that is off stay, greyed.
/// Scouts (every project is one) have no screen of their own: they are a section here, each a row that opens its
/// chat, with + for a new one, what there is to review beside the title and the retired ones as the last row. A
/// scout's chat isn't listed with the chats too.
struct ChatsView: View, Equatable {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    @Environment(\.dismiss) private var dismiss
    @State private var sheet: Sheet?
    /// The computer whose settings are up, from the line of them.
    @State private var looked: SavedConnection?
    /// The row just tapped, lit briefly: the List swallows the press state of a quick tap.
    @State private var flashed: String?
    /// A chat picked to close: blanked and dropped from the list (its row folding away) while its preview
    /// fades, before the machine confirms; it comes back if the machine hasn't closed it in 10 s.
    @State private var fading: String?
    @State private var closed: Set<String> = []
    /// The search field's words: titles filter as they're typed, and a moment later every computer that is on is asked
    /// what was said (GET /search), listed under In messages.
    @Binding var isDrawerOpen: Bool
    @State private var searchVisible = false
    @State private var query = ""
    @State private var hits: [FoundHit] = []
    @State private var searchPending = false
    /// The computers that couldn't search, and the only one to search (nil: all of them).
    @State private var searchFailed: [UUID] = []
    @State private var searchOn: UUID?
    @State private var searchModel = ""
    @State private var sessionModels: [String: String] = [:]
    @FocusState private var searchFocused: Bool
    /// A chat being carried on on another computer: that computer's folder picker is up.
    @State private var renaming: ChatInfo?   // the chat whose new title is being typed
    @State private var newTitle = ""
    @State private var continuing: Continuing?
    struct Continuing: Identifiable {
        let chat: ChatInfo
        let target: SavedConnection
        var id: String { chat.id + target.id.uuidString }
    }
    /// The retired scouts, counted on the last row of the Scouts section and listed in its sheet.
    @State private var retired: [ProjectInfo] = []
    /// Set when shown in the side drawer; a sheet falls back to `dismiss`.
    var onClose: (() -> Void)? = nil

    enum Sheet: String, Identifiable {
        case library, scheduled, sessions, settings, newScout, retired, review
        var id: String { rawValue }
        /// Settings, New scout and To review sit at full height and don't resize; Retired is a short list.
        var detents: Set<PresentationDetent> {
            switch self {
            case .settings, .newScout, .review: [.large]
            case .retired: [.medium, .large]
            default: [.fraction(0.88), .large]
            }
        }
        var grabber: Visibility {
            switch self {
            case .settings, .newScout: .hidden
            case .review: .automatic
            default: .visible
            }
        }
    }

    /// Alike unless what's shown differs (the client's changes count on their own). Closures can't be compared, so
    /// without this every pass over the drawer rebuilt the list below, and its UICollectionView re-diffed and
    /// reconfigured its rows: a hitch at the start of each open and close.
    static func == (a: ChatsView, b: ChatsView) -> Bool {
        (a.onClose == nil) == (b.onClose == nil)
    }

    private func close() {
        if let onClose { onClose() } else { dismiss() }
    }

    private var listed: [ChatInfo] {
        // A scout's chat is its row in the Scouts section; a retired scout's chat (no longer listed there) comes back here.
        let projectChats = Set(client.projects.map(\.chat))
        // Conductor's is a row of its own on top. The other paired computers' chats join in (light links), each labelled
        // with its computer, and until the one in use says hello its chats stand in as they were.
        return (client.chats.filter { !closed.contains($0.id) && !projectChats.contains($0.id) && !$0.conductor && $0.id != client.conductorChat }
                + client.standIns + client.otherChats)
            .sorted { ($0.busy ? 1 : 0, $0.updated) > ($1.busy ? 1 : 0, $1.updated) }
    }

    private var searching: Bool { !query.trimmingCharacters(in: .whitespaces).isEmpty }
    private var titled: [ChatInfo] {
        guard searching else { return listed }
        let q = query.trimmingCharacters(in: .whitespaces)
        return listed.filter { chat in
            (searchModel.isEmpty || chat.model == searchModel) && (searchOn == nil || computer(of: chat) == searchOn)
                && (chat.title.localizedCaseInsensitiveContains(q) || chat.folder.localizedCaseInsensitiveContains(q))
        }
    }
    /// The computer a row is on; nil for one on this iPhone.
    private func computer(of chat: ChatInfo) -> UUID? {
        chat.source == "phone" ? nil : chat.machine ?? client.currentConnection?.id
    }
    private func isAway(_ chat: ChatInfo) -> Bool { computer(of: chat).map { client.reach(of: $0).isAway } ?? false }
    /// Pinned chats, above the rest (the machine keeps the pins, so the desktop app shows the same).
    private var pinnedRows: [ChatInfo] { titled.filter(\.pinned) }
    private var rows: [ChatInfo] { titled.filter { !$0.pinned } }
    /// Message matches remain tappable even when the same chat's title also matches.
    private var messageHits: [FoundHit] {
        guard searching else { return [] }
        let listedByTitle = Set(titled.compactMap { chat in computer(of: chat).map { "\($0)|\(chat.isElsewhere ? chat.machineChat : chat.id)" } })
        return hits.filter { found in
            let hit = found.hit, here = found.machine == client.currentConnection?.id
            let model = hit.model ?? client.chats.first { $0.id == hit.chat }?.model ?? hit.session_id.flatMap { sessionModels[$0] } ?? ""
            return (searchModel.isEmpty || model == searchModel)
                && (hit.role != "title" || !listedByTitle.contains("\(found.machine)|\(hit.chat)"))
                && (!here || hit.chat.isEmpty || client.chats.contains { $0.id == hit.chat })
        }
    }

    @ViewBuilder private func chatRow(_ chat: ChatInfo) -> some View {
        if chat.isElsewhere { elsewhereRow(chat) } else { hereRow(chat) }
    }

    /// Another computer's chat: a tap opens it there (off, it says so, and opens once that computer is back). Long-press
    /// lifts the same preview and Pin/Close as a chat here, asked of and sent to its own computer.
    private func elsewhereRow(_ chat: ChatInfo) -> some View {
        let away = isAway(chat)
        let shown = client.awayOnScreen.map { $0.machine == chat.machine && $0.chat == chat.machineChat } ?? false
        let openIt = {
            client.open(elsewhere: chat)
            DispatchQueue.main.async { close() }
        }
        return Button {
            flash("chat:" + chat.id, then: openIt)
        } label: {
            row(chat)
        }
        .buttonStyle(DrawerRowStyle(selected: shown, flashed: flashed == "chat:" + chat.id))
        .overlay(ChatRowMenu(client: client, chat: chat) {
            flash("chat:" + chat.id, then: openIt)
        } open: { openIt() } closing: { fading = chat.id } close: {
            withAnimation(.smooth(duration: 0.4)) { client.close(elsewhere: chat) }
            if fading == chat.id { fading = nil }
        })
        .opacity(fading == chat.id ? 0 : 1)
        .accessibilityHint(away ? "Opens once \(chat.machineName) is back" : "Opens on \(chat.machineName)")
        .listRowInsets(EdgeInsets(top: 1, leading: 12, bottom: 1, trailing: 12))
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
    }

    private func hereRow(_ chat: ChatInfo) -> some View {
        Button {
            flash("chat:" + chat.id) { open(chat) }
        } label: {
            row(chat)
        }
        .buttonStyle(DrawerRowStyle(selected: chat.id == client.active?.id && client.away == nil, flashed: flashed == "chat:" + chat.id))
        // Long-press lifts a preview of the chat with its actions, as in the ChatGPT app; a tap on the
        // preview opens the chat. Laid over the row, it takes the row's plain taps too.
        .overlay(ChatRowMenu(client: client, chat: chat) {
            flash("chat:" + chat.id) { open(chat) }
        } open: { open(chat) } closing: { fading = chat.id } close: { closeChat(chat.id) }
          continueOn: { target in continuing = Continuing(chat: chat, target: target) }
          rename: { newTitle = chat.title; renaming = chat })
        .opacity(fading == chat.id ? 0 : 1)
        .listRowInsets(EdgeInsets(top: 1, leading: 12, bottom: 1, trailing: 12))
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
    }

    var body: some View {
        List {
            Group {
                header
                    .padding(.top, 8)
                    .padding(.bottom, 10)
                if client.savedConnections.count > 1, !searching { computersLine.padding(.bottom, 12) }
                if searchVisible {
                    searchField
                        .padding(.bottom, 8)
                        .onAppear { DispatchQueue.main.async { if searchVisible && isDrawerOpen { searchFocused = true } } }
                }
                if searching { searchFilters.padding(.bottom, 8) }
                if !searching {
                    if client.conductorChat != nil {
                        VStack(spacing: 0) {
                            conductorRow
                            ConductorOfferLine(conductor: client.conductor)
                        }
                        .padding(.bottom, 6)
                    }
                    ForEach(client.otherConductors, id: \.saved.id) { other in
                        otherConductorRow(other.saved, other.state).padding(.bottom, 6)
                    }
                    navRow("Library", icon: "books.vertical", sheet: .library)
                    navRow("Chat history", icon: "bubble.left.and.bubble.right", sheet: .sessions)
                    // No scouts, no section (a computer that still has some shows them).
                    if !drawerScouts.isEmpty || !retired.isEmpty {
                        scoutsTitle
                        ForEach(drawerScouts) { scout in scoutRow(scout) }
                        if !retired.isEmpty { retiredRow }
                    }
                }
            }
            .listRowInsets(EdgeInsets(top: 0, leading: 12, bottom: 0, trailing: 12))
            .listRowBackground(Color.clear)
            .listRowSeparator(.hidden)

            if !pinnedRows.isEmpty {
                Group { sectionTitle("Pinned") }
                    .listRowInsets(EdgeInsets(top: 0, leading: 12, bottom: 0, trailing: 12))
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
                ForEach(pinnedRows) { chat in chatRow(chat) }
            }

            Group {
                if !searching || !rows.isEmpty { sectionTitle("Recents") }
                if searching && titled.isEmpty && messageHits.isEmpty {
                    Text(searchPending ? "Searching…" : searchFailed.isEmpty ? "Nothing matches" : "Search unavailable")
                        .themeFont(.body)
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 10)
                } else if listed.isEmpty {
                    Text("No chats open")
                        .themeFont(.body)
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 10)
                }
            }
            .listRowInsets(EdgeInsets(top: 0, leading: 12, bottom: 0, trailing: 12))
            .listRowBackground(Color.clear)
            .listRowSeparator(.hidden)

            ForEach(rows) { chat in chatRow(chat) }

            if !messageHits.isEmpty {
                Group { sectionTitle("In messages") }
                    .listRowInsets(EdgeInsets(top: 0, leading: 12, bottom: 0, trailing: 12))
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
                ForEach(messageHits) { hit in hitRow(hit) }
            }
            if searching, let unsearched {
                Text(unsearched)
                    .themeFont(.footnote)
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 12)
                    .padding(.vertical, 12)
                    .listRowInsets(EdgeInsets(top: 0, leading: 12, bottom: 0, trailing: 12))
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
            }
        }
        .task(id: client.currentConnection?.id) {
            sessionModels = [:]
            let machine = client.currentConnection?.id
            if let sessions = try? await client.fetchSessions(), machine == client.currentConnection?.id {
                sessionModels = Dictionary(sessions.compactMap { row in
                    guard let model = row.model, !model.isEmpty else { return nil }
                    return (row.id, model)
                }, uniquingKeysWith: { _, newest in newest })
            }
        }
        .task(id: "\(searchOn?.uuidString ?? "")|\(searchModel)|\(query)") {
            let q = query.trimmingCharacters(in: .whitespaces)
            hits = []
            searchFailed = []
            guard q.count >= 2 else { searchPending = false; if q.isEmpty { searchModel = ""; searchOn = nil }; return }
            searchPending = true
            try? await Task.sleep(for: .milliseconds(250))   // a pause in typing, not every letter
            guard !Task.isCancelled else { return }
            let found = await client.searchChats(q, model: searchModel, on: searchOn)
            guard !Task.isCancelled else { return }
            hits = found.hits
            searchFailed = found.failed
            searchPending = false
        }
        .onScrollGeometryChange(for: Bool.self) { geometry in
            geometry.contentOffset.y + geometry.contentInsets.top < -60
        } action: { _, pulled in
            if pulled && isDrawerOpen && !searchVisible { searchVisible = true }
        }
        .onChange(of: isDrawerOpen) { _, open in
            if !open { dismissSearch() }
        }
        .accessibilityAction(named: "Search chats") { searchVisible = true }
        .accessibilityIdentifier("chatsList")
        .scrollBounceBehavior(.always)
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .environment(\.defaultMinListRowHeight, 0)
        .background(theme.backdrop ? Color.clear : theme.backgroundColor)   // Panes: the drawer shows the glow behind it
        // The Chat pill and the gear float over the bottom of the list, which scrolls on under them.
        .safeAreaInset(edge: .bottom, spacing: 0) { bottomBar }
        .onChange(of: client.chats.map(\.id)) { _, ids in
            closed.formIntersection(ids)
            if let f = fading, !ids.contains(f) { fading = nil }
        }
        // One retired or brought back, here or elsewhere, changes both lists.
        .task(id: "\(client.connection == .online)|" + client.projects.map(\.id).sorted().joined(separator: ",")) {
            guard client.connection == .online, let list = try? await client.fetchRetired() else { return }
            retired = list
        }
        #if DEBUG
        .task {
            // Development: `--drawer-sheet library|scheduled|…` opens one of the drawer's pages (simulator screenshots).
            if let i = CommandLine.arguments.firstIndex(of: "--drawer-sheet"), i + 1 < CommandLine.arguments.count,
               let target = Sheet(rawValue: CommandLine.arguments[i + 1]) {
                try? await Task.sleep(for: .seconds(1))
                sheet = target
            }
        }
        #endif
        .sheet(item: $sheet) { which in
            Group {
                switch which {
                case .library: LibraryView()
                case .scheduled: ScheduledView()
                case .sessions: SessionsView()
                case .settings: SettingsView()
                // Made, its chat opens on the machine and takes the screen once it arrives.
                case .newScout: NewScoutSheet { sheet = nil; close() }
                case .retired: RetiredScoutsView(scouts: $retired) { scout in sheet = nil; open(scout) }
                case .review: NeedsInboxView { scout in sheet = nil; open(scout) }
                }
            }
            .presentationDetents(which.detents)
            .presentationDragIndicator(which.grabber)
        }
        // Its settings, straight from the line of computers: what it is, whether it is on, and what it is set to.
        .sheet(item: $looked) { saved in
            SettingsView(computer: saved.id)
                .presentationDetents(Sheet.settings.detents)
                .presentationDragIndicator(Sheet.settings.grabber)
        }
        .alert("Rename chat", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } }), presenting: renaming) { chat in
            TextField("Title", text: $newTitle)
            Button("Save") { client.rename(chat.id, newTitle) }
            Button("Cancel", role: .cancel) {}
        }
        .sheet(item: $continuing) { job in
            // The folder it works in over there: the paths here mean nothing on the other computer.
            FolderPickerView(title: "Continue on \(job.target.name)", pickLabel: "Continue here",
                             fetch: { path in try await client.fetchFolders(path: path, on: job.target.id) }) { folder in
                continuing = nil
                Task { @MainActor in
                    if let problem = await client.continueChat(job.chat, on: job.target, folder: folder) {
                        client.toast = problem
                    } else {
                        close()
                    }
                }
            }
        }
    }

    private var header: some View {
        Text("Vision")
            .themeFont(size: 26, weight: .bold)
            .padding(.horizontal, 12)
            .accessibilityAddTraits(.isHeader)
    }

    /// The paired computers and whether each is there. They aren't switched between (a chat opens on whichever it is on):
    /// a tap opens that one's settings.
    private var computersLine: some View {
        PillRow(spacing: 8) {
            ForEach(client.savedConnections) { saved in
                let reach = client.reach(of: saved.id)
                Button { looked = saved } label: {
                    HStack(spacing: 7) {
                        ReachLight(reach: reach, size: 8)
                        Text(FolderPickerView.shortName(saved.name))
                            .themeFont(.subheadline, weight: .medium)
                            .lineLimit(1)
                            .foregroundStyle(reach.isAway ? AnyShapeStyle(.secondary) : AnyShapeStyle(.primary))
                    }
                    .padding(.horizontal, 12)
                    .frame(minHeight: 34)
                    .background(Color.primary.opacity(0.07), in: Capsule())
                    .contentShape(Capsule().inset(by: -5))
                }
                .buttonStyle(PressScaleStyle())
                .accessibilityLabel("\(saved.name), \(reach.word)")
                .accessibilityHint("Opens its settings")
                .accessibilityIdentifier("computer-chip-\(saved.name)")
            }
        }
        .padding(.leading, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .animation(.smooth(duration: 0.25), value: client.savedConnections.map { client.reach(of: $0.id) })
    }

    /// Which computers a search leaves out, in words; nil when it leaves out none.
    private var unsearched: String? {
        let asked = client.savedConnections.filter { searchOn == nil || $0.id == searchOn }
        guard client.hasOtherMachines else { return nil }
        let off = asked.filter { client.reach(of: $0.id).isAway }.map(\.name)
        let failed = asked.filter { searchFailed.contains($0.id) }.map(\.name)
        var said: [String] = []
        if !off.isEmpty {
            said.append("\(off.formatted(.list(type: .and))) \(off.count == 1 ? "is" : "are") offline, so only \(off.count == 1 ? "its" : "their") chat names are searched.")
        }
        if !failed.isEmpty { said.append("\(failed.formatted(.list(type: .and))) couldn't search.") }
        return said.isEmpty ? nil : said.joined(separator: " ")
    }

    private func navRow(_ title: String, icon: String, sheet target: Sheet) -> some View {
        pageRow(title, icon: icon, id: target.rawValue) { sheet = target }
    }

    /// Conductor's chat, above everything. It is always there, so it has none of a chat's menu: nothing to close, rename
    /// or unpin. With several computers that each have their own it is that of the one in use, and says which.
    private var conductorRow: some View {
        Button {
            flash("conductor") {
                client.openConductor()
                DispatchQueue.main.async { close() }
            }
        } label: {
            ConductorRow(conductor: client.conductor, machine: client.hasOtherMachines ? client.currentConnection?.name : nil)
        }
        .buttonStyle(DrawerRowStyle(selected: client.onConductor && client.away == nil, flashed: flashed == "conductor"))
        .accessibilityIdentifier("conductor-row")
    }

    /// The Conductor of another computer, which has one of its own: a tap opens it there.
    private func otherConductorRow(_ saved: SavedConnection, _ state: ConductorState) -> some View {
        Button {
            flash("conductor:\(saved.id)") {
                client.open(chat: state.chat, on: saved.id)
                DispatchQueue.main.async { close() }
            }
        } label: {
            ConductorFace(state: state, machine: saved.name)
        }
        .buttonStyle(DrawerRowStyle(selected: false, flashed: flashed == "conductor:\(saved.id)"))
        .accessibilityIdentifier("conductor-row-\(saved.name)")
    }

    /// The Scouts section's title, as Recents', with what there is to review beside it (a tap lists it all) and
    /// + for a new scout at the end.
    private var scoutsTitle: some View {
        HStack(spacing: 10) {
            Text("Scouts")
                .themeFont(size: 17, weight: .semibold)
                .accessibilityAddTraits(.isHeader)
            if projectsWaiting > 0 {
                Button { sheet = .review } label: {
                    Text("\(projectsWaiting) to review")
                        .themeFont(size: 12, weight: .semibold)
                        .monospacedDigit()
                        .foregroundStyle(.white)
                        .padding(.horizontal, 8)
                        .frame(height: 20)
                        .background(theme.accent ?? Color.accentColor, in: Capsule())
                        .contentShape(Capsule().inset(by: -8))
                }
                .buttonStyle(PressScaleStyle())
                .accessibilityIdentifier("needs-banner")
            }
            Spacer(minLength: 0)
            Button { sheet = .newScout } label: {
                Image(systemName: "plus")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(.primary)
                    .frame(width: 28, height: 28)
                    .background(Color.primary.opacity(0.08), in: Circle())
                    .contentShape(Circle().inset(by: -8))
            }
            .buttonStyle(PressScaleStyle())
            .disabled(client.connection != .online)
            .opacity(client.connection == .online ? 1 : 0.4)
            .accessibilityLabel("New scout")
        }
        .padding(.top, 22)
        .padding(.bottom, 4)
        .padding(.horizontal, 12)
    }

    /// The scouts, each with its buddy, task and what it's up to: the ones with work to review first.
    private var drawerScouts: [ProjectInfo] {
        client.projects.filter { $0.status != "archived" }.sorted { a, b in
            let (x, y) = (ScoutWords.reviews(client.threadCounts(a)), ScoutWords.reviews(client.threadCounts(b)))
            return x != y ? x > y : a.task.localizedCaseInsensitiveCompare(b.task) == .orderedAscending
        }
    }

    /// What a scout's row says under its task, and the mark at its end.
    private func state(_ scout: ProjectInfo) -> (line: String, mark: ScoutMark) {
        let chat = client.chats.first { $0.id == scout.chat }
        let reviews = ScoutWords.reviews(client.threadCounts(scout))
        if chat?.waiting == true { return ("Needs your answer", .asking) }
        let line = ScoutWords.line(scout, counts: client.threadCounts(scout))
        if reviews > 0 { return (line, .reviews(reviews)) }
        if scout.isPaused { return (line, .none) }
        if chat?.busy == true || scout.checkin?.running != nil || ["focused", "curious", "waking"].contains(scout.mood) {
            return (line == "Resting" ? "Working" : line, .working)
        }
        return (line, scout.mood == "worried" ? .failed : .none)
    }

    /// A scout: laid out as a chat's row (the task, a quiet line under it), its buddy where the icons above sit.
    /// The line stays grey whatever it says; a mark at the end says what wants a look, as a busy chat's dot does.
    private func scoutRow(_ scout: ProjectInfo) -> some View {
        let (line, mark) = state(scout)
        return Button {
            flash("scout:" + scout.id) { open(scout) }
        } label: {
            HStack(spacing: 16) {
                ScoutBuddy(project: scout, size: 28)
                    .frame(width: 26)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(scout.task).themeFont(size: 17).foregroundStyle(.primary).lineLimit(1)
                    Text([scout.scout.name, line].filter { !$0.isEmpty }.joined(separator: " · "))
                        .themeFont(.footnote)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
                switch mark {
                case .reviews(let n):
                    Text("\(n)")
                        .themeFont(size: 12, weight: .semibold)
                        .monospacedDigit()
                        .foregroundStyle(.white)
                        .padding(.horizontal, 6)
                        .frame(minWidth: 18, minHeight: 18)
                        .background(theme.accent ?? Color.accentColor, in: Capsule())
                case .asking: Circle().fill(Color.purple).frame(width: 8, height: 8)
                case .working: Circle().fill(Color.orange).frame(width: 8, height: 8)
                case .failed: Circle().fill(Color.red).frame(width: 8, height: 8)
                case .none: EmptyView()
                }
            }
            .padding(.trailing, 10)   // the mark under a busy chat's dot
            .frame(height: 52)
            .contentShape(Rectangle())
        }
        .buttonStyle(DrawerRowStyle(selected: client.activeProject?.id == scout.id, flashed: flashed == "scout:" + scout.id))
        .contextMenu {
            Button { retire(scout) } label: { Label("Retire", systemImage: "archivebox") }
        } preview: {
            ProjectPreview(project: scout)
        }
        .accessibilityLabel([scout.task, scout.scout.name, line].filter { !$0.isEmpty }.joined(separator: ", "))
        .accessibilityHint("Opens the scout's chat")
    }

    /// The retired ones, a quiet last row of the section: brought back or deleted for good in its sheet.
    private var retiredRow: some View {
        Button { flash("retired") { sheet = .retired } } label: {
            HStack(spacing: 16) {
                Image(systemName: "archivebox")
                    .font(.system(size: 16))
                    .frame(width: 26)
                Text("Retired").themeFont(size: 15)
                Text("\(retired.count)").themeFont(size: 15).monospacedDigit().foregroundStyle(.tertiary)
                Spacer(minLength: 0)
            }
            .foregroundStyle(.secondary)
            .frame(height: 40)
            .contentShape(Rectangle())
        }
        .buttonStyle(DrawerRowStyle(selected: false, flashed: flashed == "retired"))
        .accessibilityLabel("Retired, \(retired.count)")
        .accessibilityIdentifier("retired-scouts")
    }

    /// A scout's chat, in the chat's place: one already open is switched to; otherwise the machine opens it and it
    /// takes the screen as it arrives.
    private func open(_ scout: ProjectInfo) {
        client.openProject(scout)
        DispatchQueue.main.async { close() }
    }

    private func retire(_ scout: ProjectInfo) {
        Task {
            do {
                try await client.archiveProject(scout.id)
            } catch {
                client.toast = "Couldn't retire \(scout.name): \(SettingsView.explain(error))"
            }
        }
    }

    private func pageRow(_ title: String, icon: String, id: String, action: @escaping () -> Void) -> some View {
        Button { flash(id, then: action) } label: {
            HStack(spacing: 16) {
                Image(systemName: icon)
                    .font(.system(size: 19, weight: .medium))
                    .frame(width: 26)
                Text(title)
                    .themeFont(size: 17, weight: .medium)
                Spacer(minLength: 0)
            }
            .foregroundStyle(.primary)
            .frame(height: 46)
        }
        .buttonStyle(DrawerRowStyle(selected: false, flashed: flashed == id))
    }

    /// Across every scout: finished work waiting on a look from you.
    private var projectsWaiting: Int {
        client.projects.reduce(0) { $0 + ScoutWords.reviews(client.threadCounts($1)) }
    }

    private func sectionTitle(_ title: String) -> some View {
        Text(title)
            .themeFont(size: 17, weight: .semibold)
            .padding(.top, 22)
            .padding(.bottom, 4)
            .padding(.horizontal, 12)
            .accessibilityAddTraits(.isHeader)
    }

    private func dismissSearch() {
        searchFocused = false
        query = ""
        searchVisible = false
    }

    private var searchField: some View {
        HStack(spacing: 8) {
            HStack(spacing: 8) {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField("Search chats", text: $query)
                    .themeFont(.body)
                    .focused($searchFocused)
                    .submitLabel(.search)
                    .autocorrectionDisabled()
                    .textInputAutocapitalization(.never)
                    .accessibilityIdentifier("searchChats")
                if !query.isEmpty {
                    Button { query = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary) }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Clear search")
                }
            }
            .padding(.horizontal, 12)
            .frame(height: 38)
            .background(Color.primary.opacity(0.06), in: RoundedRectangle(cornerRadius: 12))
            Button("Cancel") { dismissSearch() }
                .themeFont(.body)
                .buttonStyle(.plain)
                .accessibilityIdentifier("cancelChatSearch")
        }
        .padding(.horizontal, 4)
    }

    private var searchFilters: some View {
        let models = Set(listed.map(\.model) + Array(sessionModels.values) + hits.compactMap(\.hit.model))
            .filter { !$0.isEmpty }.sorted { $0.localizedCaseInsensitiveCompare($1) == .orderedAscending }
        return HStack(spacing: 8) {
            // Which computers to look on: nothing is switched to by it.
            if client.hasOtherMachines {
                Menu {
                    Picker("Computer", selection: $searchOn) {
                        Text("All computers").tag(UUID?.none)
                        ForEach(client.savedConnections) { computer in Text(computer.name).tag(UUID?.some(computer.id)) }
                    }
                } label: {
                    Label(client.savedConnections.first { $0.id == searchOn }?.name ?? "All computers", systemImage: "desktopcomputer")
                        .lineLimit(1)
                }
                .accessibilityIdentifier("searchComputer")
            }
            Menu {
                Button("All models") { searchModel = "" }
                ForEach(models, id: \.self) { model in
                    Button {
                        searchModel = model
                    } label: {
                        if model == searchModel { Label(model, systemImage: "checkmark") }
                        else { Text(model) }
                    }
                }
            } label: {
                Label(searchModel.isEmpty ? "All models" : searchModel, systemImage: "slider.horizontal.3")
                    .lineLimit(1)
            }
            .accessibilityIdentifier("searchModel")
        }
        .themeFont(.footnote)
        .buttonStyle(.bordered)
        .padding(.horizontal, 4)
    }

    /// One chat found by what was said in it: its name, and the line that matched with the words picked out.
    private func hitRow(_ found: FoundHit) -> some View {
        let hit = found.hit
        let here = found.machine == client.currentConnection?.id
        let scout = here ? client.projects.first { $0.chat == hit.chat } : nil
        let titled = here ? client.chats.first { $0.id == hit.chat }?.title : nil
        let name = scout?.name ?? titled.flatMap { $0.isEmpty ? nil : $0 } ?? (hit.title.isEmpty ? "Chat" : hit.title)
        let machine = client.hasOtherMachines ? client.savedConnections.first { $0.id == found.machine }?.name : nil
        let whose = hit.role == "title" ? "Conversation title" : hit.role == "user" ? "You" : hit.role == "assistant" ? "Vision" : "Note"
        return Button {
            flash("hit:" + found.id) { openHit(found) }
        } label: {
            VStack(alignment: .leading, spacing: 3) {
                Text(name).themeFont(size: 17).foregroundStyle(.primary).lineLimit(1)
                if hit.role != "title" {
                    Text(marked(hit.snippet)).themeFont(.footnote).foregroundStyle(.secondary).lineLimit(2)
                }
                Text([whose, machine].compactMap { $0 }.joined(separator: " · "))
                    .themeFont(.footnote).foregroundStyle(.secondary).lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .contentShape(Rectangle())
        }
        .buttonStyle(DrawerRowStyle(selected: false, flashed: flashed == "hit:" + found.id))
        .accessibilityLabel([name, hit.snippet, machine.map { "on \($0)" } ?? ""].filter { !$0.isEmpty }.joined(separator: ", "))
        .listRowInsets(EdgeInsets(top: 1, leading: 12, bottom: 1, trailing: 12))
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
    }

    /// The snippet with every searched word in bold and the accent colour.
    private func marked(_ text: String) -> AttributedString {
        var out = AttributedString(text)
        let lower = text.lowercased()
        for word in query.lowercased().split(separator: " ").map(String.init) where !word.isEmpty {
            var from = lower.startIndex
            while let r = lower.range(of: word, range: from..<lower.endIndex) {
                if let a = AttributedString.Index(r.lowerBound, within: out), let b = AttributedString.Index(r.upperBound, within: out) {
                    out[a..<b].inlinePresentationIntent = .stronglyEmphasized
                    out[a..<b].foregroundColor = theme.accent ?? Color.accentColor
                }
                from = r.upperBound
            }
        }
        return out
    }

    private func openHit(_ found: FoundHit) {
        client.open(found: found, words: query.trimmingCharacters(in: .whitespaces))
        DispatchQueue.main.async { close() }
    }

    private func open(_ chat: ChatInfo) {
        // The new transcript lands a tick before the drawer moves: inside the drawer's animated transaction
        // every bubble faded and slid in with it. The transcripts cross-fade (ChatView animates that swap, and
        // keeps the bubbles inside still).
        client.select(chat: chat.id)
        DispatchQueue.main.async { close() }
    }

    private func closeChat(_ id: String) {
        withAnimation(.smooth(duration: 0.4)) { _ = closed.insert(id) }
        client.close(chat: id)
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(10))
            guard closed.contains(id), client.chats.contains(where: { $0.id == id }) else { return }
            withAnimation(.snappy(duration: 0.35)) {
                closed.remove(id)
                if fading == id { fading = nil }
            }
        }
    }

    /// Lights the row, lets that frame draw, runs the action, then fades the light out.
    private func flash(_ id: String, then action: @escaping () -> Void) {
        flashed = id
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(80))
            action()
            try? await Task.sleep(for: .milliseconds(150))
            withAnimation(.easeOut(duration: 0.3)) {
                if flashed == id { flashed = nil }
            }
        }
    }

    private var bottomBar: some View {
        HStack {
            Button {
                client.startNewChatWhereItCan()
                close()
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: "square.and.pencil").font(.system(size: 17, weight: .semibold))
                    Text("Chat").themeFont(size: 17, weight: .semibold)
                }
                .foregroundStyle(theme.backdrop ? Color.white : Color(.systemBackground))
                .padding(.horizontal, 20)
                .frame(height: 48)
                .background {
                    if theme.backdrop {
                        Capsule().fill(LinearGradient(colors: [theme.accent ?? .accentColor, .adaptive(light: "#5B8CFF", dark: "#6E9BFF")],
                                                      startPoint: .topLeading, endPoint: .bottomTrailing))
                    } else {
                        Capsule().fill(Color.primary)
                    }
                }
                .shadow(color: (theme.backdrop ? (theme.accent ?? .accentColor) : .black).opacity(theme.backdrop ? 0.35 : 0.18), radius: 10, y: 4)
            }
            .buttonStyle(PressScaleStyle())
            .disabled(!canStart)
            .opacity(canStart ? 1 : 0.5)
            .accessibilityLabel("New chat")
            Spacer()
            Button { sheet = .settings } label: {
                Image(systemName: "gearshape")
                    .font(.system(size: 19, weight: .medium))
                    .foregroundStyle(.primary)
                    // The glass button pads this out to the Chat pill's 48 pt (before iOS 26 the label does).
                    .frame(width: 34, height: 34)
                    .padding(gearPadding)
                    // Glass isn't hit-testable, so without this only the glyph itself takes the tap.
                    .contentShape(Circle())
            }
            .drawerGlassButton()
            .accessibilityLabel("Settings")
        }
        .padding(.horizontal, 16)
        .padding(.bottom, 6)
    }

    /// Away from the computer in use a new chat starts on another that is on, or runs on the phone, if it has a model.
    private var canStart: Bool {
        client.connection == .online || PhoneModels.shared.anyReady
            || client.spareComputer.map { $0.id != client.currentConnection?.id } ?? false
    }

    /// Pre-iOS 26 has no glass button to pad the gear's glyph out: its label carries the 7 pt itself, so the
    /// material circle and the tap stay 48 pt.
    private var gearPadding: CGFloat {
        if #available(iOS 26.0, *) { 0 } else { 7 }
    }

    private func row(_ chat: ChatInfo) -> some View {
        let machine = computer(of: chat).flatMap { id in client.savedConnections.first { $0.id == id } }
        // Its computer is off: the line under it says so, and nothing else of it is news.
        let off = isAway(chat) ? machine : nil
        return HStack(spacing: 10) {
            if chat.waiting, off == nil {
                Circle()
                    .fill(Color.purple)
                    .frame(width: 8, height: 8)
            }
            VStack(alignment: .leading, spacing: 2) {
                // The time sits up beside the title, as in Messages: the line under it then has room for the
                // computer and the model.
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(chat.title.isEmpty ? "New chat" : chat.title)
                        .themeFont(size: 17)
                        .foregroundStyle(off == nil ? AnyShapeStyle(.primary) : AnyShapeStyle(.secondary))
                        .lineLimit(1)
                        .truncationMode(.tail)
                    Spacer(minLength: 0)
                    // A running chat shows a dot where the time goes, not a word.
                    if chat.busy && !chat.waiting, off == nil {
                        Circle()
                            .fill(Color.orange)
                            .frame(width: 8, height: 8)
                            .accessibilityLabel("Working")
                    } else {
                        Text(off == nil ? status(chat) : ago(chat))
                            .themeFont(.caption)
                            .foregroundStyle(chat.waiting && off == nil ? AnyShapeStyle(Color.purple) : AnyShapeStyle(.tertiary))
                            .lineLimit(1)
                            .fixedSize()
                    }
                }
                HStack(spacing: 5) {
                    if let off {
                        Image(systemName: client.symbol(of: off)).imageScale(.small)
                        Text(ComputerWords.away(off.name, client.reach(of: off.id))).truncationMode(.tail)
                    } else {
                        about(chat, on: machine)
                    }
                }
                .themeFont(.footnote)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            }
            Spacer(minLength: 0)
        }
        .frame(height: 52)
        .contentShape(Rectangle())
    }

    /// The line under a chat's title: where it runs, on which computer, model and folder.
    @ViewBuilder private func about(_ chat: ChatInfo, on machine: SavedConnection?) -> some View {
        if chat.isTerminal {
            Image(systemName: "terminal").imageScale(.small)
        } else if chat.source == "phone" {
            Image(systemName: "iphone").imageScale(.small)
                .accessibilityLabel("On this iPhone")
        }
        // With more than one computer paired, every row says which computer it's on first; the model
        // and effort follow, and give way first when the line runs short.
        if client.hasOtherMachines {
            if chat.source == "phone" {
                Text("iPhone")
            } else {
                if !chat.isTerminal { Image(systemName: machine.map(client.symbol) ?? "desktopcomputer").imageScale(.small) }
                Text(machine?.name ?? "This computer")
                    .truncationMode(.tail)
                    .layoutPriority(-1)
            }
            if !chat.model.isEmpty { Text("·") }
        }
        if !chat.model.isEmpty {
            Text(chat.model + (chat.effort.isEmpty ? "" : " " + ModelPickerState.effortTitle(chat.effort)))
                .truncationMode(.tail)
                .layoutPriority(-2)
        }
        // The folder it works in, last: the first to give way when the line runs short.
        if let folder = Self.folderName(chat.folder) {
            if !chat.model.isEmpty || client.hasOtherMachines { Text("·") }
            Image(systemName: "folder").imageScale(.small)
            Text(folder)
                .truncationMode(.tail)
                .layoutPriority(-3)
        }
    }

    /// The chat's folder by its own name ("~" for home); nil when the server doesn't say.
    static func folderName(_ folder: String) -> String? {
        let parts = folder.split(whereSeparator: { $0 == "/" || $0 == "\\" })
        guard !folder.isEmpty else { return nil }
        return parts.last.map(String.init) ?? folder
    }

    private func status(_ chat: ChatInfo) -> String {
        if chat.waiting { return "needs you" }
        if chat.busy { return "working…" }
        return ago(chat)
    }

    private func ago(_ chat: ChatInfo) -> String {
        guard chat.updated > 0 else { return "" }
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .abbreviated
        return f.localizedString(for: Date(timeIntervalSince1970: chat.updated), relativeTo: Date())
    }
}

/// The mark at the end of a scout's row: how much there is to review, or a dot for a question waiting on you
/// (purple, as a chat's), work under way (orange, as a chat's) or something that failed (red).
private enum ScoutMark {
    case none, working, asking, failed
    case reviews(Int)
}

/// UIKit's context menu, laid over a drawer row: SwiftUI's own has no way to act on a tap on the preview.
/// A SwiftUI button under it never sees the touch, so this view takes the row's plain tap as well.
/// A terminal chat closes by quitting that terminal (the server relays /quit). Close keeps the menu up for a
/// beat so the card is told to fade where it is rather than fly back into a row that's about to go; the row
/// folds away as it fades.
private struct ChatRowMenu: UIViewRepresentable {
    let client: VisionClient
    let chat: ChatInfo
    let tap: () -> Void
    let open: () -> Void
    let closing: () -> Void
    let close: () -> Void
    /// Continue on another paired computer (the drawer shows that computer's folder picker).
    var continueOn: (SavedConnection) -> Void = { _ in }
    /// Nil: a chat that can't be renamed from here (another computer's).
    var rename: (() -> Void)? = nil

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeUIView(context: Context) -> UIView {
        let view = UIView()
        let interaction = UIContextMenuInteraction(delegate: context.coordinator)
        context.coordinator.interaction = interaction
        view.addInteraction(interaction)
        view.addGestureRecognizer(UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.tapped)))
        return view
    }

    func updateUIView(_ view: UIView, context: Context) {
        context.coordinator.row = self
    }

    final class Coordinator: NSObject, UIContextMenuInteractionDelegate {
        var row: ChatRowMenu?
        weak var interaction: UIContextMenuInteraction?
        /// Set by Close: the card fades out in place while the row folds away.
        private var closing = false
        /// What to do once the menu has gone (Continue on…'s folder picker: a sheet can't come up under it).
        private var after: (() -> Void)?

        @objc func tapped() { row?.tap() }

        private func startClose() {
            guard !closing else { return }
            closing = true
            row?.closing()
            interaction?.dismissMenu()
        }

        func contextMenuInteraction(_ interaction: UIContextMenuInteraction,
                                    willEndFor configuration: UIContextMenuConfiguration,
                                    animator: UIContextMenuInteractionAnimating?) {
            if let after {
                self.after = nil
                if let animator { animator.addCompletion(after) } else { DispatchQueue.main.async(execute: after) }
                return
            }
            guard closing else { return }
            // The row folds while the card fades, not after it: waiting left a gap that then snapped shut.
            // A tick's wait lets UIKit take the (nil) dismissal target before the row starts to go.
            DispatchQueue.main.async { [weak self] in
                guard let self, self.closing else { return }
                self.closing = false
                self.row?.close()
            }
        }

        func contextMenuInteraction(_ interaction: UIContextMenuInteraction,
                                    configurationForMenuAtLocation location: CGPoint) -> UIContextMenuConfiguration? {
            guard let row else { return nil }
            return UIContextMenuConfiguration(identifier: nil) {
                let host = UIHostingController(rootView: ChatPreview(client: row.client, chat: row.chat))
                host.preferredContentSize = ChatPreview.size
                return host
            } actionProvider: { _ in
                let quit = row.chat.isTerminal
                let pinned = row.chat.pinned
                // Carry it on on another computer: offered when this one can send it and there is somewhere to go.
                let targets = row.chat.source == "phone" || row.chat.isElsewhere || !row.client.canContinue
                    ? [] : row.client.otherMachines
                let elsewhere: [UIMenuElement] = targets.isEmpty ? [] : [
                    UIMenu(title: "Continue on", image: UIImage(systemName: "arrow.right.to.line"), children: targets.map { target in
                        UIAction(title: target.name, image: UIImage(systemName: row.client.symbol(of: target)),
                                 attributes: row.client.reach(of: target.id).isAway ? [.disabled] : []) { [weak self] _ in
                            self?.after = { row.continueOn(target) }
                        }
                    }),
                ]
                let rename: [UIMenuElement] = row.rename.map { rename in
                    [UIAction(title: "Rename", image: UIImage(systemName: "pencil")) { [weak self] _ in self?.after = rename }]
                } ?? []
                return UIMenu(children: elsewhere + rename + [
                    UIAction(title: pinned ? "Unpin" : "Pin", image: UIImage(systemName: pinned ? "pin.slash" : "pin")) { _ in
                        if row.chat.isElsewhere { row.client.setPinned(elsewhere: row.chat, !pinned) }
                        else { row.client.setPinned(row.chat.id, !pinned) }
                    },
                    UIAction(title: quit ? "Quit" : "Close", image: UIImage(systemName: quit ? "power" : "xmark"),
                             attributes: [.destructive, .keepsMenuPresented]) { [weak self] _ in
                        self?.startClose()
                    },
                ])
            }
        }

        // What lifts while the finger is held: the row itself (its list cell, cut to the row's rounded shape) on a
        // soft grey, not this clear view on UIKit's default white.
        func contextMenuInteraction(_ interaction: UIContextMenuInteraction,
                                    configuration: UIContextMenuConfiguration,
                                    highlightPreviewForItemWithIdentifier identifier: NSCopying) -> UITargetedPreview? {
            lifted(interaction)
        }

        func contextMenuInteraction(_ interaction: UIContextMenuInteraction,
                                    configuration: UIContextMenuConfiguration,
                                    dismissalPreviewForItemWithIdentifier identifier: NSCopying) -> UITargetedPreview? {
            // nil: the card fades where it stands instead of morphing back into the row.
            closing ? nil : lifted(interaction)
        }

        private func lifted(_ interaction: UIContextMenuInteraction) -> UITargetedPreview? {
            guard let view = interaction.view, view.window != nil else { return nil }
            var cell: UIView? = view.superview
            while let c = cell, !(c is UICollectionViewCell) { cell = c.superview }
            let target = cell ?? view
            let parameters = UIPreviewParameters()
            parameters.backgroundColor = .secondarySystemBackground
            parameters.visiblePath = UIBezierPath(roundedRect: view.convert(view.bounds, to: target), cornerRadius: 14)
            return UITargetedPreview(view: target, parameters: parameters)
        }

        func contextMenuInteraction(_ interaction: UIContextMenuInteraction,
                                    willPerformPreviewActionForMenuWith configuration: UIContextMenuConfiguration,
                                    animator: UIContextMenuInteractionCommitAnimating) {
            guard let row else { return }
            animator.preferredCommitStyle = .dismiss
            animator.addCompletion { row.open() }
        }
    }
}

/// The card a long-pressed chat lifts into: the time it last moved, then its last two exchanges from
/// the top of a turn, cut off at the bottom. A chat whose transcript isn't on the phone yet is fetched.
private struct ChatPreview: View {
    static let size = CGSize(width: 340, height: 420)

    @ObservedObject var client: VisionClient
    let chat: ChatInfo
    @Environment(\.theme) private var theme

    private var turns: [Message] {
        let all = ((chat.isElsewhere ? client.otherTranscripts : client.transcripts)[chat.id] ?? []).filter { $0.role != .note && !$0.trimmedText.isEmpty }
        let users = all.indices.filter { all[$0].role == .user }
        return Array(all[(users.suffix(2).first ?? all.startIndex)...])
    }

    var body: some View {
        VStack(spacing: 14) {
            if chat.updated > 0 {
                Text(Date(timeIntervalSince1970: chat.updated).formatted(.dateTime.weekday(.wide).hour().minute()))
                    .themeFont(.caption, weight: .medium)
                    .foregroundStyle(.secondary)
            }
            if turns.isEmpty {
                Text("No messages yet")
                    .themeFont(.body)
                    .foregroundStyle(.secondary)
                    .padding(.top, 40)
            }
            ForEach(turns) { turn in
                if turn.role == .user {
                    Text(turn.trimmedText)
                        .themeFont(size: 16)
                        .lineLimit(6)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 9)
                        .background(RoundedRectangle(cornerRadius: 18, style: .continuous).fill(Color(.secondarySystemBackground)))
                        .frame(maxWidth: 260, alignment: .trailing)
                        .frame(maxWidth: .infinity, alignment: .trailing)
                } else {
                    Text(inline(turn.trimmedText))
                        .themeFont(size: 16)
                        .lineLimit(14)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .padding(16)
        .frame(width: Self.size.width, height: Self.size.height, alignment: .top)
        .clipped()
        .background(theme.backgroundColor)
        .task {
            // Another computer's chat is read from there each time: the phone keeps nothing of it.
            if chat.isElsewhere { await client.fetchOtherHistory(chat) }
            else if client.transcripts[chat.id] == nil { await client.fetchHistory(chat: chat.id) }
        }
    }

    private func inline(_ text: String) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        return (try? AttributedString(markdown: text, options: options)) ?? AttributedString(text)
    }
}

/// Drawer rows: plain text on the panel, a soft rounded highlight for the chat on screen and while pressed.
private struct DrawerRowStyle: ButtonStyle {
    let selected: Bool
    var flashed = false

    func makeBody(configuration: Configuration) -> some View {
        DrawerRow(configuration: configuration, selected: selected, flashed: flashed)
    }
}

/// The row itself, so it can read the theme: Panes lights the chosen row in the accent, ringed.
private struct DrawerRow: View {
    let configuration: ButtonStyleConfiguration
    let selected: Bool
    let flashed: Bool
    @Environment(\.theme) private var theme

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 14, style: .continuous)
        let accent = theme.accent ?? .accentColor
        configuration.label
            .padding(.horizontal, 12)
            .background(
                shape.fill(theme.backdrop && selected && !(configuration.isPressed || flashed)
                           ? accent.opacity(0.16)
                           : Color(.label).opacity(configuration.isPressed || flashed ? 0.1 : selected ? 0.06 : 0))
            )
            .overlay { if theme.backdrop && selected { shape.strokeBorder(accent.opacity(0.35), lineWidth: 1) } }
            // The whole row takes the tap, not just the icon and text (a clear fill isn't hit-tested).
            .contentShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
            // Light up at once on touch, fade out slowly so even a quick tap shows.
            .animation(configuration.isPressed ? nil : .easeOut(duration: 0.3), value: configuration.isPressed)
    }
}

struct PressScaleStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.94 : 1)
            .animation(.spring(duration: 0.2, bounce: 0.3), value: configuration.isPressed)
    }
}

extension View {
    /// The system's glass button: it swells under the finger like interactive glass and still fires on every
    /// tap. Interactive glass on a plain Button's label ran its own press recogniser, which often took the tap.
    @ViewBuilder func drawerGlassButton() -> some View {
        if #available(iOS 26.0, *) {
            buttonStyle(.glass).buttonBorderShape(.circle)
        } else {
            buttonStyle(PressScaleStyle())
                .background(Circle().fill(.regularMaterial))
                .shadow(color: .black.opacity(0.12), radius: 8, y: 3)
        }
    }
}

/// Where a new chat should work: the recent folders first, then the machine's folders to walk through.
/// A tap on a recent one starts the chat there; a tap on a folder opens it, and the button at the
/// bottom starts the chat in the folder being shown.
struct FolderPickerView: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.dismiss) private var dismiss
    var title = "New chat in a folder"
    var pickLabel = "Start chat here"
    /// Where the folders come from: the computer in use unless given (another paired one, for Continue on…).
    var fetch: ((String) async throws -> FolderListing)? = nil
    /// A new chat with several computers paired: they are offered along the top, and a folder picked on another one
    /// starts the chat there. Nil: folders of the one computer only.
    var onPickOn: ((SavedConnection, String) -> Void)? = nil
    let onPick: (String) -> Void
    /// The computer whose folders are shown, when `onPickOn` offers a choice.
    @State private var target: SavedConnection?
    @State private var listing: FolderListing?
    @State private var recent: [FolderListing.Place] = []
    @State private var error: String?

    var body: some View {
        NavigationStack {
            // The computers above a plain scroll of rows. A pinned inset (or a list row) left a large empty band
            // under the title in this sheet: the scroll took the bar's height again on top of it.
            VStack(spacing: 0) {
            if choosesComputer { computers.padding(.top, 4).padding(.bottom, 6) }
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    if !recent.isEmpty {
                        VStack(alignment: .leading, spacing: 4) {
                            sectionHeader("Recent")
                            rows(recent) { place in
                                Button { pick(place.path) } label: {
                                    PlaceRow(symbol: "clock", name: Self.name(of: place.label),
                                             detail: Self.parent(of: place.label))
                                        .frame(maxWidth: .infinity, alignment: .leading)
                                        .contentShape(Rectangle())
                                }
                                .buttonStyle(PlaceButtonStyle())
                                .accessibilityLabel(place.label)
                            }
                        }
                    }
                    if let listing {
                        VStack(alignment: .leading, spacing: 4) {
                            browseHeader(listing)
                            rows(listing.folders) { folder in
                                Button { open(folder.path) } label: {
                                    HStack(spacing: 0) {
                                        PlaceRow(symbol: "folder.fill", name: folder.name, detail: nil)
                                        Spacer(minLength: 8)
                                        Image(systemName: "chevron.right")
                                            .font(.system(size: 13, weight: .semibold))
                                            .foregroundStyle(.tertiary)
                                            .accessibilityHidden(true)
                                    }
                                    .contentShape(Rectangle())
                                }
                                .buttonStyle(PlaceButtonStyle())
                            }
                            if listing.folders.isEmpty {
                                Text("No folders in here")
                                    .themeFont(.subheadline)
                                    .foregroundStyle(.secondary)
                                    .frame(maxWidth: .infinity)
                                    .padding(.vertical, 16)
                            }
                            if let more = listing.more, more > 0 {
                                Text("and \(more) more").themeFont(.subheadline).foregroundStyle(.secondary).padding(.top, 6)
                            }
                        }
                    } else if let error {
                        ContentUnavailableView("Can't see the folders", systemImage: "folder.badge.questionmark",
                                               description: Text(error))
                    } else {
                        HStack { Spacer(); ProgressView(); Spacer() }
                            .padding(.vertical, 24)
                    }
                }
                .padding(.horizontal, 22)
                .padding(.top, choosesComputer ? 8 : 4)
            }
            .contentMargins(.bottom, 96, for: .scrollContent)
            }
            .themeFont(.body)
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("Cancel") { dismiss() } }
            }
            .overlay(alignment: .bottom) {
                if let listing { startButton(listing) }
            }
            .animation(.snappy(duration: 0.25), value: listing?.path)
            .task {
                if target == nil { target = client.currentConnection }
                open("")
            }
        }
        .presentationBackground(Color(.secondarySystemBackground))   // solid: the glass let the chat wash it out
    }

    /// Rows with a hairline between each, inset to the text like a list's.
    private func rows<Item: Identifiable, Row: View>(_ items: [Item], @ViewBuilder row: @escaping (Item) -> Row) -> some View {
        VStack(spacing: 0) {
            ForEach(Array(items.enumerated()), id: \.element.id) { i, item in
                if i > 0 { Divider().padding(.leading, 36) }
                row(item).padding(.vertical, 9)
            }
        }
    }

    private var choosesComputer: Bool { onPickOn != nil && client.hasOtherMachines }

    private func sectionHeader(_ text: String) -> some View {
        Text(text)
            .themeFont(.footnote, weight: .semibold)
            .foregroundStyle(.secondary)
            .textCase(nil)
    }

    /// Where the browse list is: a back chevron to the folder above, then this folder's name over its path.
    private func browseHeader(_ listing: FolderListing) -> some View {
        HStack(spacing: 6) {
            if !listing.parent.isEmpty {
                Button { open(listing.parent) } label: {
                    Image(systemName: "chevron.left")
                        .font(.system(size: 15, weight: .semibold))
                        .frame(width: 22, height: 28)
                        .contentShape(Rectangle())
                }
                .foregroundStyle(.tint)
                .accessibilityLabel("Up one level")
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(Self.name(of: listing.label))
                    .themeFont(.subheadline, weight: .semibold)
                    .foregroundStyle(.primary)
                if !Self.parent(of: listing.label).isEmpty {
                    Text(listing.label)
                        .themeFont(.caption)
                        .foregroundStyle(.secondary)
                        .truncationMode(.head)
                }
            }
            .lineLimit(1)
        }
        .textCase(nil)
        .padding(.bottom, 2)
    }

    /// The button that starts the chat, naming the folder it starts in, over a fade so the list slides under it cleanly.
    private func startButton(_ listing: FolderListing) -> some View {
        Button { pick(listing.path) } label: {
            VStack(spacing: 1) {
                Text(pickLabel).themeFont(.body, weight: .semibold)
                Text("in \(Self.name(of: listing.label))")
                    .themeFont(.caption)
                    .opacity(0.8)
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 10)
            .foregroundStyle(.white)
            .background(Color.accentColor, in: Capsule())
            .contentTransition(.opacity)
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 20)
        .padding(.top, 28)
        .padding(.bottom, 8)
        .background {
            LinearGradient(stops: [.init(color: Color(.secondarySystemBackground).opacity(0), location: 0),
                                   .init(color: Color(.secondarySystemBackground), location: 0.45)],
                           startPoint: .top, endPoint: .bottom)
                .ignoresSafeArea()
                .allowsHitTesting(false)
        }
        .accessibilityLabel(pickLabel)
        .accessibilityHint("Picks \(listing.label)")
    }

    /// The paired computers, as a row of chips: the one whose folders are shown filled in the accent.
    private var computers: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(client.savedConnections) { saved in
                    let on = saved.id == target?.id
                    let away = client.reach(of: saved.id).isAway
                    Button {
                        guard !on else { return }
                        target = saved
                        listing = nil
                        recent = []
                        error = nil
                        open("")
                    } label: {
                        HStack(spacing: 7) {
                            Image(systemName: client.symbol(of: saved))
                                .font(.system(size: 14, weight: .semibold))
                            Text(Self.shortName(saved.name)).themeFont(.subheadline, weight: .semibold).lineLimit(1)
                            if away {
                                Circle().fill(.orange).frame(width: 6, height: 6)
                            }
                        }
                        .padding(.horizontal, 13)
                        .padding(.vertical, 8)
                        .foregroundStyle(on ? Color.white : Color.primary)
                        .background(on ? AnyShapeStyle(Color.accentColor) : AnyShapeStyle(Color(.tertiarySystemFill)),
                                    in: Capsule())
                        .contentShape(Capsule())
                    }
                    .buttonStyle(.plain)
                    .opacity(away && !on ? 0.55 : 1)
                    .accessibilityAddTraits(on ? .isSelected : [])
                    .accessibilityHint(away ? "\(saved.name) isn't answering" : "Shows \(saved.name)'s folders")
                }
            }
            .padding(.horizontal, 20)
            .animation(.snappy(duration: 0.2), value: target?.id)
        }
        .sensoryFeedback(.selection, trigger: target?.id)
    }

    /// A computer's name as a chip shows it: Windows' made-up "DESKTOP-2OE17TV" is just "Desktop",
    /// "doms-Mac-mini.local" is "doms Mac mini".
    static func shortName(_ name: String) -> String {
        var n = name
        if n.hasSuffix(".local") { n = String(n.dropLast(6)) }
        for (prefix, word) in [("DESKTOP-", "Desktop"), ("LAPTOP-", "Laptop")] where n.uppercased().hasPrefix(prefix) {
            let tail = n.dropFirst(prefix.count)
            if tail.count >= 6, tail.allSatisfy({ $0.isUppercase || $0.isNumber }) { return word }
        }
        return n.replacingOccurrences(of: "-", with: " ")
    }

    /// The last part of a path as shown ("~\src\vision" → "vision"; "~" → "Home"; "C:\" → "C:").
    static func name(of label: String) -> String {
        if label == "~" { return "Home" }
        let parts = label.split(whereSeparator: { $0 == "/" || $0 == "\\" })
        return parts.last.map(String.init) ?? label
    }

    /// The path above that last part ("~\src\vision" → "~\src"), or "" at the top.
    static func parent(of label: String) -> String {
        guard label != "~", let cut = label.dropLast().lastIndex(where: { $0 == "/" || $0 == "\\" }) else { return "" }
        let head = String(label[..<cut])
        return head.isEmpty ? String(label[...cut]) : head
    }

    private func pick(_ path: String) {
        if let onPickOn, let target, target.id != client.currentConnection?.id || client.onPhone {
            onPickOn(target, path)
        } else {
            onPick(path)
        }
    }

    /// Show a folder ("" = where the picker starts). A folder that can't be read leaves the one shown.
    private func open(_ path: String) {
        let from = target
        Task {
            do {
                let next: FolderListing
                if let fetch {
                    next = try await fetch(path)
                } else if let from, from.id != client.currentConnection?.id {
                    next = try await client.fetchFolders(path: path, on: from.id)
                } else {
                    next = try await client.fetchFolders(path: path)
                }
                guard from?.id == target?.id else { return }   // another computer picked meanwhile
                if let places = next.recent { recent = places }
                listing = next
                error = nil
            } catch {
                guard from?.id == target?.id else { return }
                if listing == nil { self.error = SettingsView.explain(error) } else { client.toast = "Couldn't open that folder" }
            }
        }
    }
}


/// A folder in the picker: its glyph in a soft accent tile, the name, and where it is in smaller type underneath.
/// A folder row's press: the row dims a little, as a list row would highlight.
private struct PlaceButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .foregroundStyle(.primary)
            .opacity(configuration.isPressed ? 0.5 : 1)
    }
}

private struct PlaceRow: View {
    let symbol: String?
    let name: String
    let detail: String?

    var body: some View {
        HStack(spacing: 12) {
            if let symbol {
                Image(systemName: symbol)
                    .font(.system(size: 17, weight: .medium))
                    .foregroundStyle(.tint)
                    .frame(width: 24)
                    .accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(name).lineLimit(1)
                if let detail, !detail.isEmpty {
                    Text(detail)
                        .themeFont(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.head)
                }
            }
        }
        .padding(.vertical, 2)
    }
}
