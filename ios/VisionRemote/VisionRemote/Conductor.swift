import SwiftUI
import UIKit

/// Conductor is the one chat that runs the rest: it hands work to workers, keeps track of it and asks when something
/// needs the user (vision/conductor.py). This file is what the computer says about it and what a tap is doing about
/// it; the screens are in ConductorViews.swift and the requests at the end of VisionClient.swift.

/// One thing going on, as the computer keeps it: a worker's job, a question, another chat, a watch, a reminder or a
/// scheduled prompt. A row of Activity and a card under a reply are the same shape.
struct ConductorItem: Identifiable, Equatable, Decodable {
    enum Kind: String { case job, question, chat, watch, reminder, prompt, other }
    enum Stand: String {
        case merge, question, failed, asking                 // needs you
        case working, queued, usage                          // at work, waiting its turn, or out of usage
        case watching, scheduled                             // in the background
        case done, merged, stopped
        case other                                           // from a newer Vision: its own line says what it is
    }

    struct Files: Equatable, Decodable {
        var n = 0
        var added = 0
        var removed = 0

        enum CodingKeys: String, CodingKey { case n, added, removed }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            n = c.lenient(.n, 0)
            added = c.lenient(.added, 0)
            removed = c.lenient(.removed, 0)
        }
    }

    struct Option: Equatable, Decodable {
        let label: String
        var detail = ""

        enum CodingKeys: String, CodingKey { case label, detail }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            label = try c.decode(String.self, forKey: .label)
            detail = c.lenient(.detail, "")
        }
    }

    let id: String
    var kind: Kind
    /// The project it is about ("" when none).
    var place: String
    var title: String
    var state: Stand
    /// One short line in plain words, ready to show.
    var line: String
    var chat: String
    var chatTitle: String
    var agent: String
    /// Conductor's own; false for another chat's worker, or another chat replying or waiting on the user.
    var mine: Bool
    var began: Double
    var at: Double
    /// When it runs or goes on (0: nothing set).
    var next: Double
    var model: String
    var files: Files?
    /// A question's words.
    var text: String
    var options: [Option]
    /// The user said Not yet: still open, no longer counted.
    var later: Bool
    /// On a card: how it ended ("Merged", "Answered: Follow the phone"); "" while it is open. "Merging" is no ending yet.
    var settled: String
    /// Whose it is, the machine and the name to show; "" both while Conductor knows only the computer it lives on.
    var machine: String
    var computer: String
    /// Its computer can't be reached now: nothing of it can be merged, stopped or looked at until it is back.
    var away: Bool
    /// When this go of a job began (`began` is the job's own start); 0 when it isn't at work, or its Vision doesn't say.
    var since: Double
    /// On the card of a job under the reply that started it, or sent it on: when that was. Such a card shows how the job
    /// goes, and at the end how it went; what it came back with has a card of its own, under the reply about that.
    var started: Double

    enum CodingKeys: String, CodingKey {
        case id, kind, place, title, state, line, chat, agent, mine, began, at, next, model, files, text, options, later, settled
        case machine, computer, away, since, started
        case chatTitle = "chat_title"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.lenient(.id, "")
        kind = Kind(rawValue: c.lenient(.kind, "")) ?? .other
        place = c.lenient(.place, "")
        title = c.lenient(.title, "")
        state = Stand(rawValue: c.lenient(.state, "")) ?? .other
        line = c.lenient(.line, "")
        chat = c.lenient(.chat, "")
        chatTitle = c.lenient(.chatTitle, "")
        agent = c.lenient(.agent, "")
        mine = c.lenient(.mine, true)
        began = c.lenient(.began, 0)
        at = c.lenient(.at, 0)
        next = c.lenient(.next, 0)
        model = c.lenient(.model, "")
        files = c.lenient(.files)
        text = c.lenient(.text, "")
        options = c.lenient(.options, [])
        later = c.lenient(.later, false)
        settled = c.lenient(.settled, "")
        machine = c.lenient(.machine, "")
        computer = c.lenient(.computer, "")
        away = c.lenient(.away, false)
        since = c.lenient(.since, 0)
        started = c.lenient(.started, 0)
    }

    /// "Website: Login bug", and with several computers whose it is: "Website · Mac mini: Login bug".
    var headline: String {
        let whose = computer.isEmpty ? "" : " · \(computer)"
        if place.isEmpty {
            // A question or a reminder about no project is of no computer in particular.
            return (title.isEmpty ? chatTitle : title) + (kind == .job || kind == .chat ? whose : "")
        }
        return title.isEmpty || title == place ? place + whose : "\(place)\(whose): \(title)"
    }

    /// The same on its open card. A question about no job has its own first words for a title, and they are right under it
    /// there: it goes by its place alone.
    var cardTitle: String {
        guard kind == .question, agent.isEmpty, !title.isEmpty else { return headline }
        let words = text.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        guard words.hasPrefix(title.hasSuffix("…") ? String(title.dropLast()) : title) else { return headline }
        return place.isEmpty ? "A question for you" : computer.isEmpty ? place : "\(place) · \(computer)"
    }

    var needsYou: Bool { [.merge, .question, .failed, .asking].contains(state) }

    /// Its work is on its way in. The computer has it among what is at work meanwhile; refused, it needs the user again.
    var isMerging: Bool { settled.isEmpty ? state == .working && line == "Merging" : settled == "Merging" }

    /// On a card: over, and staying as it is.
    var isSettled: Bool { !settled.isEmpty && settled != "Merging" }

    /// A job's card where it was started, and the job still at it (or Conductor, going over what it came back with).
    var isUnderWay: Bool { started > 0 && settled.isEmpty }

    /// Somebody is at it, or it goes on by itself.
    var isAtWork: Bool { [.working, .queued, .usage].contains(state) && !isMerging }

    /// How a go at a job went, going by where the job stands after it. The computer's own words for it say how long it took
    /// too, and come with the chat's history in a moment.
    var wentLikeThis: String {
        switch state {
        case .question: "Came back with a question"
        case .failed: "Couldn't finish"
        case .stopped: "Stopped"
        default: "Finished"
        }
    }

    /// The computer's line on a merge it couldn't do says why; "" on anything else.
    var whyNotMerged: String { state == .merge && line.hasPrefix("Couldn't be merged") ? ConductorWords.sentence(line) : "" }

    /// How it ended, once it has; nil while it is open or under way.
    var ending: String? {
        if isSettled { return settled }
        switch state {
        case .merged: return "Merged"
        case .stopped: return "Stopped"
        case .done: return "Done"
        default: return nil
        }
    }

    /// The worker it is about, whichever chat started it: what Merge and See the changes act on.
    var worker: ConductorJobRef? {
        agent.isEmpty || chat.isEmpty ? nil : ConductorJobRef(chat: chat, agent: agent, place: place, title: kind == .job ? title : "",
                                                                     machine: machine, computer: computer)
    }

    /// The same for a job of Conductor's own, which opens to its page; another chat's opens that chat.
    var job: ConductorJobRef? { kind == .job && mine ? worker : nil }

    /// A watch's or a scheduled task's own id, without the prefix that says which it is.
    var ownID: String { id.split(separator: ":", maxSplits: 1).last.map(String.init) ?? id }
}

