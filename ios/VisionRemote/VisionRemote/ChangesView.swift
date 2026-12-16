import SwiftUI

/// What GET /chats/{id}/changes answers: before each turn of a chat in `vision serve` the machine records its folder
/// (a checkpoint, as the terminal's /diff), and each comes back with every file changed in the folder since.
struct ChatChanges: Decodable {
    struct Checkpoint: Decodable, Identifiable, Hashable {
        /// The checkpoint's tree: what POST …/rewind takes.
        var id: String
        var at: Double
        /// The message that started the turn.
        var text: String
        var files: [File]
        var truncated: Bool
        /// The machine couldn't read this one: shown on its row.
        var error: String

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            id = try c.decode(String.self, forKey: .id)
            at = (try? c.decodeIfPresent(Double.self, forKey: .at)) ?? 0
            text = (try? c.decodeIfPresent(String.self, forKey: .text)) ?? ""
            files = (try? c.decodeIfPresent([File].self, forKey: .files)) ?? []
            truncated = (try? c.decodeIfPresent(Bool.self, forKey: .truncated)) ?? false
            error = (try? c.decodeIfPresent(String.self, forKey: .error)) ?? ""
        }
        private enum Keys: String, CodingKey { case id, at, text, files, truncated, error }

        var added: Int { files.reduce(0) { $0 + $1.added } }
        var removed: Int { files.reduce(0) { $0 + $1.removed } }
    }

    struct File: Decodable, Identifiable, Hashable {
        var path: String
        var added: Int
        var removed: Int
        var hunks: [DiffHunk]
        var id: String { path }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            path = try c.decode(String.self, forKey: .path)
            added = (try? c.decodeIfPresent(Int.self, forKey: .added)) ?? 0
            removed = (try? c.decodeIfPresent(Int.self, forKey: .removed)) ?? 0
            hunks = (try? c.decodeIfPresent([DiffHunk].self, forKey: .hunks)) ?? []
        }
        private enum Keys: String, CodingKey { case path, added, removed, hunks }

        /// The hunks as numbered lines, a `nil` between hunks (as an edit's card draws them).
        var lines: [DiffLine?] {
            var row = ToolRow(id: path, at: 0)
            row.diff = hunks
            return row.diffLines
        }
    }

    var folder: String
    var enabled: Bool
    var busy: Bool
    var checkpoints: [Checkpoint]

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        folder = (try? c.decodeIfPresent(String.self, forKey: .folder)) ?? ""
        enabled = (try? c.decodeIfPresent(Bool.self, forKey: .enabled)) ?? true
        busy = (try? c.decodeIfPresent(Bool.self, forKey: .busy)) ?? false
        checkpoints = (try? c.decodeIfPresent([Checkpoint].self, forKey: .checkpoints)) ?? []
    }
    private enum Keys: String, CodingKey { case folder, enabled, busy, checkpoints }
}

