import AVFoundation
import os
import PhotosUI
import SwiftUI

/// Signposts round the chat's heavy moments, so Instruments and the switching benchmark (FakeServerTests) can time them.
enum Perf {
    static let signposter = OSSignposter(subsystem: "VisionRemote", category: "perf")

    static func begin(_ name: StaticString) -> OSSignpostIntervalState {
        signposter.beginInterval(name, id: signposter.makeSignpostID())
    }

    static func end(_ name: StaticString, _ state: OSSignpostIntervalState) {
        signposter.endInterval(name, state)
    }
}

#if DEBUG
/// Performance hook: `--perf-drive <title>` switches into the chat whose title starts with that and back a few
/// times, then slides the chats drawer half out and back over it, as a finger would, frame by frame, and prints
/// how the frames kept up ("PERF …" lines on stdout). No test runner attached, so its accessibility snapshots
/// don't skew the numbers.
@MainActor final class PerfDrive: NSObject {
    /// Posted with the drawer's drag in points, or nil to let go.
    static let drag = Notification.Name("PerfDriveDrag")
    /// Posted with true or false: open or close the drawer as its button does.
    static let snap = Notification.Name("PerfDriveSnap")

    private var link: CADisplayLink?
    private var gaps: [Double] = []
    private var stamps: [Double] = []   // ms since reset, per gap: where in the switch the slow frames fell
    private var began: CFTimeInterval = 0
    private var last: CFTimeInterval = 0
    private var budget: Double = 0
    private var onTick: ((CFTimeInterval) -> Void)?

    static func run(_ client: VisionClient) async {
        if let i = CommandLine.arguments.firstIndex(of: "--swipe-drive") {   // PROFILE-TEMP
            try? await Task.sleep(for: .seconds(4))
            // `--swipe-drive <title>` measures on the chat whose title starts so: an idle one, or the sweep of a live
            // tool row (ScanRenderer) is in the figures too.
            if i + 1 < CommandLine.arguments.count, let chat = client.chats.first(where: { $0.title.hasPrefix(CommandLine.arguments[i + 1]) }) {
                client.select(chat: chat.id)
                try? await Task.sleep(for: .seconds(2))
            }
            print("PERF chat \(client.activeChat?.title.prefix(40) ?? "none"): \(client.messages.count) messages")
            let drive = PerfDrive()
            drive.start()
            for _ in 0..<3 { await drive.swipe(cycles: 4, width: 260); drive.report("swipe") }
            for _ in 0..<2 { await drive.snaps(4) }
            drive.stop()
            print("PERF done")
            return
        }
        guard let i = CommandLine.arguments.firstIndex(of: "--perf-drive"), i + 1 < CommandLine.arguments.count else { return }
        let title = CommandLine.arguments[i + 1]
        try? await Task.sleep(for: .seconds(4))
        guard let heavy = client.chats.first(where: { $0.title.hasPrefix(title) }),
              let light = client.chats.first(where: { $0.id != heavy.id }) else { print("PERF no chat titled \(title)"); return }
        let drive = PerfDrive()
        drive.start()
        func open(_ id: String) { client.select(chat: id) }   // as a tap in the drawer does (ChatsView.open)
        for pass in 0..<4 {
            open(light.id)
            try? await Task.sleep(for: .seconds(2))
            if pass == 0 { BubbleHeights.forget() }   // the first pass opens the heavy chat as if never seen
            drive.reset()
            let built = BubbleHeights.builtUnknown
            open(heavy.id)
            try? await Task.sleep(for: .seconds(2))
            drive.report(pass == 0 ? "switch in (cold)" : "switch in")
            print("PERF   \(BubbleHeights.builtUnknown - built) bubbles built with no height known, \(client.messages.count) messages")
        }
        for (name, id) in [("swipe heavy", heavy.id), ("swipe light", light.id), ("swipe heavy", heavy.id)] {
            open(id)
            try? await Task.sleep(for: .seconds(2))
            await drive.swipe(cycles: 4, width: 260)
            drive.report(name)
        }
        drive.stop()
        print("PERF done")
    }

    private func start() {
        let link = CADisplayLink(target: self, selector: #selector(tick))
        link.preferredFrameRateRange = CAFrameRateRange(minimum: 60, maximum: 120, preferred: 120)
        link.add(to: .main, forMode: .common)
        self.link = link
    }

    private func stop() { link?.invalidate() }

    private func reset() {
        gaps = []
        stamps = []
        began = 0
        last = 0
    }

    @objc private func tick(_ link: CADisplayLink) {
        if began == 0 { began = link.timestamp }
        if last > 0 { gaps.append((link.timestamp - last) * 1000); stamps.append((link.timestamp - began) * 1000) }
        last = link.timestamp
        budget = (link.targetTimestamp - link.timestamp) * 1000
        onTick?(link.targetTimestamp)
    }

    /// Out to `width` and back `cycles` times, a second each, set every frame as a drag gesture would.
    private func swipe(cycles: Int, width: CGFloat) async {
        reset()
        await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
            var began: CFTimeInterval = 0
            onTick = { [weak self] now in
                if began == 0 { began = now }
                let t = now - began
                guard t < Double(cycles) else {
                    self?.onTick = nil
                    NotificationCenter.default.post(name: Self.drag, object: nil)
                    done.resume()
                    return
                }
                NotificationCenter.default.post(name: Self.drag, object: width * 0.5 * (1 - cos(2 * .pi * t)))
            }
        }
    }

    /// Open and close the drawer `count` times as its button would, letting each snap run its course, and prints how
    /// the frames kept up snap by snap (the median one and the worst), which a total over all of them blurred.
    private func snaps(_ count: Int) async {
        var dropped: [Int] = [], late: [Double] = []
        for _ in 0..<count {
            for open in [true, false] {
                reset()
                NotificationCenter.default.post(name: Self.snap, object: open)
                try? await Task.sleep(for: .seconds(0.6))
                let slow = gaps.filter { $0 > budget * 1.5 }
                dropped.append(slow.count)
                late.append(slow.reduce(0) { $0 + $1 - budget })
            }
        }
        dropped.sort(); late.sort()
        print(String(format: "PERF snap: %d snaps, dropped median %d worst %d, late median %.0f ms worst %.0f ms (budget %.1f ms)",
                     dropped.count, dropped[dropped.count / 2], dropped.last ?? 0, late[late.count / 2], late.last ?? 0, budget))
        reset()
    }

    private func report(_ name: String) {
        let slow = gaps.filter { $0 > budget * 1.5 }
        let worst = gaps.max() ?? 0
        let late = slow.reduce(0) { $0 + $1 - budget }
        print(String(format: "PERF %@: %d frames, %d dropped, worst %.0f ms, %.0f ms late in all (budget %.1f ms)",
                     name, gaps.count, slow.count, worst, late, budget))
        let when = zip(stamps, gaps).filter { $0.1 > budget * 1.5 }.map { String(format: "%.0fms +%.0f", $0.0, $0.1) }
        if !when.isEmpty { print("PERF   slow frames at: " + when.joined(separator: ", ")) }
        reset()
    }
}
#endif

struct ChatView: View {
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    @State private var draft = ""
    @State private var attachments: [Attachment] = []
    @State private var pickedPhotos: [PhotosPickerItem] = []
    @State private var showPhotos = false
    @State private var showFiles = false
    @State private var attach: AttachMode?          // the popover above the "+", or the camera / photos card in the composer's slot

    enum AttachMode { case menu, camera, photos }
    @State private var uploading = false
    @State private var showSettings = false
    @State private var showPhoneModels = false
    @State private var showNotifications = false   // `--open notifications` (simulator screenshots)        // `--open phone-models` (simulator screenshots)
    @State private var showWelcome = false            // nothing paired yet: the first-launch screen
    @State private var showFolders = false            // the folder picker, from an empty chat's folder line
    @State private var showSessions = false
    @State private var showScheduled = false   // a tap on the Next Up widget
    #if DEBUG
    @State private var showGlances = false     // `--open widgets`: the widgets' faces, with what the computer says
    #endif
    @State private var showUsage = false
    @State private var contextNote: String?           // the gauge's readout, shown just above the composer
    @State private var beforeRewrite: String?         // what was typed and not sent when a sent message's Edit (or a question of Conductor's) took the composer
    /// Live voice mode, inside the chat: the words stream into the transcript and the composer stays live.
    @StateObject private var call = VoiceCall()
    /// The composer's microphone: dictation into the draft.
    @StateObject private var dictation = Dictation()
    /// Where the dictated words land: the field's caret.
    @State private var composerCaret = ComposerCaret()
    /// Distinguishes a newly started call from an old start task still waiting on a permission prompt.
    @State private var voiceSessionID: UUID?
    /// The model chip was tapped and the sheet is wanted; `modelSheetShown` is the sheet itself, a beat behind when the
    /// keyboard has to go first.
    @State private var modelsExpanded = false
    @State private var modelSheetShown = false
    /// The keyboard was up when the model sheet opened: it comes back when the sheet goes, as in the Claude app.
    @State private var refocusAfterSheet = false
    @StateObject private var picker = ModelPickerState()
    @State private var attachFrame: CGRect = .zero    // the "+" in global coordinates; the attach card grows out of it
    @State private var attachHole: CGRect = .zero     // the open menu or card in global coordinates; the lid leaves it live
    @State private var attachMenuSize: CGSize = .zero
    /// A scout's Threads at once as picked in the "+" menu, until the machine has it.
    @State private var pickedThreads: (project: String, count: Int)?
    @State private var savingThreads: Task<Void, Never>?
    @State private var closingFromCard = false
    @State private var cardSize: CGSize = .zero     // the camera / photos card, so the menu's glass can morph to and from it
    /// The menu opened with the keyboard up: it and its cards live in the keyboard's window, over the keys, ChatGPT style.
    @State private var overKeyboard = false
    @State private var screenHeight: CGFloat = 0     // measured by the keyboard layer
    @State private var showChats = false
    /// The chat screen is sliding for the drawer, until it comes to rest (see SideDrawer.away).
    @State private var drawerAway = false
    @State private var inputFocused = false
    @State private var composerFrame: CGRect = .zero
    /// Shell mode: `!` typed into the empty composer, the next line runs on the computer instead of going to Vision.
    @State private var shellMode = false
    @State private var composerCard: CGRect = .zero   // the composer card itself on the chat card; the attach menu lines up with it
    @State private var composerRowHeight: CGFloat = 40   // the controls row under the field, measured: room is kept for it
    /// `compactTarget`, taken up one beat later inside an animation: the card, the field and the pill then change shape
    /// as one, on the keyboard's own curve, where an animation scoped to the contents left the card snapping ahead of them.
    @State private var compactComposer = false
    @State private var pageBox: CGRect = .zero        // the chat page on the chat card; the attach menu is placed in it
    /// The user message sent from this screen most recently; it gets pinned to the top so the reply reads downward.
    @State private var pinnedTurn: UUID?
    /// The latest user message already on screen: a turn that was there before (a busy chat opened mid-reply, its
    /// earlier history landing underneath later) is no send, and never gets pinned.
    @State private var seenTurn: UUID?
    /// True for a moment after a chat is opened, while its transcript may still be loading.
    @State private var opening = false
    /// Bumped on every chat open, so a timer left over from an earlier open (fast switching) does nothing.
    @State private var openGeneration = 0
    /// Earliest messages not drawn yet while a chat comes on screen (see `stageIn`).
    @State private var heldBack = 0
    @State private var stagedChat: String?   // the chat `heldBack` was set for (see earlierMessages)
    /// That chat had nothing to show when it was staged (its history still on the way, as when it is opened from
    /// another computer's row): the history is staged in its turn when it lands.
    @State private var stagedEmpty = false
    /// The transcript as it last drew before a switch (TranscriptShotter), fading out over the next chat's.
    @State private var swapShot: UIImage?
    @State private var swapShotOpacity = 1.0
    /// The new chat's transcript waits out the old one's picture, then fades in where it stands (see fadeSwapShot).
    @State private var incomingOpacity = 1.0
    @State private var shotter = TranscriptShotter.Box()
    /// The message a search hit opened the chat at, lit for a moment (see jumpToFound).
    @State private var found: Message.ID?
    /// A chat just opened is still filling in above the fold (its history landing, pictures arriving): the scroll
    /// holds its bottom still, in the same layout pass, until a drag, the keyboard or a new turn takes over.
    @State private var settling = false
    /// The latest line is out of sight under the composer: the jump arrow is offered.
    @State private var endHidden = false
    /// Where that line ends on screen, kept off the view's state so scrolling never redraws the chat.
    @State private var endMark = EndMark()
    /// After a tap on the jump arrow the view rides the reply down as it streams, until it ends or you drag.
    @State private var following = false
    /// A scripted scroll (the send glide or a jump) is under way; the arrow stays down meanwhile.
    @State private var gliding = false
    /// Bumped for every scripted scroll and every drag, so a glide's late follow-up knows it was overtaken.
    @State private var glideGeneration = 0
    /// Where the transcript sat when the finger now dragging it landed; gone once that drag ends. A swipe for the drawer
    /// scrolls the transcript by its vertical wobble before the drawer claims it, then freezes it there (scrolling is off
    /// while the drawer is out) until it snapped back on closing; the drawer's pull puts it back here instead. Only a
    /// drag still under way counts: an earlier scroll's start kept for a moment glided a swipe straight after it back
    /// to where that scroll began.
    @State private var dragFrom: CGFloat?
    /// Where the transcript sits, and where it sat as the drawer's trip began (see DrawerHold).
    @State private var drawerHold = DrawerHold()
    @State private var transcriptScroll = ScrollPosition()

    /// The plan approval waiting on the user. It is answered from a bar above the composer, never the
    /// question card, which would cover the plan before it could be read.
    private var waitingPlan: Question? {
        guard let form = client.pendingQuestions, form.questions.count == 1,
              let q = form.questions.first, q.header == "Plan" else { return nil }
        return q
    }

    /// The question card: any form but a plan approval.
    private var shownQuestions: Binding<QuestionForm?> {
        Binding(
            get: { waitingPlan == nil ? client.pendingQuestions : nil },
            set: { if $0 == nil { client.pendingQuestions = nil } })
    }

    var body: some View {
        SideDrawer(isOpen: $showChats, away: $drawerAway, swipeEnabled: !pickerExpanded && attach == nil) {
            ChatsView(isDrawerOpen: $showChats, onClose: { withAnimation(SideDrawerMotion.animation) { showChats = false } })
                .equatable()
        } content: {
            chatScreen
        }
        #if DEBUG
        .task { await PerfDrive.run(client) }
        #endif
        // Read through a binding, here and for drawerAway below: read in this body, every open and close redrew the
        // whole chat screen (a long transcript's worth) at the start of the snap, and the snap stuttered. For the same
        // reason the frames below are measured on the chat card (SideDrawerMotion.card), which a slide doesn't move.
        .onDrawerChange($showChats) { open in
            if open { inputFocused = false }
        }
        .onChange(of: client.editDraft) { _, text in
            // A message taken back to edit (long-press → Edit): into the composer, keyboard up.
            guard let edit = text else { return }
            if client.rewriting != nil || client.answering != nil {
                if beforeRewrite == nil { beforeRewrite = draft }
                attachments = []
            }
            draft = edit.text
            attachments += edit.attachments
            client.editDraft = nil
            inputFocused = true
        }
        // Keep this outside the transcript, whose identity changes with the chat. A live call is
        // owned by the chat that started it, so switching chats must tear it down in the same UI update.
        // A call started on the empty screen opens its chat with the first thing said: that is the
        // call's own chat arriving, not a switch away from it.
        // Leaving a draft for the chat it was opened over keeps the same chat id: the picture taken of the empty
        // screen must still fade, or it sits over that chat for good.
        .onChange(of: draft) { _, text in
            // Written as it changes, so a send (which empties it) or the app being closed leaves the store right.
            ComposerDrafts.put(text, for: composerKey)
        }
        .onChange(of: client.draft == nil) { _, left in
            if left, swapShot != nil { fadeSwapShot() }
        }
        // Each chat keeps what was typed in it and not sent: switching away puts it by, switching back brings it back.
        .onChange(of: composerKey) { old, new in
            dictation.leave()   // what was said so far stays with the message it was said into
            if let kept = beforeRewrite {
                // Left while rewording a sent message: that goes, and what was typed before it stays with its chat.
                beforeRewrite = nil
                if client.rewriting != nil { client.cancelRewrite(); attachments = [] }
                client.cancelAnswer()
                draft = kept
            }
            stashComposer(for: old)
            draft = ComposerDrafts.take(new)
        }
        .onChange(of: client.activeChatID) { old, new in
            shellMode = false
            // A call begun on an empty draft (phone or machine chat) carries on into the chat its first words opened.
            if old != nil, client.callMovedTo == nil || client.callMovedTo != new { endVoice(chat: old) }
            client.callMovedTo = nil
            if swapShot != nil { fadeSwapShot() }
        }
    }