/// One thing a job of Conductor's said, or its computer about it, while it is at work (vision/posted.py). No model of
/// Conductor's wrote it and no notification goes out for it.
struct JobUpdate: Equatable, Decodable {
    /// A turning point; each new step, for who wants to hear everything; out of usage or back; nothing heard for a while.
    enum Kind: String { case point, step, wait, still }

    var agent: String
    var chat: String
    var place: String
    var title: String
    var text: String
    var at: Double
    var kind: Kind

    enum CodingKeys: String, CodingKey { case agent, chat, place, title, text, at, kind }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        agent = c.lenient(.agent, "")
        chat = c.lenient(.chat, "")
        place = c.lenient(.place, "")
        title = c.lenient(.title, "")
        text = c.lenient(.text, "")
        at = c.lenient(.at, 0)
        kind = Kind(rawValue: c.lenient(.kind, "")) ?? .point
    }

    /// From a frame's own object.
    static func from(_ raw: Any?) -> JobUpdate? {
        guard let dict = raw as? [String: Any], let data = try? JSONSerialization.data(withJSONObject: dict),
              let update = try? JSONDecoder().decode(JobUpdate.self, from: data), !update.text.isEmpty else { return nil }
        return update
    }

    /// Which one it is, in a frame and in the chat's history alike.
    var key: String { "\(agent) \(Int((at * 10).rounded())) \(text)" }

    /// "Website, Menu: Found the cause": one line, where it isn't drawn.
    var line: String {
        let name = [place, title].filter { !$0.isEmpty }.joined(separator: ", ")
        return name.isEmpty ? text : "\(name): \(text)"
    }

    var job: ConductorJobRef { ConductorJobRef(chat: chat, agent: agent, place: place, title: title) }
}

/// How much of that comes into the chat (`[conductor] updates`, or for one job the user's word to Conductor).
enum UpdatesLevel: String, CaseIterable, Identifiable {
    case all, points, end
    var id: String { rawValue }

    var name: String {
        switch self {
        case .all: "Everything"
        case .points: "Turning points"
        case .end: "Only the end"
        }
    }

    var says: String {
        switch self {
        case .all: "Each new step as well, in the worker's own words."
        case .points: "When it has found the cause, has the main part done or the tests have run, and when something takes longer."
        case .end: "Nothing in between. The card under the reply still shows what it is on."
        }
    }
}

/// Everything going on (`hello.conductor`, `GET /conductor` and the `conductor` frame).
struct ConductorState: Equatable, Decodable {
    /// The computer Conductor lives on: one for all the user's computers, whichever of them the app is connected to.
    struct Home: Equatable, Decodable {
        var machine: String
        var name: String
        /// It is the one the app is connected to.
        var here: Bool
        /// False while the connected computer can't reach it: everything else here is then as it was last known.
        var online: Bool

