import SwiftUI

/// What GET /chats/{id}/changes?by=reply answers: the machine records a chat's folder before and after each reply (as
/// the terminal's /diff), and the files a reply's edit tools change outside it, so each row is what that one reply
/// changed; rows of kind "between" are what changed while no reply ran. A machine from before ?by=reply answers with
/// every file changed since each message (`byReply` false), and only the whole-folder Undo.
struct ChatChanges: Decodable {
    struct Checkpoint: Decodable, Identifiable, Hashable {
        /// What POST …/undo takes (and, from an older machine, what …/rewind takes).
        var id: String
        var at: Double
        /// The message that started the turn.
        var text: String
        var files: [File]
        var truncated: Bool
        /// The machine couldn't read this one: shown on its row.
        var error: String
        /// "reply"; "between" for what changed between replies (no Undo); "undo" or "rewind" for the record of one.
        var kind: String
        /// The tree POST …/rewind takes ("" when the folder can't be put back).
        var tree: String
        /// Everything changed since that message (from before ends were recorded), not what the reply changed.
        var since: Bool
        /// "Undo this reply" (…/undo) applies; `rewind`, "Undo everything since" (…/rewind).
        var undo: Bool
        var rewind: Bool

        var between: Bool { kind == "between" }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            id = try c.decode(String.self, forKey: .id)
            kind = (try? c.decodeIfPresent(String.self, forKey: .kind)) ?? "reply"
            tree = (try? c.decodeIfPresent(String.self, forKey: .tree)) ?? ""
            since = (try? c.decodeIfPresent(Bool.self, forKey: .since)) ?? false
            undo = (try? c.decodeIfPresent(Bool.self, forKey: .undo)) ?? false
            rewind = (try? c.decodeIfPresent(Bool.self, forKey: .rewind)) ?? false
            at = (try? c.decodeIfPresent(Double.self, forKey: .at)) ?? 0
            text = (try? c.decodeIfPresent(String.self, forKey: .text)) ?? ""
            files = (try? c.decodeIfPresent([File].self, forKey: .files)) ?? []
            truncated = (try? c.decodeIfPresent(Bool.self, forKey: .truncated)) ?? false
            error = (try? c.decodeIfPresent(String.self, forKey: .error)) ?? ""
        }
        private enum Keys: String, CodingKey { case id, at, text, files, truncated, error, kind, tree, since, undo, rewind }

        var added: Int { files.reduce(0) { $0 + $1.added } }
        var removed: Int { files.reduce(0) { $0 + $1.removed } }
    }

    struct File: Decodable, Identifiable, Hashable {
        var path: String
        var added: Int
        var removed: Int
        var hunks: [DiffHunk]
        /// A file outside the chat's folder, recorded from the edit tool that changed it.
        var outside: Bool
        var id: String { path }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            path = try c.decode(String.self, forKey: .path)
            added = (try? c.decodeIfPresent(Int.self, forKey: .added)) ?? 0
            removed = (try? c.decodeIfPresent(Int.self, forKey: .removed)) ?? 0
            hunks = (try? c.decodeIfPresent([DiffHunk].self, forKey: .hunks)) ?? []
            outside = (try? c.decodeIfPresent(Bool.self, forKey: .outside)) ?? false
        }
        private enum Keys: String, CodingKey { case path, added, removed, hunks, outside }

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
    var byReply: Bool
    var checkpoints: [Checkpoint]

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        folder = (try? c.decodeIfPresent(String.self, forKey: .folder)) ?? ""
        enabled = (try? c.decodeIfPresent(Bool.self, forKey: .enabled)) ?? true
        busy = (try? c.decodeIfPresent(Bool.self, forKey: .busy)) ?? false
        byReply = ((try? c.decodeIfPresent(String.self, forKey: .by)) ?? "") == "reply"
        checkpoints = (try? c.decodeIfPresent([Checkpoint].self, forKey: .checkpoints)) ?? []
        if !byReply {  // an older machine: each row is "since", rewound by its id
            for i in checkpoints.indices {
                checkpoints[i].tree = checkpoints[i].id
                checkpoints[i].rewind = true
                checkpoints[i].undo = false
            }
        }
    }
    private enum Keys: String, CodingKey { case folder, enabled, busy, checkpoints, by }
}

/// What POST /chats/{id}/undo answers: `ok` false when files changed since don't merge (`conflicts`), nothing touched.
struct UndoResult: Decodable {
    var ok: Bool
    var undone: [String]
    var conflicts: [String]

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        ok = (try? c.decodeIfPresent(Bool.self, forKey: .ok)) ?? true
        undone = (try? c.decodeIfPresent([String].self, forKey: .undone)) ?? []
        conflicts = (try? c.decodeIfPresent([String].self, forKey: .conflicts)) ?? []
    }
    private enum Keys: String, CodingKey { case ok, undone, conflicts }
}

