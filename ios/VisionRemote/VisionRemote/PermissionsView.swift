import SwiftUI

/// What the computer's brains may do without asking (GET /permissions): three lists of rules, and every scout's
/// default for each kind of action.
struct Permissions: Decodable, Equatable {
    struct ScoutAction: Decodable, Equatable, Identifiable {
        let action: String
        let label: String
        let rule: String              // does | asks | never, "" while it follows the scout's own Wait for review
        let leash: [String: String]   // what that comes to: {checkins: …, autonomous: …}
        var id: String { action }

        /// "By default it leaves this to you when it waits for review, and does this when it doesn't."
        var byDefault: String {
            let word = ["does": "does this", "never": "never does this"]
            let waits = word[leash["checkins"] ?? ""] ?? "leaves this to you"
            let merges = word[leash["autonomous"] ?? ""] ?? "leaves this to you"
            return waits == merges ? "By default it \(waits)." : "By default it \(waits) when it waits for review, and \(merges) when it doesn't."
        }
    }

    /// Claude Code's own rules, from its settings file: shown, never changed here.
    struct Claude: Decodable, Equatable {
        let path: String
        let allow: [String]
        let ask: [String]
        let deny: [String]
    }

    let allow: [String]
    let ask: [String]
    let deny: [String]
    let builtin: [String]?
    let scouts: [ScoutAction]?
    let claude: Claude?

    enum Kind: String, CaseIterable, Identifiable {
        case ask, allow, deny
        var id: String { rawValue }

        var title: String {
            switch self {
            case .ask: "Asks first"
            case .allow: "Always allowed"
            case .deny: "Never allowed"
            }
        }
        var hint: String {
            switch self {
            case .ask: "Waits for your Yes, here or on the computer, before it runs."
            case .allow: "Runs without asking even when an ask-first rule covers it. Never allowed still wins."
            case .deny: "Refused every time, in every mode."
            }
        }
        var empty: String {
            switch self {
            case .ask: "Nothing asks first."
            case .allow: "No exceptions."
            case .deny: "Nothing is ruled out."
            }
        }
    }

    /// How many rules there are, for its row in Settings.
    var count: Int { ask.count + allow.count + deny.count }

    func rules(_ kind: Kind) -> [String] {
        switch kind {
        case .ask: ask
        case .allow: allow
        case .deny: deny
        }
    }

    /// The lists a rule's move (or, with no `kind`, its removal) touches, each sent whole.
    func moving(_ rule: String, to kind: Kind?) -> [String: Any] {
        var change: [String: Any] = [:]
        for k in Kind.allCases {
            let had = rules(k)
            let next = had.filter { $0 != rule } + (k == kind ? [rule] : [])
            if next != had { change[k.rawValue] = next }
        }
        return change
    }

    /// What was typed, as a rule: a rule (or a try at one, which the computer then explains) stays as it is; anything
    /// else is the start of a shell command.
    static func rule(from typed: String) -> String {
        let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty { return "" }
        let tool = #"^([A-Z*?][A-Za-z0-9_*?]*|mcp__[A-Za-z0-9_*?]+)(\(.*\))?$"#
        if text.range(of: tool, options: .regularExpression) != nil || text.range(of: #"^[A-Z][A-Za-z0-9_]*\("#, options: .regularExpression) != nil {
            return text
        }
        let command = text.replacingOccurrences(of: #"\s*(:\*|\*)$"#, with: "", options: .regularExpression).trimmingCharacters(in: .whitespaces)
        return command.isEmpty ? "" : "Bash(\(command):*)"
    }

    /// A rule in words: `Bash(git push:*)` is "Run commands starting with git push".
    static func words(_ rule: String) -> String {
        let open = rule.firstIndex(of: "(")
        let tool = String(open.map { rule[..<$0] } ?? rule[...])
        var spec = ""
        if let open, rule.hasSuffix(")") { spec = String(rule[rule.index(after: open)...].dropLast()).trimmingCharacters(in: .whitespaces) }
        if spec == "*" { spec = "" }
        let files = ["Edit": ("Edit any file", "Edit files matching"), "Write": ("Create or overwrite any file", "Create or overwrite files matching"),
                     "Read": ("Read any file", "Read files matching"), "NotebookEdit": ("Edit any notebook", "Edit notebooks matching"),
                     "Glob": ("List files anywhere", "List files matching"), "Grep": ("Search inside any file", "Search inside files matching")]
        if tool == "Bash" {
            if spec.isEmpty { return "Run any shell command" }
            for end in [":*", " *"] where spec.hasSuffix(end) { return "Run commands starting with \(spec.dropLast(2))" }
            return "Run exactly \(spec)"
        }
        if let (any, some) = files[tool] { return spec.isEmpty ? any : "\(some) \(spec)" }
        if tool == "WebFetch" {
            if spec.isEmpty { return "Fetch any web page" }
            return spec.hasPrefix("domain:") ? "Fetch pages from \(spec.dropFirst(7))" : "Fetch \(spec)"
        }
        if tool == "WebSearch" { return "Search the web" }
        if tool.hasPrefix("mcp__") {
            let parts = tool.components(separatedBy: "__")
            let server = parts.count > 1 ? parts[1] : "", name = parts.count > 2 ? parts[2] : ""
            if name.isEmpty || name == "*" { return "Use any tool from the \(server) connector" }
            return "Use \(name.replacingOccurrences(of: "*", with: "…")) from \(server == "*" ? "any connector" : server)"
        }
        return spec.isEmpty ? "Use \(tool)" : "Use \(tool) on \(spec)"
    }
}

/// Permissions, pushed from Settings: the three lists of rules, each changed by a tap on it, a new one typed as a
/// command or a rule, and what every scout does by default.
struct PermissionsView: View {
    @EnvironmentObject private var client: VisionClient
    /// The computer whose rules these are.
    @ObservedObject var desk: ComputerDesk
    @State private var data: Permissions?
    @State private var error: String?
    @State private var saving = false
    @State private var typed = ""
    @State private var kind = Permissions.Kind.ask