        enum CodingKeys: String, CodingKey { case machine, name, here, online }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            machine = c.lenient(.machine, "")
            name = c.lenient(.name, "")
            here = c.lenient(.here, true)
            online = c.lenient(.online, true)
        }
    }

    /// One of the computers it works on.
    struct Computer: Equatable, Decodable, Identifiable {
        var machine: String
        var name: String
        var home: Bool
        var online: Bool
        /// Why it can't be used right now, a sentence ready to show; "" when all is well.
        var trouble: String
        /// How many projects it has there.
        var places: Int
        var id: String { machine }

        enum CodingKeys: String, CodingKey { case machine, name, home, online, trouble, places }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            machine = c.lenient(.machine, "")
            name = c.lenient(.name, "")
            home = c.lenient(.home, false)
            online = c.lenient(.online, true)
            trouble = c.lenient(.trouble, "")
            places = c.lenient(.places, 0)
        }
    }

    /// Nil from a Vision too old to share its Conductor: each computer has its own then, and nothing offers to link them.
    var home: Home?
    /// Every computer it works on, the one it lives on first; empty while that is the only one.
    var computers: [Computer]
    var chat: String
    var needs: [ConductorItem]
    var working: [ConductorItem]
    var background: [ConductorItem]
    /// Today's and yesterday's, newest first.
    var done: [ConductorItem]
    var needsCount: Int
    var workingCount: Int
    /// How much its jobs say in the chat on the way; nil from a Vision from before they said anything.
    var updates: UpdatesLevel?

    private struct Counts: Decodable {
        let needs: Int?
        let working: Int?
    }

    enum CodingKeys: String, CodingKey { case home, computers, chat, needs, working, background, done, counts, updates }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        home = c.lenient(.home)
        computers = c.lenient(.computers, []).filter { !$0.machine.isEmpty }
        chat = try c.decode(String.self, forKey: .chat)
        func list(_ key: CodingKeys) -> [ConductorItem] { c.lenient(key, []).filter { !$0.id.isEmpty } }
        needs = list(.needs)
        working = list(.working)
        background = list(.background)
        done = list(.done)
        let counts: Counts? = c.lenient(.counts)
        needsCount = counts?.needs ?? needs.filter { !$0.later }.count
        workingCount = counts?.working ?? working.count
        updates = UpdatesLevel(rawValue: c.lenient(.updates, ""))
    }

    /// From a frame's own object; nil when there is no Conductor in it.
    static func from(_ raw: Any?) -> ConductorState? {
        guard let dict = raw as? [String: Any], dict["chat"] is String,
              let data = try? JSONSerialization.data(withJSONObject: dict) else { return nil }
        return try? JSONDecoder().decode(ConductorState.self, from: data)
    }

    func item(_ id: String) -> ConductorItem? {
        for list in [needs, working, background, done] {
            if let found = list.first(where: { $0.id == id }) { return found }
        }
        return nil
    }

    var isEmpty: Bool { needs.isEmpty && working.isEmpty && background.isEmpty && done.isEmpty }

    /// One Conductor for several computers.
    var isShared: Bool { !computers.isEmpty }

    /// The same Conductor is there on that computer too.
    func works(on machine: String?) -> Bool {
        guard let machine, !machine.isEmpty else { return false }
        return computers.contains { $0.machine == machine }
    }

    /// The name of the computer it lives on while that one can't be reached; nil when all is well.
    var unreachable: String? {
        guard let home, !home.online else { return nil }
        return home.name.isEmpty ? "The other computer" : home.name
    }

    /// Everything at work has run out of usage: when it goes on (0: not known). Nil while anything still runs.
    var pausedUntil: Double? {
        guard !working.isEmpty, working.allSatisfy({ $0.state == .usage }) else { return nil }
        return working.map(\.next).filter { $0 > 0 }.min() ?? 0
    }
}

/// A worker's job by where it is, with what to call its page until it has loaded.
struct ConductorJobRef: Hashable {
    let chat: String
    let agent: String
    var place = ""
    var title = ""
    /// The computer it runs on, as an item has it: "" both while there is only one.
    var machine = ""
    var computer = ""

    /// "Website · Mac mini", or as much of it as there is.
    var whereabouts: String { [place, computer].filter { !$0.isEmpty }.joined(separator: " · ") }

    /// Its id in the computer's lists.
    var item: String { "job:\(chat)/\(agent)" }

    /// The new worker that goes on with this one's work.
    func carried(on next: ConductorJob) -> ConductorJobRef {
        ConductorJobRef(chat: chat, agent: next.id, place: place, title: next.title, machine: machine, computer: computer)
    }
}

/// The pages of the Activity sheet above its list.
enum ConductorPage: Hashable {
    case job(ConductorJobRef)
    /// All its worker said and did.
    case session(ConductorJobRef)
    case changes(ConductorJobRef)
    case file(ConductorJobRef, WorkDiff.File)
    /// Which computers Conductor works on.
    case computers
}