/// The Changes sheet, from the chat's top bar: each message whose turn changed files in the chat's folder, newest
/// first, with the files and their +/− counts. A message opens to its files (a tap shows one's diff) and "Undo to
/// here", which after a yes puts the folder back as it was before that message (POST …/rewind). The folder as it was
/// just before an Undo becomes the newest checkpoint, so an Undo can be undone the same way. As the desktop's sheet.
struct ChangesView: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    @Environment(\.dismiss) private var dismiss
    let chatID: String
    let title: String

    @State private var data: ChatChanges?
    @State private var error: String?
    @State private var loading = false
    @State private var open: Set<String> = []
    @State private var confirming: ChatChanges.Checkpoint?
    @State private var undoing = ""
    @State private var refused: String?      // the machine's answer to the last Undo it turned down
    @State private var done: String?
    @State private var shownFile: ChatChanges.File?

    private var changed: [ChatChanges.Checkpoint] {
        (data?.checkpoints ?? []).filter { !$0.files.isEmpty || !$0.error.isEmpty }
    }

    var body: some View {
        NavigationStack {
            content
                .background(Color(.secondarySystemBackground))
                .navigationTitle("Changes")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        Button { Task { await load() } } label: {
                            if loading { ProgressView() } else { Image(systemName: "arrow.clockwise") }
                        }
                        .disabled(loading)
                        .accessibilityLabel("Refresh")
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        Button { dismiss() } label: { Image(systemName: "xmark") }
                            .accessibilityLabel("Close")
                    }
                }
        }
        .presentationBackground(Color(.secondarySystemBackground))
        .task { await load() }
        .sheet(item: $shownFile) { ChangedFileSheet(file: $0) }
        .confirmationDialog("Undo to here?", isPresented: Binding(get: { confirming != nil }, set: { if !$0 { confirming = nil } }),
                            titleVisibility: .visible, presenting: confirming) { cp in
            Button("Undo", role: .destructive) { Task { await undo(cp) } }
            Button("Cancel", role: .cancel) { confirming = nil }
        } message: { cp in
            Text("Put the files back as they were before “\(Self.short(cp.text))”? Everything changed since is undone.")
        }
    }

    @ViewBuilder private var content: some View {
        if data == nil, let error {
            ContentUnavailableView {
                Label("Couldn't load the changes", systemImage: "exclamationmark.circle")
            } description: {
                Text(error)
            } actions: {
                Button("Try again") { Task { await load() } }.buttonStyle(.bordered)
            }
        } else if let data, !data.enabled || changed.isEmpty {
            // No checkpoints (any folder, git or not) or none with changes since: nothing to show or undo yet.
            if !data.enabled {
                ContentUnavailableView("Checkpoints are off", systemImage: "info.circle",
                                       description: Text("Turn them on in Vision's settings (checkpoints) to see and undo what each reply changes."))
            } else {
                ContentUnavailableView("No changes yet", systemImage: "doc.text",
                                       description: Text("Once a reply changes files in this chat's folder, each message's changes show up here, with Undo."))
            }
        } else {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    header
                    if let refused { banner("exclamationmark.circle", refused, .red) }
                    if let done { banner("checkmark.circle", done, .green) }
                    if data?.busy == true { banner("clock", "Vision is replying: Undo is ready once it has finished.", .orange) }
                    if data == nil {
                        ProgressView().frame(maxWidth: .infinity).padding(.top, 40)
                    } else {
                        Text("Newest first. Each message shows what has changed in the folder since it was sent; Undo puts the files back as they were then.")
                            .themeFont(.caption)
                            .foregroundStyle(.secondary)
                        VStack(spacing: 0) {
                            ForEach(Array(changed.enumerated()), id: \.element.id) { i, cp in
                                if i > 0 { Divider().padding(.leading, 14) }
                                row(cp)
                            }
                        }
                        .background(theme.surfaceColor, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
            }
        }
    }

    /// The chat's title and its folder.
    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            if !title.isEmpty {
                Text(title).themeFont(.subheadline, weight: .semibold).lineLimit(1)
            }
            if let folder = data?.folder, !folder.isEmpty {
                Label(folder, systemImage: "folder")
                    .themeFont(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.head)
            }
        }
    }

    private func banner(_ glyph: String, _ text: String, _ tint: Color) -> some View {
        Label(text, systemImage: glyph)
            .themeFont(.footnote)
            .foregroundStyle(tint)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(10)
            .background(tint.opacity(0.12), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }

    /// A message: what was asked, when, and the files changed since (+/−); a tap opens its files and Undo.
    @ViewBuilder private func row(_ cp: ChatChanges.Checkpoint) -> some View {
        let isOpen = open.contains(cp.id)
        VStack(alignment: .leading, spacing: 0) {
            Button {
                withAnimation(.snappy(duration: 0.25)) {
                    if isOpen { open.remove(cp.id) } else { open.insert(cp.id) }
                }
            } label: {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Image(systemName: isOpen ? "chevron.down" : "chevron.right")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.secondary)
                        .frame(width: 12)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(cp.text.isEmpty ? "(no message)" : cp.text)
                            .themeFont(.subheadline, weight: .semibold)
                            .foregroundStyle(.primary)
                            .lineLimit(isOpen ? 4 : 2)
                            .multilineTextAlignment(.leading)
                        HStack(spacing: 6) {
                            if !cp.error.isEmpty && cp.files.isEmpty {
                                Text("Couldn't read this one").foregroundStyle(.red)
                            } else {
                                Text(cp.files.count == 1 ? "1 file" : "\(cp.files.count) files").foregroundStyle(.secondary)
                            }
                            if cp.added > 0 { Text("+\(cp.added)").foregroundStyle(Color.green) }
                            if cp.removed > 0 { Text("−\(cp.removed)").foregroundStyle(Color.red.opacity(0.9)) }
                            Spacer(minLength: 6)
                            Text(Self.when(cp.at)).foregroundStyle(.secondary)
                        }
                        .themeFont(.caption, digits: true)
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 11)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if isOpen { detail(cp) }
        }
    }

    /// An open message: its error, its files (a tap shows one's diff), and Undo.
    private func detail(_ cp: ChatChanges.Checkpoint) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if !cp.error.isEmpty {
                Text(cp.error).themeFont(.caption).foregroundStyle(.red)
            }
            if !cp.files.isEmpty {
                VStack(spacing: 0) {
                    ForEach(Array(cp.files.enumerated()), id: \.element.id) { i, file in
                        if i > 0 { Divider().padding(.leading, 12) }
                        Button { shownFile = file } label: { fileRow(file) }
                            .buttonStyle(.plain)
                    }
                }
                .background(theme.backgroundColor, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            }
            if cp.truncated {
                Text("Some of this diff was too long to send; the file list is whole.")
                    .themeFont(.caption)
                    .foregroundStyle(.secondary)
            }
            HStack {
                Spacer()
                Button(role: .destructive) {
                    refused = nil
                    done = nil
                    confirming = cp
                } label: {
                    if undoing == cp.id {
                        ProgressView().controlSize(.small)
                    } else {
                        Label("Undo to here", systemImage: "arrow.uturn.backward")
                    }
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
                .disabled(data?.busy == true || !undoing.isEmpty)
            }
        }
        .padding(.horizontal, 14)
        .padding(.bottom, 12)
    }

    private func fileRow(_ file: ChatChanges.File) -> some View {
        let name = (file.path as NSString).lastPathComponent
        let folder = (file.path as NSString).deletingLastPathComponent
        return HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 1) {
                Text(name)
                    .themeFont(.subheadline, weight: .medium)
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                    .truncationMode(.middle)
                if !folder.isEmpty {
                    Text(folder)
                        .themeFont(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.head)
                }
            }
            Spacer(minLength: 8)
            HStack(spacing: 6) {
                if file.added > 0 { Text("+\(file.added)").foregroundStyle(Color.green) }
                if file.removed > 0 { Text("−\(file.removed)").foregroundStyle(Color.red.opacity(0.9)) }
            }
            .themeFont(.footnote, weight: .medium, digits: true)
            Image(systemName: "chevron.right")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(.tertiary)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .frame(minHeight: 44)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    private func load() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        do {
            data = try await client.chatChanges(chat: chatID)
            error = nil
        } catch {
            self.error = Self.explain(error)
        }
    }

    private func undo(_ cp: ChatChanges.Checkpoint) async {
        confirming = nil
        undoing = cp.id
        refused = nil
        defer { undoing = "" }
        do {
            try await client.rewindChat(chat: chatID, checkpoint: cp.id)
            open.removeAll()
            done = "Files put back as they were before “\(Self.short(cp.text))”"
            undoing = ""
            await load()
        } catch {
            refused = Self.explain(error)
        }
    }

    /// A refusal's own words (409: still replying, a terminal chat), else the usual explanation.
    static func explain(_ error: Error) -> String {
        if case ClientError.http(_, let detail) = error, !detail.isEmpty { return detail }
        return SettingsView.explain(error)
    }

    static func short(_ text: String) -> String {
        let t = text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return t.count > 60 ? String(t.prefix(59)) + "…" : t
    }

    /// Time of day today, else the weekday and time within the week, else the date.
    static func when(_ at: Double) -> String {
        guard at > 0 else { return "" }
        let date = Date(timeIntervalSince1970: at)
        let time = date.formatted(date: .omitted, time: .shortened)
        if Calendar.current.isDateInToday(date) { return time }
        if Date().timeIntervalSince(date) < 6 * 86400 { return "\(date.formatted(.dateTime.weekday(.abbreviated))) \(time)" }
        return date.formatted(.dateTime.month(.abbreviated).day())
    }
}