    private var pickerExpanded: Bool { modelsExpanded }

    /// With no chat open the pill shows the defaults the next chat starts on, effort included. It stays through a
    /// computer's hello (a switch between two of them), so the row doesn't blink.
    private var showsEffort: Bool {
        (client.connection == .online || (client.connection == .connecting && client.isConfigured)) && !client.onPhone
            && (!client.effort.isEmpty || (client.active == nil && !(picker.effort ?? "").isEmpty))
    }
    private var threadsKey: String { "\(client.activeProject?.id ?? "")|\(client.connection == .online)" }
    /// How many more photos and videos the message can take: the cap counts what the composer already holds.
    private var mediaRoom: Int { max(0, RecentPhotosGrid.maxSelection - attachments.filter { $0.file == nil }.count) }
    /// The camera or photos card is filling the composer's slot.
    private var cardOpen: Bool { attach != nil && attach != .menu }

    /// The main screen: the chat, a scout's like any other (its name and threads are the title).
    private var chatScreen: some View {
        let away = client.awayOnScreen
        return chatPage
        // The chat picked lives on a computer that is off: a page says so in its place. (Modal, so VoiceOver passes over the
        // chat under it. Hiding that instead wraps it for good, and its composer can't be found by touch any more.)
        .overlay {
            if let away {
                AwayPage(away: away) { drawerButton }
                    .accessibilityElement(children: .contain)
                    .accessibilityAddTraits(.isModal)
                    .transition(.opacity)
            }
        }
        .animation(.smooth(duration: 0.25), value: away == nil)
        .onChange(of: away == nil) { _, here in if !here { inputFocused = false } }
        // While the attach menu or a card is open a window-level lid covers everything but it: nav bar, composer and
        // keyboard look exactly as they do, but nothing highlights or types, a tap or swipe just closes the card.
        .background(TouchLid(active: attach != nil, hole: overKeyboard ? keyboardAttachHole : attachHole) { closeAttach() }.frame(width: 0, height: 0))
        .background(KeyboardLayer(active: inputFocused || (overKeyboard && attach != nil), hole: keyboardAttachHole,
                                  content: keyboardAttachLayer).frame(width: 0, height: 0))
        .onPreferenceChange(AttachHoleKey.self) { attachHole = $0 }
        .onAppear {
            if draft.isEmpty { draft = ComposerDrafts.take(composerKey) }
            client.willSwitchChat = { swapShot = shotter.take(); swapShotOpacity = 1 }
            if client.isConfigured {
                client.connect()
            } else if !UserDefaults.standard.bool(forKey: "phoneOnly") || !PhoneModels.shared.anyReady {
                showWelcome = true   // not after "Use it on this iPhone instead", while a model is still there
            }
            #if DEBUG
            if CommandLine.arguments.contains("--compose") { ComposeRequest.pending = true }   // as Message Vision leaves it
            // `--phone-ask "text"`: a new chat on the phone's default model, sent that text (simulator checks).
            if let i = CommandLine.arguments.firstIndex(of: "--phone-ask"), i + 1 < CommandLine.arguments.count {
                let text = CommandLine.arguments[i + 1]
                Task {
                    try? await Task.sleep(for: .seconds(2))
                    showWelcome = false
                    client.startNewChat()
                    if let model = PhoneModels.shared.defaultModel { client.switchModel(model.id) }
                    client.send(text)
                }
            }
            #endif
            if CommandLine.arguments.contains("--drawer-cycle") {   // PROFILE-TEMP
                Timer.scheduledTimer(withTimeInterval: 1.2, repeats: true) { _ in
                    Task { @MainActor in withAnimation(SideDrawerMotion.animation) { showChats.toggle() } }
                }
            }
            takeComposeRequest()
            // Development: `--open model|chats` on launch (simulator screenshots).
            if let i = CommandLine.arguments.firstIndex(of: "--open"), i + 1 < CommandLine.arguments.count {
                DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
                    switch CommandLine.arguments[i + 1] {
                    case "chats": showChats = true
                    // Conductor's chat, and Activity over it (simulator screenshots).
                    case "conductor": client.openConductor()
                    case "activity":
                        client.openConductor()
                        client.conductor.openActivity()
                    case "scout":
                        // The first scout's chat with its sheet up (simulator screenshots).
                        if let first = client.projects.first { client.open(notifiedProject: first.id, thread: "", chat: first.chat, sheet: true) }
                    case "sessions": showSessions = true
                    case "folders": showFolders = true
                    case "usage": showUsage = true
                    #if DEBUG
                    case "widgets": showGlances = true
                    #endif
                    case "settings": showSettings = true
                    #if DEBUG
                    case "notifications": showNotifications = true
                    #endif
                    case "phone-models": showPhoneModels = true
                    case "voice": startVoice()
                    #if DEBUG
                    case "focus-cycle":
                        // Motion hook: a fresh chat, then the keyboard up and down every two seconds.
                        client.startNewChat()
                        Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { _ in inputFocused.toggle() }
                    case "model-sheet", "model-sheet-nokb":
                        // Motion hook: a fresh chat, the keyboard up (or not), then the model sheet as a tap on the chip
                        // opens it. The sheet picks, slides the effort and closes itself (ModelSheet's own hook).
                        client.startNewChat()
                        let keyboard = CommandLine.arguments[i + 1] == "model-sheet"
                        if keyboard { inputFocused = true } else { draft = "Hello" }
                        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
                            withAnimation(PickerMotion.animation) { modelsExpanded = true }
                        }
                    #endif
                    case "question":
                        client.pendingQuestions = QuestionForm(questions: [
                            Question(question: "Which database should the sync layer use?", header: "Storage", multiSelect: false,
                                     options: [.init(label: "SQLite (Recommended)", description: "Local file, zero setup, fine for one user"),
                                               .init(label: "Postgres", description: "Needs a server, scales to many writers"),
                                               .init(label: "Keep JSON files", description: nil)]),
                            Question(question: "Which platforms should it ship on?", header: "Targets", multiSelect: true,
                                     options: [.init(label: "iPhone", description: nil), .init(label: "Mac", description: nil),
                                               .init(label: "Linux terminal", description: nil)]),
                        ])
                    case "switch":
                        // Motion hook: hop between chats as a drawer tap does, every three seconds.
                        Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { _ in
                            let ids = client.chats.map(\.id)
                            guard ids.count > 1 else { return }
                            let next = ids[((ids.firstIndex(of: client.activeChatID ?? "") ?? -1) + 1) % ids.count]
                            var still = Transaction()
                            still.disablesAnimations = true
                            withTransaction(still) { client.select(chat: next) }
                        }
                    case "attach": openAttach()
                    case "attachkb":
                        inputFocused = true
                        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { openAttach() }
                    case "attach-kb":
                        // Keyboard up first, then the menu over it.
                        inputFocused = true
                        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { openAttach() }
                    case "attach-toggle":
                        // Motion hook: open like a tap, hold, close like a tap outside.
                        openAttach()
                        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { closeAttach() }
                    case "attach-kb-toggle":
                        // The same over the keyboard, as ChatGPT's recording.
                        inputFocused = true
                        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { openAttach() }
                        DispatchQueue.main.asyncAfter(deadline: .now() + 3.5) { closeAttach() }
                    default: break
                    }
                }
            }
        }
    }

    /// The chat itself.
    private var chatPage: some View {
        // The composer floats over the transcript so messages scroll under its translucent card.
        transcript
            .opacity(incomingOpacity)
            // Switching chats: the last chat's transcript, as last drawn, goes before the new one comes in.
            .overlay {
                if let swapShot {
                    // The picture is of the whole scroll view, which runs under the bars: laid over all of it, not
                    // centred in the room between them, where it sat low by half of how much taller the top bar is than
                    // the bottom one (most with the drawer out), and the old chat dipped as it was tapped away.
                    Image(uiImage: swapShot)
                        .scaleEffect(0.97 + 0.03 * swapShotOpacity)
                        .opacity(swapShotOpacity).allowsHitTesting(false)
                        .ignoresSafeArea()
                }
            }
            .scrollDisabled(cardOpen)
            .overlay {
                // While the camera or photos card is up the transcript is frozen; a tap on it just closes the card.
                if cardOpen {
                    Color.black.opacity(0.001).ignoresSafeArea().onTapGesture { closeAttach() }.gesture(swipeToClose)
                }
            }
            .overlay(alignment: .bottom) { note(contextNote, edge: .bottom) { contextNote = nil } }
            .composerBar { inputBar.modifier(DrawerBottomRoom()) }
            .overlay {
                // The attach menu grows out of the "+" and covers the composer; tap anywhere off it to close.  It
                // can't hang over the keyboard the way ChatGPT's does: the system draws the keys above every
                // window the app owns, so it sits flush with the composer card's left and bottom edges instead.
                // Always mounted, so its glass visibly grows out of the button and shrinks back into it. The
                // tap-catcher stays mounted too: without it the ZStack shrinks to the menu.
                let open = attach == .menu && !overKeyboard
                let menuLeft = composerCard.minX
                let menuBottom = composerCard.maxY
                let blobOffset = CGSize(width: attachFrame.minX - menuLeft, height: attachFrame.maxY - menuBottom)
                ZStack(alignment: .bottomLeading) {
                    Color.black.opacity(0.001).onTapGesture { closeAttach() }.gesture(swipeToClose).allowsHitTesting(open)
                    attachMenu(open: open, card: cardOpen && !overKeyboard, blobOffset: blobOffset)
                        .background(GeometryReader { g in
                            Color.clear.preference(key: AttachHoleKey.self, value: open ? g.frame(in: .global) : .zero)
                        })
                        .allowsHitTesting(open)
                        .padding(.leading, max(0, menuLeft - pageBox.minX))
                        .padding(.bottom, max(0, pageBox.maxY - menuBottom))
                }
                .ignoresSafeArea()
            }
            // The page's place, for the menu above: measured on the page itself, not on the overlay. A GeometryReader in
            // the overlay rebuilt the whole menu on every frame the chat slid for the drawer, and the overlay's own frame
            // (it ignores the safe area, which SwiftUI works out afresh under the shrink) jittered by fractions of a
            // point per frame, each one redrawing the whole chat screen. The two are the same box whenever the menu is
            // up: the chat lays out with no safe area (SideDrawer), and over the keyboard the menu lives elsewhere.
            .onCardFrame { pageBox = $0 }
        .background {
            ChatPageBackground().ignoresSafeArea()
            ConductorSheetHost(conductor: client.conductor)
                .onChange(of: client.answering == nil) { _, over in
                    // Conductor's question was answered, here or elsewhere: what was being typed before it comes back,
                    // unless there are words in the composer still.
                    guard over, let kept = beforeRewrite, client.rewriting == nil else { return }
                    beforeRewrite = nil
                    if draft.isEmpty { draft = kept }
                }
        }
        .navigationTitle("Vision")
        .navigationBarTitleDisplayMode(.inline)
        // No bar: just the buttons floating over the chat, no title or background; a fade at the top
        // edge keeps messages scrolling up from clashing with the clock.
        // (A project's chat keeps the title slot: its name and threads sit there.)
        .toolbar(removing: client.activeProject == nil ? .title : nil)
        .toolbarBackground(.hidden, for: .navigationBar)
        // The main screen fades only the strip under the clock and battery, not down past its buttons. Conductor's has a
        // title and its strip there, which words scrolling up behind them would make unreadable: it fades past those.
        .softScrollEdges(top: client.onConductor)
        .overlay(alignment: .top) { StatusBarFade() }
        // A call lights the edge of the screen, over the fade and under the top bar's buttons.
        .overlay {
            ZStack {
                if client.inCall { CallGlow(engine: call.engine, accent: theme.accent ?? .accentColor).transition(.opacity) }
            }
            .animation(.easeInOut(duration: 0.5), value: client.inCall)
            .ignoresSafeArea()
            .allowsHitTesting(false)
            .accessibilityHidden(true)
        }
        // The model sheet, as in the Claude app: every provider's models as rows, the effort slider under them.
        .sheet(isPresented: $modelSheetShown) { ModelSheet(state: picker, isPresented: $modelsExpanded) }
        // Swiped away: the sheet only says so once it has gone.
        .onChange(of: modelSheetShown) { _, shown in if !shown { modelsExpanded = false } }
        .onChange(of: modelsExpanded) { _, open in
            guard open else {
                // The sheet drops away at once on its own quick slide (see SheetDismissWatcher) and the keyboard
                // only starts back once it is off screen: rising under it, UIKit laid the sheet out again above the
                // keys, and it hung there as a blank slab while the composer bounced mid-screen.
                modelSheetShown = false
                DispatchQueue.main.asyncAfter(deadline: .now() + SheetDismissWatcher.slideDuration) {
                    if refocusAfterSheet && !modelsExpanded { refocusAfterSheet = false; inputFocused = true }
                }
                return
            }
            guard inputFocused else { modelSheetShown = true; return }
            // Keyboard up: it goes first, the composer riding it down, and the sheet follows a beat behind, rising as
            // the keys fall (the Claude app's timing). Presented in the same turn, UIKit takes the keyboard away
            // itself: the chat snaps to its keyboard-less layout and the sheet turns up most of the way through its
            // rise. Held back until the keys have landed, the screen sits still for a third of a second first.
            refocusAfterSheet = true
            inputFocused = false
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { if modelsExpanded { modelSheetShown = true } }
        }
        // Under the top bar, so put on before it: over the whole page it lay on the clock, which the drawer leaves no safe
        // area for (see SideDrawer).
        .overlay(alignment: .top) { toastView }
        // The buttons are a top bar of the chat's own (`chatBar`), not the navigation bar's, which under the drawer's
        // shrink laid itself out lower and snapped back as the chat landed.
        // Conductor's chat has how things stand on a strip under them.
        .topBar {
            VStack(spacing: 0) {
                chatBar
                if client.onConductor && !client.inCall {
                    ConductorStrip(conductor: client.conductor, online: client.connection == .online)
                }
            }
        }
        .sheet(isPresented: $showSettings) { SettingsView() }
        .sheet(isPresented: $showPhoneModels) { NavigationStack { PhoneModelsView() } }
        .sheet(isPresented: $showNotifications) { NavigationStack { NotificationsView() } }
        .fullScreenCover(isPresented: $showWelcome) { WelcomeView() }
        .sheet(isPresented: $showFolders) {
            FolderPickerView(title: client.hasOtherMachines ? "New chat" : "New chat in a folder",
                             onPickOn: { saved, path in
                                 showFolders = false
                                 client.startNewChat(on: saved, in: path)
                             }) { path in
                showFolders = false
                moveEmptyChat(to: path)
            }
            .presentationDetents([.fraction(0.88), .large])
            .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showSessions) {
            SessionsView()
                .presentationDetents([.fraction(0.88), .large])
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showUsage) {
            UsageView(selected: usageProvider)
                .presentationDetents([.fraction(0.88), .large])
                .presentationDragIndicator(.visible)
        }
        .sheet(isPresented: $showScheduled) {
            ScheduledView()
                .presentationDetents([.fraction(0.88), .large])
                .presentationDragIndicator(.visible)
        }
        #if DEBUG
        .sheet(isPresented: $showGlances) { GlancesPreview() }
        #endif
        .onOpenURL { open(link: $0) }
        .onReceive(NotificationCenter.default.publisher(for: ComposeRequest.now)) { _ in takeComposeRequest() }
        .sheet(item: shownQuestions) { form in
            QuestionSheet(form: form) { client.answer($0) }
                .interactiveDismissDisabled()
        }
        // A project's chat coming on screen (or the socket coming back to it) fetches its threads; frames keep them live.
        .task(id: threadsKey) {
            if let project = client.activeProject?.id, client.connection == .online {
                await client.refreshThreads(project: project)
                // What its threads showed while this phone was away came with no reply, so nothing else would
                // bring it in: the chat's history is read again, and the previews it lacks are added.
                if let chat = client.activeChatID { await client.fetchHistory(chat: chat) }
            }
        }
    }

    /// A chat's top bar: the drawer, the project's name and threads, and the usage ring (the voice settings mid-call).
    private var chatBar: some View {
        ChromeBar {
            drawerButton
        } title: {
            // A project's chat: its name and threads as the title; a tap opens the project.
            if client.onConductor { ConductorTitle() } else { ThreadStrip() }
        } trailing: {
            // Mid-call the corner turns to the voice's settings, as in the Claude app.
            if client.inCall {
                Button { showSettings = true } label: {
                    ChromeGlyph { Image(systemName: "gearshape") }.chromeButtonLabel()
                }
                .chromeButton()
                .accessibilityLabel("Settings")
                .transition(.opacity.combined(with: .scale(scale: 0.8)))
            } else {
                usageButton
                    .transition(.opacity.combined(with: .scale(scale: 0.8)))
            }
        }
    }

    /// ☰: opens the drawer.
    private var drawerButton: some View {
        Button { withAnimation(SideDrawerMotion.animation) { showChats = true } } label: { ChromeGlyph { chatsButtonLabel }.chromeButtonLabel() }
            .chromeButton()
            .accessibilityLabel("Chats")
    }

    /// The usage ring: how much of this brain's tightest window is spent, as a number in a ring the colour of the
    /// widgets' (green, yellow, red); a tap opens Usage. Moves as a reply ends when the reply says its limits, else read again,
    /// at most once every 15 seconds.
    private var usageButton: some View {
        Button { showUsage = true } label: {
            UsageRing(percent: usagePercent).chromeButtonLabel()
        }
        .accessibilityLabel(usagePercent.map { "Usage, \(Int($0.rounded())) percent used" } ?? "Usage")
        .accessibilityHint(usageProvider.map { ProviderStyle.title($0) } ?? "")
        .task(id: "\(client.connection == .online)-\(client.busy)-\(usageProvider.map { client.usageKey($0) } ?? "")") {
            guard client.connection == .online, !client.busy else { return }
            await client.refreshUsageForRing(usageProvider)
        }
        .chromeButton()
    }

    private var usageProvider: String? {
        if let active = client.active { return active.provider }
        guard let tab = picker.tab else { return nil }
        return client.providers.first { $0.label == tab }?.name ?? tab.lowercased()
    }

    private var usagePercent: Double? {
        let mine = usageProvider.flatMap { client.usageRow($0) }
        let windows = mine?.windows.filter { $0.usedPercent != nil } ?? []
        return (windows.first { $0.label == "Current session" } ?? windows.first)?.usedPercent
    }

    /// A widget tapped (`vision://…`, see GlanceLink): the screen it was about.
    private func open(link url: URL) {
        guard url.scheme == "vision" else { return }
        switch url.host() {
        case "compose": inputFocused = true
        case "talk": whenReady { client.connection == .online } then: { startVoice() }
        case "conductor":
            if client.conductorChat != nil { client.openConductor() } else { showChats = true }
        case "usage": showUsage = true
        case "scheduled": showScheduled = true
        case "project":
            if let id = url.pathComponents.dropFirst().first, let project = client.projects.first(where: { $0.id == id }) {
                client.openProject(project)
            } else {
                showScouts()
            }
        case "projects": showScouts()
        case "chat":
            if let id = url.pathComponents.dropFirst().first {
                let machine = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "machine" }?.value
                client.open(notifiedChat: id, machine: machine)
                ThreadsLiveActivity.shared.read(chat: id)   // it may have been the Lock Screen card that was tapped
                switch GlanceLink.Then(rawValue: URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "then" }?.value ?? "") {
                case .reply: whenReady { client.activeChatID == id && client.connection == .online } then: { inputFocused = true }
                case .read:
                    whenReady { client.activeChatID == id && client.connection == .online && lastReply != nil } then: {
                        if let text = lastReply, client.readAloud.reading != text { client.readAloud.toggle(text) }
                    }
                case nil: break
                }
            }
        case "chats": showChats = true
        default: break
        }
    }

    /// The latest finished reply of the chat on screen.
    private var lastReply: String? {
        guard let last = client.messages.last(where: { $0.role == .assistant }), !last.streaming, !last.text.isEmpty else { return nil }
        return last.text
    }

    /// What a link asks for once the app is there: it may have been shut, or on another computer, when it was tapped.
    private func whenReady(_ ready: @escaping () -> Bool, then act: @escaping () -> Void) {
        Task {
            for _ in 0..<60 {
                if ready() { act(); return }
                try? await Task.sleep(for: .milliseconds(200))
            }
        }
    }

    /// Message Vision (Lock Screen, Control Center): keyboard up, once.
    private func takeComposeRequest() {
        guard ComposeRequest.pending else { return }
        ComposeRequest.pending = false
        inputFocused = true
    }

    /// The scouts are a section of the drawer: a link to them opens it.
    private func showScouts() {
        withAnimation(SideDrawerMotion.animation) { showChats = true }
    }

    // MARK: transcript

    /// The transcript as drawn: queued messages wait in the strip above the composer instead, so the
    /// streaming reply never shoves them down, and land here when their turn starts.
    private var shown: [Message] { client.messages.filter { !$0.queued } }

    /// The folder picked from the empty screen: a draft just takes it. An open chat's folder is fixed when
    /// it opened, so a draft starts in the new one instead, and the empty chat it replaces is closed rather
    /// than left behind in the list. A chat in a terminal is left alone: closing it would quit that terminal.
    private func moveEmptyChat(to path: String) {
        let old = client.active
        let unused = client.messages.isEmpty
        client.startNewChat(in: path)
        if let old, unused, !old.busy, old.source != "terminal", old.id != client.conductorChat {
            client.close(chat: old.id)
        }
    }

    /// One of `transcript`'s earlier bubbles. Apart from it because Xcode 26.6 can't type-check the two as one expression.
    private func earlierRow(_ message: Message, drawn: Bool) -> some View {
        BubbleSlot(message: message, client: client, drawn: drawn).id(message.id)
            .background { FoundFlash(on: found == message.id) }
    }

    private var transcript: some View {
        ScrollViewReader { proxy in
            ScrollView {
                // A plain VStack: lazy rows have estimated heights off screen, which makes scrollTo lurch.
                VStack(alignment: .leading, spacing: 12) {
                    // A chat seen before: its bubbles stand in at their height until scrolled near (BubbleSlot), so
                    // switching back in builds a screen of bubbles, not the thread. The last few draw at once (on
                    // screen when there is no pinned turn to fill it); the rest within reach follow a frame later.
                    ForEach(Array(earlierMessages.enumerated()), id: \.element.id) { i, message in
                        earlierRow(message, drawn: earlierMessages.count - i <= 3)
                    }
                    // Claude-app style: the sent message scrolls to the top and the reply streams into the space
                    // under it.  The turn is a screen-tall frame rather than a measured spacer, so the reply growing
                    // or the status line vanishing never changes the content height and nothing on screen shifts.
                    ZStack(alignment: .top) {
                        if !pinnedMessages.isEmpty {
                            // Sized by layout from the scroll view's own height, so it shrinks in step with the
                            // keyboard: no extra scroll room appears and nothing jumps.
                            Color.clear.containerRelativeFrame(.vertical) { height, _ in max(0, height - 24) }
                        }
                        VStack(alignment: .leading, spacing: 12) {
                            ForEach(pinnedMessages) { message in
                                MessageBubble(message: message, client: client).id(message.id)
                                    .background { FoundFlash(on: found == message.id) }
                            }
                            // The end of what's written, not of the turn's screen-tall frame: the jump arrow aims here.
                            Color.clear.frame(height: 0).id("end")
                                .onGeometryChange(for: CGFloat.self) { $0.frame(in: .named(SideDrawerMotion.card)).maxY } action: { y in
                                    endMark.y = y
                                    endMoved(proxy)
                                }
                        }
                    }
                    Color.clear.frame(height: 1).id("bottom")
                }
                .padding(.horizontal, 12)
                // None under the bottom marker: scrolled to it is scrolled to the very end, where the settle anchor holds.
                .padding(.top, 8)
                // A chat coming on screen draws still: no inherited animation fades its bubbles in or slides the
                // earlier ones into place as they land. On the content, not the scroll view: there it also took
                // the animation off the scroll view's own cross-fade in. (Before `openAtBottom` has run, `opening`
                // is still the last chat's: the staging check covers the first frame.)
                .transaction { if opening || stagedChat != client.activeChatID { $0.animation = nil } }
                .background { TranscriptShotter(box: shotter) }
            }
            // Whatever room it's offered, decided here: asked for its size (the composer bar asks on every layout), a
            // scroll view measures everything in it, and a long transcript took most of a chat switch measuring.
            .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
            // An empty chat's scout sits over the scroll view, not in it: in it, it was sized to the room the keyboard
            // left, which changes in one step as the keyboard starts up, so the scout leapt there. Here it keeps to
            // the room above the composer and rides with it, on the keyboard's own curve.
            .overlay {
                if shown.isEmpty {
                    EmptyChatView(onSetUp: { showWelcome = true },
                                  // The line rides along under a drawer swipe, so the finger lifts on it: that's a swipe, not a tap.
                                  onPlace: { if !drawerAway { showFolders = true } })
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .padding(.bottom, 40)
                        // A call's dock is taller than the composer: the scout glides up with it (the dock's own
                        // spring, see inputBar) instead of leaping to the new middle in one frame.
                        .animation(.spring(duration: 0.35, bounce: 0.1), value: client.inCall)
                }
            }
            // Measures an edit's one-line rows, so edits far off screen can stand in at their height undrawn.
            .background { EditMetricsProbe().padding(.horizontal, 12) }
            // Open at the bottom, but once settled never re-anchor: the keyboard covers the transcript instead of
            // shifting it.
            .defaultScrollAnchor(.bottom, for: .initialOffset)
            .defaultScrollAnchor(settling ? .bottom : nil, for: .sizeChanges)
            // While a chat is opening its content grows above the fold (held-back bubbles, history) and its room
            // changes (insets arriving late, the card sliding home): the offset watch below keeps it on its bottom.
            // Not a `scrollTo("bottom")` from here: under the card's slide that came up a few points short for a frame.
            .scrollDismissesKeyboard(.interactively)
            .simultaneousGesture(SpatialTapGesture(coordinateSpace: .global).onEnded { tap in
                // The safe-area composer can share this recogniser; only taps outside it dismiss typing.
                guard !composerFrame.contains(tap.location) else { return }
                ReplySelection.release(unlessAt: tap.location)
                inputFocused = false
                settling = false   // a row opened by the tap grows downwards, not shoving what's above it up
            })
            // A drag lets go of a followed reply, and of any glide still under way.
            .scrollPosition($transcriptScroll)
            // The drawer never moves the transcript: wherever it sat as the chat left for the drawer, it sits when the
            // chat is home again. Scrolling is off for the whole trip, so any move meanwhile isn't the reader's: the
            // scroll view re-settling under the shrink, a point or so each trip and far more on some screens.
            // (From the top of the content, the insets taken off, which is what `scrollTo(y:)` counts in.)
            .onScrollGeometryChange(for: [CGFloat].self) {
                [$0.contentOffset.y + $0.contentInsets.top, max(0, $0.contentSize.height - $0.containerSize.height)]
            } action: { was, at in
                let y = at[0], bottom = at[1]
                drawerHold.y = y
                if !showChats && !drawerAway { drawerHold.rest = y }
                PROBELOG("offset \(y) bottom \(bottom) held \(String(describing: drawerHold.held)) gliding \(drawerHold.gliding) open \(showChats) away \(drawerAway) opening \(opening)")
                // A chat opening has nothing of the drawer's to hold: it sits at its own bottom as its history lands
                // above. Held there too, in the same measure: under the card's slide home a scroll to the bottom
                // came up a few points short, and the transcript stepped down as the drawer landed.
                if settling, pinnedTurn == nil {
                    guard !drawerHold.putting else { return }
                    if drawerAway || showChats {
                        // Under the slide, a real step only: the measure itself wavers by half a point there, and
                        // chasing that moved text that was standing still.
                        if abs(y - bottom) > 1.5 { putBottom(bottom) }
                    } else if abs(y - bottom) > 0.3 {
                        // Home: the card's last easing-in drags it a point short of its end, a pixel a frame, and
                        // it is put back as it goes. Left, the whole point was made up in one step as the history
                        // landed. This scroll takes in the same frame, which a spot by number does not: as the
                        // history lands the offset stays put, and that frame would show whatever is now there.
                        drawerHold.putting = true
                        proxy.scrollTo("bottom", anchor: .bottom)
                        DispatchQueue.main.async { drawerHold.putting = false }
                    }
                    return
                }
                // The reader has scrolled off while the rest of the thread is still landing above: each batch pushes
                // everything down by its height, and left alone the page skipped that far back mid-flick. Moved along
                // with it on the scroll view itself, which takes in this frame and leaves a flick its speed.
                if drawerHold.landing, pinnedTurn == nil, was.count == 2 {
                    let grew = bottom - was[1]
                    if grew > 1, abs(y - (was[0] + grew)) > grew / 2 { shotter.shift(by: grew) }
                    return
                }
                if opening { return }
                // On the move it wavers by a fraction of a point a frame, which nobody sees: only a real step is undone.
                guard let held = drawerHold.held, !drawerHold.gliding, !drawerHold.putting, abs(y - held) > 1 else { return }
                putBack(held)
            }
            .onScrollGeometryChange(for: [CGFloat].self) { [$0.contentSize.height, $0.containerSize.height, $0.contentInsets.top, $0.contentInsets.bottom] } action: { _, g in
                PROBELOG("geometry content \(g[0]) container \(g[1]) insets \(g[2]) \(g[3]) open \(showChats) away \(drawerAway)")
            }
            .onDrawerChange($drawerAway) { away in
                PROBELOG("away \(away) open \(showChats) y \(drawerHold.y) held \(String(describing: drawerHold.held)) dragFrom \(String(describing: dragFrom))")
                guard away else {
                    // At rest: out, the hold stays for the way back; home, it lasts out the tail of the snap (the
                    // spring is still easing in by hundredths of a point, and the transcript crept with it).
                    guard let held = drawerHold.held else { return }
                    drawerHold.gliding = false
                    if abs(drawerHold.y - held) > 0.1 { putBack(held) }
                    guard !showChats else { return }
                    drawerHold.trips += 1
                    let trip = drawerHold.trips
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) {
                        guard drawerHold.trips == trip, !showChats, !drawerAway, let held = drawerHold.held else { return }
                        if abs(drawerHold.y - held) > 0.1 { putBack(held) }
                        drawerHold.held = nil
                    }
                    return
                }
                // A pull that began as a drag on the transcript, claimed by the drawer while the finger is still down:
                // back to where the finger landed, gliding.
                drawerHold.trips += 1
                if let from = dragFrom {
                    dragFrom = nil
                    drawerHold.held = from
                    drawerHold.gliding = true
                    drawerHold.glides += 1
                    let glide = drawerHold.glides
                    withAnimation(SideDrawerMotion.animation) { transcriptScroll.scrollTo(y: from) }
                    DispatchQueue.main.asyncAfter(deadline: .now() + SideDrawerMotion.duration + 0.02) {
                        guard drawerHold.glides == glide, drawerHold.gliding else { return }
                        drawerHold.gliding = false
                        if let held = drawerHold.held, abs(drawerHold.y - held) > 0.1 { putBack(held) }
                    }
                } else if drawerHold.held == nil, !opening {
                    // Not for a chat picked in the drawer, on its way in: `rest` is still where the last chat sat.
                    drawerHold.held = drawerHold.rest
                }
            }
            // A reply riding down, a new turn or another chat moves the transcript for its own reasons.
            .onChange(of: shown.count) { _, _ in drawerHold.held = nil }
            .onChange(of: following) { _, _ in drawerHold.held = nil }
            .onScrollPhaseChange { _, phase, context in
                guard phase == .interacting else { dragFrom = nil; return }
                drawerHold.held = nil   // the reader's own scroll
                dragFrom = context.geometry.contentOffset.y + context.geometry.contentInsets.top   // as `scrollTo(y:)` counts
                glideGeneration += 1
                gliding = false
                following = false
                settling = false
            }
            .onChange(of: inputFocused) { _, focused in
                if focused { settling = false }
            }
            // Outside the tap recogniser above, so tapping the arrow leaves the keyboard alone.
            .overlay(alignment: .bottom) { jumpButton(proxy) }
            .onChange(of: composerFrame) { _, _ in endMoved(proxy) }
            .onChange(of: shown.count) { _, _ in
                guard !shown.isEmpty else { return }
                defer { seenTurn = shown.last(where: { $0.role == .user })?.id }
                if opening {
                    // History landing for a chat we just opened: stay glued to the bottom, no send choreography.
                    stageIn()
                    scrollToBottom(proxy, animated: false)
                } else if let turn = newTurn {
                    // The bubble and its frame land below the fold unanimated (nothing on screen moves), then once
                    // laid out the scroll glides the bubble to the top.
                    pinnedTurn = turn
                    following = false
                    settling = false
                    let generation = beginGlide()
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) {
                        withAnimation(Self.sendAnimation) { proxy.scrollTo(turn, anchor: .top) }
                    }
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.7) {
                        if glideGeneration == generation { gliding = false }
                    }
                } else if pinnedTurn == nil, shown.last?.updates.isEmpty ?? true {
                    scrollToBottom(proxy)
                }
            }
            // What a job says comes into view for a reader who has the end of the chat in sight, and leaves one who is
            // further up where they are.
            .onChange(of: shown.last?.updates) { _, _ in newsLands(proxy) }
            .onChange(of: shown.last?.id) { _, _ in
                if opening { scrollToBottom(proxy, animated: false) }
            }
            .onChange(of: client.activeChatID) { _, _ in openAtBottom(proxy) }
            // A hit in the chat already on screen: no opening to wait for.
            .onChange(of: client.findInChat) { _, words in if !words.isEmpty && !opening { jumpToFound(proxy) } }
            .onChange(of: client.findMessage) { _, id in if id != nil && !opening { jumpToFound(proxy) } }
            .onChange(of: client.busy) { _, busy in
                call.busyChanged(busy)
                if !busy { following = false }
            }
            .onAppear { openAtBottom(proxy) }
            // A history that lands after its chat came on screen is a chat opening, not a dozen messages arriving:
            // staged the same, or every bubble of a long thread was built in the one frame, mid-fade.
            .onChange(of: shown.isEmpty) { _, empty in
                guard !empty, stagedEmpty else { return }
                if shown.count > 12 { openAtBottom(proxy) } else { stagedEmpty = false }
            }
            // A fresh scroll view per chat: the old one's indicator and offset never animate across the swap. (A
            // picture of the old one fades out over the new, see `swapShot`: SwiftUI's own transition never ran here.)
            .id(client.activeChatID)
        }
    }

    /// Fade-through from the chat that was on screen: its picture (taken in `select`, before anything changed) is
    /// over the new transcript already. It goes first, quickly, and only then does the new one fade in, so two
    /// screens of text never sit on top of each other half-faded. In place: a rise read as the transcript shifting.
    private func fadeSwapShot() {
        swapShotOpacity = 1
        incomingOpacity = 0
        // Picked from the drawer, the card is still sliding home: the old picture rides most of that, and the new text
        // only shows once the card has all but stopped. Faded in sooner, it was seen creeping sideways as it appeared.
        let hold = showChats || drawerAway ? 0.18 : 0
        DispatchQueue.main.async {
            withAnimation(.easeIn(duration: Self.swapOut).delay(hold)) { swapShotOpacity = 0 }
            withAnimation(.easeOut(duration: hold > 0 ? 0.26 : Self.swapIn).delay(hold + Self.swapOut)) {
                incomingOpacity = 1
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + hold + Self.swapOut + 0.1) { if swapShotOpacity == 0 { swapShot = nil } }
        }
    }
    /// The transcript back where the drawer found it, in one step.
    private func putBack(_ y: CGFloat) {
        PROBELOG("putBack \(y) from \(drawerHold.y)")
        drawerHold.putting = true
        var still = Transaction()
        still.disablesAnimations = true
        withTransaction(still) { transcriptScroll.scrollTo(y: y) }
        DispatchQueue.main.async { drawerHold.putting = false }
    }

    /// The transcript on its bottom edge again, in one step (while a chat settles).

    /// The transcript on its bottom again, in one step (while a chat settles): as the history lands above, the
    /// offset stays where it was and the screen would show whatever is now there. Put there by number, the one
    /// scroll that lands exactly under the card's slide, and the pin taken off again at once: the scroll view goes
    /// back to its last pinned spot whenever the card moves, and that spot is stale the moment more lands.
    private func putBottom(_ y: CGFloat) {
        PROBELOG("putBottom \(y) from \(drawerHold.y) away \(drawerAway) open \(showChats)")
        drawerHold.putting = true
        var still = Transaction()
        still.disablesAnimations = true
        withTransaction(still) { transcriptScroll.scrollTo(y: y) }
        DispatchQueue.main.async {
            withTransaction(still) { transcriptScroll = ScrollPosition() }
            drawerHold.putting = false
        }
    }

    static let swapOut: TimeInterval = 0.16
    static let swapIn: TimeInterval = 0.32

    /// A chat coming on screen always starts at its bottom: scroll now, again once the new transcript has laid
    /// out, keep snapping there while its history is still arriving from the machine, and hold the bottom still
    /// while its pictures arrive.
    private func openAtBottom(_ proxy: ScrollViewProxy) {
        drawerHold.held = nil
        stagedChat = client.activeChatID
        stagedEmpty = shown.isEmpty
        pinnedTurn = nil
        seenTurn = shown.last(where: { $0.role == .user })?.id
        following = false
        // No restore point from the last chat's transcript for this one to land on.
        dragFrom = nil
        // No pin: the scroll view's own bottom anchor holds it while the chat settles (see putBottom).
        transcriptScroll = ScrollPosition()
        glideGeneration += 1
        gliding = false
        opening = true
        settling = true
        openGeneration += 1
        let generation = openGeneration
        let drawn = Perf.begin("Open chat")
        stageIn()
        scrollToBottom(proxy, animated: false)
        DispatchQueue.main.async { scrollToBottom(proxy, animated: false); Perf.end("Open chat", drawn) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
            if openGeneration == generation { opening = false; jumpToFound(proxy) }
        }
        // Pictures fetched from the machine can land well after that, over a slow connection especially.
        DispatchQueue.main.asyncAfter(deadline: .now() + 3.0) { settle(generation, checks: 0) }
    }

    /// Lets go of the bottom once the chat has what the machine holds of it. A cold launch draws the transcript it
    /// kept and hears from the machine seconds later: let go on a timer alone, the news landed under the fold and
    /// the chat sat short of its end. A touch lets go at once, as ever; with no machine to hear from, half a minute.
    private func settle(_ generation: Int, checks: Int) {
        guard openGeneration == generation, settling else { return }
        guard client.historyLanded(client.activeChatID) || checks >= 54 else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { settle(generation, checks: checks + 1) }
            return
        }
        // A beat more: what just landed is still being laid out.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
            if openGeneration == generation { settling = false }
        }
    }

    /// Opened from a search hit (`client.findInChat`): the newest message holding every word is scrolled to the
    /// middle and lit for a moment, once its chat has settled at the bottom. Not on the phone (it holds the last 60
    /// rows), the chat just stays at its bottom.
    private func jumpToFound(_ proxy: ScrollViewProxy) {
        let target = client.findInChat
        let words = target.lowercased().split(separator: " ").map(String.init)
        let messageID = client.findMessage
        client.findInChat = ""
        client.findMessage = nil
        guard let hit = shown.last(where: { m in
            if let messageID { return m.id == messageID }
            return !words.isEmpty && words.allSatisfy { m.text.lowercased().contains($0) }
        }) else { return }
        heldBack = 0
        settling = false
        following = false
        DispatchQueue.main.async {
            withAnimation(.easeInOut(duration: 0.35)) { proxy.scrollTo(hit.id, anchor: .center) }
            found = hit.id
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.8) { if found == hit.id { found = nil } }
        }
    }

    /// The last dozen bubbles draw at once and the rest follow once the screen is still (see landWhenStill), so
    /// laying out a long thread never shares frames with the drawer's slide.  The scroll holds its bottom while the earlier
    /// bubbles land (see `settling`), so nothing visible moves: a scrollTo here ran before their layout and left
    /// the old bottom's offset, near the top of the full thread, on screen for a few frames.
    private func stageIn() {
        heldBack = max(0, shown.count - 12)
        drawerHold.landing = false
        guard heldBack > 0 else { return }
        // The generation, not the chat id: hopping A → B → A quickly must not let A's first timer land early.
        let generation = openGeneration
        DispatchQueue.main.asyncAfter(deadline: .now() + SideDrawerMotion.duration + 0.1) { landWhenStill(generation) }
    }
    /// The landing waits for a still screen: the card home and at rest, the swap's fade done. Building a batch of
    /// bubbles takes a few frames' worth of time; on a moving screen those frames were dropped, and the last of
    /// the card's slide and of the fade-in jumped. Back out to the drawer meanwhile, it waits for that trip too.
    private func landWhenStill(_ generation: Int) {
        guard openGeneration == generation, heldBack > 0 else { return }
        guard !drawerAway, swapShot == nil else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { landWhenStill(generation) }
            return
        }
        // A beat past the card's arrival: its spring is still easing in, and the new chat still fading up.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
            if drawerAway { landWhenStill(generation) } else { land(generation) }
        }
    }


    /// The held-back bubbles, a batch a frame, nearest the bottom first: in one go a long thread stalled the
    /// screen for as long as all of them took to build. Bubbles seen before stand in (BubbleSlot), so a batch of
    /// those costs nothing much.
    private func land(_ generation: Int) {
        guard openGeneration == generation, heldBack > 0 else { return }
        let landed = Perf.begin("Land history")
        var still = Transaction()
        still.disablesAnimations = true
        drawerHold.landing = true
        withTransaction(still) { heldBack = max(0, heldBack - 16) }
        DispatchQueue.main.async { Perf.end("Land history", landed) }
        if heldBack > 0 { DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { land(generation) } } else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { if heldBack == 0 { drawerHold.landing = false } }
        }
    }

    /// A user turn that has just landed and is not pinned yet.  Sent from the phone it arrives alone; sent from the
    /// machine's terminal it arrives together with the reply's streaming bubble, so anything after it must still be
    /// streaming: a finished reply (or a history reload) behind it means it is old news.
    private var newTurn: Message.ID? {
        guard let i = shown.lastIndex(where: { $0.role == .user }) else { return nil }
        let turn = shown[i]
        guard turn.id != pinnedTurn, turn.id != seenTurn, shown[(i + 1)...].allSatisfy({ $0.streaming }) else { return nil }
        return turn.id
    }

    /// Index of the pinned user message, if it is still the latest user message on screen.
    private var pinnedIndex: Int? {
        guard let pinned = pinnedTurn, let i = shown.lastIndex(where: { $0.role == .user }),
              shown[i].id == pinned else { return nil }
        return i
    }

    private var earlierMessages: ArraySlice<Message> {
        // The frame a chat comes on screen draws before `openAtBottom` has staged it (onChange runs after the
        // body): held back here too, else the whole thread was built, torn down and built again.
        // Staged while empty, its history here now: held back the same until `openAtBottom` has run again.
        let staged = stagedChat == client.activeChatID && !(stagedEmpty && shown.count > 12)
        let held = staged ? heldBack : max(0, shown.count - 12)
        return shown[..<(pinnedIndex ?? shown.count)].dropFirst(held)
    }

    private var pinnedMessages: ArraySlice<Message> {
        pinnedIndex.map { shown[$0...] } ?? []
    }

    /// The send scroll's curve.
    private static let sendAnimation = Animation.spring(duration: 0.6, bounce: 0)
    /// The follow ride's curve: short enough that lines landing a few times a second blend into one motion.
    private static let followAnimation = Animation.spring(duration: 0.3, bounce: 0)

    private func scrollToBottom(_ proxy: ScrollViewProxy, animated: Bool = true) {
        if animated {
            withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo("bottom", anchor: .bottom) }
        } else {
            proxy.scrollTo("bottom", anchor: .bottom)
        }
    }

    // MARK: jump arrow

    /// Starts a scripted scroll; the returned generation tells its follow-up whether a drag or another glide took over.
    private func beginGlide() -> Int {
        glideGeneration += 1
        gliding = true
        return glideGeneration
    }

    /// The latest line moved, or the composer did: ride it down if following, otherwise offer the arrow once it
    /// sinks under the composer.  The marker sits a row's spacing below the text, hence the margin.
    private func endMoved(_ proxy: ScrollViewProxy) {
        guard composerFrame.height > 0 else { return }
        let below = endMark.y - composerFrame.minY
        newsLands(proxy)   // (what moved it may be news this hears of before the view does)
        if endMark.landing { return }
        if following && !gliding {
            // Each new line lands as a short glide, not a hop: a reply arrives a line at a time, so an instant
            // scroll made the ride stutter at every wrap.
            if below > 2 { withAnimation(Self.followAnimation) { proxy.scrollTo("end", anchor: .bottom) } }
            return
        }
        let hidden = below > 16
        if hidden != endHidden { endHidden = hidden }
    }

    /// A job has said something at the end of the chat: with the end in sight, it is brought into view once it is laid
    /// out. Once for each thing said.
    private func newsLands(_ proxy: ScrollViewProxy) {
        let news = shown.last?.updates.last
        guard news != endMark.news else { return }
        endMark.news = news
        endMark.landing = news != nil && !opening && !endHidden && !following && !gliding && dragFrom == nil
        guard endMark.landing else { return }
        let generation = glideGeneration
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) {
            guard glideGeneration == generation, endMark.y - composerFrame.minY > 2 else { return }
            withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo("end", anchor: .bottom) }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) {
            guard endMark.news == news else { return }   // the next one is landing
            endMark.landing = false
            endMoved(proxy)
        }
    }

    /// Glides to the latest line, then follows the reply from there if it is still coming.
    private func jumpToEnd(_ proxy: ScrollViewProxy) {
        let generation = beginGlide()
        withAnimation(.spring(duration: 0.4, bounce: 0)) { proxy.scrollTo("end", anchor: .bottom) }
        // Following starts once the glide lands: a follow scroll mid-glide would cut it short.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.45) {
            guard glideGeneration == generation else { return }
            gliding = false
            following = client.busy
            endMoved(proxy)
        }
    }

    /// ChatGPT's arrow: a small glass button just above the composer while the latest line is out of sight below it.
    private func jumpButton(_ proxy: ScrollViewProxy) -> some View {
        let offered = endHidden && !following && !gliding && !opening && !cardOpen
        return ZStack {
            if offered {
                Button { jumpToEnd(proxy) } label: {
                    Image(systemName: "arrow.down")
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(Color.primary)
                        .frame(width: 36, height: 36)
                        .contentShape(Circle())
                }
                .buttonStyle(.plain)
                .modifier(ComposerGlass(interactive: true, radius: 18))
                .accessibilityLabel("Jump to latest")
                .transition(.scale(scale: 0.85).combined(with: .opacity).combined(with: .offset(y: 8)))
            }
        }
        .animation(.spring(duration: 0.28, bounce: 0.2), value: offered)
        .padding(.bottom, 10)
    }

    // MARK: status

    /// The chat list button, with a badge while another chat is working or waiting on you.
    private var chatsButtonLabel: some View {
        let others = client.chats.filter { $0.id != client.active?.id }
        return Image(systemName: "list.bullet")
            .overlay(alignment: .topTrailing) {
                ChatsButtonDot(waiting: others.contains { $0.waiting }, working: others.contains { $0.busy },
                               onConductor: client.onConductor, conductor: client.conductor)
            }
    }

    // MARK: input

    /// Interactive Liquid Glass composer with model and action controls underneath.
    private var inputBar: some View {
        VStack(spacing: 8) {
            // A scout's chat keeps its threads in sight: what is running, and finished work with Merge.
            if let project = client.activeProject, ScoutDock.has(client.threads[project.id] ?? []) {
                ScoutDock(project: project, compact: inputFocused)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            // Messages waiting behind the reply, as faded bubbles just above the composer.
            if client.messages.contains(where: \.queued) {   // no empty slot (and its spacing) when nothing waits
                QueuedStrip(messages: client.messages.filter(\.queued), client: client)
            }
            // (Conductor's workers are on its strip and in Activity.)
            if let chat = client.active, !client.inCall, !client.onConductor,
               let crew = client.crewAgents[chat.id], crew.contains(where: \.needsAttention) {
                ChatCrewBar(chatID: chat.id)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            if let chat = client.active, chat.busy, !client.inCall, AgentsBar.shows(client.liveAgents[chat.id] ?? [], background: chat.background) {
                AgentsBar(rows: client.liveAgents[chat.id] ?? [], background: chat.background, chatID: chat.id)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            if let plan = waitingPlan {
                planBar(plan)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            if let goal = client.active?.goal, !client.inCall {
                goalBar(goal)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            if client.rewriting != nil {
                rewriteBar
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            if let question = client.answering, client.onConductor {
                AnsweringBar(question: question) {
                    draft = beforeRewrite ?? ""
                    beforeRewrite = nil
                    attachments = []
                    client.cancelAnswer()
                }
                .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            if client.onConductor, !client.inCall { ConductorAwayBar(conductor: client.conductor) }
            Group {
                if let attach, attach != .menu, !overKeyboard {
                    // One full-width card in the composer's slot: the camera or the recent-photos grid.
                    attachCard(attach)
                } else if client.inCall {
                    voiceDock
                        .transition(.opacity)   // pinned: it fades in where it sits, no slide up
                } else {
                    composer
                        .transition(.opacity)
                }
            }
            .animation(.spring(duration: 0.35, bounce: 0.1), value: client.inCall)
            .onCardFrame { composerCard = $0 }
            folderLine
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        // Measured with its padding: the transcript's dismiss tap treats this whole strip as "not outside".  Read
        // straight off its geometry: as a bar, its preferences never reach the screen.  Measured on the chat card, which the
        // drawer's slide doesn't move (SideDrawerMotion.card).
        .onCardFrame { composerFrame = $0 }
        .photosPicker(isPresented: $showPhotos, selection: $pickedPhotos, maxSelectionCount: max(1, mediaRoom), selectionBehavior: .ordered, matching: .any(of: [.images, .videos]))
        .fileImporter(isPresented: $showFiles, allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
            switch result {
            case .success(let urls):
                for url in urls {
                    do { attachments.append(try Attachment.file(from: url)) } catch { client.toast = error.localizedDescription }
                }
            case .failure(let error):
                client.toast = "Couldn't open that: \(error.localizedDescription)"
            }
        }
        .onChange(of: pickedPhotos) { _, items in
            guard !items.isEmpty else { return }
            pickedPhotos = []
            Task {
                for item in items {
                    guard mediaRoom > 0 else {
                        client.toast = "Up to \(RecentPhotosGrid.maxSelection) photos and videos in a message."
                        break
                    }
                    do {
                        if item.supportedContentTypes.contains(where: { $0.conforms(to: .movie) }) {
                            uploading = true  // converting: the send button shows its spinner
                            defer { uploading = false }
                            guard let movie = try await item.loadTransferable(type: PickedMovie.self) else {
                                client.toast = "Couldn't load that video. Please choose it again."
                                continue
                            }
                            defer { try? FileManager.default.removeItem(at: movie.url) }
                            attachments.append(try await VideoClip.attachment(from: AVURLAsset(url: movie.url)))
                            continue
                        }
                        guard let data = try await item.loadTransferable(type: Data.self),
                              let image = UIImage(data: data) else {
                            client.toast = "Couldn't load that photo. Please choose it again."
                            continue
                        }
                        attachments.append(Attachment(image: image))
                    } catch {
                        client.toast = "Couldn't load that: \(error.localizedDescription)"
                    }
                }
            }
        }

    }

    private var composer: some View {
        VStack(alignment: .leading, spacing: 14) {
            if !attachments.isEmpty {
                AttachmentStrip(attachments: $attachments)
                    .disabled(uploading)
                    .drawerSwipeGuard()   // it scrolls sideways itself
            }
            if !draft.isEmpty && !call.engine.interimTranscript.isEmpty {
                Text(call.engine.interimTranscript)
                    .themeFont(size: 18)
                    .foregroundStyle(Color.primary)
                    .lineLimit(6)
                    .padding(.horizontal, 8)
            }
            // The field, with the controls row under it; collapsed (`compactComposer`), the row lies alongside it instead.
            ZStack(alignment: .bottom) {
            VStack(alignment: .leading, spacing: 14) {
            ComposerField(text: $draft, focused: $inputFocused, caret: composerCaret,
                          placeholder: placeholder,
                          fadesPlaceholder: swapShot != nil,
                          liveText: draft.isEmpty ? call.engine.interimTranscript : "",
                          hidesCaret: client.inCall,
                          disabled: uploading,
                          inert: attach != nil,
                          onInertKey: { closeAttach() },
                          onGenmoji: { attachments.append(Attachment(image: $0)) },
                          onPictures: { pictures in
                              for picture in pictures {
                                  guard mediaRoom > 0 else {
                                      client.toast = "Up to \(RecentPhotosGrid.maxSelection) photos and videos in a message."
                                      break
                                  }
                                  attachments.append(Attachment(image: picture))
                              }
                          },
                          onBang: client.canShell && client.active != nil && !client.inCall ? { shellMode = true } : nil,
                          onDeleteEmpty: { shellMode = false },
                          plain: shellMode)
                // While typing, a drag on the text (a selection handle, the cursor) is the text's: the drawer
                // keeps its hands off, with room for the handles' knobs above and below the lines.
                .background {
                    if inputFocused { Color.clear.padding(.vertical, -24).drawerSwipeGuard() }
                }
                .padding(.horizontal, 8 - ComposerField.handleRoom)   // the field's own room for the handles, given back
                .padding(.top, compactComposer ? 0 : 6)
                // Collapsed, it sits between the "+" and the buttons on the right, centred on them.
                .padding(.leading, compactComposer ? 44 : 0)
                .padding(.trailing, compactComposer ? 140 : 0)
                .frame(minHeight: compactComposer ? composerRowHeight : nil)
                if !compactComposer { Color.clear.frame(height: composerRowHeight) }
            }
            // Every control in this row is guarded: a press that slides never pulls the chats drawer out.
            HStack(alignment: .center, spacing: 8) {
                attachButton
                    .drawerSwipeGuard()
                // One button, "Opus 5.5 Medium ⌃", the effort small and grey after the model: it opens the model card.
                ModelPickerButton(state: picker, isExpanded: $modelsExpanded, chevron: false,
                                  detail: showsEffort ? picker.selectedEffortTitle(fallback: client.effort) : nil)
                    .padding(.horizontal, 10)
                    .background(Capsule().fill(Color.primary.opacity(0.07)).frame(height: 32))
                    .contentShape(Capsule())
                    .drawerSwipeGuard()
                    .layoutPriority(1)
                    // Always in the row, so it fades in where it stands instead of popping in at the row's final place.
                    // Gone quickly on the way down and in a beat late on the way up, so it never shows through the
                    // placeholder crossing its spot. Only the fade takes this timing: its place still moves with the row.
                    .animation(compactComposer ? .easeOut(duration: 0.1) : .easeIn(duration: 0.18).delay(0.14)) {
                        $0.opacity(compactComposer ? 0 : 1)
                    }
                    .allowsHitTesting(!compactComposer)
                    .accessibilityHidden(compactComposer)
                Spacer(minLength: 0)
                if client.connection == .online, !client.inCall, let ctx = client.context {  // a call needs the room
                    // In the row collapsed too, faded like the model: taken out as the composer folds, it was left
                    // fading where it stood while the row slid away from it.
                    contextButton(tokens: ctx.tokens, window: ctx.window)
                        .drawerSwipeGuard()
                        .animation(compactComposer ? .easeOut(duration: 0.1) : .easeIn(duration: 0.18).delay(0.14)) {
                            $0.opacity(compactComposer ? 0 : 1)
                        }
                        .allowsHitTesting(!compactComposer)
                        .accessibilityHidden(compactComposer)
                }
                if dictation.state != .idle {
                    DictationMeter(dictation: dictation)
                }
                // The Claude app's pair: the microphone (dictation), then the voice disc, or send once there's text.
                if canDictate {
                    dictationButton
                        .drawerSwipeGuard()
                }
                if dictation.state == .recording {
                    finishDictationButton
                        .drawerSwipeGuard()
                } else if canStartVoice && dictation.state == .idle {
                    voiceButton
                        .drawerSwipeGuard()
                }
                if dictation.state == .idle {
                    trailingButton
                        .drawerSwipeGuard()
                }
            }
            .padding(.leading, 2)
            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { composerRowHeight = $0 }
            }
        }
        .padding(.horizontal, 12)
        .padding(.top, compactComposer ? 8 : 12)
        .padding(.bottom, compactComposer ? 8 : 10)
        // Sits behind the controls, so the buttons and the field still win a tap; anywhere else in the
        // card starts typing, and a tap while typing is a no-op rather than a dismiss.
        .background {
            Color.clear
                .contentShape(RoundedRectangle(cornerRadius: 30, style: .continuous))
                .onTapGesture { focusInput() }
        }
        .modifier(ComposerGlass(interactive: true, radius: theme.composerRadius ?? 30))
        .overlay {
            // Shell mode: a pink border, as the terminal's input box gets.
            RoundedRectangle(cornerRadius: theme.composerRadius ?? 30, style: .continuous)
                .strokeBorder(Color.shellPink, lineWidth: 1.5)
                .opacity(shellMode ? 1 : 0)
                .animation(.easeInOut(duration: 0.2), value: shellMode)
                .allowsHitTesting(false)
        }
        .overlay {
            // A /goal, typed or under way: a teal border, over Plan's green.
            RoundedRectangle(cornerRadius: theme.composerRadius ?? 30, style: .continuous)
                .strokeBorder(Color.goalTeal, lineWidth: 1.5)
                .shadow(color: .goalTeal.opacity(0.6), radius: 6)
                .opacity(goalLook ? 1 : 0)
                .animation(.easeInOut(duration: 0.2), value: goalLook)
                .allowsHitTesting(false)
        }
        .overlay {
            PlanGlow(radius: theme.composerRadius ?? 30, active: planMode)
                .opacity(planMode && !goalLook ? 1 : 0)
                .animation(.easeInOut(duration: 0.45), value: planMode)
        }
        .onChange(of: inputFocused) { _, focused in
            if focused { closePickers() }
        }
        .onChange(of: compactTarget, initial: true) { old, new in
            if old == new { compactComposer = new } else { withAnimation(ComposerMotion.keyboard) { compactComposer = new } }
        }
    }

    /// Any chat nobody is typing in: the composer is one row, "+", the placeholder and the call button, as
    /// in the Claude app; a tap in opens it up with the model under the field. The line under the greeting names
    /// the computer and folder meanwhile.
    private var compactTarget: Bool {
        !inputFocused && draft.isEmpty && attachments.isEmpty && !client.inCall && !shellMode && dictation.state == .idle
            && !pickerExpanded && !refocusAfterSheet && call.engine.interimTranscript.isEmpty
    }

    /// The model and effort sliders leave the keyboard up; a key press while one is open only shuts it.
    private func closePickers() {
        withAnimation(PickerMotion.animation) { modelsExpanded = false }
    }

    /// Plan mode, switched from the "+" menu. Auto is the norm and shows nothing; plan, the one that changes
    /// what a send does, turns the composer itself green: its edge glows and the send button follows.
    private var planMode: Bool { client.connection == .online && client.mode == "plan" }

    /// The composer is teal while a `/goal` is typed or under way (never in shell mode, nor for a scout, which has its own goal).
    private var goalLook: Bool {
        guard !shellMode else { return false }
        if client.active?.goal != nil { return true }
        return client.canGoal && client.active?.source != "phone" && (client.active?.project ?? "").isEmpty && ChatGoal.typed(draft)
    }

    /// Over the composer while a `/goal` runs: which turn it is on, what must be true, and Clear.
    private func goalBar(_ goal: ChatGoal) -> some View {
        HStack(spacing: 8) {
            Image(systemName: "target").foregroundStyle(Color.goalTeal).accessibilityHidden(true)
            Text("Turn \(goal.turn) of \(goal.max)").monospacedDigit().fixedSize()
            Text(goal.condition)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .frame(maxWidth: .infinity, alignment: .leading)
            Button("Clear", action: client.clearGoal)
                .buttonStyle(.plain)
                .foregroundStyle(Color.goalTeal)
                .frame(minHeight: 34)
                .padding(.horizontal, 10)
                .contentShape(Rectangle())
                .accessibilityLabel("Clear goal")
        }
        .themeFont(.footnote, weight: .medium)
        .padding(.leading, 16)
        .padding(.trailing, 6)
        .background(.regularMaterial, in: Capsule())
        .overlay { Capsule().strokeBorder(Color.goalTeal.opacity(0.35), lineWidth: 1).allowsHitTesting(false) }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("goal-bar")
    }

    /// "+": pops the attach card up out of the button.
    private var attachButton: some View {
        Button {
            if attach != nil { closeAttach() } else { openAttach() }
        } label: {
            Image(systemName: "plus")
                .font(.system(size: 25, weight: .regular))
                .frame(width: 34, height: 40)
                .foregroundStyle(client.connection == .online && !client.onPhone ? Color.primary : Color.secondary)
                // The menu's glass takes the button's place, then hands it back once it has shrunk home.
                .opacity(attach == .menu ? 0 : 1)
                .blur(radius: attach == .menu ? 4 : 0)
                .animation(attach == .menu ? .easeOut(duration: 0.08) : .easeOut(duration: 0.12).delay(0.2), value: attach == .menu)
                .contentShape(Rectangle())
                .onCardFrame { attachFrame = $0 }
        }
        .buttonStyle(PressHapticButtonStyle())
        .disabled(client.connection != .online || client.onPhone || uploading)   // the phone's models read text only
        .accessibilityLabel("Add attachment")
    }

    /// A call is offered whenever the composer is otherwise idle: with something to send, the
    /// trailing slot belongs to sending it.
    private var canStartVoice: Bool {
        // Not while a reply is running: the row is the microphone and Stop then, no voice disc beside them.
        (client.onPhone || client.connection == .online) && !uploading && !client.busy
            && attachments.isEmpty && draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// Live voice mode: Vision's half of a spoken conversation, with the microphone left open.
    private var voiceButton: some View {
        Button {
            // The voice switched off on the computer (Settings, /voice off): nothing there would hear or answer.
            guard client.voiceOn || client.onPhone else {   // a phone chat talks on the phone
                client.toast = "The voice is off on the computer. Turn it on in Settings."
                return
            }
            startVoice()
        } label: {
            Image(systemName: "waveform")
                .font(.system(size: 18, weight: .semibold))
                .frame(width: 38, height: 38)
                .modifier(AccentDisc(style: theme.voiceButton))
                .contentShape(Circle())
                .opacity(client.voiceOn || client.onPhone ? 1 : 0.35)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(client.voiceOn || client.onPhone ? "Live voice" : "Live voice, off on the computer")
    }

    /// The call's dock in the composer's place (see VoiceDock): "+" and the model chip work as they do in the composer.
    private var voiceDock: some View {
        VoiceDock(call: call, onEnd: { endVoice() }) {
            attachButton
        } model: {
            ModelPickerButton(state: picker, isExpanded: $modelsExpanded, chevron: true)
        }
        .drawerSwipeGuard()
    }

    private var placeholder: String {
        if client.inCall { return call.prompt }
        if shellMode { return "Run a command on the computer" }
        if client.onConductor {
            if client.answering != nil { return "Your answer" }
            if !planMode { return "Ask for anything" }   // its name is in the title, and wouldn't fit on a line here
        }
        if planMode { return "Plan with Vision" }
        return compactComposer ? collapsedPlaceholder : "Message Vision"
    }

    /// The collapsed composer's placeholder: the model and effort the next message goes to ("Opus 5.5 · High"),
    /// as the model button that says so is hidden until the composer opens.
    private var collapsedPlaceholder: String {
        let model = picker.selectedLabel(fallback: client.modelLabel)
        guard model != "Model" else { return "Message Vision" }
        return showsEffort ? "\(model) · \(picker.selectedEffortTitle(fallback: client.effort))" : model
    }

    /// The microphone sits beside the voice disc whenever nothing is uploading and nothing else has the microphone.
    private var canDictate: Bool {
        (client.onPhone || client.connection == .online) && !uploading && !shellMode && !client.inCall
    }

    /// The composer's microphone: a tap starts dictating; while it records, a tap throws the recording away.
    private var dictationButton: some View {
        Button {
            switch dictation.state {
            case .idle:
                if attach != nil { closeAttach() }
                client.player.stop()
                Task { await dictation.start(client: client, words: { LiveWords(draft: $draft, caret: composerCaret) }) }
            case .recording: dictation.cancel()
            case .transcribing: break
            }
        } label: {
            Image(systemName: dictation.state == .recording ? "xmark" : "mic")
                .font(.system(size: 19, weight: .regular))
                .foregroundStyle(Color.primary)
                .frame(width: 38, height: 38)
                .background(Circle().fill(Color.primary.opacity(dictation.state == .idle ? 0.07 : 0.12)))
                .contentShape(Circle())
                .contentTransition(.symbolEffect(.replace))
        }
        .buttonStyle(.plain)
        .disabled(dictation.state == .transcribing)
        .accessibilityLabel(dictation.state == .recording ? "Cancel dictation" : "Dictate")
    }

    /// ✓ while dictating: the last words are worked out, and the message is there to read over before sending.
    private var finishDictationButton: some View {
        Button {
            dictation.stop()
        } label: {
            Image(systemName: "checkmark")
                .font(.system(size: 17, weight: .semibold))
                .frame(width: 38, height: 38)
                .modifier(AccentDisc(style: theme.voiceButton))
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Done dictating")
    }

    /// The call runs in this chat, ChatGPT style: what you say and what Vision says stream into the
    /// transcript, and the keyboard still works; anything typed meanwhile is part of the call.
    private func startVoice() {
        guard client.connection == .online || client.onPhone, !client.inCall else { return }
        if attach != nil { closeAttach() }
        client.player.stop()   // the call brings its own engine, and it is about to take the speaker
        dictation.cancel()
        inputFocused = false   // no field mid-call: the dock takes the composer's place
        client.inCall = true
        let chatID = client.activeChatID
        let sessionID = UUID()
        voiceSessionID = sessionID
        CallRemote.end = { endVoice() }   // the island's hang-up
        Task {
            // The task can be scheduled after a chat switch. Do not let that old task acquire the mic.
            guard voiceSessionID == sessionID, client.activeChatID == chatID else { return }
            await call.start(client: client, sessionID: sessionID)
            // Permission prompts are asynchronous, so the chat may have changed while the call started.
            guard voiceSessionID == sessionID, client.activeChatID == chatID else {
                call.stop(sessionID: sessionID, chat: chatID)
                return
            }
        }
    }

    /// `chat`: the chat the call was speaking for when that is no longer the one on screen.
    private func endVoice(chat: String? = nil) {
        CallRemote.end = nil
        guard let sessionID = voiceSessionID else {
            // Every chat switch comes through here: setting it when it's already off would redraw all of the client's watchers.
            if client.inCall { client.inCall = false }
            return
        }
        voiceSessionID = nil
        call.stop(sessionID: sessionID, chat: chat)
        client.inCall = false
    }

    /// Any swipe off the attach menu or card closes it, same as a tap; the drawer's own swipe is off meanwhile.
    private var swipeToClose: some Gesture {
        DragGesture(minimumDistance: 8).onChanged { _ in if attach != nil { closeAttach() } }
    }

    private func openAttach() {
        overKeyboard = inputFocused
        closingFromCard = false
        withAnimation(.spring(duration: 0.32, bounce: 0.12)) { attach = .menu }
    }

    private func closeAttach() {
        closingFromCard = cardOpen   // a card shrinks away on its own; the menu's glass stays hidden behind it
        withAnimation(.spring(duration: 0.3, bounce: 0)) { attach = nil }
    }

    /// The back arrow on the camera or photos card drops back to the menu rather than closing everything.
    private func backToAttachMenu() {
        withAnimation(.spring(duration: 0.35, bounce: 0.25)) { attach = .menu }
    }

    private func expandAttach(_ mode: AttachMode) {
        // Over the keyboard the card lies on the keys, which stay up; in the composer's slot it needs the room.
        if !overKeyboard { inputFocused = false }
        // The card's size before it lays out, so the glass grows straight to it (camera 3:4, photos 340 tall).
        let width = composerCard.width
        cardSize = CGSize(width: width, height: mode == .camera || overKeyboard ? width * 4 / 3 : 340)
        withAnimation(.spring(duration: 0.4, bounce: 0.15)) { attach = mode }
    }

    /// The popover above the "+": a glass list of rows, icon in a circle then the label.  Shut, it is a
    /// "+"-sized blob of glass on the button; glass and rows then scale out of it together as one piece
    /// with a touch of overshoot, and squash back into it the same way (ChatGPT's, measured frame by frame).
    /// With a card open the (hidden) glass takes the card's size, so opening one grows the menu into it and
    /// the back arrow shrinks it back into the menu.
    private func attachMenu(open: Bool, card: Bool, blobOffset: CGSize, fromTop: Bool = false) -> some View {
        let menu = attachMenuSize == .zero ? CGSize(width: 266, height: 215) : attachMenuSize
        // The "+"'s centre, measured from the menu's top-left corner.
        let plus = CGPoint(x: blobOffset.width + attachFrame.width / 2,
                           y: fromTop ? blobOffset.height + attachFrame.height / 2
                                      : menu.height + blobOffset.height - attachFrame.height / 2)
        let cardRect = CGRect(x: 0, y: fromTop ? 0 : menu.height - cardSize.height, width: cardSize.width, height: cardSize.height)
        // Auto or plan lives here with the other things you pick before sending: only for a chat whose
        // Vision says which it is in.
        let plan = client.connection == .online && !client.mode.isEmpty
        let project = client.connection == .online ? client.activeProject : nil
        let last = 2 + (plan ? 1 : 0) + (project == nil ? 0 : 1)
        func arriving(_ row: Int) -> AttachArrival {
            AttachArrival(place: fromTop ? row : last - row, here: open || card, fromTop: fromTop)
        }
        return VStack(spacing: 0) {
            attachRow("camera", "Camera", enabled: UIImagePickerController.isSourceTypeAvailable(.camera)) { expandAttach(.camera) }
                .modifier(arriving(0))
            attachRow("photo", "Photos") { expandAttach(.photos) }.modifier(arriving(1))
            attachRow("paperclip", "Files") { closeAttach(); showFiles = true }.modifier(arriving(2))
            if plan {
                Divider().padding(.vertical, 6).padding(.horizontal, 6).modifier(arriving(3))
                planModeRow.modifier(arriving(3))
            }
            if let project { threadsRow(project).modifier(arriving(last)) }
        }
        .padding(.vertical, 10)
        .padding(.horizontal, 17)
        .frame(width: client.activeProject == nil ? 266 : 296, alignment: .leading)
        .onGeometryChange(for: CGSize.self) { $0.size } action: { attachMenuSize = $0 }
        .modifier(AttachBloom(progress: open || card ? 1 : 0, cardMix: card ? 1 : 0, menu: menu, plus: plus, card: cardRect,
                              glassShown: !card && !closingFromCard, rowsShown: !card))
        // Out fast with a little overshoot, home again with none; this also beats the keyboard layer's own spring.
        .animation(card ? .spring(duration: 0.4, bounce: 0.15)
                   : open ? .spring(duration: 0.32, bounce: 0.12) : .spring(duration: 0.3, bounce: 0),
                   value: (open ? 1 : 0) + (card ? 2 : 0))
    }

    private func attachRow(_ symbol: String, _ title: String, enabled: Bool = true, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 16) {
                Image(systemName: symbol)
                    .font(.system(size: 19, weight: .medium))
                    .frame(width: 42, height: 42)
                    .background(Color(.tertiarySystemFill), in: Circle())
                Text(title).themeFont(size: 21)
                Spacer(minLength: 0)
            }
            .foregroundStyle(.primary)
            .padding(.horizontal, 6)
            .padding(.vertical, 11.5)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressHapticButtonStyle())
        .disabled(!enabled)
        .opacity(enabled ? 1 : 0.4)
    }

    /// An open chat's folder as one plain line under the composer: always in sight, nothing to tap (a chat stays in
    /// the folder it started in). An empty chat says it under its greeting instead; a call's dock has no room for it.
    /// Conductor's is a folder of its own that says nothing: its work is in the projects.
    @ViewBuilder private var folderLine: some View {
        if !shown.isEmpty, !client.inCall, !client.onConductor, attach == nil || attach == .menu,
           let path = client.active?.folder, !path.isEmpty {
            Text(path)
                .themeFont(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .truncationMode(.head)
                .frame(maxWidth: .infinity)
                .padding(.top, -2)
                .allowsHitTesting(false)
                .accessibilityLabel("Working in \(path)")
        }
    }

    /// Plan mode as a switch in the "+" menu: a tick and a green icon when it is on. A tap flips it and
    /// shuts the menu. Plan is what the terminal flips with Shift-Tab: read-only until a plan is approved
    /// (the approval arrives as a question form), the safer way to hand over work from a phone.
    private var planModeRow: some View {
        let plan = client.mode == "plan"
        return Button {
            closeAttach()
            client.setMode(plan ? "auto" : "plan")
        } label: {
            HStack(spacing: 16) {
                Image(systemName: "pause.circle")
                    .font(.system(size: 19, weight: .medium))
                    .foregroundStyle(plan ? Color.green : Color.primary)
                    .frame(width: 42, height: 42)
                    .background(plan ? Color.green.opacity(0.18) : Color(.tertiarySystemFill), in: Circle())
                Text("Plan mode").themeFont(size: 21)
                Spacer(minLength: 0)
                Image(systemName: "checkmark")
                    .font(.system(size: 16, weight: .semibold))
                    .foregroundStyle(Color.green)
                    .opacity(plan ? 1 : 0)
            }
            .foregroundStyle(.primary)
            .padding(.horizontal, 6)
            .padding(.vertical, 11.5)
            .contentShape(Rectangle())
        }
        .buttonStyle(PressHapticButtonStyle())
        .disabled(client.busy)   // the machine refuses a switch mid-reply
        .opacity(client.busy ? 0.4 : 1)
        .accessibilityLabel("Plan mode")
        .accessibilityValue(plan ? "On" : "Off")
        .accessibilityHint(plan ? "Double tap for auto mode, where Vision runs tools without asking."
                                : "Double tap and Vision proposes a plan and waits for your yes.")
    }

    /// How many threads the scout may run at once, in its own chat's "+" menu. It saves once the tapping stops.
    private func threadsRow(_ project: ProjectInfo) -> some View {
        let count = pickedThreads?.project == project.id ? pickedThreads?.count ?? 3 : project.settings.maxThreads
        return HStack(spacing: 16) {
            Image(systemName: "square.stack.3d.up")
                .font(.system(size: 19, weight: .medium))
                .frame(width: 42, height: 42)
                .background(Color(.tertiarySystemFill), in: Circle())
                .accessibilityHidden(true)
            Text("Threads").themeFont(size: 21).lineLimit(1).fixedSize()
                .accessibilityLabel("Threads at once, \(count)")
            Spacer(minLength: 0)
            HStack(spacing: 0) {
                threadsStep("minus", "Fewer threads", to: count - 1, project.id)
                Text("\(count)").themeFont(.body, weight: .medium).monospacedDigit().lineLimit(1).fixedSize().frame(minWidth: 16)
                    .accessibilityHidden(true)
                threadsStep("plus", "More threads", to: count + 1, project.id)
            }
            .background(Color(.tertiarySystemFill), in: Capsule())
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 11.5)
    }

    private func threadsStep(_ symbol: String, _ label: String, to count: Int, _ project: String) -> some View {
        Button {
            pickedThreads = (project, count)
            savingThreads?.cancel()
            savingThreads = Task {
                try? await Task.sleep(for: .milliseconds(500))
                guard !Task.isCancelled else { return }
                do { _ = try await client.saveProject(project, settings: ["max_threads": count]) } catch {
                    if !Task.isCancelled { client.toast = "Couldn't change threads: \(ThreadWords.explain(error))" }
                }
                if !Task.isCancelled { pickedThreads = nil }
            }
        } label: {
            Image(systemName: symbol)
                .font(.system(size: 14, weight: .semibold))
                .frame(width: 34, height: 36)
                .contentShape(Rectangle())
        }
        .buttonStyle(PressHapticButtonStyle())
        .disabled(count < 1)
        .opacity(count < 1 ? 0.35 : 1)
        .accessibilityLabel(label)
    }

    /// A tap on the composer's dead space starts typing.  Ignored while a picker or card owns the slot,
    /// and while the keyboard is already up, so tapping the box again never closes it.
    private func focusInput() {
        if pickerExpanded { closePickers() }
        guard !inputFocused, attach == nil else { return }
        guard !uploading else { return }
        inputFocused = true
    }

    /// Where the menu and card sit over the keyboard: they share their top-left corner, the card is 3:4 across the
    /// composer's width and ends just above the bottom of the screen (ChatGPT's layout).
    private var keyboardAttachOrigin: CGPoint {
        CGPoint(x: composerCard.minX, y: screenHeight - 16 - composerCard.width * 4 / 3)
    }

    private var keyboardAttachHole: CGRect {
        guard overKeyboard, let attach else { return .zero }
        let card = CGSize(width: composerCard.width, height: composerCard.width * 4 / 3)
        return CGRect(origin: keyboardAttachOrigin, size: attach == .menu ? attachMenuSize : card)
    }

    /// The menu and its cards as drawn inside the keyboard's window (KeyboardLayer), in screen coordinates.
    private var keyboardAttachLayer: some View {
        let origin = keyboardAttachOrigin
        let blobOffset = CGSize(width: attachFrame.minX - origin.x, height: attachFrame.minY - origin.y)
        return ZStack(alignment: .topLeading) {
            if overKeyboard, let attach, attach != .menu {
                attachCard(attach, height: composerCard.width * 4 / 3, fromTop: true)
                    .frame(width: composerCard.width)
            }
            attachMenu(open: overKeyboard && attach == .menu, card: overKeyboard && cardOpen, blobOffset: blobOffset, fromTop: true)
                .allowsHitTesting(overKeyboard && attach == .menu)
        }
        // This view sits in another hosting controller, out of reach of withAnimation, so the card animates here.
        .animation(.spring(duration: 0.4, bounce: 0.15), value: attach)
        .offset(x: origin.x, y: origin.y)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .ignoresSafeArea()
        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { screenHeight = $0 }   // the keyboard window's, i.e. the screen's
    }

    /// Camera or the recent-photos grid fills the composer's slot as one full-width card.
    private func attachCard(_ mode: AttachMode, height: CGFloat? = nil, fromTop: Bool = false) -> some View {
        ZStack {
            switch mode {
            case .menu:
                EmptyView()
            case .camera:
                CameraCard(onCapture: { attachments.append(Attachment(image: $0)) }, onClose: closeAttach, onBack: backToAttachMenu)
                    .transition(.opacity)
            case .photos:
                RecentPhotosGrid(gridHeight: height ?? 340, room: mediaRoom,
                                 onPick: { attachments.append(contentsOf: $0); closeAttach() },
                                 onBrowse: { closeAttach(); showPhotos = true },
                                 onBack: backToAttachMenu)
                    .transition(.opacity)
            }
        }
        .frame(maxWidth: .infinity)
        .clipShape(RoundedRectangle(cornerRadius: 30, style: .continuous))
        .onGeometryChange(for: CGSize.self) { $0.size } action: { cardSize = $0 }
        .background(GeometryReader { g in
            Color.clear.preference(key: AttachHoleKey.self, value: g.frame(in: .global))
        })
        // Grows out of, and shrinks back into, the menu's corner by the "+", under the menu's morphing glass.
        .transition(.scale(scale: 0.8, anchor: fromTop ? .topLeading : .bottomLeading).combined(with: .opacity))
    }

    /// The gauge: a tap says the figures, with Compact where the computer can do it for this chat.
    @ViewBuilder private func contextButton(tokens: Int, window: Int) -> some View {
        let said = "\(tokenText(tokens)) of \(tokenText(window)) tokens in context"
        if client.canCompact, client.active?.source == "server" {
            Menu {
                Section(said) {
                    Button("Compact the conversation", systemImage: "arrow.down.right.and.arrow.up.left") { client.compact() }
                        .disabled(client.busy)
                }
            } label: {
                ContextGauge(tokens: tokens, window: window)
                    .id(client.activeChatID)   // another chat's figure is there at once: only this one's own growing rolls
            }
            .accessibilityHint("Shows the figures and Compact")
        } else {
            ContextGauge(tokens: tokens, window: window)
                .id(client.activeChatID)
                .onTapGesture { contextNote = said }
        }
    }

    /// How full the chat's context is: a thin ring and the percentage, orange from 70%, red from 90%.
    private struct ContextGauge: View {
        let tokens: Int
        let window: Int

        private var fraction: Double { min(1, Double(tokens) / Double(max(1, window))) }
        private var percent: Int { Int((fraction * 100).rounded()) }
        private var tint: Color { fraction >= 0.9 ? .red : fraction >= 0.7 ? .orange : .secondary }

        /// The ring alone when the row is short of room, so the model's name keeps its width.
        var body: some View {
            ViewThatFits(in: .horizontal) {
                ring(number: true).fixedSize()
                ring(number: false).fixedSize()
            }
                .animation(.snappy(duration: 0.3), value: fraction)
                .padding(.vertical, 6)
                .contentShape(Rectangle())
        }

        private func ring(number: Bool) -> some View {
            HStack(spacing: 5) {
                ZStack {
                    Circle().stroke(Color(.tertiarySystemFill), lineWidth: 2.5)
                    Circle()
                        .trim(from: 0, to: fraction)
                        .stroke(tint, style: StrokeStyle(lineWidth: 2.5, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                }
                .frame(width: 17, height: 17)
                if number {
                    Text("\(percent)%")
                        .themeFont(.footnote, digits: true)
                        .contentTransition(.numericText(value: Double(percent)))
                        .foregroundStyle(fraction >= 0.7 ? tint : .secondary)
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Context \(percent) percent full, \(tokenText(tokens)) of \(tokenText(window)) tokens")
        }
    }

    /// Whose words the composer holds: the chat on screen, or "new" for a chat not opened yet.
    private var composerKey: String { client.draft != nil ? "new" : (client.activeChatID ?? "new") }

    /// Put the composer's words by for `key`.
    private func stashComposer(for key: String) {
        ComposerDrafts.put(draft, for: key)
    }

    @ViewBuilder
    /// Every icon here is held to the voice disc's 38 points: a 38-point symbol's line runs a few points taller, which
    /// grew the row, and so the composer, the moment the send arrow took the disc's place.
    private var trailingButton: some View {
        if uploading {
            ProgressView().frame(width: 38, height: 38)
        } else if shellMode && !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            Button {
                client.runShell(draft)
                draft = ""
                shellMode = false
            } label: {
                Image(systemName: "arrow.up.circle.fill").font(.system(size: 38)).frame(width: 38, height: 38).foregroundStyle(Color.shellPink)
            }
            .accessibilityLabel("Run command")
        } else if !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !attachments.isEmpty {
            Button { sendDraft() } label: {
                Image(systemName: "arrow.up.circle.fill").font(.system(size: 38)).frame(width: 38, height: 38)
                    .foregroundStyle(goalLook ? AnyShapeStyle(Color.goalTeal) : planMode ? AnyShapeStyle(Color.green) : AnyShapeStyle(.tint))
            }
            .accessibilityLabel(client.replying ? "Send, queued until the reply ends" : "Send")
            .contextMenu {
                // Mid-reply a message queues; a long press sends it into the reply now (Ctrl-X in the terminal).
                if client.replying {
                    Button("Send now", systemImage: "arrow.turn.down.right") { sendDraft(now: true) }
                }
            }
        } else if client.shellRunning && !client.busy {
            Button(action: client.stopShell) {
                Image(systemName: "stop.circle.fill").font(.system(size: 38)).frame(width: 38, height: 38).foregroundStyle(Color.shellPink)
            }
            .accessibilityLabel("Stop command")
        } else if client.busy && !client.replying {
            // The reply is done and only its agents are at work: nothing to stop here (AgentsBar has that), so it is send again.
            Image(systemName: "arrow.up.circle.fill").font(.system(size: 38)).frame(width: 38, height: 38)
                .foregroundStyle(.tertiary)
                .accessibilityHidden(true)
        } else if client.busy {
            Button(action: client.cancel) {
                Image(systemName: "stop.circle.fill").font(.system(size: 38)).frame(width: 38, height: 38)
            }
            .accessibilityLabel("Stop")
        }
    }

    /// Over the composer while a sent message is being reworded: what sending it does, and a way out.
    private var rewriteBar: some View {
        HStack(spacing: 8) {
            Image(systemName: "pencil").foregroundStyle(.secondary).accessibilityHidden(true)
            Text("Sends as a new chat from here")
                .frame(maxWidth: .infinity, alignment: .leading)
            Button {
                client.cancelRewrite()
                draft = beforeRewrite ?? ""
                beforeRewrite = nil
                attachments = []
            } label: {
                Image(systemName: "xmark").foregroundStyle(.secondary).frame(width: 34, height: 34).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Stop editing")
        }
        .themeFont(.footnote, weight: .medium)
        .padding(.leading, 16)
        .padding(.trailing, 6)
        .background(.regularMaterial, in: Capsule())
        .accessibilityIdentifier("rewrite-bar")
    }

    /// "Go ahead with this plan?" with Change it / Start, answering the plan in one tap. Change it says no and
    /// opens the keyboard for what should change.
    private func planBar(_ plan: Question) -> some View {
        HStack(spacing: 8) {
            Text("Go ahead with this plan?")
                .themeFont(.subheadline, weight: .semibold)
                .frame(maxWidth: .infinity, alignment: .leading)
            Button {
                client.answer([plan.question: "No"])
                inputFocused = true
            } label: {
                Text("Change it")
                    .padding(.horizontal, 14)
                    .frame(height: 36)
                    .background(Capsule().fill(Color.primary.opacity(0.08)))
            }
            Button {
                client.answer([plan.question: "Yes"])
            } label: {
                Text("Start")
                    .foregroundStyle(Color(.systemBackground))
                    .padding(.horizontal, 18)
                    .frame(height: 36)
                    .background(Capsule().fill(Color(uiColor: .label)))   // Color.primary goes grey on the material
            }
        }
        .themeFont(.subheadline, weight: .semibold)
        .buttonStyle(.plain)
        .padding(.leading, 16)
        .padding(.trailing, 6)
        .padding(.vertical, 6)
        .background(.regularMaterial, in: Capsule())
    }

    private var toastView: some View {
        note(client.toast, edge: .top) { client.toast = nil }
    }

    /// A few words that slide in from `edge` and clear themselves after three seconds.
    private func note(_ text: String?, edge: Edge, clear: @escaping () -> Void) -> some View {
        Group {
            if let text {
                Text(text)
                    .themeFont(.footnote)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
                    .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 18, style: .continuous))
                    .padding(.horizontal, 16)
                    .padding(edge == .top ? .top : .bottom, 8)
                    .transition(.move(edge: edge).combined(with: .opacity))
                    .task(id: text) {
                        try? await Task.sleep(for: .seconds(3))
                        if !Task.isCancelled { clear() }
                    }
            }
        }
        .animation(.easeInOut, value: text)
    }

    // MARK: actions

    private func sendDraft(now: Bool = false) {
        guard !uploading, client.canTalk else { return }
        if client.onConductor, client.conductor.state?.unreachable != nil {
            UINotificationFeedbackGenerator().notificationOccurred(.warning)   // the bar above says why, and the words stay
            return
        }
        if client.onPhone && !attachments.isEmpty {
            client.toast = "Photos and files go to the computer. The iPhone's models read text only."
            return
        }
        inputFocused = false
        let text = draft
        let photos = attachments
        let chatID = client.activeChatID
        let rewording = client.rewriting != nil
        let answering = client.answering != nil && client.onConductor
        guard !photos.isEmpty else {
            draft = ""
            if rewording {
                beforeRewrite = nil
                Task { await client.resend(text) }
            } else if answering {
                client.sendAnswer(text)
            } else {
                client.send(text, now: now)
            }
            return
        }
        uploading = true
        Task {
            defer { uploading = false }
            do {
                var paths: [String] = []
                for photo in photos {
                    if let path = photo.uploaded {  // taken back from a queued message: already on the machine
                        paths.append(path)
                        continue
                    }
                    if let file = photo.file {
                        paths.append(try await client.uploadFile(file, name: file.lastPathComponent))
                        continue
                    }
                    if let video = photo.video {
                        paths.append(try await client.uploadVideo(video))
                        continue
                    }
                    guard let data = photo.jpegData() else {
                        client.toast = "Couldn't prepare that photo. Your message hasn't been sent."
                        return
                    }
                    paths.append(try await client.upload(data))
                }
                guard client.connection == .online, client.activeChatID == chatID else {
                    client.toast = "Chat changed or disconnected. Your attachments are still here; tap Send to retry."
                    return
                }
                let thumbnails = photos.filter { $0.file == nil }.map(\.image)
                if rewording {
                    beforeRewrite = nil
                    Task { await client.resend(text, images: paths, thumbnails: thumbnails) }
                } else if answering, client.answering != nil {
                    client.sendAnswer(text, images: paths, thumbnails: thumbnails)
                } else {
                    client.send(text, images: paths, thumbnails: thumbnails, now: now)
                }
                draft = ""
                attachments = []
            } catch {
                client.toast = "Upload failed: \(error.localizedDescription). Your attachments are still here; tap Send to retry."
            }
        }
    }
}

private struct AttachHoleKey: PreferenceKey {
    static let defaultValue: CGRect = .zero
    static func reduce(value: inout CGRect, nextValue: () -> CGRect) {
        let next = nextValue()
        if next != .zero { value = next }
    }
}

/// The attach menu's grow and shrink, driven by one animated number so glass and rows always move together.
/// progress 0 is a round blob of glass on the "+", 1 the full menu (a spring may carry it a little past);
/// cardMix then stretches the glass to the camera or photos card.  The rows are the menu at full size scaled
/// by the glass's width and clipped to it, so a squat blob crops them rather than squashing them.
private struct AttachBloom: ViewModifier, Animatable {
    var progress: CGFloat
    var cardMix: CGFloat
    var menu: CGSize
    var plus: CGPoint          // the "+"'s centre from the menu's top-left
    var card: CGRect
    var glassShown: Bool
    var rowsShown: Bool

    var animatableData: AnimatablePair<CGFloat, CGFloat> {
        get { AnimatablePair(progress, cardMix) }
        set { progress = newValue.first; cardMix = newValue.second }
    }

    private static let blob: CGFloat = 44

    func body(content: Content) -> some View {
        let p = progress, d = Self.blob
        let clamped = min(max(p, 0), 1)
        let blob = CGRect(x: plus.x - d / 2, y: plus.y - d / 2, width: d, height: d)
        let rect = mix(mix(blob, CGRect(origin: .zero, size: menu), p), card, cardMix)
        let radius = min(d / 2 + (30 - d / 2) * clamped, min(rect.width, rect.height) / 2)
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .scaleEffect(rect.width / max(menu.width, 1), anchor: .topLeading)
            .offset(x: rect.minX, y: rect.minY)
            .blur(radius: (1 - clamped) * 3)
            .opacity(min(max((p - 0.1) / 0.6, 0), 1))
            .opacity(rowsShown ? 1 : 0)
            .animation(rowsShown ? .easeOut(duration: 0.2).delay(0.06) : .easeIn(duration: 0.12), value: rowsShown)
            .mask(alignment: .topLeading) {
                shape.frame(width: rect.width, height: rect.height).offset(x: rect.minX, y: rect.minY)
            }
            .background(alignment: .topLeading) {
                Color.clear
                    .frame(width: rect.width, height: rect.height)
                    .modifier(ComposerGlass(radius: radius))
                    .offset(x: rect.minX, y: rect.minY)
                    .opacity(min(max(p / 0.1, 0), 1))   // the blob holds till it's home, then goes
                    .opacity(glassShown ? 1 : 0)
                    .animation(glassShown ? .easeOut(duration: 0.08) : .easeOut(duration: 0.2).delay(0.15), value: glassShown)
            }
    }

    private func mix(_ a: CGRect, _ b: CGRect, _ t: CGFloat) -> CGRect {
        CGRect(x: a.minX + (b.minX - a.minX) * t, y: a.minY + (b.minY - a.minY) * t,
               width: a.width + (b.width - a.width) * t, height: a.height + (b.height - a.height) * t)
    }
}

/// The attach menu's rows come in one after another as the glass grows, the one by the "+" first, each rising the last
/// few points out of it. Shut, they go back with the glass as one piece, and only then are put back for next time.
private struct AttachArrival: ViewModifier {
    let place: Int   // counted from the "+"
    let here: Bool
    let fromTop: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func body(content: Content) -> some View {
        let shown = here || reduceMotion
        content
            .opacity(shown ? 1 : 0)
            .scaleEffect(shown ? 1 : 0.86, anchor: .leading)
            .offset(y: shown ? 0 : fromTop ? -18 : 18)
            .animation(here ? .spring(duration: 0.3, bounce: 0.25).delay(0.025 * Double(place)) : .linear(duration: 0.01).delay(0.35), value: here)
    }
}

/// The composer's surface, and the attach menu's and jump arrow's: Liquid Glass under the system theme, a
/// flat card under the others (`Theme.composer`).
struct ComposerGlass: ViewModifier {
    var interactive = false
    var radius: CGFloat = 24
    @Environment(\.theme) private var theme

    func body(content: Content) -> some View {
        content.themeSurface(theme.composer, radius: radius, interactive: interactive)
    }
}

/// The chats and terminal glyphs over the transcript: the tint under the system theme (a toolbar's
/// default), the text colour under the skins.
private struct ChromeGlyph<Label: View>: View {
    @ViewBuilder let label: () -> Label
    @Environment(\.theme) private var theme

    var body: some View {
        if theme.chromeMonochrome {
            label().foregroundStyle(.primary)
        } else {
            label()
        }
    }
}

/// The main screen's top bar: a button at each end and a title in the middle, where the navigation bar put them.
private struct ChromeBar<Leading: View, Title: View, Trailing: View>: View {
    @ViewBuilder let leading: () -> Leading
    @ViewBuilder let title: () -> Title
    @ViewBuilder let trailing: () -> Trailing

    var body: some View {
        HStack(spacing: 0) {
            leading()
            Spacer(minLength: 8)
            trailing()
        }
        .overlay { title() }
        .padding(.horizontal, 20)
        .frame(height: ChromeBarHeight.value)
    }
}

/// In place of a chat whose computer is off: which one, when it was last there, and what can be done meanwhile. The chat
/// opens by itself once that computer is back.
private struct AwayPage<Leading: View>: View {
    let away: AwayChat
    @ViewBuilder let leading: () -> Leading
    @EnvironmentObject private var client: VisionClient
    @Environment(\.theme) private var theme
    @State private var trying = false
    @State private var showSettings = false

    var body: some View {
        let saved = client.savedConnections.first { $0.id == away.machine }
        let name = saved?.name ?? "This computer"
        let refused = client.reach(of: away.machine) == .refused
        ScrollView {
            VStack(spacing: 0) {
                Image(systemName: saved.map(client.symbol) ?? "desktopcomputer")
                    .font(.system(size: 32, weight: .medium))
                    .foregroundStyle(.secondary)
                    .frame(width: 78, height: 78)
                    .background(Color.primary.opacity(0.09), in: RoundedRectangle(cornerRadius: 20, style: .continuous))
                    .padding(.bottom, 20)
                    .accessibilityHidden(true)
                Text(ComputerWords.away(name, refused ? .refused : .offline))
                    .themeFont(.title2, weight: .bold)
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityIdentifier("away-title")
                Text(detail(name, refused: refused))
                    .themeFont(.body)
                    .foregroundStyle(.secondary)
                    .padding(.top, 8)
                    .padding(.bottom, 22)
                PillRow(spacing: 10) {
                    if refused {
                        button("Open its settings") { showSettings = true }
                    } else {
                        button("Try again", working: trying) {
                            trying = true
                            Task {
                                await client.tryAgain(away.machine)
                                trying = false
                            }
                        }
                        .accessibilityIdentifier("away-try-again")
                    }
                    if let place = newChatPlace {
                        button("New chat on \(place)", filled: true) { client.startNewChatWhereItCan() }
                            .accessibilityIdentifier("away-new-chat")
                    }
                }
            }
            .multilineTextAlignment(.center)
            .padding(.horizontal, 32)
            .padding(.vertical, 24)
            .frame(maxWidth: .infinity)
        }
        .scrollBounceBehavior(.basedOnSize)
        .defaultScrollAnchor(.center, for: .alignment)
        .background { ChatPageBackground().ignoresSafeArea() }
        .topBar {
            ChromeBar {
                leading()
            } title: {
                Text(away.title.isEmpty ? "Chat" : away.title)
                    .themeFont(.headline)
                    .lineLimit(1)
                    .padding(.horizontal, 48)   // clear of the button beside it
            } trailing: {}
        }
        .sheet(isPresented: $showSettings) { SettingsView(computer: away.machine) }
    }

    private func detail(_ name: String, refused: Bool) -> String {
        if refused { return "This chat lives on \(name), which doesn't take this iPhone's key any more." }
        let seen = client.lastSeenWords(away.machine).map { " Last seen \($0)." } ?? ""
        return "This chat lives on \(name), so it opens when \(name) is back.\(seen)"
    }

    /// Where a new chat can be had meanwhile: another computer that is on, else this iPhone if it has a model.
    private var newChatPlace: String? {
        client.spareComputer?.name ?? (PhoneModels.shared.anyReady ? "this iPhone" : nil)
    }

    private func button(_ title: String, filled: Bool = false, working: Bool = false, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 7) {
                if working { ProgressView().controlSize(.mini) }
                Text(title).themeFont(.subheadline, weight: .semibold).lineLimit(1)
            }
            .foregroundStyle(filled ? Color.white : Color.primary)
            .padding(.horizontal, 18)
            .frame(minHeight: 44)
            .background(filled ? AnyShapeStyle(theme.accent ?? .accentColor) : AnyShapeStyle(Color.primary.opacity(0.1)), in: Capsule())
            .contentShape(Capsule())
        }
        .buttonStyle(PressScaleStyle())
        .disabled(working)
    }
}

private enum ChromeBarHeight {
    static let value: CGFloat = 44
}

extension View {
    /// A top bar button's glyph, sized as the navigation bar's were.
    fileprivate func chromeButtonLabel() -> some View {
        font(.system(size: 20, weight: .medium))
            .frame(width: 30, height: 30)
            .contentShape(Circle())
            .drawerSwipeGuard()
    }

    /// The top bar's round glass button.
    fileprivate func chromeButton() -> some View {
        drawerGlassButton()
    }

    /// The main screen's top bar, pinned over the top of the content; on iOS 26 as a bar, which earns the soft scroll
    /// edge under it.
    @ViewBuilder
    fileprivate func topBar<Bar: View>(@ViewBuilder _ bar: () -> Bar) -> some View {
        if #available(iOS 26.0, *) {
            safeAreaBar(edge: .top, spacing: 0) { DrawerLifted(content: bar()) }
        } else {
            safeAreaInset(edge: .top, spacing: 0) { DrawerLifted(content: bar()) }
        }
    }
}

/// The top bar, kept clear of the status bar by padding (the drawer lays the screen out with no safe area, see
/// SideDrawer). Its buttons ease a little lower as the drawer shrinks the chat out, to sit as the navigation bar's did
/// on the shrunk card: drawn lower only, the bar keeps its place in the layout.
private struct DrawerLifted<Content: View>: View {
    let content: Content
    @Environment(\.drawerBars) private var bars

    var body: some View {
        content
            .visualEffect { content, geo in content.offset(y: 12 * SideDrawerMotion.shrink(of: geo)) }
            .padding(.top, bars?.top ?? 0)
    }
}

/// The drawer's state watched without ChatView's body reading it: read there, a change redrew the whole chat screen.
private struct OnDrawerChange: ViewModifier {
    @Binding var value: Bool
    let action: (Bool) -> Void

    func body(content: Content) -> some View {
        content.onChange(of: value) { _, now in action(now) }
    }
}

extension View {
    /// Reports this view's frame on the chat card (SideDrawerMotion.card), which the drawer's slide doesn't move: it only
    /// changes when the chat's own layout does. Measured on the screen, it changed every frame of a slide, and following
    /// it redrew the whole chat screen each time.
    fileprivate func onCardFrame(_ action: @escaping (CGRect) -> Void) -> some View {
        onGeometryChange(for: CGRect.self, of: { $0.frame(in: .named(SideDrawerMotion.card)) }, action: action)
    }

    fileprivate func onDrawerChange(_ value: Binding<Bool>, perform action: @escaping (Bool) -> Void) -> some View {
        modifier(OnDrawerChange(value: value, action: action))
    }
}

/// Room under the composer for the home indicator, as padding: in the drawer the screen lays out with no safe area
/// (see SideDrawer).
private struct DrawerBottomRoom: ViewModifier {
    @Environment(\.drawerBars) private var bars

    func body(content: Content) -> some View {
        content.padding(.bottom, bars?.bottom ?? 0)
    }
}

/// A round accent button (live voice): the accent at 15% behind an accent glyph today, a flat solid disc
/// or a ring under the other themes.
struct AccentDisc: ViewModifier {
    let style: ThemeAccentButton

    func body(content: Content) -> some View {
        switch style {
        case .tinted:
            content
                .background(Color.accentColor.opacity(0.15), in: Circle())
                .foregroundStyle(Color.accentColor)
        case .solid:
            content
                .background(Color.accentColor, in: Circle())
                .foregroundStyle(.white)
        case .outlined:
            content
                .overlay(Circle().strokeBorder(Color.primary, lineWidth: 1))
                .foregroundStyle(.primary)
        }
    }
}

/// Plan mode worn by the composer: the terminal's green, as a glow round the card's edge with a brighter
/// stretch of light drifting slowly round it, so the box you type in says what a send will do without a
/// word or a pixel of room. Still under Reduce Motion, and paused whenever it is not showing.
///
/// Nothing here redraws per frame: the halo is a fixed blur SwiftUI renders once, and the light is a conic
/// gradient turned by Core Animation on the render server. (A TimelineView rebuilding the gradient and its
/// blur thirty times a second made the whole app lag while plan mode was on.)
struct PlanGlow: View {
    let radius: CGFloat
    let active: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ZStack {
            // A soft halo spilling just past the edge, then the crisp line with the light running round it.
            RoundedRectangle(cornerRadius: radius, style: .continuous)
                .stroke(Color.green.opacity(0.35), lineWidth: 6)
                .blur(radius: 8)
                .opacity(0.55)
            PlanGlowLine(radius: radius, lineWidth: 1.5, moving: active && !reduceMotion)
        }
        .allowsHitTesting(false)
        .accessibilityElement()
        .accessibilityLabel(active ? "Plan mode on" : "")
        .accessibilityIdentifier(active ? "planModeGlow" : "")
        .accessibilityHidden(!active)
    }
}

/// PlanGlow's edge line: a conic green gradient seen only through a stroke of the card's outline, the
/// gradient spinning once every eight seconds.
private struct PlanGlowLine: UIViewRepresentable {
    let radius: CGFloat
    let lineWidth: CGFloat
    let moving: Bool

    func makeUIView(context: Context) -> LineView {
        LineView()
    }

    func updateUIView(_ view: LineView, context: Context) {
        view.radius = radius
        view.lineWidth = lineWidth
        view.moving = moving
    }

    final class LineView: UIView {
        private let light = CAGradientLayer()
        private let outline = CAShapeLayer()
        private static let spin = "spin"

        var radius: CGFloat = 30 { didSet { if radius != oldValue { setNeedsLayout() } } }
        var lineWidth: CGFloat = 1.5 { didSet { if lineWidth != oldValue { setNeedsLayout() } } }
        var moving = false { didSet { if moving != oldValue { updateSpin() } } }

        override init(frame: CGRect) {
            super.init(frame: frame)
            isUserInteractionEnabled = false
            backgroundColor = .clear
            let green = UIColor.systemGreen
            // Base glow, a bright streak, a softer one opposite.
            light.type = .conic
            light.startPoint = CGPoint(x: 0.5, y: 0.5)
            light.endPoint = CGPoint(x: 0.5, y: 0)
            light.colors = [0.35, 1, 0.35, 0.35, 0.8, 0.35, 0.35].map { green.withAlphaComponent($0).cgColor }
            light.locations = [0, 0.12, 0.3, 0.55, 0.68, 0.85, 1]
            layer.addSublayer(light)
            outline.fillColor = nil
            outline.strokeColor = UIColor.black.cgColor
            layer.mask = outline
        }

        required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

        override func layoutSubviews() {
            super.layoutSubviews()
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            // A square as wide as the card's diagonal, centred, so the turning gradient covers every corner.
            let side = hypot(bounds.width, bounds.height)
            light.bounds = CGRect(x: 0, y: 0, width: side, height: side)
            light.position = CGPoint(x: bounds.midX, y: bounds.midY)
            outline.frame = bounds
            outline.lineWidth = lineWidth
            let inset = lineWidth / 2
            outline.path = UIBezierPath(roundedRect: bounds.insetBy(dx: inset, dy: inset),
                                        cornerRadius: max(0, radius - inset)).cgPath
            CATransaction.commit()
        }

        // Core Animation drops animations when the view leaves the window (and on backgrounding), so re-add.
        override func didMoveToWindow() {
            super.didMoveToWindow()
            updateSpin()
        }

        private func updateSpin() {
            guard moving, window != nil else {
                light.removeAnimation(forKey: Self.spin)
                return
            }
            guard light.animation(forKey: Self.spin) == nil else { return }
            let spin = CABasicAnimation(keyPath: "transform.rotation.z")
            spin.fromValue = 0
            spin.toValue = 2 * Double.pi
            spin.duration = 8
            spin.repeatCount = .infinity
            spin.isRemovedOnCompletion = false
            light.add(spin, forKey: Self.spin)
        }
    }
}

/// The chat page's background: the theme's colour, and under Panes a soft violet wash at the top, as the desktop's
/// panes have. The strip under the clock (StatusBarFade) draws the same, so messages fade into it without a seam.
private struct ChatPageBackground: View {
    @Environment(\.theme) private var theme

    var body: some View {
        ZStack(alignment: .top) {
            theme.backgroundColor
            if theme.backdrop {
                LinearGradient(colors: [(theme.accent ?? .accentColor).opacity(0.13), .clear], startPoint: .top, endPoint: .bottom)
                    .frame(height: 260)
            }
        }
    }
}

/// A fade under the status bar alone: messages dissolve into the page's own background beneath the clock and
/// battery, and stay crisp behind the top bar's buttons. The page's background rather than a system material,
/// whose own tint turned the strip grey over Panes' violet. The drawer lays the chat out with no safe area, so the
/// height is its bars' top.
private struct StatusBarFade: View {
    @Environment(\.drawerBars) private var bars

    var body: some View {
        ChatPageBackground()
            .frame(height: bars?.top ?? 0, alignment: .top)
            .clipped()
            .mask(LinearGradient(stops: [.init(color: .black, location: 0.6), .init(color: .clear, location: 1)],
                                 startPoint: .top, endPoint: .bottom))
            .ignoresSafeArea(edges: .top)
            .allowsHitTesting(false)
    }
}

/// The transcript's scroll offset as it changes, and the one it had as the chat left for the drawer (nil at home).
/// A plain box: written on every scroll frame, it redraws nothing.
final class DrawerHold {
    var y: CGFloat = 0
    /// The last place it sat with the chat home and still.
    var rest: CGFloat = 0
    var held: CGFloat?
    /// The glide back from a pull's wobble is under way: the offset is on its way to `held`.
    var gliding = false
    var glides = 0
    /// Bumped as the chat leaves and as it comes home, so a hold's release left over from an earlier trip does nothing.
    var trips = 0
    /// Our own put-back is being applied.
    var putting = false
    /// Held-back history is landing above (see `land`): the reader's place is kept as it does.
    var landing = false
}

// PROBE-TEMP: what the transcript did, to Documents/probe.log.
func PROBELOG(_ line: @autoclosure () -> String) {
    #if DEBUG
    ProbeLog.shared.add(line())
    #endif
}
#if DEBUG
final class ProbeLog {
    static let shared = ProbeLog()
    private let handle: FileHandle?
    private let began = CACurrentMediaTime()
    init() {
        let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("probe.log")
        FileManager.default.createFile(atPath: url.path, contents: nil)
        handle = try? FileHandle(forWritingTo: url)
    }
    func add(_ line: String) {
        handle?.write(Data(String(format: "%.3f %@\n", CACurrentMediaTime() - began, line).utf8))
    }
}
#endif

/// Where the transcript's latest line ends on screen.  A plain box, so writing it on every scroll frame redraws nothing.
final class EndMark {
    var y: CGFloat = 0
    /// The last thing a job said there, and whether it is coming into view just now (see `newsLands`).
    var news: JobUpdate?
    var landing = false
}

extension View {
    /// The soft scroll-edge blur iOS 26 draws under the bars: messages fade out under the clock and buttons at the
    /// top, and soften into the composer at the bottom instead of running crisp beneath it.
    @ViewBuilder
    func softScrollEdges(top: Bool = true) -> some View {
        if #available(iOS 26.0, *) {
            scrollEdgeEffectStyle(.soft, for: top ? [.top, .bottom] : .bottom)
                .scrollEdgeEffectHidden(!top, for: .top)
        } else {
            self
        }
    }

    /// The composer pinned under the transcript.  On iOS 26 it is a bar, which is what earns it the soft edge.
    @ViewBuilder
    func composerBar<Bar: View>(@ViewBuilder _ bar: () -> Bar) -> some View {
        if #available(iOS 26.0, *) {
            safeAreaBar(edge: .bottom, spacing: 0, content: bar)
        } else {
            safeAreaInset(edge: .bottom, spacing: 0, content: bar)
        }
    }
}



#if DEBUG
/// `--open widgets`: the Home Screen widgets' faces at their sizes, filled from the computer's GET /widgets the way
/// the widgets fetch it, so the UI tests (and screenshots) can check them; Siri-free, WidgetKit-free.
private struct GlancesPreview: View {
    @EnvironmentObject private var client: VisionClient
    @State private var machines: [MachineGlance]?
    /// `--tinted`: as a Home Screen of one colour draws them.
    private let tinted = CommandLine.arguments.contains("--tinted")

    var body: some View {
        ScrollView {
            if let machines {
                let board = GlanceBoard(machines), first = machines.first
                VStack(spacing: 14) {
                    tile(.medium) { VisionGlanceView(board: board, size: .medium) }
                    HStack(spacing: 14) {
                        tile(.small) { VisionGlanceView(board: board, size: .small) }
                        tile(.small) { NextUpGlanceView(board: board, size: .small) }
                    }
                    tile(.large) { VisionGlanceView(board: board, size: .large) }
                    tile(.medium) { UsageGlanceView(glance: first?.glance, problem: first?.problem, size: .medium) }
                    HStack(spacing: 14) {
                        tile(.small) { UsageGlanceView(glance: first?.glance, problem: first?.problem, size: .small) }
                        tile(.small) { ComputersGlanceView(machines: machines, size: .small) }
                    }
                    tile(.medium) { ComputersGlanceView(machines: machines, size: .medium) }
                    tile(.medium) { NextUpGlanceView(board: board, size: .medium) }
                    HStack(spacing: 14) {   // the Lock Screen's
                        UsageGlanceView(glance: first?.glance, problem: first?.problem, size: .round).frame(width: 72, height: 72)
                        strip { VisionGlanceView(board: board, size: .lockScreen) }
                    }
                    strip { NextUpGlanceView(board: board, size: .lockScreen) }
                    VisionGlanceView(board: board, size: .inline)
                }
                .padding(.vertical)
                .frame(maxWidth: .infinity)
                .environment(\.widgetRenderingMode, tinted ? .accented : .fullColor)
            }
        }
        .defaultScrollAnchor(CommandLine.arguments.contains("--lower") ? .bottom : .top)
        .accessibilityIdentifier("glances")
        .task { machines = await GlanceFetch.ask(["current": SharedPairing.load() ?? client.glancePairing], inUse: "current") }
    }

    private func tile<V: View>(_ size: GlanceSize, @ViewBuilder _ content: () -> V) -> some View {
        content().padding(16).frame(width: size == .small ? 170 : 354, height: size == .large ? 372 : 170)
            .background { if tinted { Color.gray.opacity(0.35) } else { GlanceBackdrop() } }
            .clipShape(RoundedRectangle(cornerRadius: 24, style: .continuous))
    }

    private func strip<V: View>(@ViewBuilder _ content: () -> V) -> some View {
        content().padding(8).frame(width: 180, height: 76).background(.quaternary, in: RoundedRectangle(cornerRadius: 14))
    }
}
#endif


/// Behind a message a search hit opened the chat at: a soft accent glow that fades.
private struct FoundFlash: View {
    let on: Bool
    @Environment(\.theme) private var theme

    var body: some View {
        RoundedRectangle(cornerRadius: 14)
            .fill((theme.accent ?? Color.accentColor).opacity(on ? 0.18 : 0))
            .padding(-6)
            .animation(.easeOut(duration: on ? 0.2 : 1.2), value: on)
            .allowsHitTesting(false)
    }
}

/// A view of no size inside the transcript's content, which can picture the scroll view it sits in as it last drew
/// on screen: what a chat switch fades out from.
struct TranscriptShotter: UIViewRepresentable {
    final class Box {
        /// Every transcript's marker, held weakly: across a switch the old chat's and the new one's are both alive
        /// for a moment and either may report in last, so the one on screen is picked when a picture is wanted.
        private let views = NSHashTable<UIView>.weakObjects()

        func add(_ view: UIView) { views.add(view) }

        /// The transcript moved down by this much, in place: for content that has just grown above the reader.
        func shift(by dy: CGFloat) {
            for view in views.allObjects where view.window != nil {
                var v = view.superview
                while let next = v, !(next is UIScrollView) { v = next.superview }
                guard let scroll = v as? UIScrollView else { continue }
                scroll.contentOffset.y += dy
                return
            }
        }

        func take() -> UIImage? {
            for view in views.allObjects where view.window != nil {
                var v = view.superview
                while let next = v, !(next is UIScrollView) { v = next.superview }
                guard let scroll = v as? UIScrollView, scroll.bounds.width > 0, scroll.bounds.height > 0 else { continue }
                let box = CGRect(origin: .zero, size: scroll.bounds.size)
                return UIGraphicsImageRenderer(bounds: box).image { _ in scroll.drawHierarchy(in: box, afterScreenUpdates: false) }
            }
            return nil
        }
    }

    let box: Box

    func makeUIView(context: Context) -> UIView {
        let view = UIView()
        view.isUserInteractionEnabled = false
        view.isAccessibilityElement = false
        box.add(view)
        return view
    }

    func updateUIView(_ view: UIView, context: Context) { box.add(view) }
}

/// What was typed in each chat and not sent, by chat id ("new": a chat not opened yet). On disk, so it is still there
/// after the app is closed; a chat's entry goes once its words are sent or cleared.
enum ComposerDrafts {
    private static let key = "composerDrafts"

    static func put(_ text: String, for chat: String) {
        var all = UserDefaults.standard.dictionary(forKey: key) as? [String: String] ?? [:]
        all[chat] = text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : text
        UserDefaults.standard.set(all, forKey: key)
    }

    /// The words put by for `chat`, left in place until the next `put` for it (the composer writes it back on leaving).
    static func take(_ chat: String) -> String {
        (UserDefaults.standard.dictionary(forKey: key) as? [String: String])?[chat] ?? ""
    }
}

/// The composer opening up and closing down as the keyboard comes and goes.
enum ComposerMotion {
    /// The system keyboard's own spring, so the card grows exactly as fast as the keys rise under it.
    static let keyboard = Animation.interpolatingSpring(mass: 3, stiffness: 1000, damping: 500)
}

/// The top bar's usage ring: the percent used inside a ring that fills to it, green under 60, yellow under 85, red past
/// that. A dash until the computer's usage has been read.
private struct UsageRing: View {
    let percent: Double?

    private var fraction: Double { min(1, max(0, (percent ?? 0) / 100)) }
    private var colour: Color { fraction < 0.6 ? .green : fraction < 0.85 ? .yellow : .red }

    var body: some View {
        ZStack {
            Circle().stroke(Color.primary.opacity(0.14), lineWidth: 2)
            Circle()
                .trim(from: 0, to: fraction)
                .stroke(colour, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                .rotationEffect(.degrees(-90))
            // Big and heavy enough to read at a glance; only "100" is allowed to shrink a touch to fit.
            Text(percent.map { "\(Int($0.rounded()))" } ?? "–")
                .font(.system(size: 13, weight: .bold, design: .rounded).monospacedDigit())
                .foregroundStyle(Color(uiColor: .label))   // never the button's tint
                .minimumScaleFactor(0.85)
                .lineLimit(1)
                .padding(.horizontal, 3)
        }
        .frame(width: 30, height: 30)
        .animation(.snappy(duration: 0.4), value: fraction)
    }
}