/// A worker in full (GET /chats/{chat}/agents/{agent}): its brief, its steps and what it came back with.
struct ConductorJob: Equatable, Decodable {
    struct Report: Equatable, Decodable {
        var summary: String
        var changes: [String]
        var checks: [String]
        var findings: [String]
        var decisions: [String]
        var artifacts: [String]

        enum CodingKeys: String, CodingKey { case summary, changes, checks, findings, decisions, artifacts }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            summary = c.lenient(.summary, "")
            changes = c.lenient(.changes, [])
            checks = c.lenient(.checks, [])
            findings = c.lenient(.findings, [])
            decisions = c.lenient(.decisions, [])
            artifacts = c.lenient(.artifacts, [])
        }
    }

    var id: String
    var title: String
    /// "working", "review" (work waiting to be merged), "finished", "failed" or "stopped".
    var state: String
    var queued: Bool
    var model: String
    var effort: String
    var task: String
    var activity: String
    var steps: [String]
    var beganAt: Double
    var workedS: Double
    var retryAt: Double
    var branch: String
    var folder: String
    var merged: Bool
    /// Its work is on its way in ("working" meanwhile).
    var merging: Bool
    var toMerge: Bool
    /// Closed without merging.
    var gone: Bool
    var error: String
    var note: String
    /// It stopped with this to ask ("" when it asks nothing).
    var question: String
    var report: Report?

    enum CodingKeys: String, CodingKey {
        case id, title, state, queued, model, effort, task, activity, steps, branch, folder, merged, merging, gone, error, note, question
        case beganAt = "began_at", workedS = "worked_s", retryAt = "retry_at", toMerge = "to_merge", report = "result"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        title = c.lenient(.title, "")
        state = c.lenient(.state, "working")
        queued = c.lenient(.queued, false)
        model = c.lenient(.model, "")
        effort = c.lenient(.effort, "")
        task = c.lenient(.task, "")
        activity = c.lenient(.activity, "")
        steps = c.lenient(.steps, [])
        beganAt = c.lenient(.beganAt, 0)
        workedS = c.lenient(.workedS, 0)
        retryAt = c.lenient(.retryAt, 0)
        branch = c.lenient(.branch, "")
        folder = c.lenient(.folder, "")
        merged = c.lenient(.merged, false)
        merging = c.lenient(.merging, false)
        toMerge = c.lenient(.toMerge, false)
        gone = c.lenient(.gone, false)
        error = c.lenient(.error, "")
        note = c.lenient(.note, "")
        question = c.lenient(.question, "")
        report = c.lenient(.report)
    }

    var isWorking: Bool { state == "working" }

    /// Out of usage: it goes on by itself then.
    func isPaused(now: Date = .now) -> Bool { isWorking && retryAt > now.timeIntervalSince1970 }
}

/// What merging a worker's copy would bring in (GET …/diff): its files, and with a path asked for that file's patch.
struct WorkDiff: Equatable, Decodable {
    struct File: Hashable, Decodable, Identifiable {
        var path: String
        /// Lines added and removed; -1 for a binary file.
        var added: Int
        var removed: Int
        var id: String { path }
    }

    var files: [File]
    /// Files left out past the computer's cap.
    var more: Int
    var patch: String
    /// The patch was cut short.
    var cut: Bool

    enum CodingKeys: String, CodingKey { case files, more, patch, cut }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        files = c.lenient(.files, [])
        more = c.lenient(.more, 0)
        patch = c.lenient(.patch, "")
        cut = c.lenient(.cut, false)
    }

    struct Line: Identifiable, Equatable {
        enum Kind { case added, removed, context, hunk }
        let id: Int
        let kind: Kind
        let text: String
    }

    /// The patch line by line, git's own headers left out; a hunk's becomes "Line N".
    var lines: [Line] {
        var out: [Line] = []
        var inHunk = false
        for raw in patch.components(separatedBy: "\n") {
            if raw.hasPrefix("diff --git") {
                inHunk = false
            } else if raw.hasPrefix("@@") {
                inHunk = true
                let start = raw.split(separator: "+").dropFirst().first?.split(whereSeparator: { $0 == "," || $0 == " " }).first
                out.append(Line(id: out.count, kind: .hunk, text: start.map { "Line \($0)" } ?? ""))
            } else if !inHunk || raw.hasPrefix("\\") {
                continue   // index, ---, +++, "\ No newline at end of file"
            } else if let first = raw.first {
                let kind: Line.Kind = first == "+" ? .added : first == "-" ? .removed : .context
                out.append(Line(id: out.count, kind: kind, text: String(raw.dropFirst())))
            }
        }
        return out
    }
}

/// A folder Conductor knows (GET /conductor/places): the empty chat names one in its examples.
struct ConductorPlace: Decodable {
    let name: String
}