/// One file's diff from the Changes sheet: numbered lines, added on green, removed on red, scrolling sideways.
private struct ChangedFileSheet: View {
    @Environment(\.theme) private var theme
    @Environment(\.dismiss) private var dismiss
    let file: ChatChanges.File

    var body: some View {
        let lines = file.lines
        let width = max(2, String(lines.compactMap { $0?.number }.max() ?? 0).count)
        NavigationStack {
            Group {
                if lines.isEmpty {
                    Text(file.added > 0 || file.removed > 0 ? "Too long to show." : "Binary or renamed file.")
                        .themeFont(.subheadline)
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ScrollView([.vertical, .horizontal]) {
                        LazyVStack(alignment: .leading, spacing: 0) {
                            ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                                if let line {
                                    row(line, width: width)
                                } else {
                                    Text("⋯")
                                        .foregroundStyle(.secondary)
                                        .padding(.horizontal, 12)
                                        .padding(.vertical, 4)
                                }
                            }
                        }
                        .font(.system(size: 12, design: .monospaced))
                        .padding(.vertical, 8)
                    }
                }
            }
            .background(theme.backgroundColor.ignoresSafeArea())
            .navigationTitle((file.path as NSString).lastPathComponent)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { dismiss() } label: { Image(systemName: "xmark") }
                        .accessibilityLabel("Done")
                }
            }
        }
    }

    private func row(_ line: DiffLine, width: Int) -> some View {
        let tint: Color = line.sign == "+" ? .green : line.sign == "-" ? .red : .clear
        return HStack(spacing: 8) {
            Text(line.number.map { "\($0)" } ?? "")
                .foregroundStyle(.secondary)
                .frame(width: CGFloat(width) * 7.5 + 4, alignment: .trailing)
            Text(line.sign == " " ? " " : String(line.sign))
                .foregroundStyle(tint)
                .frame(width: 10)
            Text(line.text.isEmpty ? " " : line.text)
                .foregroundStyle(line.sign == " " ? Color.primary.opacity(0.65) : Color.primary)
                .fixedSize()
            Spacer(minLength: 12)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 1)
        .frame(minWidth: UIScreen.main.bounds.width, alignment: .leading)
        .background(tint.opacity(0.13))
    }
}