/// The Changes sheet, from the chat's top bar: what each reply changed, newest first, with the files and their +/−
/// counts, and between replies what changed while none ran. A reply opens to its files (a tap shows one's diff) and two
/// Undos, each after a yes: "Undo this reply" takes back just its files, merging around later changes (POST …/undo;
/// files that don't merge are named, to skip or overwrite), and "Undo everything since" puts the whole folder back
/// (POST …/rewind). Either is kept as the newest row, so it can be undone the same way. As the desktop's sheet.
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
    @State private var confirming: ChatChanges.Checkpoint?       // "Undo everything since" waiting for a yes
    @State private var confirmingUndo: ChatChanges.Checkpoint?   // "Undo this reply" waiting for a yes
    @State private var clash: Clash?                             // files an Undo couldn't merge: skip or overwrite?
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
        .confirmationDialog(data?.byReply == true ? "Undo everything since?" : "Undo to here?",
                            isPresented: Binding(get: { confirming != nil }, set: { if !$0 { confirming = nil } }),
                            titleVisibility: .visible, presenting: confirming) { cp in
            Button("Undo", role: .destructive) { Task { await rewind(cp) } }
            Button("Cancel", role: .cancel) { confirming = nil }
        } message: { cp in
            Text("Put the whole folder back as it was before “\(Self.short(cp.text))”? Everything changed since is undone.")
        }
        .confirmationDialog("Undo this reply?", isPresented: Binding(get: { confirmingUndo != nil }, set: { if !$0 { confirmingUndo = nil } }),
                            titleVisibility: .visible, presenting: confirmingUndo) { cp in
            Button("Undo", role: .destructive) { Task { await undo(cp) } }
            Button("Cancel", role: .cancel) { confirmingUndo = nil }
        } message: { cp in
            Text("Take back what “\(Self.short(cp.text))” changed? Later changes stay.")
        }
        .alert(clash.map { $0.paths.count == 1 ? "This file changed since" : "These files changed since" } ?? "",
               isPresented: Binding(get: { clash != nil }, set: { if !$0 { clash = nil } }), presenting: clash) { c in
            Button("Skip them") { Task { await undo(c.checkpoint, mode: "skip") } }
            Button("Overwrite them", role: .destructive) { Task { await undo(c.checkpoint, mode: "force") } }
            Button("Cancel", role: .cancel) { clash = nil }
        } message: { c in
            let one = c.paths.count == 1
            Text("\(one ? "It" : "They") can't be merged with what the reply did: \(c.paths.joined(separator: ", ")). Skip \(one ? "it" : "them") and take back the rest, or overwrite \(one ? "it" : "them"), losing the later changes.")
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
                        Text(data?.byReply == true
                             ? "Newest first. Each reply shows what it changed; Undo takes back just that and keeps later changes."
                             : "Newest first. Each message shows what has changed in the folder since it was sent; Undo puts the files back as they were then.")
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
                            .italic(cp.between)
                            .foregroundStyle(cp.between ? .secondary : .primary)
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
                            if cp.between { tag("not from a reply") } else if cp.since { tag("everything since") }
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

    /// A small outlined word beside a row's figures.
    private func tag(_ words: String) -> some View {
        Text(words)
            .themeFont(.caption2)
            .foregroundStyle(.secondary)
            .lineLimit(1)
            .padding(.horizontal, 5)
            .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).stroke(Color.secondary.opacity(0.4), lineWidth: 1))
    }

    /// An open reply: its error, its files (a tap shows one's diff), and its Undos.
    private func detail(_ cp: ChatChanges.Checkpoint) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if cp.between {
                Text("Changed while no reply was running: by you, another app, or something a reply left running.")
                    .themeFont(.caption).foregroundStyle(.secondary)
            } else if cp.since {
                Text("From before Vision recorded where each reply ended: this is everything changed since that message.")
                    .themeFont(.caption).foregroundStyle(.secondary)
            }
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
            if cp.undo || cp.rewind {
                HStack(spacing: 8) {
                    Spacer()
                    if undoing == cp.id {
                        ProgressView().controlSize(.small)
                    } else {
                        if cp.rewind {
                            Button(role: data?.byReply == true ? nil : .destructive) {
                                refused = nil
                                done = nil
                                confirming = cp
                            } label: {
                                Label(data?.byReply == true ? "Everything since" : "Undo to here", systemImage: "arrow.counterclockwise")
                            }
                            .accessibilityLabel(data?.byReply == true ? "Undo everything since" : "Undo to here")
                        }
                        if cp.undo {
                            Button(role: .destructive) {
                                refused = nil
                                done = nil
                                confirmingUndo = cp
                            } label: {
                                Label("Undo this reply", systemImage: "arrow.uturn.backward")
                            }
                        }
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
                if file.outside { tag("outside") }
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

    /// Undo this reply; with `mode` once the user said what to do about files that don't merge.
    private func undo(_ cp: ChatChanges.Checkpoint, mode: String = "") async {
        confirmingUndo = nil
        clash = nil
        undoing = cp.id
        refused = nil
        defer { undoing = "" }
        do {
            let got = try await client.undoChat(chat: chatID, checkpoint: cp.id, mode: mode)
            if !got.ok {
                clash = Clash(checkpoint: cp, paths: got.conflicts)
                return
            }
            open.removeAll()
            done = got.undone.isEmpty ? "Nothing needed taking back"
                : "Took back what “\(Self.short(cp.text))” changed" + (got.conflicts.isEmpty ? "" : ", leaving \(got.conflicts.count == 1 ? "1 file" : "\(got.conflicts.count) files")")
            undoing = ""
            await load()
        } catch {
            refused = Self.explain(error)
        }
    }

    /// Undo everything since: the whole folder as it was before that message.
    private func rewind(_ cp: ChatChanges.Checkpoint) async {
        confirming = nil
        undoing = cp.id
        refused = nil
        defer { undoing = "" }
        do {
            try await client.rewindChat(chat: chatID, checkpoint: cp.tree.isEmpty ? cp.id : cp.tree)
            open.removeAll()
            done = "Files put back as they were before “\(Self.short(cp.text))”"
            undoing = ""
            await load()
        } catch {
            refused = Self.explain(error)
        }
    }

    /// An Undo that found files changed since that don't merge, waiting for skip or overwrite.
    struct Clash: Identifiable {
        let checkpoint: ChatChanges.Checkpoint
        let paths: [String]
        var id: String { checkpoint.id }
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