/// A worker's steps as they come. The computer keeps the last twenty, so a page left open stitches what it is sent into
/// one list, each step keeping its row as the next ones arrive.
struct StepLog: Equatable {
    struct Step: Identifiable, Equatable {
        let id: Int
        let text: String
    }

    private(set) var steps: [Step] = []
    private var next = 0

    mutating func take(_ fresh: [String]) {
        let had = steps.map(\.text)
        var shared = min(had.count, fresh.count)
        while shared > 0, had.suffix(shared) != fresh.prefix(shared) { shared -= 1 }
        if shared == 0 { steps = [] }   // another go at it, or too many while the phone was away
        for text in fresh.dropFirst(shared) {
            steps.append(Step(id: next, text: text))
            next += 1
        }
    }
}

/// One thing a worker said, or was told, and the calls it then made (GET …/agents/{agent}/session).
struct WorkRow: Identifiable, Equatable {
    enum Who: String { case asked = "user", worker = "assistant", note }
    let id: Int   // its place in the session, which it keeps
    let who: Who
    var text: String
    var calls: [ToolRow]

    init(id: Int, who: Who, text: String, calls: [ToolRow]) {
        (self.id, self.who, self.text, self.calls) = (id, who, text, calls)
    }

    init?(_ raw: [String: Any]) {
        guard let n = raw["n"] as? Int, let who = Who(rawValue: raw["role"] as? String ?? "") else { return nil }
        let text = raw["text"] as? String ?? ""
        self.init(id: n, who: who, text: text, calls: (raw["tools"] as? [[String: Any]] ?? []).compactMap { raw in
            guard let id = raw["id"] as? String else { return nil }
            var row = ToolRow(id: id, at: text.unicodeScalars.count)
            row.apply(raw)
            return row
        })
    }
}

/// A worker's session as a page holds it: its newest rows, the earlier ones once they are asked for, and while it works
/// what is new.
struct WorkLog: Equatable {
    /// What the computer answers.
    struct Page {
        let rows: [WorkRow]
        let total: Int
        let rev: Int
        let session: String
        let working: Bool
        /// The computer it works on, when its Vision is too old to tell more than the words.
        let older: String

        init(_ raw: [String: Any]) {
            rows = (raw["rows"] as? [[String: Any]] ?? []).compactMap(WorkRow.init)
            total = raw["total"] as? Int ?? rows.count
            rev = raw["rev"] as? Int ?? 0
            session = raw["session"] as? String ?? ""
            working = raw["working"] as? Bool ?? false
            older = raw["older"] as? String ?? ""
        }
    }

    private(set) var rows: [WorkRow] = []
    private(set) var rev = 0
    private(set) var session = ""
    private(set) var older = ""
    private(set) var loaded = false

    var hasEarlier: Bool { (rows.first?.id ?? 0) > 0 }

    mutating func begin(_ page: Page) {
        (rows, rev, session, older, loaded) = (page.rows, page.rev, page.session, page.older, true)
    }

    /// What is new since the last page. False when that doesn't go on from what is held: it began a fresh session, or did
    /// more meanwhile than one page has.
    mutating func follow(_ page: Page) -> Bool {
        guard page.session == session else { return false }
        for row in page.rows {
            if let i = rows.firstIndex(where: { $0.id == row.id }) {
                rows[i] = row
            } else if row.id == (rows.last?.id ?? -1) + 1 {
                rows.append(row)
            } else if row.id > rows.first?.id ?? 0 {
                return false
            }
        }
        rows.removeAll { $0.id >= page.total }   // a call under way may have had a row to itself
        (rev, older) = (page.rev, page.older)
        if !page.working {   // stopped in the middle of one
            for i in rows.indices { for j in rows[i].calls.indices { rows[i].calls[j].done = true } }
        }
        return true
    }

    mutating func putBefore(_ page: Page) {
        guard page.session == session, let first = rows.first?.id else { return }
        rows = page.rows.filter { $0.id < first } + rows
    }

    /// The rows as they read: a row without words goes on from the one before it.
    var parts: [WorkRow] {
        var out: [WorkRow] = []
        for row in rows {
            if row.who == .worker, row.text.isEmpty, out.last?.who == .worker {
                out[out.count - 1].calls += row.calls
            } else {
                out.append(row)
            }
        }
        return out
    }
}

/// Keeps a page's `WorkLog` up to date: what is new every two seconds while its worker is at it.
@MainActor final class WorkFollower: ObservableObject {
    @Published private(set) var log = WorkLog()
    /// Its Vision is from before sessions could be read.
    @Published private(set) var unknown = false
    @Published private(set) var failed: String?
    private let limit: Int
    private let brief: Bool
    private var fetchingEarlier = false

    /// `brief`: without what the calls gave back, for a page that shows only what it is doing.
    init(limit: Int, brief: Bool = false) {
        self.limit = limit
        self.brief = brief
    }

    /// Until the page goes, or for the one time when its worker has stopped.
    func follow(_ job: ConductorJobRef, with client: VisionClient, working: Bool) async {
        while !Task.isCancelled {
            await fetch(job, client)
            guard working, !unknown else { return }
            try? await Task.sleep(for: .seconds(2))
        }
    }