    var body: some View {
        Group {
            if let data {
                Form { sections(data) }
                    .disabled(saving || desk.reach.isAway)
            } else if let error {
                ContentUnavailableView {
                    Label("Couldn't load permissions", systemImage: "wifi.exclamationmark")
                } description: {
                    Text(error)
                } actions: {
                    Button("Try again") { Task { await load() } }.buttonStyle(.bordered)
                }
            } else {
                ProgressView()
            }
        }
        .navigationTitle("Permissions")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
    }

    @ViewBuilder private func sections(_ data: Permissions) -> some View {
        Section {
        } footer: {
            Text("What Vision may do on \(desk.name) without asking you. In Auto mode anything no rule names just runs; Plan mode changes nothing until you approve the plan.")
        }
        ForEach(Permissions.Kind.allCases) { kind in
            Section {
                let rules = data.rules(kind)
                if rules.isEmpty { Text(kind.empty).foregroundStyle(.secondary) }
                ForEach(rules, id: \.self) { rule in ruleRow(rule, in: kind, builtin: data.builtin?.contains(rule) == true) }
            } header: {
                Text(kind.title)
            } footer: {
                Text(kind.hint)
            }
        }
        Section {
            TextField("git push, or a rule like Edit(.env)", text: $typed)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .onSubmit(add)
                .accessibilityIdentifier("new-rule")
            Picker("It", selection: $kind) {
                ForEach(Permissions.Kind.allCases) { Text($0.title.lowercased()).tag($0) }
            }
            Button("Add", action: add).disabled(Permissions.rule(from: typed).isEmpty)
        } header: {
            Text("Add a rule")
        } footer: {
            let rule = Permissions.rule(from: typed)
            Text(rule.isEmpty ? "Open chats take a change from their next step." : "\(Permissions.words(rule)).")
        }
        if let scouts = data.scouts, !scouts.isEmpty {
            Section {
                ForEach(scouts) { action in
                    Picker(selection: Binding(get: { action.rule.isEmpty ? "default" : action.rule },
                                              set: { save(["scouts": [action.action: $0]]) })) {
                        Text("Default").tag("default")
                        Text("Does it").tag("does")
                        Text("Leaves it to me").tag("asks")
                        Text("Never").tag("never")
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(action.label)
                            Text(action.byDefault).themeFont(.footnote).foregroundStyle(.secondary)
                        }
                    }
                    .pickerStyle(.menu)
                }
            } header: {
                Text("Scouts")
            } footer: {
                Text("What every scout does on its own. The exceptions above don't apply to them.")
            }
        }
        if let claude = data.claude {
            Section {
                ForEach([("Asks first", claude.ask), ("Always allowed", claude.allow), ("Never allowed", claude.deny)], id: \.0) { title, rules in
                    ForEach(rules, id: \.self) { rule in
                        LabeledContent { Text(title.lowercased()).themeFont(.footnote) } label: { words(rule) }
                    }
                }
            } header: {
                Text("Claude Code's own rules")
            } footer: {
                Text("Claude Code also applies these to Claude chats. They live in \(claude.path) on \(desk.name).")
            }
        }
    }

    private func words(_ rule: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(Permissions.words(rule))
            Text(rule).font(.system(.footnote, design: .monospaced)).foregroundStyle(.secondary)
        }
    }

    /// One rule: in words and as written; a tap moves it to another list or removes it.
    private func ruleRow(_ rule: String, in kind: Permissions.Kind, builtin: Bool) -> some View {
        Menu {
            ForEach(Permissions.Kind.allCases.filter { $0 != kind }) { other in
                Button(other.title) { move(rule, to: other) }
            }
            Button("Remove", systemImage: "trash", role: .destructive) { move(rule, to: nil) }
        } label: {
            HStack(spacing: 10) {
                words(rule)
                    .multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                if builtin { Text("default").themeFont(.caption).foregroundStyle(.tertiary) }
                Image(systemName: "chevron.up.chevron.down").font(.footnote).foregroundStyle(.tertiary).accessibilityHidden(true)
            }
            .contentShape(Rectangle())
        }
        .tint(.primary)
        .swipeActions(edge: .trailing) {
            Button(role: .destructive) { move(rule, to: nil) } label: { Label("Remove", systemImage: "trash") }
        }
        .accessibilityIdentifier("rule-\(rule)")
    }

    private func move(_ rule: String, to kind: Permissions.Kind?) {
        guard let data else { return }
        save(data.moving(rule, to: kind))
    }

    private func add() {
        let rule = Permissions.rule(from: typed)
        guard let data, !rule.isEmpty else { return }
        let change = data.moving(rule, to: kind)
        if change.isEmpty { typed = ""; return }   // already there
        save(change) { typed = "" }
    }

    private func save(_ change: [String: Any], done: @escaping () -> Void = {}) {
        saving = true
        Task {
            defer { saving = false }
            do {
                let saved = try await desk.savePermissions(change)
                withAnimation(.snappy(duration: 0.25)) { data = saved }
                done()
            } catch {
                client.toast = SettingsView.explain(error)
            }
        }
    }

    private func load() async {
        do {
            data = try await desk.fetchPermissions()
            error = nil
        } catch ClientError.http(404, _) {
            error = "Vision on \(desk.name) is too old to change permissions from here. Update it to see them."
        } catch {
            if data == nil { self.error = SettingsView.explain(error) }
        }
    }
}