    private func fetch(_ job: ConductorJobRef, _ client: VisionClient) async {
        do {
            if log.loaded {
                var next = log
                if next.follow(try await client.session(job, since: log.rev, limit: max(limit, 30), brief: brief)) {
                    if next != log { log = next }
                    failed = nil
                    return
                }
            }
            let page = try await client.session(job, limit: limit, brief: brief)
            log.begin(page)
            failed = nil
        } catch ClientError.http(let code, _) where code == 405 || (code == 404 && !log.loaded) {
            unknown = true
        } catch {
            if !Task.isCancelled { failed = ConductorWords.explain(error) }
        }
    }

    func earlier(_ job: ConductorJobRef, with client: VisionClient) async {
        guard log.hasEarlier, !fetchingEarlier, let first = log.rows.first?.id else { return }
        fetchingEarlier = true
        defer { fetchingEarlier = false }
        if let page = try? await client.session(job, before: first, limit: limit, brief: brief) { log.putBefore(page) }
    }
}

// MARK: - what a tap is doing

/// Everything the Conductor views draw from, on an object of its own: the computer says how things stand as often as
/// once a second, and on the client each of those would redraw the whole chat screen and the drawer. A card in the chat
/// and the same thing in Activity share what their buttons are doing.
@MainActor final class ConductorModel: ObservableObject {
    @Published private(set) var state: ConductorState?
    /// What a tapped button is doing ("Merging…"), by the item's id.
    @Published private(set) var doing: [String: String] = [:]
    /// Why the last tap didn't work, by the item's id, until the next one or until the thing moves on.
    @Published private(set) var refused: [String: String] = [:]
    /// Settled from here a moment ago, before the computer's own list says so.
    @Published private(set) var settled: [String: Mark] = [:]
    /// The Activity sheet, up while this is set.
    @Published var sheet: ConductorSheet?
    /// Linking or unlinking a computer, and how the last try ended. Kept here so leaving its page doesn't lose it.
    @Published var linking: ConductorLinking?

    struct Mark: Equatable {
        let words: String
        /// The item's last change when it was tapped: a later one means it has come back.
        let at: Double
    }

    /// Take the computer's list. Returns the ids whose cards have an ending to fetch: those that needed the user and are now
    /// in none of its sections (answered or closed, here or elsewhere), and the jobs that were at work and no longer are.
    @discardableResult
    func apply(_ new: ConductorState) -> (gone: Set<String>, over: Set<String>) {
        guard new != state else { return ([], []) }
        let old = state
        state = new
        let marks = settled.filter { id, mark in
            guard let now = new.item(id) else { return true }
            return now.needsYou && now.at <= mark.at
        }
        if marks != settled { settled = marks }
        let still = refused.filter { id, _ in
            guard let now = new.item(id), let was = old?.item(id) else { return false }
            // A merge that was refused comes back from being merged to where it stood: that is why, not a thing gone by.
            return now.state == was.state || (was.isMerging && now.state == .merge)
        }
        if still != refused { refused = still }
        return (Set((old?.needs ?? []).map(\.id)).filter { new.item($0) == nil },
                Set((old?.working ?? []).map(\.id)).subtracting(new.working.map(\.id)))
    }

    /// Picked in Settings, ahead of the list that says so.
    func hear(_ level: UpdatesLevel) { if state?.updates != nil { state?.updates = level } }

    func reset() {
        state = nil
        doing = [:]
        refused = [:]
        settled = [:]
        sheet = nil
    }

    /// The app goes to another computer this same Conductor works on: what it shows stays, until that one says hello.
    func move(to machine: String?) {
        guard var new = state, var home = new.home else { return }
        home.here = home.machine == machine
        home.online = home.here || home.online
        new.home = home
        if new != state { state = new }
    }

    /// The computers as linking or unlinking one left them, ahead of the list that says so. `machine`: the one in use.
    func take(computers: [ConductorState.Computer], on machine: String?) {
        guard var new = state else { return }
        // None: the one in use was let go, and has its own Conductor again.
        let lives = computers.first(where: \.home) ?? new.computers.first { $0.machine == machine }
        if let lives, var home = new.home {
            home.machine = lives.machine
            home.name = lives.name
            home.here = lives.machine == machine
            home.online = home.here || lives.online
            new.home = home
        }
        new.computers = computers
        if new != state { state = new }
    }

    /// The job's computer can't be reached now.
    func isAway(_ job: ConductorJobRef) -> Bool { state?.item(job.item)?.away ?? isAway(job.machine) }

    /// What a worker waits for the user's answer to: a question of its own, or one of Conductor's about it.
    func question(of job: ConductorJobRef) -> ConductorItem? {
        state?.needs.first { $0.state == .question && $0.chat == job.chat && $0.agent == job.agent && settled[$0.id] == nil }
    }

    /// Nobody there to take a word: a question of Conductor's own is still answered here.
    func isDeaf(_ job: ConductorJobRef) -> Bool { isAway(job) && (question(of: job).map { $0.kind == .job } ?? true) }

    private func isAway(_ machine: String) -> Bool {
        state?.computers.first { $0.machine == machine }.map { !$0.online } ?? false
    }

    /// A button was tapped. False while the last one is still at it.
    func begin(_ id: String, _ words: String) -> Bool {
        guard doing[id] == nil else { return false }
        doing[id] = words
        refused[id] = nil
        return true
    }

    func finish(_ id: String, settled words: String?) {
        doing[id] = nil
        let item = state?.item(id)
        // The computer's list can be there first, and then it has the last word.
        guard let words, item.map({ $0.needsYou || $0.isMerging }) ?? true else { return }
        settled[id] = Mark(words: words, at: item?.at ?? 0)
    }

    func refuse(_ id: String, _ why: String) {
        doing[id] = nil
        refused[id] = why
    }

    /// Not yet, or back again: shown at once, as the computer will have it in its next list.
    func putOff(_ id: String, _ on: Bool) {
        refused[id] = nil
        guard var new = state, let i = new.needs.firstIndex(where: { $0.id == id }), new.needs[i].later != on else { return }
        new.needs[i].later = on
        let item = new.needs.remove(at: i)
        if on { new.needs.append(item) } else { new.needs.insert(item, at: 0) }
        new.needsCount = new.needs.filter { !$0.later }.count
        state = new
    }

    /// What to draw for a card under a reply: the thing as it stands now, or as the reply had it once it has left the
    /// lists. A card read while its work was being merged is still open: it goes on to how that ends.
    func current(_ card: ConductorItem) -> ConductorItem {
        guard !card.isSettled else { return card }
        let live = state?.item(card.id)
        if card.started > 0 {
            // Where the job was started: how it goes, and then how it went. What can be done about that (merge it, answer it)
            // is on the card of the reply that reports on it.
            guard var item = live else { return card }
            item.started = card.started
            item.settled = item.isAtWork ? "" : item.wentLikeThis
            return item
        }
        var item = live ?? card
        if live == nil { item.away = isAway(card.machine) }   // the card has it as it was when the reply was written
        if let mark = settled[card.id] {
            item.settled = mark.words
        } else if live == nil, state != nil, card.needsYou {
            item.settled = "Settled"   // elsewhere: its words come with the chat's history in a moment
        } else if item.isMerging, doing[card.id] != nil || refused[card.id] != nil {
            // Merge was tapped here: the card stays where it is, with its button at work, and then with why it couldn't be
            // merged, which the computer's list says up to a second later.
            item.state = .merge
            item.line = card.isMerging ? "" : card.line
            item.settled = ""
        }
        return item
    }

    /// What still waits for the user, as Activity lists it: what was just settled here has left it.
    var waiting: [ConductorItem] { (state?.needs ?? []).filter { !$0.later && settled[$0.id] == nil } }
    /// What was put off, at the end of them.
    var forLater: [ConductorItem] { (state?.needs ?? []).filter { $0.later && settled[$0.id] == nil } }

    func openActivity(_ path: [ConductorPage] = []) { sheet = ConductorSheet(path: path) }
}

/// The Activity sheet, opened on its list or straight on a job's page or its changes (from a card).
struct ConductorSheet: Identifiable {
    let id = UUID()
    var path: [ConductorPage] = []
}

/// Linking one of the user's computers, or letting it go.
enum ConductorLinking: Equatable {
    /// At it, with the words beside the spinner.
    case working(String)
    /// Done: what came along, a line for each computer.
    case done([String])
    /// A sentence to show as it is. `again`: it was a link, which can be tried again.
    case failed(String, again: Bool)

    var isWorking: Bool { if case .working = self { true } else { false } }
}

/// What came along with a computer that was linked.
struct ConductorAdded: Equatable, Decodable {
    var name: String
    var places: Int
    var decisions: Int
    var jobs: Int
    var questions: Int

    enum CodingKeys: String, CodingKey { case name, places, decisions, jobs, questions }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = c.lenient(.name, "")
        places = c.lenient(.places, 0)
        decisions = c.lenient(.decisions, 0)
        jobs = c.lenient(.jobs, 0)
        questions = c.lenient(.questions, 0)
    }

    /// "12 projects and 3 decisions from Mac mini".
    func words(name fallback: String) -> String {
        let name = name.isEmpty ? fallback : name
        let parts = [(places, "project"), (decisions, "decision"), (jobs, "job"), (questions, "question")]
            .filter { $0.0 > 0 }.map { "\($0.0) \($0.1)\($0.0 == 1 ? "" : "s")" }
        return parts.isEmpty ? "\(name) has joined" : "\(parts.formatted(.list(type: .and))) from \(name)"
    }
}

// MARK: - words

enum ConductorWords {
    static func needs(_ n: Int) -> String { n == 1 ? "1 needs you" : "\(n) need you" }

    /// Said where nothing can be asked of it, as the computer says it to a message that can't be passed on.
    static func away(_ name: String) -> String { "\(name) can't be reached right now, and Conductor is there." }

    /// The quiet line under its name in the drawer.
    static func glance(_ state: ConductorState?) -> String {
        guard let state else { return "" }
        if let name = state.unreachable { return "\(name) can't be reached" }
        if let until = state.pausedUntil { return until > 0 ? "Paused until \(when(until))" : "Paused" }
        if state.workingCount > 0 { return "\(state.workingCount) working" }
        if state.needsCount > 0, let first = state.needs.first { return first.headline }
        return state.isEmpty ? "Ask it for anything" : "All caught up"
    }

    /// "now", "6m", "1h 5m", "2d": how long something has been going.
    static func clock(_ seconds: Double) -> String {
        let minutes = Int(max(0, seconds) / 60)
        if minutes < 1 { return "now" }
        if minutes < 60 { return "\(minutes)m" }
        let hours = minutes / 60
        if hours < 24 { return minutes % 60 == 0 ? "\(hours)h" : "\(hours)h \(minutes % 60)m" }
        return "\(hours / 24)d"
    }

    /// The same, said out loud.
    static func spoken(_ seconds: Double) -> String {
        Duration.seconds(max(60, seconds)).formatted(.units(allowed: [.days, .hours, .minutes], width: .wide, maximumUnitCount: 2))
    }

    /// When something runs: the time today, "Tomorrow", the day this week, then the date.
    static func when(_ ts: Double, now: Date = .now, calendar: Calendar = .current) -> String {
        let date = Date(timeIntervalSince1970: ts)
        let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: now), to: calendar.startOfDay(for: date)).day ?? 0
        if days <= 0 { return time(ts) }
        if days == 1 { return "tomorrow" }
        if days < 7 { return date.formatted(.dateTime.weekday(.wide)) }
        return date.formatted(.dateTime.day().month(.abbreviated))
    }

    /// "at 3:40 PM", "tomorrow", "on Friday": the same inside a sentence.
    static func goesOn(_ ts: Double, now: Date = .now, calendar: Calendar = .current) -> String {
        let words = when(ts, now: now, calendar: calendar)
        if words == "tomorrow" { return words }
        return (words == time(ts) ? "at " : "on ") + words
    }

    static func time(_ ts: Double) -> String {
        Date(timeIntervalSince1970: ts).formatted(date: .omitted, time: .shortened)
    }

    /// When a job said something: the time, and before today the day too.
    static func said(_ ts: Double, now: Date = .now, calendar: Calendar = .current) -> String {
        let date = Date(timeIntervalSince1970: ts)
        if calendar.isDate(date, inSameDayAs: now) { return time(ts) }
        let recent = now.timeIntervalSince(date) < 6 * 86_400
        return recent ? date.formatted(.dateTime.weekday(.abbreviated).hour().minute()) : date.formatted(.dateTime.day().month(.abbreviated).hour().minute())
    }

    /// "2 files", which the lines added and removed follow in their own colours.
    static func files(_ f: ConductorItem.Files) -> String { "\(f.n) file\(f.n == 1 ? "" : "s")" }

    /// The computer's words as a sentence: they come lower-case and without a full stop as often as not.
    static func sentence(_ text: String) -> String {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let first = text.first, let last = text.last else { return "" }
        return first.uppercased() + text.dropFirst() + (".!?…".contains(last) ? "" : ".")
    }

    /// A step as the computer has it ("editing form.py"), as a line of its own.
    static func step(_ text: String) -> String { text.prefix(1).uppercased() + text.dropFirst() }

    /// Why a tap didn't work, plainly: the computer's own sentence when it gave one.
    static func explain(_ error: Error) -> String {
        if case ClientError.http(let code, let detail) = error {
            if code == 404 { return "That's gone from the computer." }
            if code == 503, detail.hasSuffix(".") { return detail }   // a computer's name opens it, written as its user does
            if code != 401, !detail.isEmpty { return sentence(detail) }
        }
        if error is URLError { return "Couldn't reach the computer. Try again in a moment." }
        return SettingsView.explain(error)
    }
}

extension Message {
    /// Each thing has one open card, under the newest reply about it: an older copy still open goes, and one that says
    /// how it ended stays as the line it is. So does a job's where it was started: a newer card means that go is over.
    static func oneCardEach(_ list: inout [Message]) {
        var seen: [String: ConductorItem] = [:]
        for i in list.indices.reversed() where !list[i].cards.isEmpty {
            let kept = list[i].cards.compactMap { card -> ConductorItem? in
                guard let newer = seen[card.id], !card.isSettled else { return card }
                guard card.started > 0 else { return nil }
                var over = card
                over.settled = newer.wentLikeThis
                return over
            }
            seen.merge(list[i].cards.map { ($0.id, $0) }) { newer, _ in newer }
            if kept != list[i].cards { list[i].cards = kept }
        }
    }
}
