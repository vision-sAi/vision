import XCTest

/// The app against `ios/fake_server.py` on the machine, which plays out a scene on cue and records what the app
/// sends back. Run with the fake's address for the test runner:
///     TEST_RUNNER_VISION_FAKE_URL=http://<machine>:8799 xcodebuild test … -only-testing:VisionRemoteUITests/FakeServerTests
/// Skipped when it isn't set. The tests of two paired computers also want TEST_RUNNER_VISION_FAKE_URL_2, a second fake.
final class FakeServerTests: XCTestCase {
    private var base: URL!

    override func setUpWithError() throws {
        guard let url = ProcessInfo.processInfo.environment["VISION_FAKE_URL"].flatMap(URL.init(string:)) else {
            throw XCTSkip("VISION_FAKE_URL isn't set: start ios/fake_server.py and pass its address")
        }
        base = url
        continueAfterFailure = false
    }

    // MARK: - the fake

    @discardableResult
    private func call(_ path: String, _ body: Any? = nil) throws -> Any? {
        var request = URLRequest(url: base.appendingPathComponent(path))
        if let body {
            request.httpMethod = "POST"
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let done = expectation(description: path)
        var data: Data?
        URLSession.shared.dataTask(with: request) { d, _, _ in data = d; done.fulfill() }.resume()
        wait(for: [done], timeout: 10)
        return try data.flatMap { try JSONSerialization.jsonObject(with: $0) }
    }

    /// The second fake, standing for another paired computer (VISION_FAKE_URL_2); the test is skipped without it.
    private func secondComputer() throws -> URL {
        guard let url = ProcessInfo.processInfo.environment["VISION_FAKE_URL_2"].flatMap(URL.init(string:)) else {
            throw XCTSkip("VISION_FAKE_URL_2 isn't set: start a second ios/fake_server.py on another port")
        }
        return url
    }

    /// `call` on another fake.
    @discardableResult
    private func call(_ path: String, _ body: Any? = nil, on other: URL) throws -> Any? {
        let mine = base
        base = other
        defer { base = mine }
        return try call(path, body)
    }

    /// The first frame the app sent that matches, waiting for it to arrive.
    private func frame(timeout: TimeInterval = 8, where match: ([String: Any]) -> Bool) throws -> [String: Any]? {
        let end = Date().addingTimeInterval(timeout)
        repeat {
            if let hit = (try call("_frames") as? [[String: Any]] ?? []).first(where: match) { return hit }
            Thread.sleep(forTimeInterval: 0.3)
        } while Date() < end
        return nil
    }

    private func sent(_ type: String) throws -> [[String: Any]] {
        (try call("_frames") as? [[String: Any]] ?? []).filter { $0["type"] as? String == type }
    }

    private func launch(_ arguments: [String] = []) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-serverURL", base.absoluteString] + arguments
        app.launchEnvironment["VISION_TOKEN"] = "fake"
        app.launch()
        return app
    }

    /// Settings scrolled down to the computer's voice, which sits below the fold and isn't drawn until then.
    private func launchServerSettings() -> XCUIApplication {
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        XCTAssertTrue(app.staticTexts["Settings"].waitForExistence(timeout: 10))
        Thread.sleep(forTimeInterval: 2)   // connected, the section loaded
        app.swipeUp()
        return app
    }

    /// A page's rows aren't there until they are near the screen: scrolled down until this one can be tapped.
    @discardableResult
    private func reach(_ app: XCUIApplication, _ row: XCUIElement, timeout: TimeInterval = 10) -> XCUIElement {
        let end = Date().addingTimeInterval(timeout)
        var still = Date()
        while Date() < end {
            if row.exists, row.isHittable { return row }
            if Date().timeIntervalSince(still) > 1.5 { app.swipeUp(velocity: .slow); still = Date() }   // (loaded by now, if it was in sight)
            Thread.sleep(forTimeInterval: 0.2)
        }
        XCTAssertTrue(row.exists && row.isHittable, "not in reach: \(row)")
        return row
    }

    /// A row of Settings by how it begins: its value is part of what it says.
    private func setting(_ app: XCUIApplication, _ title: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", title)).firstMatch
    }

    private func element(_ app: XCUIApplication, label: String) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", label)).firstMatch
    }

    /// The match that's on screen and can take a tap (a closed drawer keeps copies of some rows out of sight).
    private func onScreen(_ query: XCUIElementQuery, timeout: TimeInterval = 5) -> XCUIElement {
        let end = Date().addingTimeInterval(timeout)
        repeat {
            if let hit = query.allElementsBoundByIndex.first(where: { $0.exists && $0.isHittable }) { return hit }
            RunLoop.current.run(until: Date().addingTimeInterval(0.2))
        } while Date() < end
        return query.firstMatch
    }

    private func text(_ app: XCUIApplication, containing part: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", part)).firstMatch
    }

    private func waitUntilHittable(_ element: XCUIElement, timeout: TimeInterval = 10) -> Bool {
        let end = Date().addingTimeInterval(timeout)
        repeat {
            if element.exists && element.isHittable { return true }
            RunLoop.current.run(until: Date().addingTimeInterval(0.2))
        } while Date() < end
        return false
    }


    // PROBE-TEMP
    func testProbeLongReply() throws {
        let para = "The sheet was taking the height of the tab you'd just left, one step behind. That's why Codex had a dead gap and the iPhone tab was too short and clipped. "
        var rows: [[String: Any]] = []
        for i in 0..<9 {
            rows.append(["role": "user", "text": "Question number \(i), do better"])
            rows.append(["role": "assistant", "text": "Answer \(i). " + String(repeating: para, count: 2 + i % 3), "duration_ms": 9000])
        }
        try call("_scene", ["chats": [["chat": "c1", "title": "Long one", "busy": false, "history_id": "h1"]], "history": ["c1": rows]])
        let app = launch(["--no-push"])
        XCTAssertTrue(text(app, containing: "Question number 8").waitForExistence(timeout: 10))
        let board = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        for label in ["Don’t Allow", "Don't Allow"] where board.buttons[label].waitForExistence(timeout: 2) { board.buttons[label].tap() }
        Thread.sleep(forTimeInterval: 2)
        let input = app.textViews["messageInput"]
        input.tap()
        input.typeText("A new turn")
        app.buttons["Send"].firstMatch.tap()
        Thread.sleep(forTimeInterval: 1.5)
        var reply = ""
        for i in 0..<8 {
            reply += "Part \(i). " + para + para + "\n\n"
            try call("_push", ["type": "delta", "chat": "c1", "text": "Part \(i). " + para + para + "\n\n"])
            Thread.sleep(forTimeInterval: 0.3)
        }
        reply += "FINALMARK the end."
        try call("_push", ["type": "delta", "chat": "c1", "text": "FINALMARK the end."])
        try call("_push", ["type": "done", "chat": "c1", "text": reply, "error": "", "busy": false, "duration_ms": 916500])
        Thread.sleep(forTimeInterval: 1.5)
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.3)).tap()   // keyboard away
        Thread.sleep(forTimeInterval: 1.5)
        for _ in 0..<4 { app.swipeUp(velocity: .fast); Thread.sleep(forTimeInterval: 0.8) }
        Thread.sleep(forTimeInterval: 2)
        let mark = app.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", "916")).firstMatch
        print("PROBE footer exists \(mark.exists)")
        let anchor = mark.exists ? mark : app.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@", "copy")).allElementsBoundByIndex.last!
        func y() -> CGFloat { anchor.frame.minY }
        print("PROBE at end: footer y \(y()) screen \(app.frame.height) composer \(input.frame.minY)")
        func close(_ how: String) {
            if how == "tap" { app.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.5)).tap() }
            else {
                let from = app.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.5))
                from.press(forDuration: 0.05, thenDragTo: from.withOffset(CGVector(dx: -260, dy: 0)))
            }
            Thread.sleep(forTimeInterval: 1.2)
        }
        func run(_ name: String, open: () -> Void, how: String) {
            let before = y()
            open()
            Thread.sleep(forTimeInterval: 1.2)
            let out = y()
            close(how)
            print("PROBE \(name): before \(before) open \(out) after \(y()) shift \(y() - before)")
        }
        let swipe = {
            let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.45))
            start.press(forDuration: 0.05, thenDragTo: start.withOffset(CGVector(dx: 260, dy: 0)))
        }
        let slow = {
            let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.45))
            start.press(forDuration: 0.05, thenDragTo: start.withOffset(CGVector(dx: 200, dy: 30)), withVelocity: .slow, thenHoldForDuration: 0.1)
        }
        let button = { app.buttons["Chats"].firstMatch.tap() }
        run("swipe, tap shut", open: swipe, how: "tap")
        run("button, tap shut", open: button, how: "tap")
        run("slow swipe, tap shut", open: slow, how: "tap")
        run("button, swipe shut", open: button, how: "swipe")
        run("swipe, swipe shut", open: swipe, how: "swipe")
    }

    // PROBE-TEMP
    func testProbeDrawerShift() throws {
        let para = "The sheet was taking the height of the tab you'd just left, one step behind. That's why Codex had a dead gap and the iPhone tab was too short and clipped. "
        var rows: [[String: Any]] = []
        for i in 0..<9 {
            rows.append(["role": "user", "text": "Question number \(i), do better"])
            rows.append(["role": "assistant", "text": "Answer \(i). " + String(repeating: para, count: 2 + i % 3), "duration_ms": 9000])
        }
        try call("_scene", ["chats": [["chat": "c1", "title": "Long one", "busy": false, "history_id": "h1"]], "history": ["c1": rows]])
        let app = launch(["--no-push"])
        let mark = text(app, containing: "Question number 8")
        XCTAssertTrue(mark.waitForExistence(timeout: 10))
        let board = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        for label in ["Don’t Allow", "Don't Allow"] where board.buttons[label].waitForExistence(timeout: 2) { board.buttons[label].tap() }
        Thread.sleep(forTimeInterval: 4)   // settled: past the opening hold
        func y() -> CGFloat { mark.frame.minY }
        func pull(_ name: String, dy: CGFloat, press: TimeInterval = 0.05) {
            let before = y()
            let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.45))
            start.press(forDuration: press, thenDragTo: start.withOffset(CGVector(dx: 260, dy: dy)))
            Thread.sleep(forTimeInterval: 1.2)
            let open = y()
            app.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.5)).tap()
            Thread.sleep(forTimeInterval: 1.2)
            print("PROBE \(name): before \(before) open \(open) after \(y()) shift \(y() - before)")
        }
        pull("flat at bottom", dy: 0)
        pull("down-right at bottom", dy: 60)
        pull("up-right at bottom", dy: -60)
        // Scrolled up a little, as after reading back.
        let mid = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.4))
        mid.press(forDuration: 0.05, thenDragTo: mid.withOffset(CGVector(dx: 0, dy: 120)))
        Thread.sleep(forTimeInterval: 1.5)
        pull("flat scrolled up", dy: 0)
        pull("down-right scrolled up", dy: 60)
        pull("up-right scrolled up", dy: -60)
        // A turn sent from here: pinned to the top, the reply under it.
        let input = app.textViews["messageInput"]
        input.tap()
        input.typeText("A new turn")
        app.buttons["Send"].firstMatch.tap()
        Thread.sleep(forTimeInterval: 3)
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.3)).tap()   // keyboard away
        Thread.sleep(forTimeInterval: 1.5)
        let turn = text(app, containing: "A new turn")
        print("PROBE pinned turn exists \(turn.exists) at \(turn.exists ? turn.frame.minY : -1)")
        func pull2(_ name: String, dy: CGFloat) {
            let before = turn.frame.minY
            let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.45))
            start.press(forDuration: 0.05, thenDragTo: start.withOffset(CGVector(dx: 260, dy: dy)))
            Thread.sleep(forTimeInterval: 1.2)
            app.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.5)).tap()
            Thread.sleep(forTimeInterval: 1.2)
            print("PROBE \(name): before \(before) after \(turn.frame.minY) shift \(turn.frame.minY - before)")
        }
        pull2("pinned flat", dy: 0)
        pull2("pinned down-right", dy: 60)
        pull2("pinned up-right", dy: -60)
    }

    private static let file = "/u/20260930-000000-aaaaaa-notes.md"
    private static let photo = "/u/20260930-000001-bbbbbb.jpg"
    private static let withAttachments = "Look at this\n\n[Attached file: \(file)]\n[Attached image: \(photo)]"

    private func busyChat(queued: [String]) -> [String: Any] {
        ["chat": "c1", "title": "Story", "busy": true, "user_text": "Tell me a story", "partial": "Once upon a time",
         "queued": queued, "history_id": "h1"]
    }

    // MARK: - tests

    /// A phone with nothing paired opens on the welcome screen. An address typed there (the simulator has no
    /// camera to scan with) is checked on the spot, and the chat takes over once the Vision answers.
    func testAFirstLaunchPairsFromTheWelcomeScreen() throws {
        try call("_scene", ["chats": []])
        let app = XCUIApplication()
        app.launchArguments = ["-serverURL", ""]
        app.launch()
        XCTAssertTrue(text(app, containing: "Vision runs on your computer").waitForExistence(timeout: 8))
        XCTAssertTrue(app.buttons["Not now"].exists)

        app.buttons["Enter address manually"].firstMatch.tap()
        let address = app.textFields["https://vision.example.com"]
        XCTAssertTrue(address.waitForExistence(timeout: 5))
        address.tap()
        address.typeText(base.absoluteString)
        let key = app.textFields["Access key"]
        key.tap()
        key.typeText("fake")
        app.buttons["Save"].tap()

        // The confirmation is up for a moment only, so look for it more often than waitForExistence does.
        let connected = text(app, containing: "Connected to")
        let deadline = Date().addingTimeInterval(10)
        var confirmed = false
        while !confirmed && Date() < deadline {
            confirmed = connected.exists
            if !confirmed { Thread.sleep(forTimeInterval: 0.05) }
        }
        XCTAssertTrue(confirmed, "the welcome screen should say it connected")
        XCTAssertTrue(app.buttons["Not now"].waitForNonExistence(timeout: 5), "the welcome screen should close itself once paired")
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 5), "the chat should be up behind it")
    }

    /// A reply says how long its turn took, as the terminal's footer does: from history, and from the
    /// `done` of a reply that finishes while the app is watching.
    func testARepliesFooterSaysHowLongItTook() throws {
        try call("_scene", ["chats": [["chat": "t1", "title": "Timed", "busy": false, "history_id": "h1"]],
                            "history": ["t1": [["role": "user", "text": "First question"],
                                               ["role": "assistant", "text": "First answer.", "duration_ms": 12300]]]])
        let app = launch()
        XCTAssertTrue(text(app, containing: "First answer.").waitForExistence(timeout: 10))
        XCTAssertTrue(element(app, label: "Took 12.3s").waitForExistence(timeout: 5), "a past reply's time, from history")

        try call("_push", ["type": "start", "chat": "t1", "text": "Second question"])
        XCTAssertTrue(element(app, label: "Working").waitForExistence(timeout: 5), "the timer runs while the reply does")
        try call("_push", ["type": "delta", "chat": "t1", "text": "Second answer."])
        // The app refetches history after `done`. Here the machine has the new turn without its time (as after
        // a restart), so the 4.2 s can only have come from the `done` itself, and must survive the refetch.
        try call("_scene", ["chats": [["chat": "t1", "title": "Timed", "busy": false, "history_id": "h1"]],
                            "history": ["t1": [["role": "user", "text": "First question"],
                                               ["role": "assistant", "text": "First answer.", "duration_ms": 12300],
                                               ["role": "user", "text": "Second question"],
                                               ["role": "assistant", "text": "Second answer."]]]])
        try call("_push", ["type": "done", "chat": "t1", "text": "Second answer.", "error": "", "busy": false,
                           "history_id": "h1", "duration_ms": 4200])
        XCTAssertTrue(element(app, label: "Took 4.2s").waitForExistence(timeout: 5), "the reply that just finished")
        XCTAssertTrue(element(app, label: "Took 12.3s").exists, "the earlier one keeps its own")
    }

    /// The first key typed into the empty composer, and the draft cleared again, leave it where it was: one line
    /// of text is as tall as the empty field.
    func testTheComposerHoldsStillAsTheFirstKeyGoesIn() throws {
        try call("_scene", ["chats": [["chat": "s1", "title": "Still", "busy": false, "history_id": "h1"]],
                            "history": ["s1": [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]]])
        let app = launch()
        let input = app.textViews["messageInput"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        input.tap()
        Thread.sleep(forTimeInterval: 1.5)   // the keyboard up and settled
        let empty = input.frame
        shoot(app, "composer-empty")
        input.typeText("W")
        Thread.sleep(forTimeInterval: 0.5)
        let typed = input.frame
        shoot(app, "composer-typed")
        input.typeText(XCUIKeyboardKey.delete.rawValue)
        Thread.sleep(forTimeInterval: 0.5)
        let cleared = input.frame
        shoot(app, "composer-cleared")
        XCTAssertEqual(typed, empty, "the first key moved the field: \(empty) → \(typed)")
        XCTAssertEqual(cleared, empty, "clearing the draft moved the field: \(empty) → \(cleared)")
    }

    /// Dictated words land where the caret is, a space apart on both sides; on the end when the field isn't being typed in.
    func testDictatedWordsLandAtTheCaret() throws {
        let chat = "d-\(UUID().uuidString)"   // the app keeps a chat's unsent words: an earlier run's would be there still
        try call("_scene", ["chats": [["chat": chat, "title": "Caret", "busy": false, "history_id": "h1"]],
                            "history": [chat: [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]],
                            "voice_on": true, "transcribe": true, "heard": "buy milk"])
        let app = launch(["--no-push", "--no-mic"])
        let input = app.textViews["messageInput"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        func dictate() {
            // The composer's, not the keyboard's own microphone.
            let mic = app.buttons.matching(identifier: "Dictate").allElementsBoundByIndex.first { $0.frame.minY < app.keyboards.firstMatch.frame.minY }
            mic?.tap()
            let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Allow"]
            if allow.waitForExistence(timeout: 2) { allow.tap() }
            XCTAssertTrue(app.buttons["Done dictating"].waitForExistence(timeout: 5))
            Thread.sleep(forTimeInterval: 1)
            app.buttons["Done dictating"].tap()
            XCTAssertTrue(app.buttons["Done dictating"].waitForNonExistence(timeout: 8))
            Thread.sleep(forTimeInterval: 0.5)
        }
        input.tap()
        Thread.sleep(forTimeInterval: 1.5)   // the keyboard up and settled
        input.typeText("Please today")
        // On the last letter of "Please": the caret goes to the word's end.
        input.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: 14 + 48, dy: 10)).tap()
        Thread.sleep(forTimeInterval: 0.5)
        dictate()
        XCTAssertEqual(input.value as? String, "Please buy milk today")
        input.typeText("!")
        XCTAssertEqual(input.value as? String, "Please buy milk! today", "the caret is left after the words")
        shoot(app, "dictated-at-caret")
    }

    /// The words appear while still talking, ones typed meanwhile stay, and ✕ takes only the dictated ones back out.
    func testDictatedWordsAppearAsYouSpeak() throws {
        let chat = "l-\(UUID().uuidString)"
        let said = "one two three four five six seven eight nine ten"
        try call("_scene", ["chats": [["chat": chat, "title": "Live", "busy": false, "history_id": "h1"]],
                            "history": [chat: [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]],
                            "voice_on": true, "transcribe": true, "heard": said])
        let app = launch(["--no-push", "--no-mic"])
        let input = app.textViews["messageInput"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        func value() -> String { input.value as? String ?? "" }
        func waitFor(_ part: String) {
            let end = Date().addingTimeInterval(8)
            while !value().contains(part), Date() < end { Thread.sleep(forTimeInterval: 0.1) }
            XCTAssertTrue(value().contains(part), "no “\(part)” in “\(value())”")
        }
        func listen() {
            XCTAssertTrue(app.buttons["Dictate"].firstMatch.waitForExistence(timeout: 10))   // there once connected
            Thread.sleep(forTimeInterval: 1.5)   // the composer settled
            app.buttons.matching(identifier: "Dictate").allElementsBoundByIndex.first?.tap()
            let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Allow"]
            if allow.waitForExistence(timeout: 2) { allow.tap() }
            XCTAssertTrue(app.buttons["Done dictating"].waitForExistence(timeout: 5))
        }
        // With the keyboard down.
        listen()
        waitFor("One two three")
        XCTAssertTrue(app.buttons["Done dictating"].exists, "still listening")
        shoot(app, "dictating-live")
        app.buttons["Done dictating"].tap()
        XCTAssertTrue(app.buttons["Done dictating"].waitForNonExistence(timeout: 8))
        waitFor("ten")
        XCTAssertEqual(value(), "One two three four five six seven eight nine ten")
        // Again on the end of it, then taken back.
        listen()
        waitFor("ten one two")
        app.buttons["Cancel dictation"].tap()
        Thread.sleep(forTimeInterval: 0.7)
        XCTAssertEqual(value(), "One two three four five six seven eight nine ten")
        // Typing right after the live words keeps them, and the next ones follow.
        input.coordinate(withNormalizedOffset: CGVector(dx: 0.95, dy: 0.9)).tap()   // past the last word
        Thread.sleep(forTimeInterval: 1.5)
        input.typeText(". ")
        app.buttons.matching(identifier: "Dictate").allElementsBoundByIndex.first { $0.frame.minY < app.keyboards.firstMatch.frame.minY }?.tap()
        waitFor("ten. One two")
        input.typeText(" typed")
        waitFor("typed one")
        shoot(app, "dictating-typed-over")
        app.buttons["Done dictating"].tap()
        XCTAssertTrue(app.buttons["Done dictating"].waitForNonExistence(timeout: 8))
        XCTAssertTrue(value().hasPrefix("One two three four five six seven eight nine ten. One two"), value())
        XCTAssertTrue(value().hasSuffix("typed " + said), value())
    }

    /// A computer without a GPU can't answer while you talk: the words come when you finish.
    func testDictationWithoutPreviews() throws {
        let chat = "n-\(UUID().uuidString)"
        try call("_scene", ["chats": [["chat": chat, "title": "No GPU", "busy": false, "history_id": "h1"]],
                            "history": [chat: [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]],
                            "voice_on": true, "transcribe": true, "heard": "buy milk", "previews": false])
        let app = launch(["--no-push", "--no-mic"])
        let input = app.textViews["messageInput"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["Dictate"].firstMatch.waitForExistence(timeout: 10))   // there once connected
        Thread.sleep(forTimeInterval: 1.5)   // the composer settled
        app.buttons.matching(identifier: "Dictate").allElementsBoundByIndex.first?.tap()
        let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Allow"]
        if allow.waitForExistence(timeout: 2) { allow.tap() }
        XCTAssertTrue(app.buttons["Done dictating"].waitForExistence(timeout: 5))
        Thread.sleep(forTimeInterval: 1.5)
        app.buttons["Done dictating"].tap()
        XCTAssertTrue(app.buttons["Done dictating"].waitForNonExistence(timeout: 8))
        Thread.sleep(forTimeInterval: 0.5)
        XCTAssertEqual(input.value as? String, "Buy milk")
    }

    /// Settings › Transcription: Whisper until This iPhone is picked, and the pick is there on the next launch.
    func testTranscriptionIsPickedInSettings() throws {
        try call("_scene", ["chats": [], "voice_on": true])
        func open() -> XCUIApplication {
            let app = launch(["--no-push", "-savedConnections", "<5b5d>", "--open", "settings"])
            XCTAssertTrue(app.staticTexts["Settings"].waitForExistence(timeout: 10))
            return app
        }
        var app = open()
        for _ in 0..<4 where !app.buttons["transcription"].exists { app.swipeUp() }
        guard app.buttons["transcription"].waitForExistence(timeout: 5) else { throw XCTSkip("no on-device speech recognition here") }
        reach(app, app.buttons["transcription"]).tap()
        setting(app, "Whisper").tap()   // (left at the other by a run that was cut off)
        XCTAssertTrue(setting(app, "Whisper").isSelected)
        shoot(app, "transcription")
        setting(app, "This iPhone").tap()
        XCTAssertTrue(setting(app, "This iPhone").isSelected)
        XCTAssertFalse(setting(app, "Whisper").isSelected)
        Thread.sleep(forTimeInterval: 1)
        app.terminate()
        app = open()
        let row = reach(app, app.buttons["transcription"])
        XCTAssertTrue(row.label.contains("This iPhone"), "kept over a launch: \(row.label)")
        row.tap()
        setting(app, "Whisper").tap()   // the other dictation tests are Whisper's
        app.navigationBars.buttons.firstMatch.tap()
        XCTAssertTrue(app.buttons["transcription"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["transcription"].label.contains("Whisper"))
        Thread.sleep(forTimeInterval: 1)
    }

    /// With This iPhone picked, dictation in a computer's chat sends it no sound, and works with its voice off.
    /// With TEST_RUNNER_VISION_SPEECH=<16 kHz mono WAV of "buy milk and bread"> the words are checked too.
    func testDictationIsTranscribedOnThePhoneWhenPicked() throws {
        let chat = "t-\(UUID().uuidString)"
        try call("_scene", ["chats": [["chat": chat, "title": "Engine", "busy": false, "history_id": "h1"]],
                            "history": [chat: [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]],
                            "voice_on": false, "transcribe": true, "heard": "from the computer"])
        let speech = ProcessInfo.processInfo.environment["VISION_SPEECH"]
        let app = launch(["--no-push", "-dictationEngine", "iphone"] + (speech.map { ["--mic-file", $0] } ?? ["--no-mic"]))
        let input = app.textViews["messageInput"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["Dictate"].firstMatch.waitForExistence(timeout: 10))
        Thread.sleep(forTimeInterval: 1.5)   // the composer settled
        app.buttons.matching(identifier: "Dictate").allElementsBoundByIndex.first?.tap()
        // The simulator has no speech model to recognise with, and the app then says so and stops: fine, as long as the
        // sound doesn't go to the computer instead.
        let refused = text(app, containing: "Failed to initialize recognizer")
        let board = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        var listened = false
        let end = Date().addingTimeInterval(10)
        while !refused.exists, Date() < end {
            let allow = board.alerts.buttons["Allow"].firstMatch   // the microphone, then speech recognition
            if allow.exists { allow.tap() }
            if app.buttons["Done dictating"].exists { listened = true }
        }
        shoot(app, "transcription-dictating")
        let noModel = refused.exists
        XCTAssertTrue(listened || noModel, "the microphone never opened")
        if app.buttons["Done dictating"].exists {
            app.buttons["Done dictating"].tap()
            XCTAssertTrue(app.buttons["Done dictating"].waitForNonExistence(timeout: 15))
            Thread.sleep(forTimeInterval: 1)
        }
        XCTAssertTrue(try sent("_transcribe").isEmpty, "no sound goes to the computer")
        if speech != nil, !noModel {
            let heard = input.value as? String ?? ""
            XCTAssertTrue(heard.lowercased().contains("milk"), "heard “\(heard)”")
        }
    }

    /// After a model or effort switch the machine says so just before the next turn starts, after the phone has
    /// already put the message up: the message stays one bubble, under the note and above its reply.
    func testAMessageSentAfterAnEffortSwitchShowsOnce() throws {
        try call("_scene", ["chats": [["chat": "e1", "title": "Effort", "busy": false, "history_id": "h1"]],
                            "history": ["e1": [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]]])
        let app = launch()
        let input = app.textViews["messageInput"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        input.tap()
        input.typeText("Make it louder")
        app.buttons["Send"].tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "message" && $0["text"] as? String == "Make it louder" })
        try call("_push", ["type": "note", "chat": "e1", "text": "Effort set to high", "switch": true])
        try call("_push", ["type": "start", "chat": "e1", "text": "Make it louder"])
        try call("_push", ["type": "delta", "chat": "e1", "text": "Turning it up."])
        XCTAssertTrue(text(app, containing: "Turning it up.").waitForExistence(timeout: 5))
        shoot(app, "effort-then-send")
        let bubbles = app.staticTexts.matching(NSPredicate(format: "label == %@", "Make it louder"))
        XCTAssertEqual(bubbles.count, 1, "one bubble for one message")
        let note = text(app, containing: "Effort set to high")
        XCTAssertTrue(note.exists)
        XCTAssertLessThan(note.frame.minY, bubbles.firstMatch.frame.minY, "the switch is said above the message it came before")
    }

    /// `!` in the empty composer turns it into a shell prompt; the command goes to the computer, and its row
    /// shows what it printed.
    func testBangRunsACommandOnTheComputer() throws {
        try call("_scene", ["chats": [["chat": "sh1", "title": "Shell", "busy": false, "history_id": "h1"]],
                            "history": ["sh1": [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]],
                            "shell": true])
        let app = launch()
        let input = app.textViews["messageInput"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        input.tap()
        Thread.sleep(forTimeInterval: 1)
        input.typeText("!")
        XCTAssertEqual(input.value as? String ?? "", "", "the ! switches the mode; it isn't typed")
        input.typeText("git status")   // (the simulator's typing never auto-capitalises, so `Pwd` can't be caught here)
        shoot(app, "shell-typing")
        app.buttons["Run command"].tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "shell" && $0["text"] as? String == "git status" })
        XCTAssertTrue(app.buttons["Run command"].waitForNonExistence(timeout: 3), "back to a message box")

        try call("_push", ["type": "shell", "chat": "sh1", "text": "git status", "running": true])
        XCTAssertTrue(text(app, containing: "running…").waitForExistence(timeout: 5))
        // What it prints while it runs shows straight away (a login's code, printed before it waits).
        try call("_push", ["type": "shell_output", "chat": "sh1", "text": "git status", "output": "code: 7ADB-FA3A"])
        XCTAssertTrue(text(app, containing: "7ADB-FA3A").waitForExistence(timeout: 5))
        XCTAssertTrue(text(app, containing: "running…").exists, "still going")
        shoot(app, "shell-live")
        try call("_push", ["type": "shell", "chat": "sh1", "text": "git status",
                           "output": "On branch master\nnothing to commit, working tree clean", "code": 1])
        XCTAssertTrue(text(app, containing: "nothing to commit").waitForExistence(timeout: 5))
        XCTAssertTrue(text(app, containing: "exit 1").exists)
        shoot(app, "shell-row")

        input.tap()
        input.typeText("!")
        input.typeText(XCUIKeyboardKey.delete.rawValue)  // Backspace on the empty box leaves shell mode
        input.typeText("hello")
        XCTAssertTrue(app.buttons["Send"].waitForExistence(timeout: 3), "a message again, not a command")
    }

    /// `/goal` turns the composer teal, and while one runs a strip over it says which turn it's on, with Clear.
    func testAGoalShowsOverTheComposerAndCanBeCleared() throws {
        let chat: [String: Any] = ["chat": "g1", "title": "Tests", "busy": false, "history_id": "h1"]
        try call("_scene", ["chats": [chat], "history": ["g1": [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]], "goal": true])
        let app = launch()
        let input = app.textViews["messageInput"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        input.tap()
        Thread.sleep(forTimeInterval: 1)
        input.typeText("/goal the tests pass")
        shoot(app, "goal-typing")
        app.buttons["Send"].tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "message" && $0["text"] as? String == "/goal the tests pass" })

        let running = chat.merging(["type": "chat", "busy": true, "goal": ["condition": "the tests pass", "turn": 3, "max": 30]]) { $1 }
        try call("_push", running)
        XCTAssertTrue(text(app, containing: "Turn 3 of 30").waitForExistence(timeout: 5))
        shoot(app, "goal-running")
        app.buttons["Clear goal"].tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "message" && $0["text"] as? String == "/goal clear" })
        try call("_push", chat.merging(["type": "chat"]) { $1 })
        XCTAssertTrue(app.buttons["Clear goal"].waitForNonExistence(timeout: 5), "over: the strip goes")
    }

    /// The voice switch: off on the computer, the call button says so instead of starting a call; Settings'
    /// switch turns it back on there.
    func testTheVoiceSwitchTurnsTheComputersVoiceOnAndOff() throws {
        try call("_scene", ["chats": [["chat": "v1", "title": "Voice", "busy": false, "history_id": "h1"]],
                            "history": ["v1": [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]],
                            "voice_on": false,
                            // As a real Vision reports them: the voice row is labelled "Voice" too.
                            "status": ["rows": [["label": "Voice", "value": "jarvis · cuda", "state": "ready"],
                                                ["label": "Speech recognition", "value": "large-v3-turbo", "state": "ready"]],
                                       "problems": []]])
        let app = launch()
        let callButton = app.buttons["Live voice, off on the computer"]
        XCTAssertTrue(callButton.waitForExistence(timeout: 10))
        callButton.tap()
        XCTAssertTrue(text(app, containing: "voice is off on the computer").waitForExistence(timeout: 3))
        shoot(app, "voice-off-chat")

        let settings = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        let toggle = settings.switches["voiceSwitch"]
        reach(settings, toggle)
        Thread.sleep(forTimeInterval: 2)   // the status rows arrive
        shoot(settings, "voice-off-settings")
        XCTAssertTrue(element(settings, containing: "its GPU is free").exists)
        XCTAssertFalse(element(settings, containing: "Speaks as").exists, "off: no speech rows under the switch")
        XCTAssertFalse(element(settings, containing: "Speech recognition").exists)
        toggle.switches.firstMatch.exists ? toggle.switches.firstMatch.tap() : toggle.tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_voice_power" && $0["on"] as? Bool == true })
        XCTAssertTrue(element(settings, containing: "Speaks as").waitForExistence(timeout: 5), "on: the voice row, under its own name")
        shoot(settings, "voice-on-settings")
        XCTAssertEqual(settings.switches.matching(NSPredicate(format: "label BEGINSWITH 'Voice'")).count, 1, "one row called Voice")
    }

    /// Keep voice loaded: says what each side does, and the switch changes it on the computer.
    func testKeepVoiceLoadedSaysWhatItDoesAndSwitches() throws {
        try call("_scene", ["chats": [["chat": "v1", "title": "Voice", "busy": false, "history_id": "h1"]],
                            "voice_on": true, "voice_warm": true])
        let settings = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        let toggle = settings.switches["voiceWarmSwitch"]
        reach(settings, toggle)
        XCTAssertTrue(element(settings, containing: "Stays loaded a minute after use").waitForExistence(timeout: 5))
        shoot(settings, "voice-warm-on")
        toggle.switches.firstMatch.exists ? toggle.switches.firstMatch.tap() : toggle.tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_voice_warm" && $0["on"] as? Bool == false })
        XCTAssertTrue(element(settings, containing: "Unloads as soon as it's done").waitForExistence(timeout: 5))
        shoot(settings, "voice-warm-off")
        XCTAssertTrue(try sent("voice_mode").isEmpty, "no call, so no voice_mode frame")
    }

    private func voiceSetupScene(_ setup: [String: Any]) throws {
        try call("_scene", ["chats": [["chat": "v1", "title": "Voice", "busy": false, "history_id": "h1"]],
                            "voice_on": true, "voice_setup": setup,
                            "status": ["rows": [["label": "Speech recognition", "value": "large-v3-turbo", "state": "off"]],
                                       "problems": ["The voice model is not downloaded. Run: vision setup"]]])
    }

    private static let voiceOffer: [String: Any] = [
        "state": "offered", "hardware": "RTX 4070 · 12 GB", "download": "about 6 GB of packages and 10 GB of speech models",
        "warnings": ["Only 15 GB of disk is free; the voice needs most of that."]]

    /// The computer's voice set up from the phone: what it needs, each step as it goes, the computer's restart
    /// without losing the page, then a line to hear.
    func testTheVoiceIsSetUpFromThePhone() throws {
        try voiceSetupScene(Self.voiceOffer)
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        let row = app.buttons["voiceSetup"]
        reach(app, row)
        Thread.sleep(forTimeInterval: 2)
        XCTAssertFalse(app.switches["voiceSwitch"].exists, "nothing to switch yet")
        XCTAssertFalse(text(app, containing: "Run: vision setup").exists, "the row is the way, not a command")
        shoot(app, "voice-setup-settings")
        row.tap()
        XCTAssertTrue(text(app, containing: "RTX 4070").waitForExistence(timeout: 5))
        XCTAssertTrue(text(app, containing: "15 GB of disk").exists)
        shoot(app, "voice-setup-offered")

        app.buttons["voiceSetupStart"].tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_voice_setup_start" })
        XCTAssertTrue(app.buttons["voiceSetupStop"].waitForExistence(timeout: 5))
        try call("_voice_setup", ["state": "installing", "step": "models", "detail": "", "elapsed_s": 204, "fetched": 3.2e9])
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS '3.2 GB'")).firstMatch.waitForExistence(timeout: 5))
        shoot(app, "voice-setup-installing")

        try call("_voice_setup", ["state": "restarting", "step": "ears", "elapsed_s": 700, "fetched": 9e9])
        XCTAssertTrue(text(app, containing: "reconnects by itself").waitForExistence(timeout: 5))
        shoot(app, "voice-setup-restarting")
        try call("_voice_setup", ["state": "ready", "restart": true])
        let play = app.buttons["soundCheck"]
        XCTAssertTrue(play.waitForExistence(timeout: 20), "the page is still there when the computer is back")
        shoot(app, "voice-setup-ready")
        play.tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_speak" && ($0["text"] as? String)?.hasPrefix("Hello. This is Vision") == true })
        XCTAssertTrue(text(app, containing: "Did you hear Vision?").waitForExistence(timeout: 15))
        shoot(app, "voice-setup-heard")
        app.buttons["Yes"].tap()
        XCTAssertTrue(text(app, containing: "You're set").waitForExistence(timeout: 3))

        app.navigationBars.buttons.firstMatch.tap()
        XCTAssertTrue(app.switches["voiceSwitch"].waitForExistence(timeout: 5), "and now there is a voice to switch")
    }

    func testAVoiceSetupCanBeStoppedAndAFailedOneTriedAgain() throws {
        try voiceSetupScene(["state": "installing", "step": "packages", "detail": "Downloading torch", "elapsed_s": 40, "fetched": 0])
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        reach(app, app.buttons["voiceSetup"]).tap()
        XCTAssertTrue(app.buttons["voiceSetupStop"].waitForExistence(timeout: 5), "one started elsewhere shows where it is")
        app.buttons["voiceSetupStop"].tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_voice_setup_stop" })
        XCTAssertTrue(app.buttons["voiceSetupStart"].waitForExistence(timeout: 5))

        try call("_voice_setup", Self.voiceOffer.merging(["state": "failed", "error": "error: Failed to fetch torch"]) { $1 })
        XCTAssertTrue(text(app, containing: "Failed to fetch torch").waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Try again"].exists)
        shoot(app, "voice-setup-failed")
    }

    func testAComputerThatCannotRunTheVoiceSaysWhy() throws {
        try voiceSetupScene(["state": "unavailable", "reason": "The voice needs an Apple Silicon Mac or an NVIDIA graphics card to keep up with speech, and this computer has neither."])
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        reach(app, app.buttons["voiceSetup"]).tap()
        XCTAssertTrue(text(app, containing: "has neither").waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["voiceSetupStart"].exists)
        shoot(app, "voice-setup-unavailable")
    }

    private func shoot(_ app: XCUIApplication, _ name: String) {
        let shot = app.screenshot()
        let attachment = XCTAttachment(screenshot: shot)
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
        try? shot.pngRepresentation.write(to: URL(fileURLWithPath: "/tmp/\(name).png"))
    }

    /// A message sent mid-reply leaves the agents' rows in the bubble above; the bar over the composer still counts
    /// them. With the reply finished and only agents at work, the timer holds still and Stop is gone; each agent
    /// has its own.
    func testRunningAgentsStayInSightAndTheReplyRests() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Build", "busy": false, "history_id": "h1"]], "history": ["c1": []]])
        let app = launch(["--no-push", "-activeChatID", "c1", "-composerDrafts", "{}"])   // (words left in the box by an earlier test would have Send where Stop is)
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        Thread.sleep(forTimeInterval: 1)
        try call("_push", ["type": "start", "chat": "c1", "text": "Build all of it"])
        func agent(_ id: String, _ label: String, _ more: [String: Any] = [:]) throws {
            try call("_push", ["type": "agent", "chat": "c1", "id": id, "kind": "general-purpose", "label": label, "done": false, "tools": 3,
                               "model": "Opus 5.6", "effort": "high", "started": Date().timeIntervalSince1970 - 90,
                               "step": ["tool": "Edit", "detail": "a.gd"], "can_stop": true].merging(more) { $1 })
        }
        try agent("w1#0", "build:tunnel", ["can_stop": false])
        try agent("a2", "Build the kennels")
        try agent("a3", "Record the sounds")
        XCTAssertTrue(app.buttons["3 agents running"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Stop"].exists, "the reply is still being written")

        try call("_push", ["type": "steered", "chat": "c1", "text": "How is it going?"])
        try call("_push", ["type": "delta", "chat": "c1", "text": String(repeating: "All three are being built now. ", count: 12)])
        try agent("a3", "Record the sounds", ["done": true, "failed": false, "status": "3 tools · 1m 30s"])
        try call("_push", ["type": "background", "chat": "c1", "label": "2 agents still working…", "elapsed_ms": 4000])
        let bar = app.buttons["2 agents running, 1 done"]
        XCTAssertTrue(bar.waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Stop"].waitForNonExistence(timeout: 3), "nothing is being replied")
        XCTAssertTrue(app.buttons["Copy reply"].firstMatch.waitForExistence(timeout: 3), "the reply reads as finished")
        let took = app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Took'")).allElementsBoundByIndex.map(\.label)
        XCTAssertFalse(took.isEmpty)
        Thread.sleep(forTimeInterval: 2)
        XCTAssertEqual(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Took'")).allElementsBoundByIndex.map(\.label), took, "the timer holds still")
        shoot(app, "agents-bar")

        bar.tap()
        XCTAssertTrue(app.navigationBars["Agents"].waitForExistence(timeout: 5))
        Thread.sleep(forTimeInterval: 1)
        shoot(app, "agents-sheet")
        XCTAssertFalse(app.buttons["Stop build:tunnel"].exists, "a workflow's agents only go with their workflow")
        XCTAssertTrue(app.buttons["Stop everything"].exists)
        app.buttons["Stop Build the kennels"].tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "stop_agent" }?["id"] as? String, "a2")
        try agent("a2", "Build the kennels", ["done": true, "failed": true, "cut_off": true, "status": "3 tools · 1m 32s"])
        XCTAssertTrue(app.buttons["Stop Build the kennels"].waitForNonExistence(timeout: 5))
        app.navigationBars["Agents"].buttons["Done"].tap()

        try call("_push", ["type": "background", "chat": "c1", "label": ""])
        XCTAssertTrue(app.buttons["Stop"].waitForExistence(timeout: 5), "an agent reported and the model is at work again")
        try call("_push", ["type": "done", "chat": "c1", "text": "", "error": "", "busy": false, "duration_ms": 6000])
        XCTAssertTrue(app.buttons["agents-bar"].waitForNonExistence(timeout: 5))
    }

    /// What finishes while it's watched changes where it stands: an agent's ring into a check or an x, an edit's line
    /// into the finished words, with none of the old ones left behind.
    func testRowsFinishInPlace() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Build", "busy": false, "history_id": "h1"]], "history": ["c1": []]])
        let app = launch(["--no-push", "-activeChatID", "c1"])
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        Thread.sleep(forTimeInterval: 1)
        try call("_push", ["type": "start", "chat": "c1", "text": "Build all of it"])
        func agent(_ id: String, _ label: String, _ more: [String: Any] = [:]) throws {
            try call("_push", ["type": "agent", "chat": "c1", "id": id, "kind": "general-purpose", "label": label, "done": false].merging(more) { $1 })
        }
        func edit(_ more: [String: Any] = [:]) throws {
            try call("_push", ["type": "tool", "chat": "c1", "id": "t1", "name": "Edit", "detail": "src/main.ts", "done": false].merging(more) { $1 })
        }
        func row(_ name: String, _ state: String) -> XCUIElement {
            app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@ AND label CONTAINS %@", name, state)).firstMatch
        }
        try agent("a1", "Build the kennels")
        try agent("a2", "Record the sounds")
        try edit()
        XCTAssertTrue(row("Build the kennels", "Working").waitForExistence(timeout: 5))
        XCTAssertTrue(row("main.ts", "Editing").waitForExistence(timeout: 5))

        try agent("a1", "Build the kennels", ["done": true, "failed": false])
        try agent("a2", "Record the sounds", ["done": true, "failed": true])
        try edit(["done": true, "diff": [["old": 1, "new": 1, "lines": ["-let a = 1", "+let a = 2"]]]])
        XCTAssertTrue(row("Build the kennels", "Done").waitForExistence(timeout: 5))
        XCTAssertTrue(row("Record the sounds", "Failed").waitForExistence(timeout: 5))
        XCTAssertTrue(row("main.ts", "Edited").waitForExistence(timeout: 5))
        XCTAssertFalse(row("main.ts", "Editing").exists)
        shoot(app, "rows-finished")
    }

    func testBackgroundAgentsStayVisibleAfterTheReply() throws {
        let agent: [String: Any] = ["id": "worker1", "title": "Fix search", "state": "working",
                                    "model": "Codex", "activity": "Reading files"]
        try call("_scene", ["chats": [["chat": "c1", "title": "Chat", "busy": false,
                                      "history_id": "h1", "crew": [agent]]], "history": ["c1": []]])
        let app = launch(["-activeChatID", "c1"])
        let bar = app.buttons["chat-crew-bar"]
        XCTAssertTrue(bar.waitForExistence(timeout: 10), "An agent remains visible while the chat is idle")
        bar.tap()
        XCTAssertTrue(text(app, containing: "Reading files").waitForExistence(timeout: 5))
        try call("_push", ["type": "crew", "chat": "c1", "agent": ["id": "worker1", "title": "Fix search",
                         "state": "working", "model": "Codex", "activity": "Running checks"]])
        XCTAssertTrue(text(app, containing: "Running checks").waitForExistence(timeout: 5))
        try call("_push", ["type": "crew", "chat": "c1", "agent": ["id": "worker1", "title": "Fix search",
                         "state": "finished", "summary": "Search is ready"]])
        XCTAssertTrue(bar.waitForNonExistence(timeout: 5))
    }

    /// A message sent mid-reply and taken in while the phone was away: it has left the queue and no `steered` frame
    /// ever reached the phone, so the snapshot's `steers` put it back, between what came before it and after.
    func testAMessageTakenInWhileThePhoneWasAwayIsStillThere() throws {
        try call("_scene", ["chats": [busyChat(queued: [Self.withAttachments])]])
        let app = launch(["--no-push", "-activeChatID", "c1"])
        XCTAssertTrue(text(app, containing: "Queued").waitForExistence(timeout: 10))
        var chat = busyChat(queued: [])
        let first = "Once upon a time"
        chat["partial"] = first + "And then the photo."
        chat["steers"] = [["text": Self.withAttachments, "at": first.unicodeScalars.count, "agents": 1, "tools": 0, "ms": 2000]]
        chat["agents"] = [["type": "agent", "id": "a1", "kind": "Explore", "label": "Began before it", "done": false, "at": first.unicodeScalars.count],
                          ["type": "agent", "id": "a2", "kind": "Explore", "label": "Began after it", "done": false, "at": first.unicodeScalars.count + 4]]
        chat["type"] = "chat"
        try call("_push", chat)
        let sent = text(app, containing: "Look at this")
        XCTAssertTrue(text(app, containing: "then the photo").waitForExistence(timeout: 5))
        XCTAssertTrue(sent.exists, "the message is still in the chat")
        XCTAssertFalse(text(app, containing: "Queued").exists)
        shoot(app, "steer-kept")
        XCTAssertLessThan(text(app, containing: first).frame.minY, sent.frame.minY)
        XCTAssertLessThan(sent.frame.minY, text(app, containing: "then the photo").frame.minY)
        XCTAssertLessThan(element(app, containing: "Began before it").frame.minY, sent.frame.minY)
        XCTAssertGreaterThan(element(app, containing: "Began after it").frame.minY, sent.frame.minY)
        try call("_push", chat)   // told again: nothing doubles
        Thread.sleep(forTimeInterval: 1)
        XCTAssertEqual(app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'Look at this'")).count, 1)
    }

    private func element(_ app: XCUIApplication, containing part: String) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", part)).allElementsBoundByIndex.last ?? app.staticTexts[part]
    }

    /// Opened while only agents are at work: the snapshot alone says it all.
    func testAChatOpenedWithItsReplyRestingShowsItsAgents() throws {
        var chat = busyChat(queued: [])
        chat["background"] = "1 agent still working…"
        chat["elapsed_ms"] = 5000
        chat["agents"] = [["type": "agent", "id": "a1", "kind": "Explore", "label": "Look through the logs", "done": false, "tools": 1,
                           "started": Date().timeIntervalSince1970 - 30, "at": 0]]
        try call("_scene", ["chats": [chat]])
        let app = launch(["--no-push", "-activeChatID", "c1"])
        XCTAssertTrue(app.buttons["1 agent running, Look through the logs"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Stop"].exists)
    }

    /// A provider whose read fails keeps its card, saying so, and one that has been read keeps its figures.
    func testAProviderThatCannotBeReadKeepsItsCard() throws {
        let rows: [[String: Any]] = [
            ["provider": "claude", "label": "Claude", "notes": [], "source": "live", "windows": [["label": "Current session", "used_percent": 31.0]]],
            ["provider": "codex", "label": "Codex", "notes": [], "source": "live", "windows": [["label": "Current session", "used_percent": 74.0]]],
            ["provider": "grok", "label": "Grok", "notes": [], "windows": []]]   // never read in any test: the phone keeps what it has read
        let chats: [[String: Any]] = [["chat": "c1", "title": "A chat", "busy": false, "history_id": "h1", "provider": "claude"]]
        try call("_scene", ["chats": chats, "usage": rows, "usage_down": ["grok"]])
        let app = launch(["--no-push", "-activeChatID", "c1", "--open", "usage"])
        XCTAssertTrue(app.navigationBars["Usage"].waitForExistence(timeout: 10))
        XCTAssertTrue(text(app, containing: "74%").waitForExistence(timeout: 10) || app.otherElements["Session"].exists)
        XCTAssertTrue(text(app, containing: "Couldn't be read").waitForExistence(timeout: 5), "Grok's card is there, saying why")
        shoot(app, "usage-one-down")
        try call("_scene", ["chats": chats, "usage": rows, "usage_down": ["claude", "codex", "grok"]])
        app.terminate()
        app.launch()   // the figures from last time, though nothing can be read now
        XCTAssertTrue(app.buttons["Usage, 31 percent used"].waitForExistence(timeout: 10) || app.navigationBars["Usage"].exists)
        for figure in ["31 percent", "74 percent"] {
            XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "value CONTAINS %@", figure)).firstMatch.waitForExistence(timeout: 5))
        }
        shoot(app, "usage-kept")
    }

    /// A finished reply can be copied or shared whole from under it; one still being written cannot.
    func testAFinishedReplyCanBeCopiedAndShared() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Copy", "busy": false, "history_id": "h1"]],
                            "history": ["c1": [["role": "user", "text": "First question"],
                                               ["role": "assistant", "text": "First answer.", "duration_ms": 2000]]]])
        let app = launch()
        XCTAssertTrue(text(app, containing: "First answer.").waitForExistence(timeout: 10))
        XCTAssertEqual(app.buttons.matching(identifier: "Copy reply").count, 1)

        try call("_push", ["type": "start", "chat": "c1", "text": "Second question"])
        try call("_push", ["type": "delta", "chat": "c1", "text": "Second answer, so far"])
        XCTAssertTrue(text(app, containing: "Second answer, so far").waitForExistence(timeout: 5))
        XCTAssertEqual(app.buttons.matching(identifier: "Copy reply").count, 1, "nothing to copy on a reply that is still coming")

        // The new turn's question went to the top, taking the first reply up under the bar: pull it back down.
        app.swipeDown()
        onScreen(app.buttons.matching(identifier: "Copy reply")).tap()
        XCTAssertTrue(text(app, containing: "Copied").waitForExistence(timeout: 3))

        onScreen(app.buttons.matching(identifier: "Share reply")).tap()
        let sheet = app.otherElements["ActivityListView"]
        let bar = app.navigationBars["UIActivityContentView"]
        XCTAssertTrue(sheet.waitForExistence(timeout: 6) || bar.exists, "the system share sheet")
    }

    private func readAloudScene(voiceOn: Bool, readAloud: Bool = true) throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Read", "busy": false, "history_id": "h1"]],
                            "history": ["c1": [["role": "user", "text": "Why does my loop run once?"],
                                               ["role": "assistant", "text": "The return is inside the loop. Move it one level out.",
                                                "duration_ms": 2000]]],
                            "voice_on": voiceOn, "read_aloud": readAloud])
    }

    /// The speaker under a finished reply reads it in the computer's voice, a piece at a time, and stops when
    /// tapped again.
    func testAFinishedReplyIsReadAloudInTheComputersVoice() throws {
        try readAloudScene(voiceOn: true)
        let app = launch()
        let button = app.buttons["Read aloud"].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 10))
        button.tap()
        let cut = try frame { $0["type"] as? String == "_speak_pieces" }
        XCTAssertEqual(cut?["text"] as? String, "The return is inside the loop. Move it one level out.")
        XCTAssertNotNil(try frame { $0["type"] as? String == "_speak" && $0["text"] as? String == "The return is inside the loop." })
        XCTAssertNotNil(try frame { $0["type"] as? String == "_speak" && $0["text"] as? String == "Move it one level out." })
        XCTAssertEqual(try sent("_speak").first?["spoken"] as? Bool, true, "already speakable: not put through speechify again")
        let stop = app.buttons["Stop reading"].firstMatch
        XCTAssertTrue(stop.waitForExistence(timeout: 3))
        shoot(app, "read-aloud-playing")
        stop.tap()
        XCTAssertTrue(app.buttons["Read aloud"].firstMatch.waitForExistence(timeout: 3))
    }

    /// With the voice off on the computer, the phone reads the same pieces in its own voice and asks for no WAVs.
    func testWithTheComputersVoiceOffTheReplyIsReadInThePhonesVoice() throws {
        try readAloudScene(voiceOn: false)
        let app = launch()
        let button = app.buttons["Read aloud"].firstMatch
        XCTAssertTrue(button.waitForExistence(timeout: 10))
        button.tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_speak_pieces" })
        XCTAssertTrue(app.buttons["Stop reading"].firstMatch.waitForExistence(timeout: 3))
        XCTAssertEqual(try sent("_speak").count, 0, "nothing asked of a voice that is off")
        // Said through, it comes back to the speaker by itself.
        XCTAssertTrue(app.buttons["Read aloud"].firstMatch.waitForExistence(timeout: 20))
    }

    /// A Vision from before read-aloud has nothing to cut the reply with: no speaker under it.
    func testNoReadAloudForAVisionThatCannotCutAReply() throws {
        try readAloudScene(voiceOn: true, readAloud: false)
        let app = launch()
        XCTAssertTrue(app.buttons["Copy reply"].firstMatch.waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["Read aloud"].exists)
    }

    private func widgetScene(_ widgets: [String: Any]?) throws {
        var scene: [String: Any] = ["chats": [["chat": "c1", "title": "Chat", "busy": false, "history_id": "h1"]],
                                    "history": ["c1": [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]]]
        if let widgets { scene["widgets"] = widgets }
        try call("_scene", scene)
    }

    /// What the widgets have to show on a busy day: one chat asking to run a command, two at work, one done.
    private func busyWidgets() -> [String: Any] {
        let now = Date().timeIntervalSince1970, inTwoHours = now + 2 * 3600
        func usage(_ id: String, _ label: String, _ session: Double, _ week: Double) -> [String: Any] {
            ["provider": id, "label": label, "windows": [["label": "Current session", "used_percent": session, "resets_at": inTwoHours],
                                                         ["label": "Current week", "used_percent": week, "resets_at": inTwoHours + 86400 * 3]]]
        }
        return [
            "threads": ["working": 2, "needsYou": 1, "ready": 0, "projects": 2],
            "board": [
                "needs": [["chat": "c2", "title": "Login bug", "place": "Shop", "text": "Run git push origin login-fix", "run": true, "since": now - 90, "at": now - 90,
                           "buttons": [["label": "Allow", "path": "chats/c2/answer", "body": ["token": "t1", "decision": "allow"]],
                                       ["label": "Deny", "path": "chats/c2/answer", "body": ["token": "t1", "decision": "deny"]]]]],
                "working": [["chat": "c3", "title": "Import from a photo", "place": "Recipes", "text": "", "since": now - 372, "at": now - 20],
                            ["chat": "c4", "title": "Watering plan", "place": "Garden", "text": "", "since": now - 160, "at": now - 5]],
                "done": [["chat": "c1", "title": "Monthly chart", "place": "Budget", "text": "The chart shows each month now.", "at": now - 1500]]],
            "usage": [usage("claude", "Claude", 24, 41), usage("codex", "Codex", 82, 37)],
            "next": ["id": "t1", "title": "Call the dentist", "kind": "reminder", "at": inTwoHours],
            "upcoming": [["id": "t1", "title": "Call the dentist", "kind": "reminder", "at": inTwoHours],
                         ["id": "t2", "title": "Check the nightly build", "kind": "task", "at": inTwoHours + 3600]],
            "computer": ["name": "desktop", "cpu": 12, "memory": 48, "disk": 63, "uptime": 3 * 86400.0,
                         "voice_on": false, "working": 2, "update": "vision upgrade"],
        ]
    }

    /// The widgets' faces show what the computer's GET /widgets says: what needs you with its buttons, what is at work
    /// and done, each subscription's usage, what is coming up and the computer.
    func testTheWidgetsShowWhatTheComputerSays() throws {
        try widgetScene(busyWidgets())
        let app = launch(["--open", "widgets"])
        XCTAssertTrue(text(app, containing: "Shop").waitForExistence(timeout: 10))
        XCTAssertTrue(text(app, containing: "git push origin login-fix").exists, "the command it wants to run")
        XCTAssertTrue(app.buttons["Allow"].firstMatch.exists)
        XCTAssertTrue(app.buttons["Deny"].firstMatch.exists)
        shoot(app, "widgets")
        for words in ["Recipes", "Monthly chart", "Claude", "24%", "82%", "Call the dentist", "Check the nightly build", "desktop"] {
            XCTAssertTrue(text(app, containing: words).exists, words)
        }
        app.swipeUp()
        shoot(app, "widgets-more")
        app.swipeUp()
        shoot(app, "widgets-last")
    }

    /// Allow on the widget answers the chat on the computer, with no screen of the app in between.
    func testAWidgetsButtonAnswersTheChat() throws {
        try widgetScene(busyWidgets())
        let app = launch(["--open", "widgets"])
        let allow = app.buttons["Allow"].firstMatch
        XCTAssertTrue(allow.waitForExistence(timeout: 10))
        allow.tap()
        let sent = try frame { $0["type"] as? String == "_http" && $0["path"] as? String == "chats/c2/answer" }
        XCTAssertEqual(sent?["decision"] as? String, "allow")
        XCTAssertEqual(sent?["token"] as? String, "t1")
    }

    /// A Vision from before the widgets: they say to update it, not that the computer can't be reached.
    func testTheWidgetsAskForAnUpdateFromAnOldVision() throws {
        try widgetScene(nil)   // no /widgets at all
        let app = launch(["--open", "widgets"])
        XCTAssertTrue(text(app, containing: "run vision upgrade").waitForExistence(timeout: 10))
    }

    /// Nothing running and nothing scheduled reads as such, not as an error.
    func testQuietWidgets() throws {
        try widgetScene(["threads": ["projects": 1]])
        let app = launch(["--open", "widgets"])
        XCTAssertTrue(text(app, containing: "All quiet").waitForExistence(timeout: 10))
        XCTAssertTrue(text(app, containing: "Nothing scheduled").exists)
    }

    func testDraftUsageFollowsDefaultProvider() throws {
        try call("_scene", ["chats": [], "usage": [
            ["provider": "claude", "label": "Claude", "notes": [], "windows": [["label": "Current session", "used_percent": 12.0]]],
            ["provider": "codex", "label": "Codex", "notes": [], "windows": [["label": "Current session", "used_percent": 74.0]]]
        ]])
        try call("defaults", ["model": "gpt-5.5-codex"])
        let app = launch(["--no-push"])
        let ring = app.buttons["Usage, 74 percent used"]
        XCTAssertTrue(ring.waitForExistence(timeout: 12))
        ring.tap()
        XCTAssertTrue(app.images["Selected model provider"].waitForExistence(timeout: 5))
        XCTAssertLessThan(app.staticTexts["Codex"].firstMatch.frame.minY, app.staticTexts["Claude"].firstMatch.frame.minY)
    }

    /// Two Claude accounts, each with usage of its own, and one Codex login.
    private func accountsScene(chats: [[String: Any]] = []) throws {
        func row(_ id: String, _ label: String, _ plan: String, _ on: Bool, _ used: Double) -> [String: Any] {
            ["id": id, "kind": "login", "label": label, "plan": plan, "default": on,
             "usage": ["used_percent": used, "at": Date().timeIntervalSince1970]]
        }
        func usage(_ provider: String, _ label: String, _ account: [String: Any], _ used: Double) -> [String: Any] {
            ["provider": provider, "label": label, "plan": account["plan"]!, "account": account, "notes": [],
             "windows": [["label": "Current session", "used_percent": used]]]
        }
        let max = row("main", "sam@example.com", "Max 20x", true, 21)
        let pro = row("a2", "sam.work@example.com", "Pro", false, 64)
        let gpt = row("main", "sam@example.com", "Plus", true, 5)
        try call("_scene", ["chats": chats.map { $0.merging(["account": max]) { mine, _ in mine } },
                            "accounts": ["Claude": [max, pro], "Codex": [gpt]],
                            "usage": [usage("claude", "Claude", max, 21), usage("claude", "Claude", pro, 64), usage("codex", "Codex", gpt, 5)]])
    }

    /// The model sheet names the account under the tabs; picking another moves this chat to it, and the ring with it.
    /// Another provider's account is named but can't be picked from here.
    func testAChatMovesToAnotherAccount() throws {
        try accountsScene(chats: [["chat": "a1", "title": "Plans", "busy": false, "history_id": "h1", "provider": "claude",
                                   "model": "Opus 5.5", "model_id": "opus", "effort": "high"]])
        let app = launch(["--no-push", "-activeChatID", "a1"])
        XCTAssertTrue(app.buttons["Usage, 21 percent used"].waitForExistence(timeout: 15))
        app.textViews["messageInput"].tap()   // the model button is in the open composer
        Thread.sleep(forTimeInterval: 2)   // the keyboard is up and the button has stopped moving
        app.buttons["Choose model and provider"].tap()
        let account = app.buttons["Account"]
        XCTAssertTrue(account.waitForExistence(timeout: 5))
        XCTAssertEqual(account.value as? String, "sam@example.com")
        Thread.sleep(forTimeInterval: 1)
        shoot(app, "accounts-sheet")
        account.tap()
        let work = onScreen(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "sam.work@example.com")))
        Thread.sleep(forTimeInterval: 0.8)
        shoot(app, "accounts-menu")
        work.tap()
        let sent = try XCTUnwrap(try frame { $0["type"] as? String == "account" })
        XCTAssertEqual(sent["account"] as? String, "a2")
        XCTAssertEqual(sent["chat"] as? String, "a1")
        let moved = NSPredicate(format: "value == %@", "sam.work@example.com")
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: moved, evaluatedWith: account)], timeout: 5), .completed)
        onScreen(app.buttons.matching(NSPredicate(format: "label == %@", "Codex"))).tap()
        XCTAssertTrue(element(app, label: "Account, sam@example.com").waitForExistence(timeout: 5))
        Thread.sleep(forTimeInterval: 0.6)
        shoot(app, "accounts-other-provider")
        onScreen(app.buttons.matching(identifier: "Close")).tap()
        XCTAssertTrue(app.buttons["Usage, 64 percent used"].waitForExistence(timeout: 8), "the ring is the new account's")
        app.buttons["Usage, 64 percent used"].tap()
        XCTAssertTrue(text(app, containing: "sam.work@example.com").waitForExistence(timeout: 5))
        Thread.sleep(forTimeInterval: 1)
        shoot(app, "accounts-usage")
    }

    /// Picked with no chat open, the account goes with the chat the first message opens, and only that one.
    func testANewChatStartsOnThePickedAccount() throws {
        try accountsScene()
        let app = launch(["--no-push"])
        XCTAssertTrue(app.buttons["Usage, 21 percent used"].waitForExistence(timeout: 15))
        app.textViews["messageInput"].tap()   // the model button is in the open composer
        Thread.sleep(forTimeInterval: 2)   // the keyboard is up and the button has stopped moving
        app.buttons["Choose model and provider"].tap()
        let account = app.buttons["Account"]
        XCTAssertTrue(account.waitForExistence(timeout: 5))
        account.tap()
        onScreen(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "sam.work@example.com"))).tap()
        XCTAssertNil(try sent("account").first, "no chat to move yet")
        onScreen(app.buttons.matching(identifier: "Close")).tap()
        XCTAssertTrue(app.buttons["Usage, 64 percent used"].waitForExistence(timeout: 8))
        app.textViews["messageInput"].tap()
        app.textViews["messageInput"].typeText("hello")
        app.buttons["Send"].tap()
        let opened = try XCTUnwrap(try frame { $0["type"] as? String == "new" })
        XCTAssertEqual(opened["account"] as? String, "a2")
    }

    /// Settings lists the accounts: a tap sets where new chats start, a swipe takes one away, and a key is added.
    func testAccountsAreManagedInSettings() throws {
        try accountsScene()
        let app = launch(["--no-push", "-savedConnections", "<5b5d>", "--open", "settings"])
        XCTAssertTrue(app.staticTexts["Settings"].waitForExistence(timeout: 10))
        reach(app, setting(app, "Accounts"), timeout: 15).tap()
        let work = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "sam.work@example.com")).firstMatch
        XCTAssertTrue(work.waitForExistence(timeout: 5))
        Thread.sleep(forTimeInterval: 1)
        shoot(app, "accounts-settings")
        work.tap()
        let picked = try XCTUnwrap(try frame { $0["type"] as? String == "_accounts_default" })
        XCTAssertEqual(picked["account"] as? String, "a2")
        let on = NSPredicate(format: "isSelected == true")
        XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: on, evaluatedWith: work)], timeout: 5), .completed)

        let field = app.textFields["apiKey"]
        field.tap()
        field.typeText("nonsense\n")
        XCTAssertTrue(text(app, containing: "doesn't know whose key").waitForExistence(timeout: 5))
        shoot(app, "accounts-key-refused")
        field.tap()
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 10) + "sk-ant-api-wxyz\n")
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "wxyz")).firstMatch.waitForExistence(timeout: 5))

        work.swipeLeft()
        app.buttons["Remove"].firstMatch.tap()
        app.alerts.buttons["Remove"].tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_accounts_remove" && $0["account"] as? String == "a2" })
        XCTAssertTrue(work.waitForNonExistence(timeout: 5))
    }

    /// A reply that says its own limits as it ends moves the usage ring at once, in a scout's chat too; the windows it
    /// didn't speak of stay, and nothing is read again for it.
    func testAReplyMovesTheUsageRing() throws {
        try call("_scene", [
            "chats": [["chat": "pc1", "title": "Ship the app", "busy": false, "history_id": "h1", "project": "p1", "provider": "claude"]],
            "projects": [["id": "p1", "title": "Ship the app", "goal": "Ship the app", "chat": "pc1", "status": "active"]],
            "usage": [["provider": "claude", "label": "Claude", "plan": "Max", "notes": [], "windows": [
                ["label": "Current session", "used_percent": 12.0], ["label": "Fable", "used_percent": 40.0]]]],
        ])
        let app = launch(["--no-push", "-activeChatID", "pc1"])
        XCTAssertTrue(app.buttons["Usage, 12 percent used"].waitForExistence(timeout: 15))
        try call("_push", ["type": "start", "chat": "pc1", "text": "go"])
        try call("_push", ["type": "done", "chat": "pc1", "text": "Done.", "error": "", "busy": false,
                           "usage": ["provider": "claude", "at": 1, "windows": [["label": "Current session", "used_percent": 63.0]]]])
        let ring = app.buttons["Usage, 63 percent used"]
        XCTAssertTrue(ring.waitForExistence(timeout: 3))
        shoot(app, "usage-ring")
        ring.tap()
        XCTAssertTrue(text(app, containing: "40%").waitForExistence(timeout: 5), "the window the reply didn't name is still there")
    }

    /// `vision phone …` on the computer: the app does it and says how it went, even when that puts another app in front
    /// (which closes its socket).
    func testTheComputerOpensSomethingOnThePhone() throws {
        try call("_scene", ["chats": [["chat": "v1", "title": "First", "busy": false, "history_id": "h1"]], "phone_actions": true])
        let app = launch(["--no-push", "-activeChatID", "v1"])
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        let can = try frame(timeout: 10) { $0["type"] as? String == "phone_can" }
        XCTAssertTrue((can?["can"] as? [String] ?? []).contains("play"))

        try call("_push", ["type": "phone_action", "id": "a1", "action": "open", "args": ["name": "Nonesuch"]])
        let missed = try frame(timeout: 10) { $0["id"] as? String == "a1" }
        XCTAssertEqual(missed?["ok"] as? Bool, false)

        try call("_push", ["type": "phone_action", "id": "a2", "action": "open", "args": ["name": "example.com"]])
        let opened = try frame(timeout: 15) { $0["id"] as? String == "a2" }
        XCTAssertEqual(opened?["ok"] as? Bool, true)
        XCTAssertEqual(opened?["text"] as? String, "Opened example.com.")
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) || app.state == .runningBackgroundSuspended)
    }

    /// A widget's tap opens its screen: Next Up the scheduled list, Message Vision the keyboard.
    func testWidgetTapsOpenTheirScreens() throws {
        try widgetScene(["threads": ["projects": 0]])
        let app = launch()
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.open(URL(string: "vision://scheduled")!)
        XCTAssertTrue(app.navigationBars["Coming up"].waitForExistence(timeout: 5))
        app.buttons["Close"].firstMatch.tap()
        app.open(URL(string: "vision://compose")!)
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        app.terminate()
        let again = launch()   // Reply on the Lock Screen card, with the app shut until then
        again.open(URL(string: "vision://chat/c1?then=reply")!)
        XCTAssertTrue(again.keyboards.firstMatch.waitForExistence(timeout: 12), "Reply opens the chat with the keyboard up")
        XCTAssertTrue(text(again, containing: "Hello.").exists)
    }

    /// Pull down inside the drawer, starting on its list rather than the chat card beside it.
    private func revealChatSearch(_ app: XCUIApplication) -> XCUIElement {
        let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.24))
        let end = app.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.65))
        start.press(forDuration: 0.05, thenDragTo: end)
        return app.textFields["searchChats"]
    }

    func testPullingDownRevealsAndFocusesChatSearch() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Chat", "busy": false, "history_id": "h1"]],
                            "history": ["c1": []]])
        let app = launch()
        app.buttons["Chats"].tap()
        XCTAssertFalse(app.textFields["searchChats"].exists)
        let field = revealChatSearch(app)
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 10), "Pulling down focuses search")
        field.typeText("orchard")
        XCTAssertNotNil(try frame { $0["type"] as? String == "_search" && $0["q"] as? String == "orchard" })
        app.buttons["cancelChatSearch"].tap()
        XCTAssertFalse(app.textFields["searchChats"].exists)
        XCTAssertTrue(revealChatSearch(app).waitForExistence(timeout: 10))
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 10))
    }

    /// The drawer's search finds what was said in a chat, not only titles, and a hit opens that chat.
    func testSearchFindsWhatWasSaidInAChat() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Groceries", "busy": false, "history_id": "h1", "updated": 2],
                                      ["chat": "c2", "title": "Homelab backup plan", "busy": false, "history_id": "h2", "updated": 1]],
                            "history": ["c1": [["role": "user", "text": "milk and eggs"]],
                                        "c2": [["role": "user", "text": "what should the backup plan be?"],
                                               ["role": "assistant", "text": "A weekly copy to the offsite box with restic."]]]])
        let app = launch()
        app.buttons["Chats"].tap()
        let field = revealChatSearch(app)
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        XCTAssertTrue(field.isHittable, "Search is visible and usable in the drawer")
        field.tap()
        field.typeText("restic")
        let hit = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "offsite box")).firstMatch
        XCTAssertTrue(hit.waitForExistence(timeout: 5), "In messages lists the chat with the line that matched")
        XCTAssertTrue(text(app, containing: "In messages").exists)
        XCTAssertFalse(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Groceries")).firstMatch.exists, "titles filter too")
        XCTAssertNotNil(try frame { $0["type"] as? String == "_search" && $0["q"] as? String == "restic" })
        hit.tap()
        XCTAssertTrue(text(app, containing: "with restic").waitForExistence(timeout: 5), "the hit opens its chat")
    }

    func testSearchOpensAnOlderMessage() throws {
        var rows: [[String: String]] = [["role": "user", "text": "Old orchard lantern"]]
        rows += (0..<80).map { ["role": "user", "text": "Recent message \($0)"] }
        try call("_scene", ["chats": [["chat": "c1", "title": "Long chat", "busy": false, "history_id": "h1", "updated": 1]],
                            "history": ["c1": rows], "history_limit": true])
        let app = launch()
        app.buttons["Chats"].tap()
        let field = revealChatSearch(app)
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("orchard")
        let hit = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Old orchard lantern")).firstMatch
        XCTAssertTrue(hit.waitForExistence(timeout: 5))
        hit.tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_search_context" })
        XCTAssertTrue(waitUntilHittable(text(app, containing: "Old orchard lantern")), "the old result is scrolled onscreen")
        // Force the ordinary refresh down its replacement path: none of its 60 rows overlap the visible tail.
        let later = (0..<65).map { ["role": "user", "text": "Later message \($0)"] }
        try call("_history", ["chat": "c1", "rows": later])
        try call("_push", ["type": "done", "chat": "c1", "text": "", "busy": false])
        XCTAssertNotNil(try frame { $0["type"] as? String == "_history_read" && $0["rows"] as? Int == 146 })
        Thread.sleep(forTimeInterval: 1) // let the response land before checking the displayed result
        XCTAssertTrue(waitUntilHittable(text(app, containing: "Old orchard lantern")), "the loaded result survives a later history refresh")
    }

    func testSearchOpensAMessageWithATypo() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Notes", "busy": false, "history_id": "h1", "updated": 1]],
                            "history": ["c1": [["role": "user", "text": "The orchrad lantern is blue"]]]])
        let app = launch()
        app.buttons["Chats"].tap()
        let field = revealChatSearch(app)
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("orchard lantern")
        let hit = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "orchrad lantern")).firstMatch
        XCTAssertTrue(hit.waitForExistence(timeout: 5))
        hit.tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_search_context" })
        XCTAssertTrue(waitUntilHittable(text(app, containing: "The orchrad lantern is blue")))
    }

    func testChatHistoryFiltersAndOpensOnAnotherComputer() throws {
        let mac = try secondComputer()
        try call("_scene", ["chats": [["chat": "c1", "title": "Home", "busy": false, "history_id": "h1"]],
                            "sessions": [["id": "same", "title": "PC saved chat", "provider": "codex", "age": "just now", "current": false]],
                            "name": "PC", "machine": "aaaa1111"])
        try call("_scene", ["chats": [["chat": "m1", "title": "Mac", "busy": false, "history_id": "m1"]],
                            "sessions": [["id": "same", "title": "Mac saved chat", "provider": "claude", "age": "just now", "current": false]],
                            "name": "Mac mini", "machine": "bbbb2222"], on: mac)
        let app = launch(["--also-pair", "{\"url\": \"\(mac.absoluteString)\", \"token\": \"fake\", \"name\": \"Mac mini\"}"])
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.buttons["Chats"].tap()
        app.buttons["Chat history"].tap()
        XCTAssertTrue(text(app, containing: "PC saved chat").waitForExistence(timeout: 15))
        XCTAssertTrue(text(app, containing: "Mac saved chat").exists)
        app.buttons["Mac mini"].tap()
        XCTAssertTrue(text(app, containing: "Mac saved chat").exists)
        XCTAssertFalse(text(app, containing: "PC saved chat").exists)
        app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Mac saved chat")).firstMatch.tap()
        let deadline = Date().addingTimeInterval(10)
        var resumed = false
        repeat {
            resumed = (try call("_frames", on: mac) as? [[String: Any]] ?? []).contains {
                $0["type"] as? String == "resume" && $0["session_id"] as? String == "same"
            }
            if !resumed { Thread.sleep(forTimeInterval: 0.3) }
        } while !resumed && Date() < deadline
        XCTAssertTrue(resumed, "the session resumes on the Mac")
    }

    func testChatHistoryCountsFollowTheComputerAndOneThatIsOffSaysSo() throws {
        func saved(_ id: String, _ title: String, _ provider: String) -> [String: Any] {
            ["id": id, "title": title, "provider": provider, "age": "just now", "current": false]
        }
        let mac = try secondComputer()
        let macChats: [[String: Any]] = [["chat": "m1", "title": "Mac", "busy": false, "history_id": "m1"]]
        let macSaved = [saved("m1", "Mac saved chat", "claude")]
        try call("_scene", ["chats": [["chat": "c1", "title": "Home", "busy": false, "history_id": "h1"]],
                            "sessions": [saved("a", "First PC chat", "codex"), saved("b", "Second PC chat", "codex"),
                                         saved("c", "Third PC chat", "claude")],
                            "name": "PC", "machine": "aaaa1111"])
        try call("_scene", ["chats": macChats, "sessions": macSaved, "name": "Mac mini", "machine": "bbbb2222"], on: mac)
        let app = launch(["--also-pair", "{\"url\": \"\(mac.absoluteString)\", \"token\": \"fake\", \"name\": \"Mac mini\"}"])
        func chip(_ provider: String, _ count: Int) -> XCUIElement {
            app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@ AND label ENDSWITH %@", provider, " \(count)")).firstMatch
        }
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.buttons["Chats"].tap()
        app.buttons["Chat history"].tap()
        XCTAssertTrue(chip("All", 4).waitForExistence(timeout: 15), "both computers' chats")
        XCTAssertTrue(chip("Claude", 2).exists)
        app.buttons["PC"].tap()
        XCTAssertTrue(chip("All", 3).waitForExistence(timeout: 5), "the PC's alone")
        XCTAssertTrue(chip("Claude", 1).exists)
        chip("Codex", 2).tap()
        app.buttons["Mac mini"].tap()
        XCTAssertTrue(chip("Codex", 0).waitForExistence(timeout: 5), "the picked provider stays, to be switched off")
        chip("All", 1).tap()
        XCTAssertTrue(text(app, containing: "Mac saved chat").waitForExistence(timeout: 5))
        app.buttons["Close"].tap()

        // The Mac has gone to sleep: asked for a while, then named, and there again once it wakes.
        try call("_scene", ["chats": macChats, "sessions_down": 5, "name": "Mac mini", "machine": "bbbb2222"], on: mac)
        app.buttons["Chat history"].tap()
        XCTAssertTrue(chip("All", 3).waitForExistence(timeout: 15))
        app.buttons["Mac mini"].tap()
        XCTAssertTrue(app.activityIndicators["Loading conversations"].waitForExistence(timeout: 3), "still being asked")
        XCTAssertFalse(text(app, containing: "Nothing here yet").exists)
        XCTAssertTrue(text(app, containing: "Couldn't reach Mac mini").waitForExistence(timeout: 10))
        app.buttons["All machines"].tap()
        XCTAssertTrue(text(app, containing: "Could not load: Mac mini").waitForExistence(timeout: 5))
        app.buttons["Mac mini"].tap()
        try call("_scene", ["chats": macChats, "sessions": macSaved, "name": "Mac mini", "machine": "bbbb2222"], on: mac)
        app.buttons["Try again"].tap()
        XCTAssertTrue(text(app, containing: "Mac saved chat").waitForExistence(timeout: 10))
    }

    /// One search goes through every computer that is on; the menu narrows it to one, which doesn't move the app there. A
    /// hit on the other computer opens over there.
    func testSearchGoesThroughEveryComputer() throws {
        let mac = try secondComputer()
        try call("_scene", ["chats": [["chat": "c1", "title": "PC chat", "busy": false, "history_id": "h1", "updated": 1]],
                            "history": ["c1": [["role": "user", "text": "orchard apples"]]], "name": "PC", "machine": "aaaa1111"])
        try call("_scene", ["chats": [["chat": "m1", "title": "Mac chat", "busy": false, "history_id": "m1", "updated": 1]],
                            "history": ["m1": [["role": "user", "text": "orchard pears"], ["role": "assistant", "text": "Pears it is."]]],
                            "name": "Mac mini", "machine": "bbbb2222"], on: mac)
        let app = launch(["--no-push", "-activeChatID", "c1"] + alsoPaired(mac))
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.buttons["Chats"].tap()
        XCTAssertTrue(button(app, containing: "Mac chat").waitForExistence(timeout: 15))
        let field = revealChatSearch(app)
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("orchard")
        XCTAssertTrue(text(app, containing: "orchard apples").waitForExistence(timeout: 10))
        XCTAssertTrue(text(app, containing: "orchard pears").waitForExistence(timeout: 5), "and the Mac's")
        XCTAssertTrue(text(app, containing: "You · Mac mini").exists, "each says where it is")
        shoot(app, "search-all")
        app.buttons["searchComputer"].tap()
        onScreen(app.buttons.matching(NSPredicate(format: "label == 'Mac mini'"))).tap()
        // (The words are in the PC's chat behind the drawer too: only its row goes.)
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS 'orchard apples'")).firstMatch.waitForNonExistence(timeout: 10))
        let there = button(app, containing: "orchard pears")
        XCTAssertTrue(there.waitForExistence(timeout: 10))
        there.tap()
        XCTAssertTrue(text(app, containing: "Pears it is.").waitForExistence(timeout: 15), "opened on the Mac")
    }

    func testSearchFiltersByModel() throws {
        try call("_scene", ["chats": [
            ["chat": "c1", "title": "First", "model": "Opus 5.5", "busy": false, "history_id": "h1", "updated": 2],
            ["chat": "c2", "title": "Second", "model": "GPT-6.1", "busy": false, "history_id": "h2", "updated": 1]],
            "history": ["c1": [["role": "user", "text": "orchard apples"]],
                        "c2": [["role": "user", "text": "orchard pears"]]]])
        let app = launch()
        app.buttons["Chats"].tap()
        let field = revealChatSearch(app)
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("orchard")
        XCTAssertTrue(text(app, containing: "orchard apples").waitForExistence(timeout: 5))
        app.buttons["searchModel"].tap()
        app.buttons["GPT-6.1"].tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_search" && $0["model"] as? String == "GPT-6.1" })
        XCTAssertTrue(text(app, containing: "orchard pears").waitForExistence(timeout: 5))
        XCTAssertFalse(text(app, containing: "orchard apples").exists)
    }

    func testSearchReportsUnavailableMessage() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Chat", "busy": false, "history_id": "h1", "updated": 1]],
                            "history": ["c1": [["role": "user", "text": "orchard lantern"]]], "search_context_failure": true])
        let app = launch()
        app.buttons["Chats"].tap()
        let field = revealChatSearch(app)
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("orchard")
        let hit = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "orchard lantern")).firstMatch
        XCTAssertTrue(hit.waitForExistence(timeout: 5))
        hit.tap()
        XCTAssertTrue(text(app, containing: "Could not open that search result").waitForExistence(timeout: 5))
    }

    func testSearchReopensASavedConversation() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Current", "busy": false, "history_id": "h1", "updated": 1]],
                            "history": ["c1": []], "saved_search": [["id": "saved1", "provider": "codex", "title": "Saved chat",
                                "rows": [["role": "user", "text": "Old orchard lantern"]]]]])
        let app = launch()
        app.buttons["Chats"].tap()
        let field = revealChatSearch(app)
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("orchard")
        let hit = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Old orchard lantern")).firstMatch
        XCTAssertTrue(hit.waitForExistence(timeout: 5))
        hit.tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "resume" && $0["session_id"] as? String == "saved1" })
        XCTAssertNotNil(try frame { $0["type"] as? String == "_search_context" && $0["session_id"] as? String == "saved1" })
        Thread.sleep(forTimeInterval: 1.5)   // the drawer shut: asked after while it slides, its own row of these words fails the test
        XCTAssertTrue(waitUntilHittable(text(app, containing: "Old orchard lantern")))
    }

    func testSearchShowsMessageEvenWhenTitleMatches() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Orchard notes", "busy": false, "history_id": "h1", "updated": 1]],
                            "history": ["c1": [["role": "user", "text": "The orchard lantern is blue"]]]])
        let app = launch()
        app.buttons["Chats"].tap()
        let field = revealChatSearch(app)
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("orchard")
        let hit = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "The orchard lantern is blue")).firstMatch
        XCTAssertTrue(hit.waitForExistence(timeout: 5))
        hit.tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_search_context" })
        XCTAssertTrue(text(app, containing: "The orchard lantern is blue").waitForExistence(timeout: 10))
    }

    func testSearchIgnoresCancelledOlderQuery() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Chat", "busy": false, "history_id": "h1", "updated": 1]],
                            "history": ["c1": [["role": "user", "text": "orchard only"], ["role": "user", "text": "orchard lantern"]]],
                            "search_delays": ["orchard": 2]])
        let app = launch()
        app.buttons["Chats"].tap()
        let field = revealChatSearch(app)
        XCTAssertTrue(field.waitForExistence(timeout: 10))
        field.tap()
        field.typeText("orchard")
        XCTAssertNotNil(try frame { $0["type"] as? String == "_search" && $0["q"] as? String == "orchard" })
        field.typeText(" lantern")
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "orchard lantern")).firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "orchard only")).firstMatch.exists)
    }

    /// A pinned chat sits under Pinned above the others, and a long press pins another (the machine keeps it).
    func testAChatIsPinnedToTheTopOfTheDrawer() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Groceries", "busy": false, "history_id": "h1", "pinned": true, "updated": 1,
                                       "folder": "~/code/vision"],
                                      ["chat": "c2", "title": "Tax return", "busy": false, "history_id": "h2", "updated": 2]],
                            "history": ["c1": [], "c2": []]])
        let app = launch()
        app.buttons["Chats"].tap()
        let pinned = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Groceries")).firstMatch
        let other = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Tax return")).firstMatch
        XCTAssertTrue(pinned.waitForExistence(timeout: 10))
        XCTAssertTrue(text(app, containing: "Pinned").exists)
        XCTAssertTrue(pinned.label.contains("vision"), "its row says the folder it works in: \(pinned.label)")
        XCTAssertLessThan(pinned.frame.minY, other.frame.minY, "pinned first, though the other moved last")
        other.press(forDuration: 1.0)
        let pin = app.buttons["Pin"]
        XCTAssertTrue(pin.waitForExistence(timeout: 5))
        pin.tap()
        let sent = try frame { $0["type"] as? String == "pin" }
        XCTAssertEqual(sent?["chat"] as? String, "c2")
        XCTAssertEqual(sent?["pinned"] as? Bool, true)
    }

    /// Two paired computers: the other one's chats are listed in the drawer beside this one's, each with its
    /// computer's name, both computers are told where notifications go, and a tap on the other's row switches to
    /// that computer with the chat open.
    func testAnotherComputersChatsAreListedAndOpenThere() throws {
        let mac = try secondComputer()
        try call("_scene", ["chats": [["chat": "c1", "title": "Groceries", "busy": false, "history_id": "h1", "updated": 1]],
                            "history": ["c1": []], "name": "PC", "machine": "aaaa1111", "continue": true])
        try call("_scene", ["chats": [["chat": "c1", "title": "Xcode build", "busy": false, "history_id": "m1", "updated": 2]],
                            "history": ["c1": [["role": "user", "text": "Build it"], ["role": "assistant", "text": "Built on the Mac."]]],
                            "name": "Mac mini", "machine": "bbbb2222", "continue": true], on: mac)
        let app = launch(["--also-pair", "{\"url\": \"\(mac.absoluteString)\", \"token\": \"fake\", \"name\": \"Mac mini\"}"])
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.buttons["Chats"].tap()
        let there = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Xcode build")).firstMatch
        XCTAssertTrue(there.waitForExistence(timeout: 15), "the Mac's chat is listed")
        XCTAssertTrue(there.label.contains("Mac mini"), "labelled with its computer: \(there.label)")
        let here = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Groceries")).firstMatch
        XCTAssertTrue(here.label.contains("PC"), "this one's rows too: \(here.label)")
        XCTAssertNotNil(try frame(timeout: 15) { $0["path"] as? String == "push/register" }, "the PC knows where pushes go")
        let macPush = Date().addingTimeInterval(15)
        var told = false
        repeat {
            told = (try call("_frames", on: mac) as? [[String: Any]] ?? []).contains { $0["path"] as? String == "push/register" }
            if !told { Thread.sleep(forTimeInterval: 0.3) }
        } while !told && Date() < macPush
        // A simulator gets a push token only with a signed-in account: when it has none, neither computer hears.
        if (try sent("_http")).isEmpty { XCTAssertFalse(told) } else { XCTAssertTrue(told, "so does the Mac") }
        there.tap()
        XCTAssertTrue(text(app, containing: "Built on the Mac.").waitForExistence(timeout: 10), "switched to the Mac, chat open")
    }

    /// Another computer's row long-pressed: the preview shows its last turns, read from that computer, and Pin and
    /// Close go to that computer, not the one in use.
    func testAnotherComputersChatPreviewsAndIsPinnedAndClosedThere() throws {
        let mac = try secondComputer()
        try call("_scene", ["chats": [["chat": "c1", "title": "Groceries", "busy": false, "history_id": "h1", "updated": 1]],
                            "history": ["c1": []], "name": "PC", "machine": "aaaa1111", "continue": true])
        try call("_scene", ["chats": [["chat": "m1", "title": "Xcode build", "busy": false, "history_id": "m1", "updated": 2]],
                            "history": ["m1": [["role": "user", "text": "Build it"], ["role": "assistant", "text": "Built on the Mac."]]],
                            "name": "Mac mini", "machine": "bbbb2222", "continue": true], on: mac)
        let app = launch(["--also-pair", "{\"url\": \"\(mac.absoluteString)\", \"token\": \"fake\", \"name\": \"Mac mini\"}"])
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.buttons["Chats"].tap()
        let there = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Xcode build")).firstMatch
        XCTAssertTrue(there.waitForExistence(timeout: 15))
        func macSent(_ path: String) throws -> [String: Any]? {
            let until = Date().addingTimeInterval(10)
            repeat {
                if let f = (try call("_frames", on: mac) as? [[String: Any]] ?? []).first(where: { $0["path"] as? String == path }) { return f }
                Thread.sleep(forTimeInterval: 0.3)
            } while Date() < until
            return nil
        }
        there.press(forDuration: 1.0)
        // (iOS 26.5 doesn't call what's in a menu's preview static text.)
        XCTAssertTrue(anything(app, containing: "Built on the Mac.").waitForExistence(timeout: 8), "the preview, from the Mac")
        XCTAssertFalse(app.buttons["Continue on"].exists, "it is already on another computer")
        app.buttons["Pin"].tap()
        XCTAssertEqual(try macSent("chats/m1/pin")?["pinned"] as? Bool, true, "pinned on the Mac")
        XCTAssertNil(try frame(timeout: 1) { $0["type"] as? String == "pin" }, "not on the PC")
        XCTAssertTrue(there.waitForExistence(timeout: 5))
        there.press(forDuration: 1.0)
        let close = app.buttons["Close"]
        XCTAssertTrue(close.waitForExistence(timeout: 5))
        close.tap()
        XCTAssertNotNil(try macSent("chats/m1/close"), "closed on the Mac")
        let gone = NSPredicate(format: "exists == false")
        expectation(for: gone, evaluatedWith: there)
        waitForExpectations(timeout: 5)
    }

    /// Continue on…: a chat's long-press menu carries it to the other computer, into a folder picked there. The
    /// other computer gets its rows, this one's chat gets a note, and the new chat opens on the other computer.
    func testAChatIsContinuedOnAnotherComputer() throws {
        let mac = try secondComputer()
        try call("_scene", ["chats": [["chat": "c1", "title": "Upload race", "busy": false, "history_id": "h1", "updated": 1,
                                       "folder": "~/src/app"]],
                            "history": ["c1": [["role": "user", "text": "Why does it race?"],
                                               ["role": "assistant", "text": "Two writers, one lock."]]],
                            "name": "PC", "machine": "aaaa1111", "continue": true])
        try call("_scene", ["chats": [], "history": [:], "name": "Mac mini", "machine": "bbbb2222", "continue": true,
                            "folders": ["": ["path": "/Users/dom", "label": "~", "parent": "",
                                             "folders": [["name": "src", "path": "/Users/dom/src"]]]]], on: mac)
        let app = launch(["--also-pair", "{\"url\": \"\(mac.absoluteString)\", \"token\": \"fake\", \"name\": \"Mac mini\"}"])
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.buttons["Chats"].tap()
        let row = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Upload race")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        Thread.sleep(forTimeInterval: 2)   // the Mac looked at once, so it is reachable
        row.press(forDuration: 1.0)
        let menu = app.buttons["Continue on"]
        XCTAssertTrue(menu.waitForExistence(timeout: 5))
        menu.tap()
        let mini = app.buttons["Mac mini"]
        XCTAssertTrue(mini.waitForExistence(timeout: 5))
        mini.tap()
        XCTAssertTrue(app.staticTexts["Continue on Mac mini"].waitForExistence(timeout: 5), "the Mac's folder picker")
        let here = app.buttons["Continue here"]
        XCTAssertTrue(here.waitForExistence(timeout: 5))
        here.tap()
        let carried = Date().addingTimeInterval(10)
        var got: [String: Any]?
        repeat {
            got = (try call("_frames", on: mac) as? [[String: Any]] ?? []).first { $0["path"] as? String == "chats/continue" }
            if got == nil { Thread.sleep(forTimeInterval: 0.3) }
        } while got == nil && Date() < carried
        XCTAssertEqual(got?["workdir"] as? String, "/Users/dom")
        XCTAssertEqual(got?["from"] as? String, "PC")
        XCTAssertEqual((got?["rows"] as? [[String: Any]])?.count, 2)
        let note = try frame { $0["path"] as? String == "chats/c1/note" }
        XCTAssertEqual(note?["text"] as? String, "Continued on Mac mini")
        XCTAssertTrue(text(app, containing: "Two writers, one lock.").waitForExistence(timeout: 10), "open on the Mac")
    }

    /// A chat tapped on Recent Chats opens that chat.
    func testARecentChatTappedOpensIt() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "First", "busy": false, "history_id": "h1"],
                                      ["chat": "c2", "title": "Second", "busy": false, "history_id": "h2"]],
                            "history": ["c1": [["role": "user", "text": "Hi"], ["role": "assistant", "text": "First chat's reply."]],
                                        "c2": [["role": "user", "text": "Yo"], ["role": "assistant", "text": "Second chat's reply."]]],
                            "widgets": ["threads": ["projects": 0]]])
        let app = launch()
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.open(URL(string: "vision://chat/c1")!)
        XCTAssertTrue(text(app, containing: "First chat's reply.").waitForExistence(timeout: 5))
        app.open(URL(string: "vision://chat/c2")!)
        XCTAssertTrue(text(app, containing: "Second chat's reply.").waitForExistence(timeout: 5))
    }

    /// A reply from a Windows computer names its pictures by drive: they draw like any other, not as a bare caption.
    func testPicturesFromAWindowsComputerAreDrawn() throws {
        let paths = ["Forward": "C:/Users/me/shots/one.jpg", "Back": #"C:\Users\me\shots\two.png"#,
                     "Link": "file:///C:/Users/me/shots/three.png", "Home": "~/shots/four.png", "Unix": "/tmp/five.png"]
        for (caption, path) in paths {
            try call("_scene", ["chats": [["chat": "c1", "title": "Shots", "busy": false, "history_id": "h1"]],
                                "history": ["c1": [["role": "user", "text": "Show me"],
                                                   ["role": "assistant", "text": "Here it is:\n\n![\(caption)](\(path))", "duration_ms": 900]]]])
            let app = launch(["--no-push"])
            XCTAssertTrue(element(app, label: "\(caption), tap to preview").waitForExistence(timeout: 10), path)
            app.terminate()
        }
    }

    /// A message sent with more pictures than fit side by side wraps them: in one row they widened the whole chat past
    /// the screen, and every message in it was cut off at both sides.
    func testAMessageWithManyPicturesStaysOnTheScreen() throws {
        let tags = (1...9).map { "[Attached image: /uploads/20261228-05025\($0)-abc00\($0).png]" }.joined(separator: "\n")
        let reply = "The room proportions, alcove depth, furniture models and placement all follow the photos, but I wouldn't call it an exact match."
        try call("_scene", ["chats": [["chat": "c1", "title": "Room", "busy": false, "history_id": "h1"]],
                            "history": ["c1": [["role": "user", "text": "Match these\n\n\(tags)"],
                                               ["role": "assistant", "text": reply, "duration_ms": 900]]]])
        let app = launch(["--no-push"])
        let pictures = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "Sent photo, tap to preview"))
        XCTAssertTrue(pictures.firstMatch.waitForExistence(timeout: 10))
        let words = element(app, label: reply)
        XCTAssertTrue(words.waitForExistence(timeout: 5))
        shoot(app, "many-pictures")
        let screen = app.windows.firstMatch.frame
        for picture in pictures.allElementsBoundByIndex {
            XCTAssertGreaterThanOrEqual(picture.frame.minX, screen.minX)
            XCTAssertLessThanOrEqual(picture.frame.maxX, screen.maxX)
        }
        XCTAssertGreaterThanOrEqual(words.frame.minX, screen.minX)
        XCTAssertLessThanOrEqual(words.frame.maxX, screen.maxX)
    }

    /// A code block in a reply says its language and copies just its code, ready to paste.
    func testACodeBlockCopiesJustItsCode() throws {
        let reply = "Move the return out:\n\n```python\nfor x in items:\n    total += x\nreturn total\n```\n\nThat's it."
        try call("_scene", ["chats": [["chat": "k1", "title": "Code", "busy": false, "history_id": "h1"]],
                            "history": ["k1": [["role": "user", "text": "Fix my loop"], ["role": "assistant", "text": reply]]]])
        let app = launch()
        let copy = app.buttons["Copy code"].firstMatch
        XCTAssertTrue(copy.waitForExistence(timeout: 10))
        XCTAssertTrue(text(app, containing: "python").exists, "the fence's language is shown over the code")
        shoot(app, "code-block")
        copy.tap()
        XCTAssertTrue(app.buttons["Copied"].waitForExistence(timeout: 3))
        shoot(app, "code-block-copied")
        XCTAssertTrue(app.buttons["Copy code"].waitForExistence(timeout: 4), "back to Copy after a moment")

        let input = app.textViews["messageInput"]
        input.tap()
        input.press(forDuration: 1.0)
        let paste = app.menuItems["Paste"]
        XCTAssertTrue(paste.waitForExistence(timeout: 5))
        paste.tap()
        let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Allow Paste"]
        if allow.waitForExistence(timeout: 2) { allow.tap() }
        XCTAssertEqual(input.value as? String, "for x in items:\n    total += x\nreturn total", "the code alone, no fences")
    }

    /// A picture on the clipboard pastes into the message box as a photo to send, where a text view
    /// alone would offer no Paste for it.
    func testAPictureOnTheClipboardPastesAsAPhoto() throws {
        try call("_scene", ["chats": [["chat": "p1", "title": "Paste", "busy": false, "history_id": "h1"]], "history": ["p1": []]])
        let picture = UIGraphicsImageRenderer(size: CGSize(width: 40, height: 30)).image { context in
            UIColor.systemOrange.setFill()
            context.fill(CGRect(x: 0, y: 0, width: 40, height: 30))
        }
        UIPasteboard.general.image = picture
        let app = launch()
        let input = app.textViews["messageInput"]
        XCTAssertTrue(input.waitForExistence(timeout: 10))
        input.tap()
        input.press(forDuration: 1.0)
        let paste = app.menuItems["Paste"]
        XCTAssertTrue(paste.waitForExistence(timeout: 5), "Paste is offered for a picture")
        paste.tap()
        // Reading another app's clipboard can ask first.
        let allow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Allow Paste"]
        if allow.waitForExistence(timeout: 2) { allow.tap() }
        XCTAssertTrue(app.buttons["Remove photo"].waitForExistence(timeout: 5), "the picture is attached")
        XCTAssertEqual(input.value as? String ?? "", "", "nothing was typed in its place")
    }

    /// A long press on a finished reply selects the word under the finger and brings up the system's menu
    /// for a selection; a Text only offered the whole block to copy. Its paragraphs select as one, and a
    /// slide that starts on it still pulls the chats drawer.
    func testAWordInAFinishedReplyCanBeSelected() throws {
        try call("_scene", ["chats": [["chat": "s1", "title": "Select", "busy": false, "history_id": "h1"]],
                            "history": ["s1": [["role": "user", "text": "First question"],
                                               ["role": "assistant", "text": "First answer, with words to choose from.\n\nAnd a second paragraph."]]]])
        let app = launch()
        let reply = text(app, containing: "words to choose from")
        XCTAssertTrue(reply.waitForExistence(timeout: 10))
        XCTAssertTrue(reply.label.contains("second paragraph"), "both paragraphs are one stretch of text")
        reply.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.2)).press(forDuration: 1.0)
        XCTAssertTrue(app.menuItems["Look Up"].waitForExistence(timeout: 5), "a word is selected, not the whole reply")
        XCTAssertTrue(app.menuItems["Copy"].exists)
        // A slide that starts on the selection drags its handle: the drawer stays shut.
        let held = reply.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.2))
        held.press(forDuration: 0.05, thenDragTo: held.withOffset(CGVector(dx: 200, dy: 0)))
        let shut = app.staticTexts.matching(NSPredicate(format: "label == 'Vision'")).firstMatch
        sleep(1)
        XCTAssertFalse(shut.exists && shut.isHittable, "the slide pulled the drawer out from under the selection")

        app.terminate()
        let again = launch()
        let text = text(again, containing: "words to choose from")
        XCTAssertTrue(text.waitForExistence(timeout: 10))
        let start = text.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.5))
        start.press(forDuration: 0.05, thenDragTo: start.withOffset(CGVector(dx: 260, dy: 0)))
        let drawer = again.staticTexts.matching(NSPredicate(format: "label == 'Vision'")).firstMatch
        XCTAssertTrue(drawer.waitForExistence(timeout: 3) && drawer.isHittable, "the drawer is out")
    }

    /// Holding one of your own messages brings up a menu, as ChatGPT's app does: copy it, share it, or
    /// make its words selectable in the bubble, until a tap elsewhere lets the selection go.
    func testHoldingYourOwnMessageOffersCopySelectAndShare() throws {
        try call("_scene", ["chats": [["chat": "o1", "title": "Own", "busy": false, "history_id": "h1"]],
                            "history": ["o1": [["role": "user", "text": "A question with several words in it"],
                                               ["role": "assistant", "text": "An answer."]]]])
        let app = launch()
        let mine = text(app, containing: "A question with several words")
        XCTAssertTrue(mine.waitForExistence(timeout: 10))
        mine.press(forDuration: 1.0)
        XCTAssertTrue(app.buttons["Copy"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["Share"].exists)
        app.buttons["Select Text"].tap()

        // No sheet: the bubble itself is text to select from now, so holding a word selects it.
        XCTAssertTrue(mine.waitForExistence(timeout: 5))
        XCTAssertFalse(app.navigationBars["Select Text"].exists)
        mine.press(forDuration: 1.0)
        XCTAssertTrue(app.menuItems["Look Up"].waitForExistence(timeout: 5), "a word of it is selected, in the bubble")
        XCTAssertFalse(app.buttons["Select Text"].exists, "the bubble's own menu stays away while it is being selected from")

        // A tap elsewhere lets the selection go, and the bubble is itself again.
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.6)).tap()
        XCTAssertTrue(app.menuItems["Look Up"].waitForNonExistence(timeout: 5))
        mine.press(forDuration: 1.0)
        XCTAssertTrue(app.buttons["Select Text"].waitForExistence(timeout: 5))
        app.buttons["Copy"].tap()
        XCTAssertTrue(text(app, containing: "Copied").waitForExistence(timeout: 3))
    }

    private let talked: [[String: Any]] = [["role": "user", "text": "What is the capital of France?"],
                                           ["role": "assistant", "text": "Paris.", "duration_ms": 900],
                                           ["role": "user", "text": "And of Spain?"],
                                           ["role": "assistant", "text": "Madrid.", "duration_ms": 900]]

    /// Edit on a sent message puts it back in the composer, and sending it carries on from there in a new chat.
    func testASentMessageIsEditedAndSentAgain() throws {
        try call("_scene", ["chats": [["chat": "e1", "title": "Capitals", "busy": false, "history_id": "h1"]], "history": ["e1": talked]])
        let app = launch()
        let mine = text(app, containing: "And of Spain?")
        XCTAssertTrue(mine.waitForExistence(timeout: 10))
        mine.press(forDuration: 1.0)
        let edit = app.buttons["Edit"]
        XCTAssertTrue(edit.waitForExistence(timeout: 5))
        edit.tap()
        XCTAssertTrue(text(app, containing: "Sends as a new chat from here").waitForExistence(timeout: 5))
        let input = app.textViews["messageInput"]
        XCTAssertEqual(input.value as? String, "And of Spain?")
        app.buttons["Stop editing"].tap()
        XCTAssertTrue(text(app, containing: "Sends as a new chat from here").waitForNonExistence(timeout: 5), "the way out")

        mine.press(forDuration: 1.0)
        XCTAssertTrue(edit.waitForExistence(timeout: 5))
        edit.tap()
        XCTAssertTrue(text(app, containing: "Sends as a new chat from here").waitForExistence(timeout: 5))
        input.typeText(" And Italy?")
        app.buttons["Send"].tap()
        let branch = try frame { $0["type"] as? String == "branch" }
        XCTAssertEqual(branch?["chat"] as? String, "e1")
        XCTAssertEqual(branch?["at"] as? Int, 2, "the row it stands at")
        XCTAssertEqual(branch?["text"] as? String, "And of Spain? And Italy?")
        XCTAssertTrue(text(app, containing: "Here is the answer to the edited message").waitForExistence(timeout: 8), "the new chat is on screen")
        XCTAssertFalse(text(app, containing: "Madrid").exists, "with what came after the message left behind")
        XCTAssertTrue(text(app, containing: "Paris").exists)
    }

    /// Retry under a reply sends the message it answered again, in the same chat.
    func testAReplyIsRetried() throws {
        try call("_scene", ["chats": [["chat": "r1", "title": "Capitals", "busy": false, "history_id": "h1"]], "history": ["r1": talked]])
        let app = launch()
        XCTAssertTrue(text(app, containing: "Madrid").waitForExistence(timeout: 10))
        let retries = app.buttons.matching(NSPredicate(format: "label == %@", "Retry"))
        XCTAssertEqual(retries.count, 2, "one under each reply")
        retries.allElementsBoundByIndex.max { $0.frame.minY < $1.frame.minY }?.tap()
        let again = try frame { $0["text"] as? String == "What is the capital of France?" || $0["text"] as? String == "And of Spain?" }
        XCTAssertEqual(again?["chat"] as? String, "r1")
        XCTAssertEqual(again?["text"] as? String, "And of Spain?")
    }

    func testAChatIsRenamedFromTheDrawer() throws {
        try call("_scene", ["chats": [["chat": "n1", "title": "Groceries", "busy": false, "history_id": "h1"]], "history": ["n1": []]])
        let app = launch()
        app.buttons["Chats"].tap()
        let row = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Groceries")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        row.press(forDuration: 1.0)
        let rename = app.buttons["Rename"]
        XCTAssertTrue(rename.waitForExistence(timeout: 5))
        rename.tap()
        let field = app.alerts["Rename chat"].textFields.firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        XCTAssertEqual(field.value as? String, "Groceries")
        field.typeText(" for Friday")
        app.alerts.buttons["Save"].tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "rename" }?["title"] as? String, "Groceries for Friday")
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Groceries for Friday")).firstMatch.waitForExistence(timeout: 5))
    }

    /// The context gauge's menu compacts the conversation, where the computer says it can.
    func testTheConversationIsCompactedFromTheGauge() throws {
        try call("_scene", ["chats": [["chat": "k1", "title": "Long one", "busy": false, "history_id": "h1", "source": "server",
                                       "context": ["tokens": 160_000, "window": 200_000]]],
                            "history": ["k1": talked], "compact": true])
        let app = launch()
        XCTAssertTrue(text(app, containing: "Madrid").waitForExistence(timeout: 10))
        app.textViews["messageInput"].tap()   // the gauge is in the composer's row once it's open
        let gauge = app.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@", "context")).firstMatch
        XCTAssertTrue(gauge.waitForExistence(timeout: 5))
        gauge.tap()
        let compact = app.buttons["Compact the conversation"]
        XCTAssertTrue(compact.waitForExistence(timeout: 5))
        compact.tap()
        XCTAssertTrue(text(app, containing: "Summarising the conversation").waitForExistence(timeout: 5), "what it's doing meanwhile")
        XCTAssertEqual(try frame { $0["type"] as? String == "compact" }?["chat"] as? String, "k1")
        XCTAssertTrue(text(app, containing: "Compacted the conversation").waitForExistence(timeout: 8), "it says so in the chat")
    }

    /// Settings › Permissions: the rules in words, a command added to a list, and what scouts do on their own.
    func testPermissionsAreReadAndChanged() throws {
        try call("_scene", ["chats": [], "permissions": [
            "allow": ["Bash(git push:*)"], "ask": [], "deny": ["Read(.env)"], "builtin": ["Read(.env)"],
            "scouts": [["action": "publish", "label": "Push or open a pull request", "rule": "",
                        "leash": ["checkins": "asks", "autonomous": "does"]]]]])
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        reach(app, setting(app, "Permissions"), timeout: 15).tap()
        XCTAssertTrue(text(app, containing: "Run commands starting with git push").waitForExistence(timeout: 5), "a rule in words")
        let typed = app.textFields["new-rule"]
        for _ in 0..<4 where !typed.isHittable { app.swipeUp() }
        typed.tap()
        typed.typeText("npm publish")
        app.buttons["Add"].tap()
        let end = Date().addingTimeInterval(6)
        var ask: [String] = []
        repeat {
            ask = (try call("permissions") as? [String: Any])?["ask"] as? [String] ?? []
            Thread.sleep(forTimeInterval: 0.3)
        } while ask.isEmpty && Date() < end
        XCTAssertEqual(ask, ["Bash(npm publish:*)"], "a command typed plainly becomes a rule")
    }

    /// Coming up's plus sets a reminder without asking in a chat first.
    func testAReminderIsSetFromComingUp() throws {
        try call("_scene", ["chats": [["chat": "c1", "title": "Groceries", "busy": false, "history_id": "h1"]], "history": ["c1": []]])
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        reach(app, setting(app, "Coming up"), timeout: 15).tap()
        XCTAssertTrue(app.navigationBars["Coming up"].waitForExistence(timeout: 10))
        app.navigationBars["Coming up"].buttons["New reminder"].tap()
        let prompt = app.descendants(matching: .any).matching(identifier: "scheduled-prompt").firstMatch
        XCTAssertTrue(prompt.waitForExistence(timeout: 5))
        prompt.tap()
        prompt.typeText("Call the dentist")
        app.buttons["Save"].tap()
        let saved = try frame { $0["type"] as? String == "_scheduled_save" }
        XCTAssertEqual(saved?["prompt"] as? String, "Call the dentist")
        XCTAssertEqual(saved?["kind"] as? String, "reminder")
        XCTAssertEqual(saved?["repeat"] as? String, "once")
        XCTAssertTrue(text(app, containing: "Call the dentist").waitForExistence(timeout: 5), "and it's listed")
    }

    /// Memory is searched across its files, and a fact reworded where it stands.
    func testMemoryIsSearchedAndAFactEdited() throws {
        try call("_scene", ["chats": [], "vision_memory": [
            "": ["about": "", "facts": ["- 2026-10-01: Likes tea"]],
            "homelab": ["about": "the homelab", "facts": ["- 2026-10-02: The NAS is at home", "- 2026-10-03: Backups run weekly"]]]])
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        reach(app, setting(app, "Memory"), timeout: 15).tap()
        XCTAssertTrue(app.navigationBars["Memory"].waitForExistence(timeout: 10))
        let search = onScreen(app.searchFields)
        search.tap()
        search.typeText("NAS")
        let hit = text(app, containing: "The NAS is at home")
        XCTAssertTrue(hit.waitForExistence(timeout: 5), "a hit from a topic's file")
        XCTAssertFalse(text(app, containing: "Backups run weekly").exists)
        hit.press(forDuration: 1.0)
        app.buttons["Edit"].tap()
        let field = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "Fact")).firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText(" office")
        app.buttons["Save"].tap()
        let edited = try frame { $0["type"] as? String == "_vision_edit" }
        XCTAssertEqual(edited?["line"] as? String, "- 2026-10-02: The NAS is at home")
        XCTAssertEqual(edited?["topic"] as? String, "homelab")
        XCTAssertTrue((edited?["text"] as? String ?? "").contains("office"))
    }

    /// A new chat is a draft until its first message, and says where it will work. That line opens the
    /// machine's folders: the recent ones, and the rest to walk through. The draft takes the one picked,
    /// and the first message asks the machine for a new chat there.
    func testANewChatCanBeStartedInAChosenFolder() throws {
        let home: [String: Any] = ["path": "/home/me", "label": "~", "parent": "/home",
                                   "folders": [["name": "code", "path": "/home/me/code"], ["name": "notes", "path": "/home/me/notes"]],
                                   "recent": [["path": "/home/me/code/vision", "label": "~/code/vision"]], "more": 0]
        let code: [String: Any] = ["path": "/home/me/code", "label": "~/code", "parent": "/home/me",
                                   "folders": [["name": "vision", "path": "/home/me/code/vision"]], "more": 0]
        try call("_scene", ["chats": [["chat": "f1", "title": "Here", "busy": false, "history_id": "h1", "folder": "~/code/vision"]],
                            "history": ["f1": []], "folders": ["": home, "/home/me/code": code]])
        let app = launch()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", "working in ~/code/vision")).firstMatch.waitForExistence(timeout: 10), "an empty chat says where it works")

        app.buttons["Chats"].tap()
        let newChat = app.buttons["New chat"]
        XCTAssertTrue(newChat.waitForExistence(timeout: 5))
        newChat.tap()
        // The draft starts in the folder last picked on this phone, whatever that was: its line opens the picker.
        let line = app.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@", "working in")).firstMatch
        XCTAssertTrue(line.waitForExistence(timeout: 5), "a draft says where it will work")
        line.tap()
        XCTAssertTrue(app.buttons["~/code/vision"].waitForExistence(timeout: 5), "the recent folder")
        app.buttons["code"].tap()
        XCTAssertTrue(app.buttons["vision"].waitForExistence(timeout: 5), "inside the folder that was tapped")
        app.buttons["Start chat here"].tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@ AND label ENDSWITH %@", "working in", "code")).firstMatch
            .waitForExistence(timeout: 5), "the draft takes the folder")
        XCTAssertTrue(try sent("new").isEmpty, "nothing is opened on the machine until there is a message")

        let input = app.textViews["messageInput"]
        input.tap()
        input.typeText("hello")
        app.buttons["Send"].tap()
        let opened = try frame { $0["type"] as? String == "new" }
        XCTAssertEqual(opened?["workdir"] as? String, "/home/me/code")
    }

    /// A new chat starts on the saved default, whatever the chat before it runs on or an unsent new chat had picked;
    /// a folder picked for the new chat on screen leaves its model alone.
    func testANewChatStartsOnTheDefaultModel() throws {
        let home: [String: Any] = ["path": "/home/me", "label": "~", "parent": "/home", "folders": [], "recent": [], "more": 0]
        try call("_scene", ["chats": [["chat": "m1", "title": "Earlier", "busy": false, "history_id": "h1", "folder": "~",
                                       "model": "Opus 5.5", "model_id": "opus", "effort": "high"]],
                            "history": ["m1": []], "folders": ["": home]])
        try call("defaults", ["model": "sonnet", "effort": "low"])   // after the scene, which puts the defaults back
        let app = launch()
        let pill = app.buttons["Choose model and provider"]
        func shows(_ name: String, _ why: String) {
            let is_ = NSPredicate(format: "value CONTAINS %@", name)
            XCTAssertEqual(XCTWaiter.wait(for: [expectation(for: is_, evaluatedWith: pill)], timeout: 8), .completed,
                           "\(why): \(String(describing: pill.value))")
        }
        func newChat() {
            onScreen(app.buttons.matching(identifier: "Chats"), timeout: 10).tap()
            onScreen(app.buttons.matching(identifier: "New chat")).tap()
            Thread.sleep(forTimeInterval: 1)
            app.textViews["messageInput"].tap()
        }
        newChat()
        shows("Sonnet", "the default, not the last chat's model")

        pill.tap()
        onScreen(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Opus 5.5"))).tap()
        onScreen(app.buttons.matching(identifier: "Close")).tap()
        shows("Opus", "a pick shows on the new chat")
        Thread.sleep(forTimeInterval: 1.5)   // the sheet gone and the keyboard back up: the folder line has stopped moving
        onScreen(app.buttons.matching(NSPredicate(format: "label CONTAINS[c] %@", "working in"))).tap()
        XCTAssertTrue(app.buttons["Start chat here"].waitForExistence(timeout: 5))
        app.buttons["Start chat here"].tap()
        shows("Opus", "a folder for the same new chat keeps the pick")

        newChat()
        shows("Sonnet", "the pick went with the chat that was never sent")
        app.textViews["messageInput"].typeText("hello")
        app.buttons["Send"].tap()
        let opened = try XCTUnwrap(try frame { $0["type"] as? String == "new" })
        XCTAssertNil(opened["model"], "the computer opens it on the default")
        XCTAssertNil(opened["effort"])
    }

    /// Scouts (every project is one) are a section of the drawer, with no screen of their own, and a scout's chat
    /// isn't listed with the chats. A tap on one opens its chat in the chat's place (one whose chat isn't open is
    /// asked of the machine); + makes one there and opens its chat.
    func testProjectsAreListedApartFromChatsAndCanBeStarted() throws {
        let projects: [[String: Any]] = [
            ["id": "p1", "title": "Flaky tests", "goal": "Fix the flaky tests", "folder": "~/code/vision", "chat": "pc1", "status": "active"],
            ["id": "p2", "title": "Widget", "goal": "Ship the widget", "folder": "~/code/app", "chat": "", "status": "active"],
        ]
        try call("_scene", ["chats": [["chat": "pc1", "title": "Flaky tests", "busy": false, "history_id": "h1", "project": "p1",
                                       "folder": "~/code/vision"],
                                      ["chat": "c2", "title": "Groceries", "busy": false, "history_id": "h2"]],
                            "history": ["pc1": [], "c2": []], "projects": projects,
                            "folders": ["": ["path": "/home/me", "label": "~", "parent": "/home", "recent": [],
                                             "folders": [["name": "code", "path": "/home/me/code"]], "more": 0],
                                        "/home/me/code": ["path": "/home/me/code", "label": "~/code", "parent": "/home/me", "folders": [], "more": 0]]])
        let app = launch()
        app.buttons["Chats"].tap()
        XCTAssertTrue(text(app, containing: "Groceries").waitForExistence(timeout: 10))
        // Scouts are listed in their section with their buddies, not among the chats; a scout's own chat isn't a chat row.
        XCTAssertTrue(app.staticTexts["Scouts"].exists, "the section has its title")
        XCTAssertFalse(app.buttons["Scouts"].exists, "and no screen of its own to go to")
        let widget = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Widget,")).firstMatch
        XCTAssertTrue(widget.exists, "the scout is in the drawer")
        let flaky = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Flaky tests"))
        XCTAssertEqual(flaky.count, 1, "a project's chat isn't listed with the chats too")

        // One whose chat is open: it takes the chat's place, the drawer's button still in its corner.
        flaky.firstMatch.tap()
        XCTAssertTrue(app.buttons["Threads"].waitForExistence(timeout: 5), "the scout's chat is on screen")
        XCTAssertEqual(app.navigationBars.count, 0, "with no screen under it to go back to")

        // One whose chat isn't open: the machine is asked for it.
        app.buttons["Chats"].tap()
        XCTAssertTrue(widget.waitForExistence(timeout: 5))
        widget.tap()
        let opened = try frame { $0["type"] as? String == "new" }
        XCTAssertEqual(opened?["project"] as? String, "p2")

        // New scout is one sentence: nothing runs when it's made, and any schedule comes out of the words, shown before that.
        Thread.sleep(forTimeInterval: 1)   // the drawer has closed behind the tap
        app.buttons["Chats"].tap()
        let newScout = app.buttons["New scout"]
        XCTAssertTrue(newScout.waitForExistence(timeout: 5))
        newScout.tap()
        let ask = app.textFields["quick-scout-text"]
        XCTAssertTrue(ask.waitForExistence(timeout: 5))
        ask.tap()
        ask.typeText("Tidy the docs every weekday at 9")
        let when = app.staticTexts["quick-scout-when"]
        XCTAssertTrue(when.waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["Runs weekdays at 9 AM and does this each time"].waitForExistence(timeout: 5), "one line says when: \(when.label)")
        XCTAssertTrue(app.buttons["Create"].isEnabled, "a sentence is enough: the folder is optional")
        app.buttons["Folder"].tap()
        XCTAssertTrue(app.buttons["code"].waitForExistence(timeout: 5))
        app.buttons["code"].tap()
        app.buttons["Use this folder"].tap()
        app.buttons["Create"].tap()
        let made = try frame { $0["type"] as? String == "_post_scouts" }
        XCTAssertEqual(made?["text"] as? String, "Tidy the docs every weekday at 9")
        XCTAssertEqual(made?["workdir"] as? String, "/home/me/code")
        let scheduled = try frame { $0["type"] as? String == "_checkins" }
        XCTAssertEqual(scheduled?["repeat"] as? String, "weekdays")
        let openedNew = try frame { $0["type"] as? String == "new" && $0["project"] as? String == "p3" }
        XCTAssertNotNil(openedNew, "the new scout's chat is opened")
    }

    /// An idle scout has Run now on its page, which sets it off and shows its chat; one at work has none.
    func testRunNowSetsAnIdleScoutOff() throws {
        try call("_scene", ["chats": [["chat": "pj1", "title": "Widget", "busy": false, "history_id": "h1", "project": "p1", "folder": "~/code/app"]],
                            "history": ["pj1": []], "projects": [
            ["id": "p1", "title": "Widget", "goal": "Ship the widget", "folder": "~/code/app", "chat": "pj1", "status": "active",
             "scout": ["name": "Atlas", "hue": 205, "trait": "antenna"]]]])
        let app = launch()
        let strip = app.buttons["Threads"]
        XCTAssertTrue(strip.waitForExistence(timeout: 10))
        strip.tap()
        let run = app.buttons["Run now"]
        XCTAssertTrue(run.waitForExistence(timeout: 5))
        run.tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_checkin" }?["project"] as? String, "p1")
        XCTAssertTrue(run.waitForNonExistence(timeout: 5), "back on its chat")
        try call("_push", ["type": "start", "chat": "pj1", "text": "Ship the widget", "speak": false])
        strip.tap()
        XCTAssertTrue(app.buttons["New thread"].firstMatch.waitForExistence(timeout: 5))
        XCTAssertFalse(run.exists, "it's working")
    }

    /// With no time in the words there is no schedule, and Name and look opens in place with what was suggested.
    func testANewScoutsNameAndLookArePickedInPlace() throws {
        try call("_scene", ["chats": [], "history": [:], "projects": [
            ["id": "p1", "title": "Widget", "goal": "Ship the widget", "folder": "~/code/app", "chat": "", "status": "active",
             "scout": ["name": "Atlas", "hue": 205, "trait": "antenna"]]]])
        let app = launch()
        app.buttons["Chats"].tap()
        let newScout = app.buttons["New scout"]
        XCTAssertTrue(newScout.waitForExistence(timeout: 5))
        newScout.tap()
        let ask = app.textFields["quick-scout-text"]
        XCTAssertTrue(ask.waitForExistence(timeout: 5))
        ask.tap()
        ask.typeText("Tidy the docs")
        XCTAssertTrue(app.staticTexts["Runs when you start it"].waitForExistence(timeout: 5), "no time named, no schedule")
        XCTAssertFalse(text(app, containing: "report").exists, "nothing about reports")
        app.buttons["Name and look"].tap()
        let name = app.textFields["Scout's name"]
        XCTAssertTrue(name.waitForExistence(timeout: 5))
        XCTAssertEqual(name.value as? String, "Pip", "the name the draft suggested, none of the others'")
        name.tap()
        name.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 8) + "Quill")
        app.buttons["sprout"].tap()
        app.buttons["Create"].tap()
        let made = try frame { $0["type"] as? String == "_post_scouts" }
        XCTAssertEqual(made?["text"] as? String, "Tidy the docs")
        let scout = made?["scout"] as? [String: Any]
        XCTAssertEqual(scout?["name"] as? String, "Quill")
        XCTAssertEqual(scout?["trait"] as? String, "sprout")
        XCTAssertNotNil(try frame { $0["type"] as? String == "new" && $0["project"] as? String == "p2" }, "its chat is opened")
        XCTAssertTrue(try sent("_checkins").isEmpty, "nothing is scheduled")
    }

    /// To review: one list of every scout's finished work, landed right there. A question isn't in it: that is asked
    /// in the scout's chat.
    func testToReviewGathersEveryScoutsFinishedWork() throws {
        let projects: [[String: Any]] = [
            ["id": "p1", "title": "Desktop app", "goal": "Keep the desktop app moving", "folder": "~/code/vision", "chat": "", "status": "active",
             "scout": ["name": "Atlas", "hue": 205, "trait": "antenna"], "mood": "proud"],
            ["id": "p2", "title": "Homelab", "goal": "Keep the homelab tidy", "folder": "~", "chat": "", "status": "active",
             "scout": ["name": "Juniper", "hue": 32, "trait": "sprout"], "mood": "asleep"],
        ]
        let threads: [String: Any] = [
            "p1": [["id": "t1", "title": "Tray fix", "objective": "Fix the tray", "state": "ready_for_review", "branch": "vision/tray-t1",
                    "last_result": ["status": "completed", "summary": "The tray icon follows the theme"], "updated": 30, "created": 1]],
            "p2": [["id": "t2", "title": "Old images", "objective": "Clear old Docker images", "state": "waiting_on_you",
                    "question": "Keep the ones tagged latest?", "updated": 20, "created": 1, "edits": false]]]
        try call("_scene", ["chats": [], "history": [:], "projects": projects, "threads": threads])
        let app = launch()
        app.buttons["Chats"].tap()
        let banner = app.buttons["needs-banner"]
        XCTAssertTrue(banner.waitForExistence(timeout: 10))
        XCTAssertTrue(banner.label.contains("1 to review"), "finished work is all it counts: \(banner.label)")
        banner.tap()
        XCTAssertTrue(text(app, containing: "The tray icon follows the theme").waitForExistence(timeout: 5))
        XCTAssertFalse(text(app, containing: "Keep the ones tagged latest?").exists)
        app.buttons["Merge"].firstMatch.tap()
        let landed = try frame { $0["type"] as? String == "_thread_land" }
        XCTAssertEqual(landed?["thread"] as? String, "t1")
        XCTAssertTrue(text(app, containing: "Nothing to review").waitForExistence(timeout: 5))
    }

    /// A scout's page is its chat: listed by its task with its name under it, a scheduled run a line like any note,
    /// no report cards. Its settings hold the task, Wait for review and the goal, whose words say when it runs.
    func testAScoutIsListedByItsTaskAndItsPageIsItsChat() throws {
        let projects: [[String: Any]] = [
            ["id": "p1", "title": "Desktop app", "goal": "Keep the desktop app moving", "folder": "~/code/vision", "chat": "sc1",
             "brief": "Keep the desktop app moving, every 6 hours from 9 AM to 9 PM",
             "status": "active", "scout": ["name": "Atlas", "hue": 205, "trait": "antenna"], "mood": "proud", "leash": "checkins",
             "settings": ["leash": "checkins", "autonomy": "balanced"],
             "checkin": ["schedule": ["id": "k1", "repeat": "every", "every_minutes": 360, "from": "09:00", "until": "21:00", "enabled": true], "last": NSNull(), "running": NSNull()]],
        ]
        let threads: [[String: Any]] = [
            ["id": "t1", "title": "Tray fix", "objective": "Fix the tray", "state": "ready_for_review", "branch": "vision/tray-t1",
             "last_result": ["status": "completed", "summary": "The tray icon follows the theme"], "updated": 30, "created": 1]]
        let history: [[String: Any]] = [
            ["role": "note", "text": "Scheduled run"],
            ["role": "assistant", "text": "Fixed the tray icon on its own branch.", "duration_ms": 900],
        ]
        try call("_scene", ["chats": [["chat": "sc1", "title": "Desktop app", "busy": false, "history_id": "h1", "project": "p1",
                                       "folder": "~/code/vision"],
                                      ["chat": "c9", "title": "Groceries", "busy": false, "history_id": "h9"]],
                            "history": ["sc1": history, "c9": []], "projects": projects, "threads": ["p1": threads]])
        let app = launch()
        app.buttons["Chats"].tap()
        // The count arrives with the scout's threads, a moment after the section.
        let toReview = app.buttons["needs-banner"]
        XCTAssertTrue(toReview.waitForExistence(timeout: 10), "the Scouts title has what's to review beside it")
        XCTAssertEqual(toReview.label, "1 to review")
        let row = app.buttons["Desktop app, Atlas, 1 to review"]
        XCTAssertTrue(row.waitForExistence(timeout: 10), "its task leads, its name and what's to review under it")
        row.tap()

        XCTAssertTrue(text(app, containing: "Scheduled run").waitForExistence(timeout: 5))
        XCTAssertTrue(text(app, containing: "Fixed the tray icon").exists, "what it said is a plain reply")
        app.buttons["Threads"].tap()
        XCTAssertTrue(app.navigationBars["Desktop app"].waitForExistence(timeout: 5), "its sheet goes by its task")

        app.buttons["Project settings"].tap()
        let task = app.textFields["Task"]
        XCTAssertTrue(task.waitForExistence(timeout: 5))
        XCTAssertEqual(task.value as? String, "Desktop app")
        app.switches["scout-wait"].firstMatch.switches.firstMatch.tap()
        XCTAssertTrue(text(app, containing: "merges it to the main branch").waitForExistence(timeout: 5), "what the switch means is under it")
        app.buttons["scout-threads-Increment"].firstMatch.tap()
        XCTAssertEqual(app.steppers["scout-threads"].label, "Threads at once, 4", "one more than the usual 3")
        // When it runs is in the goal's words, and changes with them.
        let goal = app.textFields["Goal"]
        XCTAssertEqual(goal.value as? String, "Keep the desktop app moving, every 6 hours from 9 AM to 9 PM")
        let when = app.staticTexts["scout-when"]
        XCTAssertTrue(when.waitForExistence(timeout: 5))
        XCTAssertTrue(when.label.hasPrefix("Runs every 6 hours from 9 AM to 9 PM"), when.label)
        goal.tap()
        goal.press(forDuration: 1.2)
        app.menuItems["Select All"].tap()
        goal.typeText("Keep the desktop app moving every day at 8pm")
        XCTAssertTrue(app.staticTexts["Runs every evening at 8 PM and does this each time"].waitForExistence(timeout: 5))
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
        XCTAssertFalse(app.buttons["Schedule"].exists, "nothing else sets it")
        app.buttons["Save"].tap()
        let changed = try frame { $0["type"] as? String == "_post_projects" && ($0["settings"] as? [String: Any])?["leash"] as? String == "autonomous" }
        XCTAssertNotNil(changed, "Wait for review, off, is saved as the leash that merges")
        XCTAssertEqual(changed?["brief"] as? String, "Keep the desktop app moving every day at 8pm")
        XCTAssertEqual((changed?["settings"] as? [String: Any])?["max_threads"] as? Int, 4)
    }

    /// A retired one can be brought back or deleted for good.
    func testARetiredScoutComesBackOrIsDeletedForGood() throws {
        func retired(_ id: String, _ title: String, _ name: String) -> [String: Any] {
            ["id": id, "title": title, "goal": title, "folder": "~", "chat": "", "status": "archived",
             "scout": ["name": name, "hue": 205, "trait": "antenna"]]
        }
        try call("_scene", ["chats": [["chat": "c1", "title": "Groceries", "busy": false, "history_id": "h1"]], "history": ["c1": []],
                            "projects": [["id": "p1", "title": "Widget", "goal": "Ship the widget", "folder": "~", "chat": "", "status": "active",
                                          "scout": ["name": "Moss", "hue": 32, "trait": "sprout"]],
                                         retired("p2", "Old site", "Fern"), retired("p3", "Photo sort", "Wren")]])
        let app = launch()
        app.buttons["Chats"].tap()
        let row = app.buttons["retired-scouts"]
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        XCTAssertEqual(row.label, "Retired, 2")
        row.tap()
        app.buttons["Photo sort options"].tap()
        app.buttons["Delete for good"].tap()
        let sure = app.buttons["Delete"].firstMatch
        XCTAssertTrue(sure.waitForExistence(timeout: 5), "it asks first")
        sure.tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_project_delete" }?["project"] as? String, "p3")
        XCTAssertTrue(app.buttons["Photo sort options"].waitForNonExistence(timeout: 5))
        app.buttons["Old site options"].tap()
        app.buttons["Bring back"].tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_project_resume" }?["project"] as? String, "p2")
        XCTAssertEqual(try frame { $0["type"] as? String == "new" }?["project"] as? String, "p2", "back, its chat opens")
    }

    /// A scout's chat keeps its threads just above the composer, as the desktop does: what is running and for
    /// how long, what waits its turn, and finished work with Merge and Close. A thread's preview is a line with
    /// its picture under it, from history and as it arrives.
    func testAScoutsChatKeepsItsThreadsInSightAndShowsTheirPreviews() throws {
        let now = Date().timeIntervalSince1970
        let projects: [[String: Any]] = [
            ["id": "p1", "title": "Zombie models", "goal": "Make the zombies look real", "folder": "~/HouseAlwaysWins", "chat": "zc1",
             "status": "active", "scout": ["name": "Bramble", "hue": 140, "trait": "curl"], "mood": "focused", "leash": "checkins",
             "settings": ["leash": "checkins", "autonomy": "balanced"]],
        ]
        let threads: [[String: Any]] = [
            ["id": "t1", "title": "The Dealer", "objective": "Build the Dealer", "state": "working", "activity": "rendering the face",
             "branch": "vision/dealer-t1", "began_at": now - 250, "worked_s": 0, "created": 1, "updated": 5],
            ["id": "t2", "title": "Hair and cloth", "objective": "Hair that moves", "state": "working", "queued": true,
             "branch": "vision/hair-t2", "created": 2, "updated": 4],
            ["id": "t3", "title": "Real stumps", "objective": "Stumps where limbs came off", "state": "ready_for_review",
             "branch": "vision/stumps-t3", "last_result": ["status": "completed", "summary": "Stumps show bone and torn cloth"],
             "created": 1, "updated": 3],
            ["id": "t4", "title": "Old lighting pass", "objective": "Light the dead", "state": "resolved", "created": 1, "updated": 1],
        ]
        let shot = "C:\\Users\\me\\.local\\share\\vision\\projects\\p1\\previews\\1797800000000-t1.png"
        let history: [[String: Any]] = [
            ["role": "user", "text": "make the dealer look like he's been dead a week"],
            ["role": "assistant", "text": "On it. One thread is on the Dealer's skin and eyes.", "duration_ms": 5200],
            ["role": "note", "text": "The Dealer: first skin pass", "picture": shot, "thread": "t1"],
        ]
        try call("_scene", ["chats": [["chat": "zc1", "title": "Zombie models", "busy": false, "history_id": "h1", "project": "p1",
                                       "folder": "~/HouseAlwaysWins"]],
                            "history": ["zc1": history], "projects": projects, "threads": ["p1": threads]])
        let app = launch(["--no-push", "-activeChatID", "zc1"])

        let head = app.buttons["3 threads"]
        XCTAssertTrue(head.waitForExistence(timeout: 10), "open threads are counted above the composer; a closed one isn't")
        let dealer = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "The Dealer, ")).firstMatch
        XCTAssertTrue(dealer.waitForExistence(timeout: 5))
        XCTAssertEqual(dealer.label, "The Dealer, Rendering the face", "a running thread says what it is doing")
        XCTAssertTrue((dealer.value as? String ?? "").hasPrefix("4m "), "and for how long: \(dealer.value ?? "")")
        XCTAssertTrue(app.buttons["Hair and cloth, Waiting to start"].exists, "one waiting its turn says so")
        XCTAssertTrue(app.buttons["Real stumps, Ready for review"].exists)
        XCTAssertTrue(app.buttons["Merge Real stumps"].exists, "finished work can be merged from the chat")
        XCTAssertTrue(app.buttons["Close Real stumps"].exists)
        XCTAssertFalse(app.buttons["Merge The Dealer"].exists, "nothing merges while it works")

        // The preview: its line, and the picture under it.
        XCTAssertTrue(text(app, containing: "The Dealer: first skin pass").waitForExistence(timeout: 5))
        let pictures = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "Picture, tap to preview"))
        XCTAssertTrue(pictures.firstMatch.waitForExistence(timeout: 8), "a preview from history draws its picture")
        try call("_push", ["type": "note", "chat": "zc1", "text": "The Dealer: eyes clouded, jaw slack",
                           "picture": shot.replacingOccurrences(of: "1797800000000", with: "1797800600000"), "thread": "t1"])
        XCTAssertTrue(text(app, containing: "eyes clouded").waitForExistence(timeout: 5), "one that arrives is added")
        let both = expectation(for: NSPredicate(format: "count == 2"), evaluatedWith: pictures)
        wait(for: [both], timeout: 8)
        shoot(app, "scout-dock-open")

        // One shown while the phone was away: the machine has it and no reply came with it. Back in the app it
        // is there, after the ones already on screen, and those aren't drawn twice.
        XCUIDevice.shared.press(.home)
        try call("_history", ["chat": "zc1", "rows": [["role": "note", "text": "The Dealer: wounds along the jaw",
                                                         "picture": shot.replacingOccurrences(of: "1797800000000", with: "1797801200000"), "thread": "t1"]]])
        app.activate()
        XCTAssertTrue(text(app, containing: "wounds along the jaw").waitForExistence(timeout: 10), "a preview shown while the phone was away")
        let three = expectation(for: NSPredicate(format: "count == 3"), evaluatedWith: pictures)
        wait(for: [three], timeout: 8)
        XCTAssertEqual(app.staticTexts.matching(NSPredicate(format: "label == %@", "The Dealer: first skin pass")).count, 1)

        // Merge takes the row away and says so.
        app.buttons["Merge Real stumps"].tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_thread_land" }?["thread"] as? String, "t3")
        XCTAssertTrue(text(app, containing: "Merged “Real stumps”").waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["2 threads"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Merge Real stumps"].exists)

        // Folded, it is the count and what it's made of.
        app.buttons["2 threads"].tap()
        XCTAssertEqual(app.buttons["2 threads"].value as? String, "1 working, 1 waiting")
        XCTAssertFalse(dealer.exists, "the rows fold away")
        RunLoop.current.run(until: Date().addingTimeInterval(0.8))   // the fold has settled
        shoot(app, "scout-dock-folded")
        app.buttons["2 threads"].tap()

        // A row opens the thread's own page.
        XCTAssertTrue(dealer.waitForExistence(timeout: 5))
        dealer.tap()
        XCTAssertTrue(app.textFields["Message this thread"].waitForExistence(timeout: 8), "the thread's page, with its field")
    }

    /// A project's chat with open threads shows one small pill saying so; a tap lists them, each with where
    /// it is, and the one waiting on you is answered from its own page.
    func testAProjectChatListsItsThreadsAndOneCanBeAnswered() throws {
        // Its own chat id: the app keeps the chat it last showed across launches, and a later test's scene
        // shouldn't open on this one.
        let projects: [[String: Any]] = [
            ["id": "p1", "title": "Flaky tests", "goal": "Fix the flaky tests", "folder": "~/code/vision", "chat": "tc1", "status": "active"],
        ]
        let threads: [[String: Any]] = [
            ["id": "t1", "title": "Find the flaky test", "objective": "Find which test is flaky", "state": "working",
             "activity": "running tests", "tools": 4, "created": 1, "updated": 2],
            ["id": "t2", "title": "Check the CI config", "objective": "Check the CI config", "state": "waiting_on_you",
             "question": "Should I pin the Python version?", "created": 1, "updated": 3,
             "runs": [["at": 3, "kind": "start", "status": "needs_input", "summary": "Read the workflow files", "findings": [],
                       "changes": [], "duration_s": 42]]],
        ]
        try call("_scene", ["chats": [["chat": "tc1", "title": "Flaky tests", "busy": false, "history_id": "h1", "project": "p1",
                                       "folder": "~/code/vision"]],
                            "history": ["tc1": []], "projects": projects, "threads": ["p1": threads]])
        let app = launch()
        let strip = app.buttons["Threads"]
        XCTAssertTrue(strip.waitForExistence(timeout: 10), "the project's chat shows its threads")
        XCTAssertEqual(strip.value as? String, "2 threads, 1 needs you")

        strip.tap()
        let working = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Find the flaky test")).firstMatch
        let waiting = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Check the CI config")).firstMatch
        XCTAssertTrue(working.waitForExistence(timeout: 5))
        XCTAssertTrue(working.label.contains("Running tests"), "a working thread says what it is doing")
        XCTAssertTrue(waiting.exists)
        XCTAssertTrue(waiting.label.contains("Should I pin the Python version?"), "a waiting thread shows its question")

        waiting.tap()
        let answer = app.textFields["Answer"]
        XCTAssertTrue(answer.waitForExistence(timeout: 5))
        XCTAssertTrue(text(app, containing: "Read the workflow files").exists, "its run log")
        answer.tap()
        answer.typeText("Yes, 3.12")
        app.buttons["Send"].tap()
        let told = try frame { $0["type"] as? String == "_thread_message" }
        XCTAssertEqual(told?["thread"] as? String, "t2")
        XCTAssertEqual(told?["text"] as? String, "Yes, 3.12")
        XCTAssertTrue(app.textFields["Message this thread"].waitForExistence(timeout: 5), "answered, it is working again")
    }

    /// A closed thread isn't reopened: a message to it starts a new thread carrying it on, and its page is what shows.
    func testAMessageToAClosedThreadOpensTheThreadThatCarriesItOn() throws {
        let projects: [[String: Any]] = [
            ["id": "p1", "title": "Docs", "goal": "Write the docs", "folder": "~/code/vision", "chat": "tc2", "status": "active"],
        ]
        let threads: [[String: Any]] = [
            ["id": "t1", "title": "Write the guide", "objective": "Write the guide", "state": "resolved", "created": 1, "updated": 2],
        ]
        try call("_scene", ["chats": [["chat": "tc2", "title": "Docs", "busy": false, "history_id": "h1", "project": "p1",
                                       "folder": "~/code/vision"]],
                            "history": ["tc2": []], "projects": projects, "threads": ["p1": threads]])
        let app = launch()
        let strip = app.buttons["Threads"]
        XCTAssertTrue(strip.waitForExistence(timeout: 10))
        strip.tap()
        let closed = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Write the guide")).firstMatch
        XCTAssertTrue(closed.waitForExistence(timeout: 5))
        closed.tap()

        let field = app.textFields["Message to carry it on"]
        XCTAssertTrue(field.waitForExistence(timeout: 5), "it is closed")
        field.tap()
        field.typeText("Add a section on projects")
        app.buttons["Send"].tap()
        let told = try frame { $0["type"] as? String == "_thread_message" }
        XCTAssertEqual(told?["thread"] as? String, "t1")
        XCTAssertTrue(app.textFields["Message this thread"].waitForExistence(timeout: 5), "the new thread's page, working")
        XCTAssertFalse(app.textFields["Message to carry it on"].exists, "not the closed one's")
    }

    /// The project screen: threads grouped by state, a finished one landed from its page, a report shown as a
    /// note in the chat rather than as the user's words, the memory tab, and pausing from its settings.
    func testTheProjectScreenGroupsThreadsLandsOneAndShowsReportsAsNotes() throws {
        let projects: [[String: Any]] = [
            ["id": "p1", "title": "Calendar", "goal": "Add a calendar", "folder": "~/code/cal", "chat": "pj1", "status": "active",
             "tokens_out": 12400],
        ]
        let threads: [[String: Any]] = [
            ["id": "t1", "title": "Storage", "objective": "Set up storage", "state": "ready_for_review", "branch": "vision/calendar/storage-t1",
             "last_result": ["status": "completed", "summary": "SQLite tables in place", "changes": ["db.py"], "checks": [], "findings": [],
                             "question": NSNull(), "decisions": ["Dates are stored in UTC"]],
             "created": 1, "updated": 5,
             "runs": [["at": 1, "kind": "start", "status": "completed", "summary": "SQLite tables in place", "findings": [], "changes": []],
                      ["at": 4, "kind": "continue", "status": "completed", "summary": "Added an index", "findings": [], "changes": []]]],
            ["id": "t2", "title": "Docs", "objective": "Write the docs", "state": "working", "activity": "reading the code",
             "created": 2, "updated": 6],
        ]
        try call("_scene", ["chats": [["chat": "pj1", "title": "Calendar", "busy": false, "history_id": "h1", "project": "p1",
                                       "folder": "~/code/cal"]],
                            "history": ["pj1": []], "projects": projects, "threads": ["p1": threads],
                            "memory": ["p1": ["- 2026-10-11: Dates are stored in UTC (thread Storage)"]]])
        let app = launch()
        let strip = app.buttons["Threads"]
        XCTAssertTrue(strip.waitForExistence(timeout: 10))

        // A report turn: a note, never a user bubble.
        try call("_push", ["type": "start", "chat": "pj1", "text": "[Thread report] Thread “Storage” is ready for review: SQLite tables in place\n<vision-report>[]</vision-report>",
                           "note": "Thread “Storage” is ready for review: SQLite tables in place", "speak": false])
        XCTAssertTrue(text(app, containing: "is ready for review: SQLite tables in place").waitForExistence(timeout: 5))
        XCTAssertFalse(text(app, containing: "<vision-report>").exists, "the report's data never shows")
        try call("_push", ["type": "done", "chat": "pj1", "text": "Storage is done.", "error": "", "busy": false])

        strip.tap()
        XCTAssertTrue(app.staticTexts["Ready for review"].waitForExistence(timeout: 5), "threads are grouped by state")
        XCTAssertTrue(app.staticTexts["Working"].exists)

        // The row on the sheet: the chat under it lists the thread too, above its composer.
        onScreen(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "Storage"))).tap()
        let decided = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Decided")).firstMatch
        XCTAssertTrue(decided.waitForExistence(timeout: 5))
        decided.tap()   // folded until asked for
        XCTAssertTrue(text(app, containing: "Dates are stored in UTC").waitForExistence(timeout: 5), "its decisions")
        app.buttons["Merge"].firstMatch.tap()
        app.sheets.buttons["Merge"].firstMatch.tap()
        let landed = try frame { $0["type"] as? String == "_thread_land" }
        XCTAssertEqual(landed?["thread"] as? String, "t1")
        XCTAssertTrue(app.textFields["Message to carry it on"].waitForExistence(timeout: 5), "landed, it is closed")

        app.navigationBars.buttons["Calendar"].tap()   // back to the project
        let memory = app.buttons["project-tab-Memory"]
        XCTAssertTrue(memory.waitForExistence(timeout: 5))
        memory.tap()
        XCTAssertTrue(text(app, containing: "Dates are stored in UTC").waitForExistence(timeout: 5))
        XCTAssertTrue(text(app, containing: "thread Storage").exists, "who decided it, under the fact")

        app.buttons["Project settings"].tap()
        XCTAssertTrue(app.textFields["Goal"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.textFields["Goal"].value as? String, "Add a calendar", "its goal, in its settings")
        let pause = app.buttons["Pause"]
        for _ in 0..<3 where !pause.isHittable { app.swipeUp() }
        pause.tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_project_pause" })
        XCTAssertTrue(app.buttons["Resume"].waitForExistence(timeout: 5))
        app.buttons["Cancel"].tap()
        XCTAssertTrue(text(app, containing: "Paused").waitForExistence(timeout: 5))
    }

    /// The folder line on an empty chat opens the same picker. An open chat's folder is fixed, so a draft
    /// in the one picked takes its place: the empty chat is closed rather than left behind in the list, and
    /// the first message opens the new one there.
    func testTheFolderOfAnEmptyChatCanBeChangedFromTheChatItself() throws {
        let home: [String: Any] = ["path": "/home/me", "label": "~", "parent": "/home",
                                   "folders": [["name": "code", "path": "/home/me/code"]],
                                   "recent": [["path": "/home/me/notes", "label": "~/notes"]], "more": 0]
        try call("_scene", ["chats": [["chat": "e1", "title": "", "busy": false, "history_id": "h1", "folder": "~"]],
                            "history": ["e1": []], "folders": ["": home]])
        let app = launch()
        let line = app.buttons.matching(NSPredicate(format: "label ENDSWITH %@", "working in ~")).firstMatch
        XCTAssertTrue(line.waitForExistence(timeout: 10))
        line.tap()
        XCTAssertTrue(app.buttons["~/notes"].waitForExistence(timeout: 5))
        app.buttons["~/notes"].tap()
        let closed = try frame { $0["type"] as? String == "close" }
        XCTAssertEqual(closed?["chat"] as? String, "e1", "the empty chat it replaces is closed")
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label CONTAINS %@ AND label ENDSWITH %@", "working in", "notes")).firstMatch
            .waitForExistence(timeout: 5), "the draft says where it will work")

        let input = app.textViews["messageInput"]
        input.tap()
        input.typeText("hello")
        app.buttons["Send"].tap()
        let opened = try frame { $0["type"] as? String == "new" }
        XCTAssertEqual(opened?["workdir"] as? String, "/home/me/notes")
    }

    /// Plan mode is switched on and off from the "+" menu, follows what the machine then says, and shows as
    /// the composer's green glow (auto shows nothing).
    func testPlanModeIsSwitchedFromThePlusMenu() throws {
        let chat: [String: Any] = ["chat": "m1", "title": "Careful", "busy": false, "history_id": "h1", "mode": "auto"]
        try call("_scene", ["chats": [chat], "history": ["m1": []]])
        let app = launch()
        let plus = app.buttons["Add attachment"]
        let label = app.descendants(matching: .any)["planModeGlow"]
        XCTAssertTrue(plus.waitForExistence(timeout: 10))
        XCTAssertFalse(label.exists, "auto shows nothing")

        plus.tap()
        let row = app.buttons["Plan mode"]
        XCTAssertTrue(row.waitForExistence(timeout: 3))
        XCTAssertEqual(row.value as? String, "Off")
        row.tap()
        let sent = try frame { $0["type"] as? String == "mode" }
        XCTAssertEqual(sent?["mode"] as? String, "plan")
        XCTAssertEqual(sent?["chat"] as? String, "m1")

        try call("_push", chat.merging(["type": "chat", "mode": "plan"]) { _, new in new })
        XCTAssertTrue(label.waitForExistence(timeout: 5))
        plus.tap()
        XCTAssertTrue(row.waitForExistence(timeout: 3))
        XCTAssertEqual(row.value as? String, "On")
        row.tap()
        let back = try frame { $0["type"] as? String == "mode" && $0["mode"] as? String == "auto" }
        XCTAssertEqual(back?["chat"] as? String, "m1")
    }

    /// A scout's chat has its Threads at once in the "+" menu: it stays open while it's tapped, and saves once.
    func testAScoutsThreadsAtOnceIsSetFromThePlusMenu() throws {
        try call("_scene", ["chats": [["chat": "sc1", "title": "Desktop app", "busy": false, "history_id": "h1", "project": "p1", "mode": "auto"]],
                            "history": ["sc1": []],
                            "projects": [["id": "p1", "title": "Desktop app", "goal": "Keep it moving", "folder": "~", "chat": "sc1", "status": "active",
                                          "scout": ["name": "Atlas", "hue": 205, "trait": "antenna"], "settings": ["max_threads": 9]]]])
        let app = launch()
        let plus = app.buttons["Add attachment"]
        XCTAssertTrue(plus.waitForExistence(timeout: 10))
        plus.tap()
        let more = app.buttons["More threads"]
        XCTAssertTrue(more.waitForExistence(timeout: 5))
        more.tap()
        more.tap()
        XCTAssertTrue(app.staticTexts["Threads at once, 11"].waitForExistence(timeout: 3))
        let shot = XCTAttachment(screenshot: app.screenshot())
        shot.name = "scout-plus"
        shot.lifetime = .keepAlways
        add(shot)
        // (Taps more than half a second apart, as a slow simulator's are, save each time: the last is what counts.)
        let saved = try frame { $0["type"] as? String == "_post_projects" && ($0["settings"] as? [String: Any])?["max_threads"] as? Int == 11 }
        XCTAssertNotNil(saved, "where it ended up is sent")
    }

    /// A Vision from before modes says nothing about one, and the menu has no plan row.
    func testNoPlanModeForAVisionThatDoesNotSayItsMode() throws {
        try call("_scene", ["chats": [["chat": "o1", "title": "Old", "busy": false, "history_id": "h1"]], "history": ["o1": []]])
        let app = launch()
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.buttons["Add attachment"].tap()
        XCTAssertTrue(app.buttons["Files"].waitForExistence(timeout: 3))
        XCTAssertFalse(app.buttons["Plan mode"].exists)
    }

    /// A Vision older than the app needs (0 stands in for one the app has outgrown) says so in
    /// Settings, with both ways to update when it can't say which.
    func testAnOutOfDateVisionIsSaidInSettings() throws {
        try call("_scene", ["chats": [["chat": "v1", "title": "Old", "busy": false, "history_id": "h1"]],
                            "history": ["v1": []], "protocol": 0])
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        XCTAssertTrue(app.staticTexts["Vision here is out of date"].waitForExistence(timeout: 10))
        XCTAssertTrue(text(app, containing: "run Vision's installer again").exists)
    }

    /// The other two: an app behind the computer's Vision, and a Vision that fits with an update out,
    /// saying what to run. One that fits and is current says nothing, and neither does one from before
    /// the number, which is protocol 1.
    func testSettingsSaysWhenTheAppIsBehindOrAnUpdateIsOut() throws {
        try call("_scene", ["chats": [], "protocol": 99])
        var app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        XCTAssertTrue(app.staticTexts["This app is out of date"].waitForExistence(timeout: 10))
        app.terminate()

        try call("_scene", ["chats": [], "update": "git -C ~/vision pull"])
        app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        XCTAssertTrue(app.staticTexts["Update ready"].waitForExistence(timeout: 10))
        XCTAssertTrue(text(app, containing: "git -C ~/vision pull").exists)
        app.terminate()

        for scene: [String: Any] in [["chats": []], ["chats": [], "protocol": NSNull()]] {
            try call("_scene", scene)
            app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
            XCTAssertTrue(app.staticTexts["Settings"].waitForExistence(timeout: 10))
            Thread.sleep(forTimeInterval: 2)
            XCTAssertFalse(text(app, containing: "out of date").exists)
            XCTAssertFalse(app.staticTexts["Update ready"].exists)
            app.terminate()
        }
    }

    /// An update that is out is said over the chat too, so it isn't only found by opening Settings.
    /// (The empty list stands in for a day on which it hasn't been said yet.)
    func testAnUpdateThatIsOutIsSaidOverTheChat() throws {
        try call("_scene", ["chats": [], "update": "vision upgrade"])
        let app = launch(["-savedConnections", "<5b5d>", "-stalenessToasted", "()"])
        XCTAssertTrue(text(app, containing: "An update is ready for your computer").waitForExistence(timeout: 10))
    }

    /// An update the machine finds while the app is connected shows up without reconnecting, and goes
    /// once the machine says it's gone.
    func testAnUpdateFoundWhileConnectedShowsInSettings() throws {
        try call("_scene", ["chats": []])
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        XCTAssertTrue(app.staticTexts["Settings"].waitForExistence(timeout: 10))
        try call("_push", ["type": "update", "update": "sh ~/install.sh"])
        XCTAssertTrue(app.staticTexts["Update ready"].waitForExistence(timeout: 10))
        try call("_push", ["type": "update", "update": NSNull()])
        XCTAssertTrue(app.staticTexts["Update ready"].waitForNonExistence(timeout: 10))
    }

    /// A computer that can update itself gets a button in place of the command; the row follows it through the
    /// restart, and goes once the computer is back on the new version.
    func testTheComputerIsUpdatedFromSettings() throws {
        try call("_scene", ["chats": [], "update": "vision upgrade", "server_update": ["state": "", "detail": "", "error": ""]])
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        XCTAssertTrue(app.buttons["updateServer"].waitForExistence(timeout: 10))
        XCTAssertFalse(text(app, containing: "vision upgrade").exists)
        shoot(app, "server-update-offered")
        app.buttons["updateServer"].tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_update" })
        XCTAssertTrue(app.staticTexts["Updating Vision"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["updateServer"].exists)
        shoot(app, "server-update-installing")

        try call("_server_update", ["state": "restarting", "detail": "", "error": ""])
        XCTAssertTrue(app.staticTexts["Restarting Vision"].waitForExistence(timeout: 5))
        shoot(app, "server-update-restarting")
        try call("_server_update", ["state": "", "detail": "", "error": "", "restart": true])
        XCTAssertTrue(app.staticTexts["Restarting Vision"].waitForNonExistence(timeout: 20))
        XCTAssertFalse(app.buttons["updateServer"].exists)
    }

    func testAFailedUpdateSaysWhyAndCanBeTriedAgain() throws {
        // The code may already be the new one, so no update waits any more: the failure still shows.
        try call("_scene", ["chats": [], "server_update": ["state": "failed", "detail": "", "error": "Setup failed. The disk is full."]])
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        XCTAssertTrue(text(app, containing: "The disk is full").waitForExistence(timeout: 10))
        shoot(app, "server-update-failed")
        app.buttons["Try again"].tap()
        XCTAssertTrue(app.staticTexts["Updating Vision"].waitForExistence(timeout: 5))
    }

    /// Settings shows what the Vision runs for speech in the server's own words, problems included.
    func testSettingsShowsTheServersSpeechStatus() throws {
        try call("_scene", ["chats": [], "status": [
            "rows": [["label": "Voice", "value": "phoenix · 1.7B 8-bit · 0.65 s per second of speech", "state": "ready"],
                     ["label": "Speech recognition", "value": "large-v3-turbo", "state": "ready"]],
            "problems": ["The voice model is not downloaded. Run: vision setup"],
        ]])
        let app = launchServerSettings()
        XCTAssertTrue(element(app, containing: "Speech recognition, large-v3-turbo").waitForExistence(timeout: 10))
        XCTAssertTrue(anything(app, containing: "Speaks as, Phoenix").exists, "the voice, without what it runs on while all is well")
        XCTAssertFalse(element(app, containing: "1.7B 8-bit").exists)
        XCTAssertTrue(element(app, containing: "Run: vision setup").exists)
    }

    /// Paired through Tailscale but at home with it off: the Tailscale address doesn't answer, so the app
    /// falls back to the Wi-Fi address the pairing code also carried, and connects there.
    func testWhenTheMainAddressIsDownTheWiFiAddressIsUsed() throws {
        try call("_scene", ["chats": []])
        // Its own address: a saved Vision keeps the Wi-Fi address it was paired with, and the
        // unreachable-address test must not find one.
        let code = #"{"url": "http://10.255.255.2:8765", "token": "fake", "local": "\#(base.absoluteString)"}"#
        let app = XCUIApplication()
        app.launchArguments = ["-savedConnections", "<5b5d>", "--pair", code, "--open", "settings"]
        app.launch()
        XCTAssertTrue(text(app, containing: "10.255.255.2").waitForExistence(timeout: 10))  // paired with the code
        let row = app.buttons["computer-10.255.255.2"]
        expectation(for: NSPredicate(format: "label CONTAINS 'Online'"), evaluatedWith: row)
        waitForExpectations(timeout: 40)
    }

    /// A Vision from before the status report: no section, nothing broken.
    func testSettingsWithoutAStatusLeavesTheSectionOut() throws {
        try call("_scene", ["chats": []])
        let app = launch(["-savedConnections", "<5b5d>", "--open", "settings"])
        XCTAssertTrue(element(app, containing: "Online").waitForExistence(timeout: 10))
        XCTAssertFalse(app.staticTexts["Speech recognition"].waitForExistence(timeout: 3))
    }

    /// Settings lists the voices made on the machine. One can be heard before it is chosen, which changes
    /// nothing; a tap on it saves it there, and Settings shows what the machine saved.
    func testAVoiceIsHeardThenPickedInSettings() throws {
        try call("_scene", ["chats": [], "voices": [
            "voice": "jarvis",
            "voices": [["id": "jarvis", "note": "designed", "sample": true], ["id": "narrator", "note": "cloned", "sample": true]],
        ]])
        let app = launchServerSettings()
        let row = { (name: String) in
            app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Speaks as' AND label CONTAINS %@", name)).firstMatch
        }
        let said = { (key: String) in (try self.call("voice") as? [String: Any])?[key] as? String }
        XCTAssertTrue(row("Jarvis").waitForExistence(timeout: 10))
        row("Jarvis").tap()

        XCTAssertTrue(app.buttons["Hear Narrator"].waitForExistence(timeout: 5))
        app.buttons["Hear Narrator"].tap()
        XCTAssertTrue(app.buttons["Stop Narrator"].waitForExistence(timeout: 5), "its sample is playing")
        XCTAssertEqual(try said("sampled"), "narrator")
        XCTAssertEqual(try said("voice"), "jarvis", "hearing a voice doesn't choose it")
        app.buttons["Stop Narrator"].tap()
        XCTAssertTrue(app.buttons["Hear Narrator"].waitForExistence(timeout: 3))

        app.buttons["Narrator"].tap()
        let chosen = app.buttons.matching(NSPredicate(format: "label == 'Narrator' AND isSelected == true")).firstMatch
        XCTAssertTrue(chosen.waitForExistence(timeout: 5))
        XCTAssertEqual(try said("voice"), "narrator")
        app.navigationBars.buttons.firstMatch.tap()
        XCTAssertTrue(row("Narrator").waitForExistence(timeout: 5), "Settings shows the voice in use")
    }

    /// With the server reporting its voice, that row opens the list of voices, its words under the name
    /// picked there, and the speed under it in the same section.
    func testTheServersVoiceRowPicksTheVoice() throws {
        try call("_scene", ["chats": [], "status": [
            "rows": [["label": "Voice", "value": "jarvis · loading", "state": "loading"]], "problems": [],
        ], "voices": [
            "voice": "jarvis",
            "voices": [["id": "jarvis", "note": "designed"], ["id": "narrator", "note": "cloned"]],
        ]])
        let app = launchServerSettings()
        let row = app.buttons["speaks-as"]
        XCTAssertTrue(row.waitForExistence(timeout: 10))
        XCTAssertTrue(row.label.contains("Jarvis"), row.label)
        XCTAssertTrue(app.staticTexts["Speaking speed"].exists)
        row.tap()
        XCTAssertTrue(app.buttons["Narrator"].waitForExistence(timeout: 3))
        app.buttons["Narrator"].tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label == 'Narrator' AND isSelected == true")).firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual((try call("voice") as? [String: Any])?["voice"] as? String, "narrator")
        app.navigationBars.buttons.firstMatch.tap()
        expectation(for: NSPredicate(format: "label CONTAINS 'Narrator'"), evaluatedWith: app.buttons["speaks-as"])
        waitForExpectations(timeout: 5)
    }

    /// No chat open, then one appears (from a terminal, a scheduled run) and asks a question: the form can be
    /// answered, and the answer goes to that chat.
    func testAQuestionFromAChatThatAppearsWithNoneOpenCanBeAnswered() throws {
        try call("_scene", ["chats": []])
        let app = launch()
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        Thread.sleep(forTimeInterval: 2)   // connected, with nothing open
        let questions: [[String: Any]] = [["question": "Which colour?", "header": "Colour", "multiSelect": false,
                                           "options": [["label": "Red", "description": "Warm"], ["label": "Blue", "description": "Cool"]]]]
        try call("_push", ["type": "chat", "chat": "q1", "source": "terminal", "title": "Asking", "busy": true,
                           "waiting": true, "questions": questions, "user_text": "ask me", "partial": "", "history_id": "h"])
        let blue = app.buttons.matching(NSPredicate(format: "label CONTAINS 'Blue'")).firstMatch
        XCTAssertTrue(blue.waitForExistence(timeout: 8), "the form should open")
        blue.tap()
        app.buttons["Send"].tap()
        let answer = try frame { $0["type"] as? String == "answer" }
        XCTAssertEqual(answer?["chat"] as? String, "q1")
        XCTAssertEqual((answer?["answers"] as? [String: String])?["Which colour?"], "Blue")
        XCTAssertTrue(text(app, containing: "Which colour?").waitForNonExistence(timeout: 5), "the form should close")
    }

    /// Send now on a queued message sends it into the running reply, once.
    func testSendNowOnAQueuedMessage() throws {
        try call("_scene", ["chats": [busyChat(queued: ["Hi there"])]])
        let app = launch()
        let bubble = element(app, label: "Queued: Hi there")
        XCTAssertTrue(bubble.waitForExistence(timeout: 10))
        bubble.press(forDuration: 1.0)
        app.buttons["Send now"].tap()
        let steer = try frame { $0["type"] as? String == "steer" }
        XCTAssertEqual(steer?["text"] as? String, "Hi there")
        Thread.sleep(forTimeInterval: 1)
        XCTAssertEqual(try sent("steer").count, 1)
    }

    /// Remove on a queued message with a file then a photo names them in the order they were sent, which is
    /// how the machine finds it in its queue.
    func testRemovingAQueuedMessageWithAFileAndAPhoto() throws {
        try call("_scene", ["chats": [busyChat(queued: [Self.withAttachments])]])
        let app = launch()
        let bubble = element(app, label: "Queued: Look at this")
        XCTAssertTrue(bubble.waitForExistence(timeout: 10))
        bubble.press(forDuration: 1.0)
        app.buttons["Remove"].tap()
        let unqueue = try frame { $0["type"] as? String == "unqueue" }
        XCTAssertEqual(unqueue?["text"] as? String, "Look at this")
        XCTAssertEqual(unqueue?["images"] as? [String], [Self.file, Self.photo])
        XCTAssertNil(unqueue?["keep"])
        XCTAssertTrue(bubble.waitForNonExistence(timeout: 3))
    }

    /// Edit on a queued message brings its text and its photo and file back into the composer.
    func testEditingAQueuedMessageBringsItsAttachmentsBack() throws {
        try call("_scene", ["chats": [busyChat(queued: [Self.withAttachments])]])
        let app = launch()
        let bubble = element(app, label: "Queued: Look at this")
        XCTAssertTrue(bubble.waitForExistence(timeout: 10))
        bubble.press(forDuration: 1.0)
        app.buttons["Edit"].tap()
        let unqueue = try frame { $0["type"] as? String == "unqueue" }
        XCTAssertEqual(unqueue?["keep"] as? Bool, true)
        XCTAssertEqual(app.textViews["messageInput"].value as? String, "Look at this")
        XCTAssertTrue(app.buttons["Remove photo"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.buttons["Remove file"].exists)
    }

    /// A reply's run of calls opens in a sheet, as the Claude app shows them: every call on its own line, a failed
    /// one marked, and a tap on one shows what it ran and what came back. A call from a machine that sends no input
    /// still has a page, its detail standing in. `SHOT_DIR` (TEST_RUNNER_SHOT_DIR) keeps a picture of each screen.
    func testAReplysCallsOpenInASheetAndEachCallHasItsPage() throws {
        let text1 = "I'll check the row class's fields, fix the test, and rerun the suite."
        let calls: [[String: Any]] = [
            ["id": "a", "name": "Bash", "detail": "Check MenuRow's field names", "done": true, "is_error": false, "at": text1.count,
             "output": "@dataclass\nclass MenuRow:\n    label: str\n    hint: str",
             "input": [["description", "Check MenuRow's field names"], ["command", "cd ~/vision && sed -n '1235,1242p' vision/ui.py"]]],
            ["id": "b", "name": "Bash", "detail": "Fix the menu test field name, rerun it, then run the full suite", "done": true,
             "is_error": true, "at": text1.count, "output": "FAILED (failures=1, skipped=1)",
             "input": [["description", "Fix the menu test field name, rerun it, then run the full suite"],
                       ["command", "sed -i 's/r.value/r.label/g' tests/test_menu.py && .venv/bin/python -m unittest discover -s tests 2>&1 | tail -4"]]],
            ["id": "c", "name": "Read", "detail": "~/vision/vision/ui.py", "done": true, "is_error": false, "at": text1.count,
             "output": "1235  @dataclass"],
        ]
        try call("_scene", ["chats": [["chat": "k1", "title": "Calls", "busy": false, "history_id": "h1"]],
                            "history": ["k1": [["role": "user", "text": "Fix the menu test"],
                                               ["role": "assistant", "text": text1 + "\n\nThe pacer test only fails in the full suite.",
                                                "tools": calls]]]])
        let app = launch()
        if !text(app, containing: "The pacer test").waitForExistence(timeout: 5) {
            app.buttons["Chats"].tap()
            let chat = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Calls'")).firstMatch
            XCTAssertTrue(chat.waitForExistence(timeout: 5))
            chat.tap()
        }
        let group = element(app, label: "Ran 2 commands, read 1 file, 1 failed")
        let folded = group.waitForExistence(timeout: 10)
        if !folded { print("TREE>>>\n" + app.debugDescription + "\n<<<TREE") }
        XCTAssertTrue(folded, "the run folds to its total")
        group.tap()

        let first = text(app, containing: "Check MenuRow's field names")
        XCTAssertTrue(first.waitForExistence(timeout: 5), "the sheet lists each call")
        XCTAssertTrue(text(app, containing: "Fix the menu test field name").exists)
        XCTAssertTrue(text(app, containing: "~/vision/vision/ui.py").exists)
        Thread.sleep(forTimeInterval: 0.8)
        shot(app, "tool-sheet")

        text(app, containing: "Fix the menu test field name").tap()
        XCTAssertTrue(text(app, containing: "Command").waitForExistence(timeout: 5), "the call's page shows its input")
        XCTAssertTrue(text(app, containing: "unittest discover").exists, "the command, whole")
        XCTAssertTrue(text(app, containing: "FAILED (failures=1").exists, "and what came back")
        Thread.sleep(forTimeInterval: 0.8)
        shot(app, "tool-page")

        // The page's own bar: the chat's bar is still there behind the sheet, and its Chats button comes first.
        app.navigationBars["Bash"].buttons.firstMatch.tap()
        XCTAssertTrue(first.waitForExistence(timeout: 5), "back to the list")
        text(app, containing: "~/vision/vision/ui.py").tap()
        XCTAssertTrue(text(app, containing: "Detail").waitForExistence(timeout: 5), "no input sent: the detail stands in")
        XCTAssertTrue(text(app, containing: "1235  @dataclass").exists)
    }

    private func shot(_ app: XCUIApplication, _ name: String) {
        let png = app.screenshot().pngRepresentation
        let attachment = XCTAttachment(data: png, uniformTypeIdentifier: "public.png")
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
        if let dir = ProcessInfo.processInfo.environment["SHOT_DIR"] {
            try? png.write(to: URL(fileURLWithPath: dir).appendingPathComponent("\(name).png"))
        }
    }

    /// A chat at work puts a card on the Lock Screen: its name and clock, what it asks when it needs you, and its reply once
    /// it is done, ending with a whole sentence. Pulled down over the Home Screen, the card is there to read with the app in
    /// the background.
    func testAChatAtWorkPutsACardOnTheLockScreenThatEndsWithItsReply() throws {
        try call("_scene", ["chats": []])
        let app = launch()
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        Thread.sleep(forTimeInterval: 2)   // connected
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        func says(_ words: String) -> XCUIElement {
            springboard.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
        }
        /// The card as it is now, on the Lock Screen with the app away; back in the app after.
        func card(_ rows: [[String: Any]], working: Int = 0, needsYou: Int = 0, open: Bool = true, shot name: String, _ check: () -> Void) throws {
            try call("_push", ["type": "threads_live", "state": [
                "rows": rows, "working": working, "needsYou": needsYou, "ready": 0, "open": open,
            ]])
            Thread.sleep(forTimeInterval: 2)
            XCUIDevice.shared.press(.home)
            if !app.wait(for: .runningBackground, timeout: 8) { XCUIDevice.shared.press(.home) }
            Thread.sleep(forTimeInterval: 3)
            save("island-" + name)
            if open {   // held, the Dynamic Island opens up to the same words
                springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.03)).press(forDuration: 1.2)
                Thread.sleep(forTimeInterval: 1)
                save("held-" + name)
                XCUIDevice.shared.press(.home)
                Thread.sleep(forTimeInterval: 1)
            }
            springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.001))
                .press(forDuration: 0.1, thenDragTo: springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.7)))
            Thread.sleep(forTimeInterval: 1.5)
            check()
            save("card-" + name)
            springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.99))
                .press(forDuration: 0.05, thenDragTo: springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.2)))
            app.activate()
            Thread.sleep(forTimeInterval: 2)
        }
        func save(_ name: String) {
            guard let dir = ProcessInfo.processInfo.environment["SHOT_DIR"] else { return }
            try? XCUIScreen.main.screenshot().pngRepresentation.write(to: URL(fileURLWithPath: dir).appendingPathComponent("\(name).png"))
        }
        let since = Date.now.timeIntervalSince1970 - 134
        func button(_ label: String, _ path: String, _ body: [String: String] = [:]) -> [String: Any] { ["label": label, "path": path, "body": body] }
        let login: [String: Any] = ["title": "Fix the login loop", "state": "working", "chat": "l1", "since": since, "agents": 2,
                                    "buttons": [button("Stop", "chats/l1/stop")]]
        let asks: [String: Any] = ["title": "Fix the login loop", "state": "waiting_on_you", "chat": "l1", "since": since,
                                   "text": "Run git push origin login-fix", "run": true,
                                   "buttons": [button("Allow", "chats/l1/answer", ["token": "t1", "decision": "allow"]),
                                               button("Deny", "chats/l1/answer", ["token": "t1", "decision": "deny"])]]
        let reply = "The login loop is fixed. The session cookie was being written before the redirect, so every sign-in came back signed "
            + "out. I moved it after the redirect and added a test that signs in twice. All 212 tests pass. Nothing is committed yet: say the "
            + "word and I'll open a pull request with the change and a short note on how it happened."

        try card([login], working: 1, shot: "working") {
            XCTAssertTrue(says("Fix the login loop").waitForExistence(timeout: 10), "the card names the chat")
            XCTAssertTrue(says("2 agents are at work").exists)
            XCTAssertTrue(springboard.buttons["Stop"].firstMatch.exists, "it can be stopped from here")
            // iOS asks once, under the first card, whether Vision may show them: its Allow isn't the card's.
            if springboard.buttons["Don’t Allow"].firstMatch.exists { springboard.buttons["Allow"].firstMatch.tap() }
        }
        try card([login.merging(["state": "waiting_on_you", "text": "Should the old sessions be signed out as well?",
                                 "buttons": [button("Sign them out", "chats/l1/answer"), button("Leave them", "chats/l1/answer")]]) { $1 }],
                 needsYou: 1, shot: "needs-you") {
            XCTAssertTrue(says("Needs you").waitForExistence(timeout: 10))
            XCTAssertTrue(says("Should the old sessions be signed out").exists)
            XCTAssertTrue(springboard.buttons["Leave them"].firstMatch.exists, "its answers are buttons")
        }
        try card([asks], needsYou: 1, shot: "command") {
            XCTAssertTrue(says("git push origin login-fix").waitForExistence(timeout: 10), "the whole command, over the yes to it")
            springboard.buttons["Allow"].firstMatch.tap()
            let sent = try? frame { $0["type"] as? String == "_http" && $0["path"] as? String == "chats/l1/answer" }
            XCTAssertEqual(sent?["decision"] as? String, "allow", "Allow on the card answers the chat")
        }
        try card([login,
                  ["title": "Weekend in Lisbon", "state": "done", "chat": "l2", "text": "Two good options, both near Alfama and under budget.", "more": true]],
                 working: 1, shot: "two") {
            XCTAssertTrue(says("1 working").waitForExistence(timeout: 10))
            XCTAssertTrue(says("Two good options").exists)
        }
        try card([asks.merging(["text": "Run npm run deploy"]) { $1 },
                  ["title": "Back up the photo library", "state": "working", "chat": "l3", "since": since - 4000],
                  ["title": "Weekend in Lisbon", "state": "done", "chat": "l2", "text": "Two good options.", "more": false],
                  ["title": "Check the router's logs", "state": "failed", "chat": "l4", "text": "Out of usage until 3 PM.", "more": false]],
                 working: 1, needsYou: 1, shot: "several") {
            XCTAssertTrue(says("1 needs you · 1 working").waitForExistence(timeout: 10))
            XCTAssertTrue(says("npm run deploy").exists && springboard.buttons["Allow"].firstMatch.exists, "a short command can be allowed from its line")
        }
        try card([["title": "Fix the login loop", "state": "done", "chat": "l1", "text": reply, "more": false]], shot: "done") {
            XCTAssertTrue(says("The login loop is fixed.").waitForExistence(timeout: 10), "the reply is on the card")
            let shown = says("The login loop is fixed.").label
            XCTAssertTrue(shown.hasSuffix(". …") || shown == reply, "cut where a sentence ends, not inside one: \(shown)")
            XCTAssertTrue(springboard.links["Reply"].firstMatch.exists || springboard.buttons["Reply"].firstMatch.exists)
        }
        // Over: the card ends with the reply on it, and stays on the Lock Screen for a while.
        try card([["title": "Fix the login loop", "state": "done", "chat": "l1", "text": "It was the cookie.", "more": false]], open: false, shot: "over") {
            XCTAssertTrue(says("It was the cookie.").waitForExistence(timeout: 10))
        }
    }

    /// Away while one reply ended and the next began: back in the app, each reply sits under its own message.
    func testComingBackAfterAReplyEndedAndAnotherBegan() throws {
        try call("_scene", ["chats": [["chat": "s1", "title": "Two", "busy": true, "user_text": "First question",
                                       "partial": "First answer so far", "history_id": "h1"]],
                            "history": ["s1": []]])
        let app = launch()
        XCTAssertTrue(text(app, containing: "First answer so far").waitForExistence(timeout: 10))
        XCUIDevice.shared.press(.home)
        Thread.sleep(forTimeInterval: 3)
        try call("_scene", ["chats": [["chat": "s1", "title": "Two", "busy": true, "user_text": "Second question",
                                       "partial": "Second answer so far", "history_id": "h2"]],
                            "history": ["s1": [["role": "user", "text": "First question"],
                                               ["role": "assistant", "text": "First answer, complete."]]]])
        app.activate()
        XCTAssertTrue(text(app, containing: "Second question").waitForExistence(timeout: 10), "the new turn's message")
        XCTAssertTrue(text(app, containing: "Second answer so far").waitForExistence(timeout: 5))
        let finished = text(app, containing: "First answer, complete.").waitForExistence(timeout: 5)
        if !finished { print("TREE>>>\n" + app.debugDescription + "\n<<<TREE") }
        XCTAssertTrue(finished, "the finished reply")
        XCTAssertFalse(text(app, containing: "First answer so far").exists, "the old live bubble is gone")
    }

    /// A reply that runs on under the composer offers the jump arrow. A tap brings the latest line up and the view
    /// rides the rest of the reply down; a drag back up lets go, and the arrow comes back.
    func testTheJumpArrowFollowsAReplyThatRunsUnderTheComposer() throws {
        try call("_scene", ["chats": [["chat": "j1", "title": "Long", "busy": false, "history_id": "h1"]],
                            "history": ["j1": [["role": "user", "text": "Hi"], ["role": "assistant", "text": "Hello."]]]])
        let app = launch()
        XCTAssertTrue(text(app, containing: "Hello.").waitForExistence(timeout: 10))
        // A fresh simulator asks about notifications, and the prompt would sit over the transcript.
        let dontAllow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Don’t Allow"]
        if dontAllow.waitForExistence(timeout: 3) { dontAllow.tap() }
        let arrow = app.buttons["Jump to latest"]
        let line = "P is the class of problems a computer can solve quickly, and NP the class whose answers can be checked quickly. "
        func stream(_ count: Int, from start: Int) throws {
            for i in start..<(start + count) {
                try call("_push", ["type": "delta", "chat": "j1", "text": "Step \(i): " + line + (i % 3 == 2 ? "\n\n" : "")])
                Thread.sleep(forTimeInterval: 0.12)
            }
        }

        try call("_push", ["type": "start", "chat": "j1", "text": "Explain P vs NP"])
        try stream(4, from: 0)
        shot(app, "jump-1-short")
        XCTAssertFalse(arrow.exists, "a reply that fits on screen offers no arrow")

        try stream(14, from: 4)
        shot(app, "jump-2-under-composer")
        XCTAssertTrue(arrow.waitForExistence(timeout: 3), "the reply ran on under the composer")
        XCTAssertTrue(arrow.isHittable)

        arrow.tap()
        Thread.sleep(forTimeInterval: 0.8)
        try stream(6, from: 18)
        shot(app, "jump-3-following")
        XCTAssertFalse(arrow.exists, "following the reply, the latest line stays in sight")
        XCTAssertTrue(text(app, containing: "Step 23:").isHittable, "the newest line is on screen")

        app.swipeDown()
        Thread.sleep(forTimeInterval: 0.8)
        try stream(2, from: 24)
        shot(app, "jump-4-let-go")
        XCTAssertTrue(arrow.waitForExistence(timeout: 3), "a drag up lets go, and the arrow is back")
    }

    // MARK: - Conductor

    /// Conductor with work of every kind: two jobs of its own (one to merge), a question, a chat that waits, another
    /// chat's worker, a watch, a morning prompt and what was done today. `changes` puts other keys over the scene's.
    private func conductorScene(_ changes: [String: Any] = [:], board: [String: Any] = [:], cards: [[String: Any]]? = nil) -> [String: Any] {
        let now = Date().timeIntervalSince1970
        let merge: [String: Any] = ["id": "job:k0/a1", "place": "Website", "title": "Login bug", "state": "merge", "at": now - 60,
                                    "line": "The form was sent twice.", "files": ["n": 2, "added": 18, "removed": 4]]
        let question: [String: Any] = ["id": "question:q1", "place": "Recipes app", "agent": "a4", "state": "question", "at": now - 50,
                                       "text": "Follow the phone's setting, or a switch of its own?",
                                       "options": [["label": "Follow the phone"], ["label": "Its own switch"]]]
        let full: [String: Any] = [
            "chat": "k0", "needs": [merge, question],
            "working": [["id": "job:k0/a2", "place": "Notes", "title": "Faster search", "state": "working", "began": now - 370, "line": "Running the tests"],
                        ["id": "job:c2/b1", "place": "Website", "title": "New footer", "state": "working", "began": now - 60, "line": "Reading the styles",
                         "chat_title": "Footer ideas"]],
            "background": [["id": "watch:w1", "title": "The site is back up", "state": "watching"],
                           ["id": "scheduled:s1", "title": "Sum up yesterday", "state": "scheduled", "next": now + 86_400]],
            "done": [["id": "job:k0/a0", "place": "Website", "title": "Broken links", "state": "merged", "at": now - 30]],
        ]
        var scene: [String: Any] = [
            "chats": [["chat": "k0", "title": "Conductor", "conductor": true, "pinned": true, "busy": false, "history_id": "h0"],
                      ["chat": "c2", "title": "Footer ideas", "busy": false, "history_id": "h2", "updated": 2]],
            "history": ["k0": [["role": "user", "text": "Fix the login bug and add dark mode to the recipes app"],
                               ["role": "assistant", "text": "The login bug is fixed and ready. Dark mode has a question.",
                                "cards": cards ?? [merge, question]]],
                        "c2": [["role": "user", "text": "Ideas for a footer"], ["role": "assistant", "text": "Three plain columns."]]],
            "conductor": full.merging(board) { $1 },
            "agents": [
                "k0/a1": ["title": "Login bug", "state": "review", "branch": "vision/agents/login-bug", "to_merge": true, "worked_s": 420,
                          "task": "Find out why the login form fails and fix it.", "steps": ["reading form.py", "editing form.py", "running the tests"],
                          "result": ["summary": "The form was sent twice, so the second one failed. It is sent once now.",
                                     "changes": ["form.py: sent once"], "checks": ["All 42 tests pass"], "findings": []]],
                "k0/a2": ["title": "Faster search", "state": "working", "began_at": now - 370, "task": "Make search answer as you type.",
                          "branch": "vision/agents/faster-search", "steps": ["reading search.py", "editing search.py"]],
                "k0/a4": ["title": "Dark mode", "state": "stopped", "task": "Give the recipes app a dark mode.", "worked_s": 240,
                          "question": "Should it follow the system or have its own setting?"],
            ],
            "diffs": ["k0/a1": ["commits": 1, "files": [["path": "web/form.py", "added": 16, "removed": 4], ["path": "web/tests.py", "added": 2, "removed": 0]],
                                "patches": ["web/form.py": "diff --git a/web/form.py b/web/form.py\n@@ -10,2 +10,2 @@ def send\n context\n-send twice\n+send once\n"]]],
            "places": [["name": "Website"]],
        ]
        scene.merge(changes) { $1 }
        return scene
    }

    private func conductorCard(_ app: XCUIApplication, _ headline: String) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: "conductor-card")
            .containing(NSPredicate(format: "label CONTAINS %@", headline)).firstMatch
    }

    private func button(_ app: XCUIApplication, containing part: String) -> XCUIElement {
        app.buttons.matching(NSPredicate(format: "label CONTAINS %@", part)).firstMatch
    }

    /// The same, but the one that can be tapped: the chat under Activity can hold a card about the same thing.
    private func inSight(_ app: XCUIApplication, containing part: String) -> XCUIElement {
        onScreen(app.buttons.matching(NSPredicate(format: "label CONTAINS %@", part)))
    }

    private func anything(_ app: XCUIApplication, containing part: String) -> XCUIElement {
        app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", part)).firstMatch
    }

    /// Its row is the first in the drawer, says how much is going on, and is the only place its chat is listed. The
    /// Scouts section has gone with the scouts.
    func testConductorsRowIsOnTopAndNowhereElse() throws {
        try call("_scene", conductorScene())
        // (Nothing paired by an earlier test: another computer's own Conductor would have a row too.)
        let app = launch(["--no-push", "-activeChatID", "c2", "-savedConnections", "<5b5d>"])
        XCTAssertTrue(text(app, containing: "Three plain columns.").waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["conductor-strip"].exists, "another chat has no strip")
        app.buttons["Chats"].tap()
        let row = app.buttons["conductor-row"]
        XCTAssertTrue(waitUntilHittable(row))
        shoot(app, "conductor-drawer")
        XCTAssertEqual(row.label, "Conductor, 2 need you, 2 working")
        XCTAssertLessThan(row.frame.maxY, app.buttons["Library"].firstMatch.frame.minY + 1, "above everything")
        XCTAssertEqual(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Conductor'")).count, 1, "not under Pinned or Recents too")
        XCTAssertFalse(app.staticTexts["Pinned"].exists)
        XCTAssertFalse(app.staticTexts["Scouts"].exists, "no scouts, no section")

        // It moves with the computer's list, without a word from the chat.
        try call("_push", ["type": "conductor", "chat": "k0", "counts": ["needs": 0, "working": 0], "needs": [], "working": [], "background": [], "done": []])
        let calm = NSPredicate(format: "label BEGINSWITH 'Conductor, ' AND label ENDSWITH 'Ask it for anything' AND NOT label CONTAINS 'need'")
        expectation(for: calm, evaluatedWith: row)
        waitForExpectations(timeout: 5)

        row.tap()
        XCTAssertTrue(text(app, containing: "The login bug is fixed and ready.").waitForExistence(timeout: 10), "its chat is on screen")
        XCTAssertTrue(app.staticTexts["Conductor"].waitForExistence(timeout: 5), "with its name on top")
        XCTAssertFalse(app.buttons["conductor-strip"].exists, "nothing has gone on, so there is nothing to open")
    }

    /// The strip says how things stand and opens Activity, which lists them; a row of another chat's opens that chat.
    func testConductorsStripOpensActivity() throws {
        try call("_scene", conductorScene())
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let strip = app.buttons["conductor-strip"]
        XCTAssertTrue(waitUntilHittable(strip))
        XCTAssertEqual(strip.value as? String, "2 need you, 2 working")
        shoot(app, "conductor-chat")
        strip.tap()
        XCTAssertTrue(app.navigationBars["Activity"].waitForExistence(timeout: 5))
        for title in ["Needs you", "Working", "In the background", "Done today"] {
            XCTAssertTrue(app.staticTexts[title].waitForExistence(timeout: 3), title)
        }
        shoot(app, "conductor-activity")
        XCTAssertTrue(button(app, containing: "The site is back up").exists)
        XCTAssertTrue(button(app, containing: "Website: Broken links").exists)

        // One finishes while the list is up: it moves to what is done.
        try call("_push", ["type": "conductor", "chat": "k0", "counts": ["needs": 0, "working": 1], "needs": [],
                           "working": [["id": "job:c2/b1", "kind": "job", "place": "Website", "title": "New footer", "state": "working", "mine": false,
                                        "chat": "c2", "agent": "b1", "chat_title": "Footer ideas", "line": "Reading the styles"]],
                           "background": [], "done": [["id": "job:k0/a2", "kind": "job", "place": "Notes", "title": "Faster search", "state": "done", "mine": true,
                                                       "chat": "k0", "agent": "a2", "at": Date().timeIntervalSince1970]]])
        XCTAssertTrue(app.staticTexts["Needs you"].waitForNonExistence(timeout: 5))
        XCTAssertTrue(button(app, containing: "Notes: Faster search").waitForExistence(timeout: 5), "as a thing that is done")
        XCTAssertFalse(anything(app, containing: "Running the tests").exists, "not still at it, under Done")

        let other = button(app, containing: "New footer")
        XCTAssertTrue(other.label.contains("Footer ideas"), "it says whose it is: \(other.label)")
        other.tap()
        XCTAssertTrue(text(app, containing: "Three plain columns.").waitForExistence(timeout: 10), "that chat, not a page of its own")
        XCTAssertFalse(app.navigationBars["Activity"].exists)
    }

    /// A job to merge, on a card under the reply: a merge that can't be done says why and can be tried again, Not yet
    /// folds it to a line that brings it back, and merged it is one quiet line.
    func testAConductorCardMergesAndSaysWhenItCant() throws {
        try call("_scene", conductorScene(["refuse": ["merge": "the folder has changes of its own"]]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let card = conductorCard(app, "Website: Login bug")
        XCTAssertTrue(card.waitForExistence(timeout: 10))
        XCTAssertTrue(button(app, containing: "2 files, 18 lines added, 4 removed").exists, "what merging brings in")
        card.buttons["Merge"].tap()
        XCTAssertTrue(app.staticTexts["Not merged: the folder has changes of its own."].waitForExistence(timeout: 8), "the computer's own reason, on the card")
        Thread.sleep(forTimeInterval: 2.5)
        XCTAssertTrue(app.staticTexts["Not merged: the folder has changes of its own."].exists, "and still there once its list has caught up")
        XCTAssertFalse(anything(app, containing: "Couldn't be merged").exists, "said once")
        shoot(app, "conductor-card-refused")

        card.buttons["Not yet"].tap()
        let later = try frame { $0["type"] as? String == "_conductor_later" }
        XCTAssertEqual(later?["id"] as? String, "job:k0/a1")
        XCTAssertEqual(later?["on"] as? Bool, true)
        let show = app.buttons["Show"]
        XCTAssertTrue(show.waitForExistence(timeout: 5))
        let strip = app.buttons["conductor-strip"]
        expectation(for: NSPredicate(format: "value == '1 needs you, 2 working'"), evaluatedWith: strip)
        waitForExpectations(timeout: 5)
        show.tap()
        XCTAssertTrue(card.buttons["Merge"].waitForExistence(timeout: 5), "back as it was")

        card.buttons["Merge"].tap()
        XCTAssertTrue(app.staticTexts["Merging…"].waitForExistence(timeout: 2), "it says it is at it")
        XCTAssertTrue(card.waitForNonExistence(timeout: 8))
        XCTAssertTrue(button(app, containing: "Website: Login bug · Merged").waitForExistence(timeout: 5))
        XCTAssertEqual(try sent("_agent_merge").count, 2)
    }

    /// A question is answered with a tap on an option or in words through the composer, and can be closed.
    func testAConductorQuestionIsAnsweredFromItsCard() throws {
        let long: [String: Any] = ["id": "question:q2", "place": "Notes", "state": "question", "text": "What should happen to notes nobody has opened in a year?",
                                   "options": [["label": "Archive them", "detail": "Out of the list, still found by search"], ["label": "Leave them", "detail": "Nothing changes"]]]
        let third: [String: Any] = ["id": "question:q3", "place": "Website", "state": "question", "text": "Which photos go on the front page?"]
        let first: [String: Any] = ["id": "question:q1", "place": "Recipes app", "agent": "a4", "state": "question", "text": "Follow the phone's setting, or a switch of its own?",
                                    "options": [["label": "Follow the phone"], ["label": "Its own switch"]]]
        try call("_scene", conductorScene(["refuse": ["answer": "it was just answered on the computer"]], board: ["needs": [first, long, third]], cards: [first, long, third]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let dark = conductorCard(app, "Recipes app: Dark mode")
        XCTAssertTrue(dark.waitForExistence(timeout: 10))
        app.buttons["Follow the phone"].tap()
        XCTAssertTrue(app.staticTexts["It was just answered on the computer."].waitForExistence(timeout: 8))
        app.buttons["Follow the phone"].tap()
        XCTAssertTrue(anything(app, containing: "Recipes app: Dark mode · Answered: Follow the phone").waitForExistence(timeout: 8))
        XCTAssertEqual(try sent("_conductor_answer").compactMap { $0["text"] as? String }, ["Follow the phone", "Follow the phone"])
        shoot(app, "conductor-questions")

        // Options that say more under their name are rows.
        button(app, containing: "Out of the list, still found by search").tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_conductor_answer" && $0["id"] as? String == "q2" && $0["text"] as? String == "Archive them" })

        // No options, so in words: the composer takes it, and what is sent is the answer and no message.
        let photos = conductorCard(app, "Which photos go on the front page?")
        XCTAssertTrue(waitUntilHittable(photos.buttons["Answer"]))
        photos.buttons["Answer"].tap()
        let bar = app.descendants(matching: .any)["answering-bar"].firstMatch
        XCTAssertTrue(bar.waitForExistence(timeout: 5))
        let input = app.textViews["messageInput"]
        XCTAssertTrue(waitUntilHittable(input))
        input.typeText("The three from the summer")
        app.buttons["Send"].firstMatch.tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_conductor_answer" && $0["id"] as? String == "q3" && $0["text"] as? String == "The three from the summer" })
        XCTAssertTrue(bar.waitForNonExistence(timeout: 5))
        XCTAssertTrue(try sent("message").isEmpty, "not a message too")
    }

    /// A job that got stuck can be set going again; another chat that waits for you is opened from its card.
    func testConductorCardsOfWhatIsStuckAndOfOtherChats() throws {
        let stuck: [String: Any] = ["id": "job:k0/a3", "place": "Notes", "title": "Sync", "state": "failed", "line": "The tests never finished."]
        let asking: [String: Any] = ["id": "chat:c2", "title": "Footer ideas", "chat_title": "Footer ideas", "state": "asking", "line": "Wants to run a command"]
        try call("_scene", conductorScene(["agents": ["k0/a3": ["title": "Sync", "state": "failed", "error": "The tests never finished."]]],
                                          board: ["needs": [stuck, asking], "working": []], cards: [stuck, asking]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(conductorCard(app, "Notes: Sync").waitForExistence(timeout: 10))
        shoot(app, "conductor-stuck")
        app.buttons["Try again"].tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_agent_tell" }?["agent"] as? String, "a3")
        XCTAssertTrue(app.buttons["Try again"].waitForNonExistence(timeout: 8), "at work again, a line and no buttons")
        app.buttons["Open the chat"].tap()
        XCTAssertTrue(text(app, containing: "Three plain columns.").waitForExistence(timeout: 10))
    }

    /// A job's page: what was asked, its steps as they come, a word to it, and once it ends what it came back with,
    /// the changes down to their lines, and Merge.
    func testAConductorJobsPageFollowsItsWorker() throws {
        try call("_scene", conductorScene())
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(waitUntilHittable(app.buttons["conductor-strip"]))
        app.buttons["conductor-strip"].tap()
        inSight(app, containing: "Faster search").tap()
        let state = app.descendants(matching: .any)["conductor-job-state"].firstMatch
        XCTAssertTrue(state.waitForExistence(timeout: 5))
        XCTAssertTrue(state.label.contains("Working"), state.label)
        XCTAssertTrue(anything(app, containing: "Make search answer as you type.").waitForExistence(timeout: 5), "what it was asked")
        XCTAssertTrue(anything(app, containing: "Editing search.py").exists)
        try call("_push", ["type": "crew", "chat": "k0", "agent": ["id": "a2", "title": "Faster search", "state": "working",
                                                                   "steps": ["reading search.py", "editing search.py", "running the tests"]]])
        XCTAssertTrue(anything(app, containing: "Running the tests").waitForExistence(timeout: 5), "the next step, as it is taken")
        shoot(app, "conductor-job")

        let tell = app.descendants(matching: .any)["conductor-tell"].firstMatch
        tell.tap()
        tell.typeText("Leave the old index alone")
        onScreen(app.buttons.matching(NSPredicate(format: "label == 'Send'"))).tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_agent_tell" }?["text"] as? String, "Leave the old index alone")
        XCTAssertTrue(anything(app, containing: "Sent").waitForExistence(timeout: 5))
        app.buttons["Stop"].firstMatch.tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_agent_stop" }?["agent"] as? String, "a2")
        expectation(for: NSPredicate(format: "label CONTAINS 'Stopped'"), evaluatedWith: state)
        waitForExpectations(timeout: 8)

        // The one that is done, from its card in Activity: its report, its changes, and Merge at the foot of them.
        app.navigationBars.buttons.element(boundBy: 0).tap()
        inSight(app, containing: "See the changes").tap()
        XCTAssertTrue(app.navigationBars["Changes"].waitForExistence(timeout: 5))
        shoot(app, "conductor-changes")
        inSight(app, containing: "form.py").tap()
        XCTAssertTrue(anything(app, containing: "send once").waitForExistence(timeout: 5), "its lines")
        app.navigationBars.buttons.element(boundBy: 0).tap()
        XCTAssertTrue(app.navigationBars["Changes"].waitForExistence(timeout: 5))
        inSight(app, containing: "Merge").tap()
        XCTAssertNotNil(try frame { $0["type"] as? String == "_agent_merge" })
        XCTAssertTrue(app.navigationBars["Changes"].waitForNonExistence(timeout: 8), "back where it was opened from")
    }

    /// What the worker on "Faster search" has said and done so far.
    private let searchWork: [[String: Any]] = [
        ["role": "user", "text": "Make search answer as you type."],
        ["text": "I'll look at how search works **today** first.",
         "tools": [["name": "Read", "detail": "web/search.py"], ["name": "Read", "detail": "web/index.py"], ["name": "Grep", "detail": "def rank"]]],
        ["text": "Each letter starts a whole new search. I'm making it wait until you pause.",
         "tools": [["name": "Edit", "detail": "web/search.py", "diff": [["old": 12, "new": 12, "lines": ["-    search(text)", "+    later(search, text)"]]]],
                   ["name": "Bash", "detail": "Run the search tests", "output": "12 passed in 0.8s"],
                   ["name": "Bash", "detail": "Time a search over 5,000 notes", "done": false]]],
    ]

    /// A job's page says what its worker is doing in its own words, with what it runs under them, and follows it. The whole
    /// session is a tap away: each call opens to what came back, it goes on live, and it takes a word to the worker too.
    func testAConductorJobsSessionIsReadAsItWorks() throws {
        try call("_scene", conductorScene(["worklogs": ["k0/a2": ["rows": searchWork]]]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(waitUntilHittable(app.buttons["conductor-strip"]))
        app.buttons["conductor-strip"].tap()
        inSight(app, containing: "Faster search").tap()
        let steps = app.descendants(matching: .any)["conductor-steps"].firstMatch
        XCTAssertTrue(steps.waitForExistence(timeout: 8))
        XCTAssertTrue(anything(app, containing: "I'll look at how search works today first.").exists, "its own words")
        XCTAssertTrue(anything(app, containing: "I'm making it wait until you pause.").exists)
        XCTAssertTrue(anything(app, containing: "Timing a search over 5,000 notes").exists, "what it runs now")
        shoot(app, "conductor-doing")

        var now = searchWork[2]
        var calls = now["tools"] as? [[String: Any]] ?? []
        calls[2]["done"] = true
        now["tools"] = calls
        try call("_worklog", ["agent": "k0/a2", "last": now, "rows": [["text": "Fast enough. Last, the empty list.", "tools": [["name": "Read", "detail": "web/empty.html", "done": false]]]]])
        XCTAssertTrue(anything(app, containing: "Fast enough. Last, the empty list.").waitForExistence(timeout: 6), "as it goes on")

        named(app, "See the whole session").tap()
        XCTAssertTrue(app.navigationBars["Faster search"].waitForExistence(timeout: 5))
        XCTAssertTrue(anything(app, containing: "What Conductor asked for").waitForExistence(timeout: 5))
        XCTAssertTrue(anything(app, containing: "Edited search.py").exists, "what it changed (its lines are in the picture)")
        shoot(app, "conductor-session")
        try call("_worklog", ["agent": "k0/a2", "rows": [["text": "All of it works now."]]])
        XCTAssertTrue(anything(app, containing: "All of it works now.").waitForExistence(timeout: 6))

        let tell = app.descendants(matching: .any)["conductor-tell"].firstMatch
        tell.tap()
        tell.typeText("Leave the old index alone")
        onScreen(app.buttons.matching(NSPredicate(format: "label == 'Send'"))).tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_agent_tell" }?["text"] as? String, "Leave the old index alone")
        XCTAssertTrue(anything(app, containing: "It takes this in at its next step").waitForExistence(timeout: 5))
        try call("_worklog", ["agent": "k0/a2", "rows": [["role": "user", "text": "Leave the old index alone"], ["text": "The old index stays."]]])
        XCTAssertTrue(anything(app, containing: "The old index stays.").waitForExistence(timeout: 6))
        XCTAssertFalse(anything(app, containing: "It takes this in at its next step").exists, "it has")
        XCTAssertEqual(app.staticTexts.matching(NSPredicate(format: "label == 'Leave the old index alone'")).count, 1)
    }

    /// A long session opens at its end. What came before it is fetched as one scrolls up to it, and nothing that comes in
    /// pulls one away from what one is reading.
    func testAConductorSessionGoesBackToItsStart() throws {
        let rows: [[String: Any]] = [["role": "user", "text": "Make search answer as you type."]] + (1...69).map {
            ["text": "Part \($0) of the work.", "tools": [["name": "Bash", "detail": "Check note \($0)", "output": "fine"]]]
        }
        try call("_scene", conductorScene(["worklogs": ["k0/a2": ["rows": rows]]]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(waitUntilHittable(app.buttons["conductor-strip"]))
        app.buttons["conductor-strip"].tap()
        inSight(app, containing: "Faster search").tap()
        named(app, "See the whole session").tap()
        XCTAssertTrue(waitUntilHittable(anything(app, containing: "Part 69 of the work.")), "its end first")
        XCTAssertFalse(app.buttons["To the end"].exists, "it is there")
        app.swipeDown()
        XCTAssertTrue(waitUntilHittable(app.buttons["To the end"]))
        let reading = (40...69).reversed().map { anything(app, containing: "Part \($0) of the work.") }.first { $0.isHittable }!
        let was = reading.frame.minY
        try call("_worklog", ["agent": "k0/a2", "rows": [["text": "Part 70 of the work."]]])
        Thread.sleep(forTimeInterval: 4)
        XCTAssertEqual(reading.frame.minY, was, accuracy: 2, "what is being read stays put")
        // A swipe brings in the rows before, and the ones being read stay there: none is skipped on the way up.
        let fortieth = anything(app, containing: "Part 40 of the work."), thirtyninth = anything(app, containing: "Part 39 of the work.")
        for _ in 0..<12 where !fortieth.isHittable { app.swipeDown() }
        XCTAssertTrue(fortieth.isHittable, "the first row it had")
        for _ in 0..<2 where !(thirtyninth.exists && thirtyninth.isHittable) { app.swipeDown(velocity: .slow) }
        XCTAssertTrue(thirtyninth.exists && thirtyninth.isHittable, "and the one before it")
        let first = anything(app, containing: "What Conductor asked for")
        for _ in 0..<30 where !(first.exists && first.isHittable) { app.swipeDown(velocity: .fast) }
        XCTAssertTrue(first.exists && first.isHittable, "back to where it began")
        shoot(app, "conductor-session-start")
        app.buttons["To the end"].tap()
        XCTAssertTrue(waitUntilHittable(anything(app, containing: "Part 70 of the work.")))
    }

    /// One that is over tells what it did; and where its computer's Vision only knows the words, the page says what to update.
    func testAConductorJobThatIsOverTellsWhatItDid() throws {
        let rows: [[String: Any]] = [["role": "user", "text": "Find out why the login form fails and fix it."],
                                     ["text": "The button sends the form, and so does the page.", "tools": [["name": "Edit", "detail": "web/form.py"], ["name": "Bash", "detail": "Run the form tests"]]],
                                     ["text": "The form was sent twice, so the second one failed. It is sent once now."]]
        try call("_scene", conductorScene(["worklogs": ["k0/a1": ["rows": rows, "older": "Mac mini"]]]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let card = button(app, containing: "Website: Login bug")
        XCTAssertTrue(waitUntilHittable(card))
        card.tap()
        XCTAssertTrue(anything(app, containing: "What it did").waitForExistence(timeout: 8))
        XCTAssertTrue(anything(app, containing: "The button sends the form, and so does the page.").exists)
        XCTAssertTrue(anything(app, containing: "Update Vision on Mac mini to see each step.").exists)
        XCTAssertEqual(app.staticTexts.matching(NSPredicate(format: "label CONTAINS 'the second one failed'")).count, 1, "its report, once")
        shoot(app, "conductor-did")
    }

    /// A card's words open the job's page straight away, with its report on it.
    func testAConductorCardOpensItsJob() throws {
        try call("_scene", conductorScene())
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let card = button(app, containing: "Website: Login bug")
        XCTAssertTrue(waitUntilHittable(card))
        card.tap()
        let state = app.descendants(matching: .any)["conductor-job-state"].firstMatch
        XCTAssertTrue(state.waitForExistence(timeout: 5))
        XCTAssertTrue(state.label.contains("Ready to merge"), state.label)
        XCTAssertTrue(anything(app, containing: "The form was sent twice, so the second one failed.").waitForExistence(timeout: 5))
        button(app, containing: "What it checked").tap()
        XCTAssertTrue(anything(app, containing: "All 42 tests pass").waitForExistence(timeout: 5))
        shoot(app, "conductor-report")
        app.buttons["Close"].firstMatch.tap()
        XCTAssertTrue(state.waitForNonExistence(timeout: 5), "the whole sheet goes, not just the page")
        XCTAssertTrue(waitUntilHittable(app.buttons["conductor-strip"]))
    }

    /// Text on a Conductor screen that says why something didn't work, where it can be seen: the chat under Activity can
    /// have a card that says the same.
    private func refusal(_ app: XCUIApplication, timeout: TimeInterval = 8) -> XCUIElement {
        onScreen(app.staticTexts.matching(identifier: "conductor-refused"), timeout: timeout)
    }

    /// A button by its whole name, the one that can be tapped.
    private func named(_ app: XCUIApplication, _ name: String) -> XCUIElement {
        onScreen(app.buttons.matching(NSPredicate(format: "label == %@", name)))
    }

    /// Merge on a job's page: while it is at it the page says so and has no Stop, and why it couldn't be done stays until
    /// it is tried again.
    func testAConductorJobsPageSaysWhyItWasntMerged() throws {
        try call("_scene", conductorScene(["refuse": ["merge": "the folder has changes of its own"]]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let card = button(app, containing: "Website: Login bug")
        XCTAssertTrue(waitUntilHittable(card))
        card.tap()
        let state = app.descendants(matching: .any)["conductor-job-state"].firstMatch
        XCTAssertTrue(state.waitForExistence(timeout: 5))
        XCTAssertTrue(state.label.contains("Ready to merge"), state.label)
        named(app, "Merge").tap()
        expectation(for: NSPredicate(format: "label CONTAINS 'Merging'"), evaluatedWith: state)
        waitForExpectations(timeout: 3)
        XCTAssertFalse(app.buttons["Stop"].exists, "nothing is at work that could be stopped")
        shoot(app, "conductor-job-merging")

        XCTAssertEqual(refusal(app).label, "Not merged: the folder has changes of its own.")
        Thread.sleep(forTimeInterval: 2.5)   // the computer's list goes from merging to back again meanwhile
        XCTAssertEqual(refusal(app, timeout: 1).label, "Not merged: the folder has changes of its own.", "it stays")
        XCTAssertTrue(state.label.contains("Ready to merge"), state.label)
        shoot(app, "conductor-job-refused")

        named(app, "Merge").tap()
        expectation(for: NSPredicate(format: "label CONTAINS 'Merged'"), evaluatedWith: state)
        waitForExpectations(timeout: 8)
        XCTAssertFalse(refusal(app, timeout: 1).exists)
        XCTAssertFalse(app.buttons["Merge"].exists)
    }

    /// The same on the page with its changes: Merge stays at the foot, with why over it, and done it goes back a page.
    func testConductorsChangesPageSaysWhyItWasntMerged() throws {
        try call("_scene", conductorScene(["refuse": ["merge": "the folder has changes of its own"]]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let changes = app.buttons["See the changes"].firstMatch
        XCTAssertTrue(waitUntilHittable(changes))
        changes.tap()
        XCTAssertTrue(app.navigationBars["Changes"].waitForExistence(timeout: 5))
        named(app, "Merge").tap()
        XCTAssertTrue(inSight(app, containing: "Merging").exists, "it says it is at it")
        XCTAssertEqual(refusal(app).label, "Not merged: the folder has changes of its own.")
        Thread.sleep(forTimeInterval: 2.5)
        XCTAssertEqual(refusal(app, timeout: 1).label, "Not merged: the folder has changes of its own.", "it stays")
        shoot(app, "conductor-changes-refused")
        named(app, "Merge").tap()
        XCTAssertTrue(app.navigationBars["Changes"].waitForNonExistence(timeout: 8))
        XCTAssertTrue(app.descendants(matching: .any)["conductor-job-state"].firstMatch.label.contains("Merged"))
    }

    /// A chat read while a merge begun elsewhere is under way: its card goes on to how that ends, and until then neither
    /// the card nor the job's page takes it for a worker at work.
    func testAConductorCardReadWhileMergingGoesOnToItsEnd() throws {
        let merging: [String: Any] = ["id": "job:k0/a1", "place": "Website", "title": "Login bug", "state": "working", "line": "Merging", "settled": "Merging",
                                      "files": ["n": 2, "added": 18, "removed": 4]]
        let agents: [String: Any] = ["k0/a1": ["title": "Login bug", "state": "working", "merging": true, "to_merge": true, "worked_s": 420,
                                               "branch": "vision/agents/login-bug", "task": "Find out why the login form fails and fix it."]]
        try call("_scene", conductorScene(["agents": agents], board: ["needs": [], "working": [merging]], cards: [merging]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let line = button(app, containing: "Website: Login bug · Merging")
        XCTAssertTrue(waitUntilHittable(line))
        XCTAssertEqual(app.descendants(matching: .any).matching(identifier: "conductor-line-done").count, 0, "no tick yet")
        line.tap()
        let state = app.descendants(matching: .any)["conductor-job-state"].firstMatch
        XCTAssertTrue(state.waitForExistence(timeout: 5))
        XCTAssertTrue(state.label.contains("Merging"), state.label)
        XCTAssertFalse(app.buttons["Stop"].exists)
        app.buttons["Close"].firstMatch.tap()
        XCTAssertTrue(state.waitForNonExistence(timeout: 5))

        try call("_merged", ["agent": "k0/a1", "why": "the folder has changes of its own"])
        let card = conductorCard(app, "Website: Login bug")
        XCTAssertTrue(card.waitForExistence(timeout: 5), "refused, it waits for the user again")
        XCTAssertTrue(anything(app, containing: "Couldn't be merged: the folder has changes of its own").exists, "and says why")
        shoot(app, "conductor-card-back")
        card.buttons["Merge"].tap()
        XCTAssertTrue(button(app, containing: "Website: Login bug · Merged").waitForExistence(timeout: 8))
    }

    /// A worker that stopped with a question Conductor hasn't made its own: the job itself is what waits for an answer.
    private func workerAsks() -> [String: Any] {
        let asks: [String: Any] = ["id": "job:k0/a5", "place": "Website", "title": "Photos", "state": "question"]
        let agents: [String: Any] = ["k0/a5": ["title": "Photos", "state": "stopped", "task": "Put new photos on the front page.", "worked_s": 300,
                                               "question": "Which photos go on the front page?"]]
        return conductorScene(["agents": agents], board: ["needs": [asks], "working": []], cards: [asks])
    }

    /// Its answer goes to that worker, from its card and from Activity through the composer.
    func testAConductorWorkersOwnQuestionIsAnsweredFromItsCard() throws {
        for fromActivity in [false, true] {
            try call("_scene", workerAsks())
            let app = launch(["--no-push", "-activeChatID", "k0"])
            let card = conductorCard(app, "Website: Photos")
            XCTAssertTrue(card.waitForExistence(timeout: 10))
            XCTAssertTrue(anything(app, containing: "Which photos go on the front page?").exists)
            if fromActivity {
                app.buttons["conductor-strip"].tap()
                XCTAssertTrue(app.navigationBars["Activity"].waitForExistence(timeout: 5))
            }
            shoot(app, fromActivity ? "conductor-asks-activity" : "conductor-asks-card")
            named(app, "Answer").tap()
            let bar = app.descendants(matching: .any)["answering-bar"].firstMatch
            XCTAssertTrue(bar.waitForExistence(timeout: 5))
            let input = app.textViews["messageInput"]
            expectation(for: NSPredicate(format: "hasKeyboardFocus == true"), evaluatedWith: input)
            waitForExpectations(timeout: 5)   // from Activity it comes once the sheet has gone
            input.typeText("The three from the summer")
            named(app, "Send").tap()
            let told = try frame { $0["type"] as? String == "_agent_tell" }
            XCTAssertEqual(told?["agent"] as? String, "a5")
            XCTAssertEqual(told?["text"] as? String, "The three from the summer")
            XCTAssertTrue(anything(app, containing: "Website: Photos · Getting started").waitForExistence(timeout: 8), "it is at work again")
            XCTAssertTrue(try sent("_conductor_answer").isEmpty, "Conductor never asked it")
            XCTAssertTrue(try sent("message").isEmpty)
            app.terminate()
        }
    }

    /// The page of a worker that asks shows the question, and the field at its foot takes the answer.
    func testAConductorWorkersOwnQuestionIsAnsweredOnItsPage() throws {
        try call("_scene", workerAsks())
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let card = conductorCard(app, "Website: Photos")
        XCTAssertTrue(card.waitForExistence(timeout: 10))
        card.buttons["More"].tap()
        XCTAssertTrue(app.buttons["Open the job"].waitForExistence(timeout: 5))
        app.buttons["Open the job"].tap()
        let state = app.descendants(matching: .any)["conductor-job-state"].firstMatch
        XCTAssertTrue(state.waitForExistence(timeout: 5))
        XCTAssertTrue(state.label.contains("Has a question for you"), state.label)
        XCTAssertTrue(onScreen(app.staticTexts.matching(NSPredicate(format: "label == 'Which photos go on the front page?'"))).isHittable, "what it asks")
        XCTAssertFalse(app.buttons["Stop"].exists)
        shoot(app, "conductor-asks-page")
        let field = app.descendants(matching: .any)["conductor-tell"].firstMatch
        XCTAssertEqual(field.label, "Your answer")
        named(app, "Answer").tap()
        expectation(for: NSPredicate(format: "hasKeyboardFocus == true"), evaluatedWith: field)
        waitForExpectations(timeout: 5)
        field.typeText("The three from the summer")
        named(app, "Send").tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_agent_tell" }?["text"] as? String, "The three from the summer")
        expectation(for: NSPredicate(format: "label CONTAINS 'Working'"), evaluatedWith: state)
        waitForExpectations(timeout: 8)
        XCTAssertNotEqual(field.label, "Your answer", "nothing is asked any more")
        XCTAssertTrue(try sent("_conductor_answer").isEmpty)
    }

    /// Closed instead of answered, from its card and from its page: the job is over, and says so with a cross.
    func testAConductorWorkersOwnQuestionIsClosedWithItsJob() throws {
        for onItsPage in [false, true] {
            try call("_scene", workerAsks())
            let app = launch(["--no-push", "-activeChatID", "k0"])
            let card = conductorCard(app, "Website: Photos")
            XCTAssertTrue(card.waitForExistence(timeout: 10))
            card.buttons["More"].tap()
            let state = app.descendants(matching: .any)["conductor-job-state"].firstMatch
            if onItsPage {
                XCTAssertTrue(app.buttons["Open the job"].waitForExistence(timeout: 5))
                app.buttons["Open the job"].tap()
                XCTAssertTrue(state.waitForExistence(timeout: 5))
                named(app, "More").tap()
            }
            XCTAssertTrue(app.buttons["Close the job"].waitForExistence(timeout: 5))
            app.buttons["Close the job"].tap()
            XCTAssertEqual(try frame { $0["type"] as? String == "_agent_close" }?["agent"] as? String, "a5")
            if onItsPage {
                expectation(for: NSPredicate(format: "label CONTAINS 'Closed'"), evaluatedWith: state)
                waitForExpectations(timeout: 8)
                app.buttons["Close"].firstMatch.tap()
            }
            XCTAssertTrue(line(app, "closed", containing: "Website: Photos · Closed").waitForExistence(timeout: 8))
            XCTAssertTrue(try sent("_conductor_dismiss").isEmpty)
            app.terminate()
        }
    }

    /// Conductor's question about a job is on that job's page too, with its answers to tap.
    func testAConductorQuestionIsAnsweredOnItsJobsPage() throws {
        try call("_scene", conductorScene())
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let card = conductorCard(app, "Recipes app: Dark mode")
        XCTAssertTrue(card.waitForExistence(timeout: 10))
        card.buttons["More"].tap()
        XCTAssertTrue(app.buttons["Open the job"].waitForExistence(timeout: 5))
        app.buttons["Open the job"].tap()
        let state = app.descendants(matching: .any)["conductor-job-state"].firstMatch
        XCTAssertTrue(state.waitForExistence(timeout: 5))
        XCTAssertTrue(state.label.contains("Has a question for you"), state.label)
        shoot(app, "conductor-question-page")
        named(app, "Its own switch").tap()
        let answer = try frame { $0["type"] as? String == "_conductor_answer" }
        XCTAssertEqual(answer?["id"] as? String, "q1")
        XCTAssertEqual(answer?["text"] as? String, "Its own switch")
        expectation(for: NSPredicate(format: "label CONTAINS 'Conductor is passing your answer on'"), evaluatedWith: state)
        waitForExpectations(timeout: 8)
        XCTAssertFalse(named(app, "Its own switch").isHittable)
        XCTAssertTrue(try sent("_agent_tell").isEmpty, "Conductor passes it on")
    }

    /// A question about no job has its own first words for a title: its card says them once, under the place it is about.
    func testAConductorQuestionSaysItsWordsOnce() throws {
        let notes: [String: Any] = ["id": "question:q2", "place": "Notes", "state": "question",
                                    "text": "What should happen to notes nobody has opened in a year, and to the photos in them?"]
        let bare: [String: Any] = ["id": "question:q3", "state": "question", "text": "Is Friday still the day?"]
        try call("_scene", conductorScene(board: ["needs": [notes, bare]], cards: [notes, bare]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        for (words, name) in [("What should happen to notes nobody", "Notes"), ("Is Friday still the day?", "A question for you")] {
            let card = conductorCard(app, words)
            XCTAssertTrue(card.waitForExistence(timeout: 10), words)
            XCTAssertEqual(card.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", words)).count, 1, words)
            XCTAssertTrue(card.staticTexts[name].exists, name)
        }
        shoot(app, "conductor-questions-once")
    }

    /// The quiet line of something settled, by its mark: "closed" has a cross, "done" a tick.
    private func line(_ app: XCUIApplication, _ mark: String, containing words: String) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: "conductor-line-\(mark)")
            .matching(NSPredicate(format: "label CONTAINS %@", words)).firstMatch
    }

    /// Put aside or no longer needed, a question came to nothing: a cross, where an answered one has a tick.
    func testAConductorQuestionThatCameToNothingHasACross() throws {
        let first: [String: Any] = ["id": "question:q1", "place": "Recipes app", "agent": "a4", "state": "question", "text": "Follow the phone's setting?",
                                    "options": [["label": "Yes"], ["label": "No"]]]
        let second: [String: Any] = ["id": "question:q3", "place": "Website", "state": "question", "text": "Which photos go on the front page?"]
        let gone: [String: Any] = ["id": "question:q4", "place": "Notes", "state": "question", "text": "As a file or a link?", "settled": "No longer needed"]
        try call("_scene", conductorScene(board: ["needs": [first, second]], cards: [first, second, gone]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(line(app, "closed", containing: "No longer needed").waitForExistence(timeout: 10))
        let photos = conductorCard(app, "Which photos go on the front page?")
        photos.buttons["More"].tap()
        XCTAssertTrue(app.buttons["Close the question"].waitForExistence(timeout: 5))
        app.buttons["Close the question"].tap()
        XCTAssertTrue(line(app, "closed", containing: "Put aside").waitForExistence(timeout: 8))
        XCTAssertEqual(try frame { $0["type"] as? String == "_conductor_dismiss" }?["id"] as? String, "q3")
        named(app, "Yes").tap()
        XCTAssertTrue(line(app, "done", containing: "Answered: Yes").waitForExistence(timeout: 8))
        shoot(app, "conductor-crosses")
    }

    /// What waits in the background can be stopped or run from Activity.
    func testWhatWaitsInConductorsBackgroundIsStoppedAndRun() throws {
        try call("_scene", conductorScene(board: ["needs": [], "working": []]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(waitUntilHittable(app.buttons["conductor-strip"]))
        XCTAssertEqual(app.buttons["conductor-strip"].value as? String, "All caught up")
        app.buttons["conductor-strip"].tap()
        let morning = button(app, containing: "Sum up yesterday")
        XCTAssertTrue(waitUntilHittable(morning))
        morning.tap()
        XCTAssertTrue(app.buttons["Run it now"].waitForExistence(timeout: 5))
        app.buttons["Run it now"].tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_scheduled_run" }?["id"] as? String, "s1")
        let watch = button(app, containing: "The site is back up")
        XCTAssertTrue(waitUntilHittable(watch))
        watch.tap()
        XCTAssertTrue(app.buttons["Stop watching"].waitForExistence(timeout: 5))
        app.buttons["Stop watching"].tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_watch_delete" }?["id"] as? String, "w1")
        XCTAssertTrue(watch.waitForNonExistence(timeout: 5))
    }

    /// A reply that ends with a card shows it at once, and one put off long ago is not counted.
    func testAConductorReplyBringsItsCard() throws {
        try call("_scene", conductorScene(["history": ["k0": [["role": "user", "text": "Hello"], ["role": "assistant", "text": "Hello. What should be done?"]]]],
                                          board: ["needs": [], "working": [], "background": [], "done": []]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(text(app, containing: "What should be done?").waitForExistence(timeout: 10))
        let item: [String: Any] = ["id": "question:q9", "kind": "question", "place": "Notes", "state": "question", "mine": true, "chat": "k0",
                                   "text": "As a file or a link?", "options": [["label": "A file"], ["label": "A link"]]]
        try call("_push", ["type": "conductor", "chat": "k0", "counts": ["needs": 1, "working": 0], "needs": [item], "working": [], "background": [], "done": []])
        try call("_push", ["type": "start", "chat": "k0", "text": "Export my notes"])
        try call("_push", ["type": "delta", "chat": "k0", "text": "One question about the export."])
        // The machine has the turn, cards and all, by the time it says it is done: the app reads it again then.
        try call("_history", ["chat": "k0", "rows": [["role": "user", "text": "Export my notes"],
                                                     ["role": "assistant", "text": "One question about the export.", "cards": [item]]]])
        try call("_push", ["type": "done", "chat": "k0", "text": "One question about the export.", "error": "", "busy": false, "duration_ms": 900, "cards": [item]])
        XCTAssertTrue(conductorCard(app, "As a file or a link?").waitForExistence(timeout: 5))
        Thread.sleep(forTimeInterval: 2)
        XCTAssertTrue(conductorCard(app, "As a file or a link?").exists, "and it stays once the chat was read again")
        XCTAssertEqual(app.buttons["conductor-strip"].value as? String, "1 needs you")
    }

    /// While a job is at work its card says what it is on, and what it says on the way stands in the chat: together, each
    /// once, after the reply it came during, older lines folded. At the end the card says how it went.
    func testAConductorJobSaysHowItGoes() throws {
        let now = Date().timeIntervalSince1970
        let job: [String: Any] = ["id": "job:k0/a2", "place": "Notes", "title": "Faster search", "state": "working", "began": now - 370, "since": now - 370,
                                  "line": "Reading how the search works now"]
        let board: [String: Any] = ["needs": [], "working": [job], "background": [], "done": [], "updates": "points"]
        func going(_ part: String, _ change: [String: Any]) -> [String: Any] {
            board.merging(["type": "conductor", "chat": "k0", "working": []]) { $1 }.merging([part: [job.merging(change) { $1 }]]) { $1 }
        }
        func says(_ text: String, _ ago: Double, kind: String = "point", of other: [String: Any] = [:]) throws {
            let update: [String: Any] = ["agent": "a2", "place": "Notes", "title": "Faster search", "text": text, "at": (now - ago).rounded(), "kind": kind]
            try call("_push", ["type": "note", "chat": "k0", "update": update.merging(other) { $1 }])
        }
        try call("_scene", conductorScene(["history": ["k0": [
            ["role": "user", "text": "Make the search in my notes app faster"],
            ["role": "assistant", "text": "On it. One agent is looking into the search.", "cards": [job.merging(["started": now - 370]) { $1 }]]]]], board: board))
        var app = launch(["--no-push", "-activeChatID", "k0"])
        let card = app.buttons["conductor-under-way"].firstMatch
        XCTAssertTrue(card.waitForExistence(timeout: 10))
        for part in ["Notes", "Faster search", "for 6 minutes", "Reading how the search works now"] { XCTAssertTrue(card.label.contains(part), card.label) }

        try says("Found the cause: every letter typed searched all the notes again.", 200)
        let news = app.buttons.matching(identifier: "job-news")
        XCTAssertTrue(news.firstMatch.waitForExistence(timeout: 5))
        try says("The new search is in. Now its tests.", 120)
        func heard(_ text: String) { expectation(for: NSPredicate(format: "label CONTAINS %@", text), evaluatedWith: news.firstMatch) ; waitForExpectations(timeout: 5) }
        heard("Now its tests.")
        XCTAssertEqual(news.count, 1, "one after the other is one message")
        XCTAssertEqual(news.firstMatch.label.components(separatedBy: "Faster search").count, 2, "its name is there once: \(news.firstMatch.label)")
        try call("_push", going("working", ["line": "Running the tests"]))
        expectation(for: NSPredicate(format: "label CONTAINS 'Running the tests'"), evaluatedWith: card)
        waitForExpectations(timeout: 5)
        shoot(app, "job-news")

        // Conductor is free to talk meanwhile, and what comes during its reply stands after it.
        try call("_push", ["type": "start", "chat": "k0", "text": "What's the capital of Peru?"])
        try call("_push", ["type": "delta", "chat": "k0", "text": "Lima."])
        XCTAssertTrue(text(app, containing: "Lima.").waitForExistence(timeout: 5))
        try says("2 of the 40 tests failed, so it looks at those first.", 60)
        XCTAssertTrue(news.element(boundBy: 1).waitForExistence(timeout: 5))
        try call("_history", ["chat": "k0", "rows": [["role": "user", "text": "What's the capital of Peru?"], ["role": "assistant", "text": "Lima."]]])
        try call("_push", ["type": "done", "chat": "k0", "text": "Lima.", "error": "", "busy": false, "duration_ms": 900])
        Thread.sleep(forTimeInterval: 2)   // the chat was read again
        XCTAssertEqual(news.count, 2, "each is there once")
        XCTAssertGreaterThan(news.element(boundBy: 1).frame.minY, text(app, containing: "Lima.").frame.maxY)

        // Many of them fold, and each job has its own under its name.
        try says("Both failed on notes without a title. Fixed.", 50)
        try says("The footer stands, in three plain columns.", 40, of: ["agent": "a5", "place": "Website", "title": "New footer"])
        try says("Running all the tests once more", 30, kind: "step")
        try says("Its plan has usage again, so it goes on", 20, kind: "wait")
        try says("All 42 tests pass, and a search takes a tenth of a second.", 10)
        let earlier = app.buttons["job-news-earlier"]
        XCTAssertTrue(earlier.waitForExistence(timeout: 5))
        XCTAssertEqual(earlier.label, "2 earlier")
        shoot(app, "job-news-folded")
        earlier.tap()
        expectation(for: NSPredicate(format: "label CONTAINS '2 of the 40 tests failed'"), evaluatedWith: news.element(boundBy: 1))
        waitForExpectations(timeout: 5)

        XCTAssertEqual(news.count, 4, "three in the last message: one job, the other, and the first again")

        // A tap opens the job.
        news.element(boundBy: 1).tap()
        XCTAssertTrue(app.descendants(matching: .any)["conductor-job-state"].firstMatch.waitForExistence(timeout: 5))
        app.buttons["Close"].firstMatch.tap()

        // Over: the card says how it went. Merging it is for the card of the reply that reports on it.
        try call("_push", going("needs", ["state": "merge", "line": "It searches as you type now.", "at": now - 10]))
        let over = app.buttons.matching(identifier: "conductor-line-done").firstMatch
        XCTAssertTrue(over.waitForExistence(timeout: 5))
        expectation(for: NSPredicate(format: "label CONTAINS 'Finished after 6 minutes'"), evaluatedWith: over)
        waitForExpectations(timeout: 5)
        XCTAssertFalse(app.buttons["Merge"].exists)
        let report: [String: Any] = job.merging(["state": "merge", "line": "It searches as you type now.", "at": now - 10, "files": ["n": 2, "added": 40, "removed": 12]]) { $1 }
        try call("_history", ["chat": "k0", "rows": [["role": "assistant", "text": "The search is fast now.", "cards": [report]]]])
        app.terminate()

        app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(conductorCard(app, "Notes: Faster search").waitForExistence(timeout: 10))
        XCTAssertEqual(app.buttons.matching(identifier: "job-news").count, 3, "the chat's history has them the same way, folded")
        XCTAssertTrue(app.buttons.matching(identifier: "conductor-line-done").firstMatch.label.contains("Finished after 6 minutes"))
        XCTAssertTrue(app.buttons["Merge"].exists)
        shoot(app, "job-news-after")
        app.swipeDown()
        shoot(app, "job-news-over")
    }

    /// What a job says comes into view while the end of the chat is in sight, and doesn't move a chat that is being read
    /// further up.
    func testWhatAJobSaysLeavesAReaderWhereTheyAre() throws {
        let rows = (1...14).flatMap { i in [["role": "user", "text": "Question \(i)"], ["role": "assistant", "text": "Answer \(i).\n\nWith a second line to it."]] }
        try call("_scene", conductorScene(["history": ["k0": rows]], board: ["needs": [], "background": [], "done": [], "updates": "points"]))
        func says(_ text: String) throws {
            try call("_push", ["type": "note", "chat": "k0", "update": ["agent": "a2", "place": "Notes", "title": "Faster search", "text": text]])
        }
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(text(app, containing: "Answer 14.").waitForExistence(timeout: 10))
        Thread.sleep(forTimeInterval: 4)   // let go of the bottom by now
        let news = app.buttons["job-news"].firstMatch, composer = app.textViews["messageInput"]
        for i in 1...4 {
            try says("Turning point number \(i) of this job, with words enough for a second line.")
            expectation(for: NSPredicate(format: "label CONTAINS 'number \(i) '"), evaluatedWith: news)
            waitForExpectations(timeout: 5)
            Thread.sleep(forTimeInterval: 0.6)
            XCTAssertLessThan(news.frame.maxY, composer.frame.minY, "number \(i) is in view")
        }
        shoot(app, "job-news-end")
        app.swipeDown()
        Thread.sleep(forTimeInterval: 1.5)
        let here = onScreen(app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Answer'")))
        let words = here.label, y = here.frame.minY
        try says("One more, while an earlier answer is being read.")
        Thread.sleep(forTimeInterval: 1.5)
        XCTAssertEqual(app.staticTexts[words].firstMatch.frame.minY, y, accuracy: 1, "the page stays")
        XCTAssertTrue(app.buttons["Jump to latest"].exists)
    }

    /// Joining in the middle of a reply: what a job said during it is under it, and not above the question.
    func testWhatAJobSaidDuringAReplyStandsUnderIt() throws {
        try call("_scene", conductorScene(["history": ["k0": [["role": "user", "text": "Hello"], ["role": "assistant", "text": "Hello."]]]],
                                          board: ["needs": [], "background": [], "done": [], "updates": "points"]))
        try call("_push", ["type": "start", "chat": "k0", "text": "What's the capital of Peru?"])   // (to nobody yet)
        try call("_push", ["type": "note", "chat": "k0", "update": ["agent": "a2", "place": "Notes", "title": "Faster search", "text": "Found the cause."]])
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(text(app, containing: "Hello.").waitForExistence(timeout: 10))
        let chat: [String: Any] = ["type": "chat", "chat": "k0", "title": "Conductor", "conductor": true, "pinned": true, "history_id": "h1", "busy": true,
                                   "user_text": "What's the capital of Peru?", "partial": "Let me think."]
        try call("_push", chat)
        let reply = text(app, containing: "Let me think."), news = app.buttons.matching(identifier: "job-news")
        XCTAssertTrue(reply.waitForExistence(timeout: 5))
        Thread.sleep(forTimeInterval: 2)
        XCTAssertEqual(news.count, 1)
        XCTAssertGreaterThan(news.firstMatch.frame.minY, reply.frame.maxY)
    }

    /// How much of it there is, is picked in Settings. One from before that has nothing to pick.
    func testHowMuchJobsSayIsPickedInSettings() throws {
        try call("_scene", conductorScene(["refuse": ["updates": "the settings file can't be written"]], board: ["updates": "points"]))
        var app = launch(["--no-push", "-savedConnections", "<5b5d>", "--open", "settings"])
        let row = app.buttons["job-updates"]
        reach(app, row, timeout: 20)
        XCTAssertTrue(row.label.contains("Turning points"), row.label)
        shoot(app, "job-updates-settings")
        row.tap()
        let all = app.buttons["job-updates-all"], points = app.buttons["job-updates-points"]
        XCTAssertTrue(waitUntilHittable(all))
        XCTAssertTrue(points.isSelected)
        all.tap()
        XCTAssertTrue(text(app, containing: "The settings file can't be written.").waitForExistence(timeout: 5))
        XCTAssertTrue(points.isSelected, "refused, it is as it was")
        all.tap()
        expectation(for: NSPredicate(format: "isSelected == true"), evaluatedWith: all)
        waitForExpectations(timeout: 5)
        XCTAssertEqual(try sent("_conductor_updates").compactMap { $0["level"] as? String }, ["all", "all"])
        Thread.sleep(forTimeInterval: 1.5)   // the computer's own list says so by now
        XCTAssertTrue(all.isSelected)
        XCTAssertFalse(text(app, containing: "can't be written").exists)
        shoot(app, "job-updates-page")
        app.terminate()

        try call("_scene", conductorScene())
        app = launch(["--no-push", "-savedConnections", "<5b5d>", "--open", "settings"])
        reach(app, setting(app, "Notifications"), timeout: 20)
        XCTAssertFalse(app.buttons["job-updates"].exists)
    }

    /// Before anything was said it says what it is for, and an example goes into the composer.
    func testConductorsFirstOpen() throws {
        try call("_scene", conductorScene(["history": ["k0": []]], board: ["needs": [], "working": [], "background": [], "done": []]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(app.staticTexts["One chat to run the rest"].waitForExistence(timeout: 10))
        let example = button(app, containing: "Look over Website")
        XCTAssertTrue(example.waitForExistence(timeout: 5), "with the name of a project it knows")
        shoot(app, "conductor-first")
        XCTAssertFalse(app.buttons["conductor-strip"].exists)
        button(app, containing: "Tell me when my site is back up").tap()
        let input = app.textViews["messageInput"]
        expectation(for: NSPredicate(format: "value CONTAINS 'Tell me when my site is back up'"), evaluatedWith: input)
        waitForExpectations(timeout: 5)
        XCTAssertTrue(try sent("message").isEmpty, "nothing is sent until you do")
        app.buttons["Send"].firstMatch.tap()   // (left there, it would be this chat's draft in the next test)
        XCTAssertNotNil(try frame { $0["type"] as? String == "message" && ($0["text"] as? String ?? "").hasPrefix("Tell me when my site is back up") })
    }

    /// A notification's link opens Conductor's chat, and Settings has a switch for its kind.
    func testConductorsNotificationsHaveASwitchAndOpenItsChat() throws {
        try call("_scene", conductorScene())
        var app = launch(["--no-push", "-activeChatID", "c2"])
        XCTAssertTrue(text(app, containing: "Three plain columns.").waitForExistence(timeout: 10))
        app.open(URL(string: "vision://chat/k0")!)
        XCTAssertTrue(app.buttons["conductor-strip"].waitForExistence(timeout: 10))
        app.terminate()
        app = launch(["--no-push", "--open", "notifications"])
        let toggle = app.switches.matching(NSPredicate(format: "label CONTAINS 'Conductor'")).firstMatch
        XCTAssertTrue(toggle.waitForExistence(timeout: 10))
    }

    /// Two computers, each with a Conductor: each is a row on top that says whose it is, never a chat in the list, and a tap
    /// opens it on its own computer.
    func testEachComputersConductorIsTheRowOfItsOwn() throws {
        let mac = try secondComputer()
        try call("_scene", conductorScene(["name": "PC", "machine": "aaaa1111"]))
        try call("_scene", conductorScene(["name": "Mac mini", "machine": "bbbb2222", "agents": [:],
                                           "chats": [["chat": "k9", "title": "Conductor", "conductor": true, "pinned": true, "busy": false, "history_id": "m0"],
                                                     ["chat": "m1", "title": "Garden plan", "busy": false, "history_id": "m1", "updated": 3]],
                                           "history": ["k9": [], "m1": [["role": "user", "text": "Plan it"], ["role": "assistant", "text": "Beans at the back."]]],
                                           "conductor": ["chat": "k9", "working": [["id": "job:k9/z1", "title": "Seeds", "state": "working"]]]]), on: mac)
        let app = launch(["--no-push", "-activeChatID", "c2"] + alsoPaired(mac))
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.buttons["Chats"].tap()
        let there = button(app, containing: "Garden plan")
        XCTAssertTrue(there.waitForExistence(timeout: 15), "the Mac's chats are listed")
        let rows = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Conductor'"))
        XCTAssertEqual(rows.count, 2, "and its Conductor, once")
        XCTAssertTrue(app.buttons["conductor-row"].label.contains("PC"), "each says whose it is: \(app.buttons["conductor-row"].label)")
        let other = app.buttons["conductor-row-Mac mini"]
        XCTAssertTrue(other.label.contains("Mac mini") && other.label.contains("1 working"), other.label)
        shoot(app, "conductor-one-each")
        there.tap()
        XCTAssertTrue(text(app, containing: "Beans at the back.").waitForExistence(timeout: 15))
        app.buttons["Chats"].tap()
        expectation(for: NSPredicate(format: "label CONTAINS 'Mac mini' AND label CONTAINS '1 working'"), evaluatedWith: app.buttons["conductor-row"])
        waitForExpectations(timeout: 10)
        let pcs = app.buttons["conductor-row-PC"]
        XCTAssertTrue(waitUntilHittable(pcs, timeout: 25), "the PC's is the other one now")
        XCTAssertEqual(rows.count, 2)
        pcs.tap()
        XCTAssertTrue(text(app, containing: "The login bug is fixed and ready.").waitForExistence(timeout: 15), "its chat, on the PC")
    }

    /// The Mac mini paired beside the computer in use, and no other an earlier test may have left (`<5b5d>` is an empty list).
    private func alsoPaired(_ mac: URL) -> [String] {
        ["-savedConnections", "<5b5d>", "--also-pair", "{\"url\": \"\(mac.absoluteString)\", \"token\": \"fake\", \"name\": \"Mac mini\"}"]
    }

    private let pc: [String: Any] = ["machine": "aaaa1111", "computer": "PC"]
    private let mini: [String: Any] = ["machine": "bbbb2222", "computer": "Mac mini"]

    /// The two fakes as computers of one Conductor, which lives on the PC: the scene of the PC, or of the Mac mini.
    private func sharedScene(onMac: Bool = false, pcOnline: Bool = true, macOnline: Bool = true, _ changes: [String: Any] = [:],
                             board: [String: Any] = [:], cards: [[String: Any]]? = nil) -> [String: Any] {
        let home: [String: Any] = ["machine": "aaaa1111", "name": "PC", "here": !onMac, "online": pcOnline]
        let computers: [[String: Any]] = [
            ["machine": "aaaa1111", "name": "PC", "home": true, "online": pcOnline, "trouble": pcOnline ? "" : "PC can't be reached right now.", "places": 2],
            ["machine": "bbbb2222", "name": "Mac mini", "home": false, "online": macOnline,
             "trouble": macOnline ? "" : "Mac mini can't be reached right now.", "places": 1],
        ]
        let named: [String: Any] = ["name": onMac ? "Mac mini" : "PC", "machine": onMac ? "bbbb2222" : "aaaa1111"]
        let shared: [String: Any] = ["home": home, "computers": computers]
        return conductorScene(named.merging(changes) { $1 }, board: shared.merging(board) { $1 }, cards: cards)
    }

    /// A Conductor that works on its own computer only and could be linked to others.
    private func aloneScene(_ name: String, _ machine: String, _ changes: [String: Any] = [:]) -> [String: Any] {
        let home: [String: Any] = ["machine": machine, "name": name, "here": true, "online": true]
        let named: [String: Any] = ["name": name, "machine": machine]
        return conductorScene(named.merging(changes) { $1 }, board: ["home": home, "computers": []])
    }

    // MARK: - several computers

    /// The PC and the Mac mini, each with a chat and settings of its own.
    private func twoComputers(_ mac: URL, pc more: [String: Any] = [:], mac its: [String: Any] = [:]) throws {
        let rules: [String: Any] = ["allow": ["Bash(git push:*)"], "ask": [], "deny": [], "builtin": [], "scouts": []]
        let status: [String: Any] = ["rows": [["label": "Voice", "value": "bella · on the GPU", "state": "ready"],
                                              ["label": "Speech recognition", "value": "large-v3-turbo", "state": "ready"]], "problems": []]
        func voices(_ one: String) -> [String: Any] { ["voice": one, "voices": [["id": "bella", "note": "designed"], ["id": "heart", "note": "designed"]]] }
        let now = Date().timeIntervalSince1970
        let first: [String: Any] = [
            "chats": [["chat": "c1", "title": "Groceries", "model": "Opus 5.5", "effort": "high", "busy": false, "history_id": "h1", "updated": now - 300]],
            "history": ["c1": [["role": "user", "text": "What's left?"], ["role": "assistant", "text": "Oats and milk."]]],
            "name": "PC", "machine": "aaaa1111", "kind": "desktop", "voice_on": true, "voice_warm": true, "voices": voices("bella"), "status": status,
            "permissions": rules, "vision_memory": ["": ["about": "", "facts": ["- 2026-10-01: Likes tea"]]]]
        let second: [String: Any] = [
            "chats": [["chat": "m1", "title": "Garden plan", "model": "Sonnet 5.5", "effort": "high", "busy": false, "history_id": "m1", "updated": now - 7200]],
            "history": ["m1": [["role": "user", "text": "Plan it"], ["role": "assistant", "text": "Beans at the back."]]],
            "name": "Mac mini", "machine": "bbbb2222", "kind": "desktop", "version": "0.9.31", "voice_on": true, "voice_warm": true, "voices": voices("heart"), "status": status,
            "vision_memory": ["": ["about": "", "facts": ["- 2026-10-01: Grows beans", "- 2026-10-02: Waters at seven"]]]]
        try call("_scene", first.merging(more) { $1 })
        try call("_scene", second.merging(its) { $1 }, on: mac)
    }

    private func frame(on other: URL, timeout: TimeInterval = 8, where match: ([String: Any]) -> Bool) throws -> [String: Any]? {
        let mine = base
        base = other
        defer { base = mine }
        return try frame(timeout: timeout, where: match)
    }

    /// Settings lists every computer. One's page shows and changes what is on that one, and the app stays where it was.
    func testAComputersSettingsAreChangedWithoutGoingThere() throws {
        let mac = try secondComputer()
        try twoComputers(mac)
        let app = launch(["--no-push", "-activeChatID", "c1", "--open", "settings"] + alsoPaired(mac))
        let row = app.buttons["computer-Mac mini"]
        XCTAssertTrue(waitUntilHittable(row))
        expectation(for: NSPredicate(format: "label CONTAINS 'Opus 5.5 High · voice on' AND label CONTAINS 'Online'"), evaluatedWith: row)
        waitForExpectations(timeout: 15)
        XCTAssertTrue(app.buttons["computer-PC"].exists)
        shoot(app, "settings-computers")
        row.tap()
        let standing = app.descendants(matching: .any)["computer-standing"].firstMatch
        XCTAssertTrue(standing.waitForExistence(timeout: 5))
        XCTAssertTrue(standing.label.contains("Online") && standing.label.contains("0.9.31"), standing.label)
        XCTAssertTrue(app.buttons["default-model"].waitForExistence(timeout: 10))
        shoot(app, "settings-computer")
        let voice = reach(app, app.switches["voiceSwitch"])
        XCTAssertTrue(app.buttons["speaks-as"].label.contains("Heart"), "the Mac's own voice: \(app.buttons["speaks-as"].label)")
        voice.switches.firstMatch.exists ? voice.switches.firstMatch.tap() : voice.tap()
        XCTAssertEqual(try frame(on: mac) { $0["type"] as? String == "_voice_power" }?["on"] as? Bool, false)
        XCTAssertTrue(app.buttons["speaks-as"].waitForNonExistence(timeout: 5))
        let memory = reach(app, setting(app, "Memory"))
        XCTAssertTrue(memory.label.contains("2"), memory.label)
        memory.tap()
        let profile = onScreen(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Profile'")))
        XCTAssertTrue(profile.waitForExistence(timeout: 5))
        profile.tap()
        XCTAssertTrue(text(app, containing: "Waters at seven").waitForExistence(timeout: 5), "the Mac's memory")
        XCTAssertTrue(try sent("_voice_power").isEmpty, "the PC heard nothing of it")
        app.navigationBars["Profile"].buttons.firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Memory"].waitForExistence(timeout: 5))
        app.navigationBars["Memory"].buttons.firstMatch.tap()
        XCTAssertTrue(waitUntilHittable(app.buttons["Done"].firstMatch))
        app.buttons["Done"].firstMatch.tap()
        XCTAssertTrue(text(app, containing: "Oats and milk.").waitForExistence(timeout: 5), "still on the PC's chat")
    }

    /// The search goes through every computer, and what it finds is changed right there.
    func testSettingsAreSearchedOnEveryComputer() throws {
        let mac = try secondComputer()
        try twoComputers(mac)
        let app = launch(["--no-push", "--open", "settings"] + alsoPaired(mac))
        let row = app.buttons["computer-Mac mini"]
        expectation(for: NSPredicate(format: "label CONTAINS 'voice on'"), evaluatedWith: row)
        waitForExpectations(timeout: 15)
        let field = onScreen(app.searchFields)
        field.tap()
        field.typeText("voice")
        let switches = app.switches.matching(identifier: "voiceSwitch")
        expectation(for: NSPredicate(format: "count == 2"), evaluatedWith: switches)
        waitForExpectations(timeout: 10)
        shoot(app, "settings-search")
        field.typeText(" mac")
        expectation(for: NSPredicate(format: "count == 1"), evaluatedWith: switches)
        waitForExpectations(timeout: 5)
        let only = switches.firstMatch
        only.switches.firstMatch.exists ? only.switches.firstMatch.tap() : only.tap()
        XCTAssertEqual(try frame(on: mac) { $0["type"] as? String == "_voice_power" }?["on"] as? Bool, false)
        field.clearText()
        field.typeText("zzz")
        XCTAssertTrue(text(app, containing: "No Results").waitForExistence(timeout: 5))
    }

    /// The line of computers on top of the chats: a tap opens that one's settings. One that goes off keeps its chats, greyed;
    /// one of them opened says so, and comes up by itself once that computer is back.
    func testAChatOnAComputerThatIsOffOpensWhenItIsBack() throws {
        let mac = try secondComputer()
        try twoComputers(mac)
        let app = launch(["--no-push", "-activeChatID", "c1"] + alsoPaired(mac))
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.buttons["Chats"].tap()
        let chip = app.buttons["computer-chip-Mac mini"]
        XCTAssertTrue(chip.waitForExistence(timeout: 10))
        expectation(for: NSPredicate(format: "label == 'Mac mini, Online'"), evaluatedWith: chip)
        waitForExpectations(timeout: 15)
        shoot(app, "drawer-computers")
        try call("_off", ["off": true], on: mac)
        expectation(for: NSPredicate(format: "label == 'Mac mini, Offline'"), evaluatedWith: chip)
        waitForExpectations(timeout: 40)
        let row = button(app, containing: "Garden plan")
        XCTAssertTrue(row.label.contains("Mac mini is offline"), row.label)
        shoot(app, "drawer-offline")

        chip.tap()
        XCTAssertTrue(app.descendants(matching: .any)["computer-standing"].firstMatch.waitForExistence(timeout: 5), "its page, without Settings before it")
        XCTAssertTrue(element(app, containing: "last seen today at").waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["try-again"].exists)
        XCTAssertFalse(app.buttons["default-model"].exists, "nothing to set while it is off")
        shoot(app, "settings-offline")
        app.buttons["Done"].firstMatch.tap()

        XCTAssertTrue(waitUntilHittable(row))
        row.tap()
        let title = app.staticTexts["away-title"]
        XCTAssertTrue(title.waitForExistence(timeout: 5))
        XCTAssertEqual(title.label, "Mac mini is offline")
        XCTAssertTrue(text(app, containing: "This chat lives on Mac mini").exists)
        XCTAssertEqual(app.buttons["away-new-chat"].label, "New chat on PC")
        Thread.sleep(forTimeInterval: 1)
        shoot(app, "chat-offline")
        app.buttons["away-try-again"].tap()
        XCTAssertTrue(title.exists, "still off")
        try call("_off", ["off": false], on: mac)
        XCTAssertTrue(text(app, containing: "Beans at the back.").waitForExistence(timeout: 20), "by itself")
        XCTAssertFalse(title.exists)
    }

    /// From that page a new chat starts on a computer that is on.
    func testANewChatStartsOnTheComputerThatIsOn() throws {
        let mac = try secondComputer()
        try twoComputers(mac)
        let app = launch(["--no-push", "-activeChatID", "c1"] + alsoPaired(mac))
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        app.buttons["Chats"].tap()
        let chip = app.buttons["computer-chip-PC"]
        expectation(for: NSPredicate(format: "label == 'Mac mini, Online'"), evaluatedWith: app.buttons["computer-chip-Mac mini"])
        waitForExpectations(timeout: 15)
        try call("_off", ["off": true])   // the one in use
        expectation(for: NSPredicate(format: "label == 'PC, Offline'"), evaluatedWith: chip)
        waitForExpectations(timeout: 40)
        XCTAssertTrue(button(app, containing: "Groceries").label.contains("PC is offline"))
        shoot(app, "drawer-in-use-off")
        app.buttons["New chat"].firstMatch.tap()
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'On Mac mini'")).firstMatch.waitForExistence(timeout: 10), "a draft there")
        XCTAssertFalse(app.staticTexts["away-title"].exists)
        let input = app.textViews["messageInput"]
        XCTAssertTrue(waitUntilHittable(input), "nothing is left over it")
        input.tap()
        input.typeText("Water the beans")
        app.buttons["Send"].firstMatch.tap()
        XCTAssertNotNil(try frame(on: mac) { $0["type"] as? String == "new" }, "begun on the Mac")
    }

    /// What this iPhone keeps of a computer: its name and how it is reached, and it can be let go.
    func testAComputerIsRenamedAndRemoved() throws {
        let mac = try secondComputer()
        try twoComputers(mac)
        let app = launch(["--no-push", "--open", "settings"] + alsoPaired(mac))
        let row = app.buttons["computer-Mac mini"]
        XCTAssertTrue(waitUntilHittable(row))
        row.tap()
        reach(app, app.buttons["computer-name"], timeout: 15).tap()
        let name = app.alerts.textFields.firstMatch
        XCTAssertTrue(name.waitForExistence(timeout: 5))
        name.clearText()
        name.typeText("Garden Mac")
        app.alerts.buttons["Save"].tap()
        expectation(for: NSPredicate(format: "label CONTAINS 'Garden Mac'"), evaluatedWith: app.buttons["computer-name"])
        waitForExpectations(timeout: 5)
        app.buttons["computer-addresses"].tap()
        let address = app.textFields["address"]
        XCTAssertTrue(address.waitForExistence(timeout: 5))
        XCTAssertEqual(address.value as? String, mac.absoluteString)
        XCTAssertFalse(app.buttons["Save"].isEnabled, "nothing changed")
        shoot(app, "settings-addresses")
        address.tap()
        address.clearText()
        address.typeText(base.absoluteString)
        app.buttons["Save"].tap()
        XCTAssertTrue(text(app, containing: "PC").waitForExistence(timeout: 5), "that address is another computer's")
        XCTAssertTrue(app.navigationBars["Addresses"].exists)
        app.navigationBars["Addresses"].buttons.firstMatch.tap()
        reach(app, app.buttons["Remove from this iPhone"]).tap()
        app.alerts.buttons["Remove"].tap()
        XCTAssertTrue(app.buttons["computer-PC"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["computer-Garden Mac"].exists)
        XCTAssertTrue(app.buttons["default-model"].waitForExistence(timeout: 10), "one left: its settings are right here")
        shoot(app, "settings-one")
    }

    /// Coming up gathers what is set on every computer that is on, says which has it, and sets something new on the one picked.
    func testComingUpHasEveryComputers() throws {
        let mac = try secondComputer()
        func task(_ id: String, _ words: String, _ hours: Double) -> [String: Any] {
            ["id": id, "title": words, "prompt": words, "kind": "reminder", "repeat": "once", "time": "09:00", "enabled": true,
             "next_run": Date().timeIntervalSince1970 + hours * 3600]
        }
        try twoComputers(mac, pc: ["scheduled": [task("t1", "Call the dentist", 5)]], mac: ["scheduled": [task("t1", "Water the beans", 2)]])
        let app = launch(["--no-push", "--open", "settings"] + alsoPaired(mac))
        let row = reach(app, app.buttons["coming-up"], timeout: 15)
        expectation(for: NSPredicate(format: "label CONTAINS '2'"), evaluatedWith: row)
        waitForExpectations(timeout: 10)
        row.tap()
        let beans = text(app, containing: "Water the beans"), dentist = text(app, containing: "Call the dentist")
        XCTAssertTrue(beans.waitForExistence(timeout: 10))
        XCTAssertTrue(dentist.exists)
        XCTAssertLessThan(beans.frame.minY, dentist.frame.minY, "the next one first")
        XCTAssertTrue(text(app, containing: "· Mac mini").exists)
        shoot(app, "coming-up")
        app.navigationBars["Coming up"].buttons["New reminder"].tap()
        let prompt = app.descendants(matching: .any).matching(identifier: "scheduled-prompt").firstMatch
        XCTAssertTrue(prompt.waitForExistence(timeout: 5))
        prompt.tap()
        prompt.typeText("Pick the beans")
        app.buttons["scheduled-computer"].tap()
        onScreen(app.buttons.matching(NSPredicate(format: "label == 'Mac mini'"))).tap()
        app.buttons["Save"].tap()
        XCTAssertEqual(try frame(on: mac) { $0["type"] as? String == "_scheduled_save" }?["prompt"] as? String, "Pick the beans")
        XCTAssertTrue(try sent("_scheduled_save").isEmpty)
        XCTAssertTrue(text(app, containing: "Pick the beans").waitForExistence(timeout: 5))
    }

    /// One Conductor for two computers: its row belongs to neither, its lists say whose a thing is, and the chat of a job on
    /// the other computer opens there, where the same Conductor is. A computer the app isn't paired with is named.
    func testOneConductorNamesTheComputersAndOpensTheirChats() throws {
        let mac = try secondComputer()
        let now = Date().timeIntervalSince1970
        let merge: [String: Any] = ["id": "job:k0/a1", "place": "Website", "title": "Login bug", "state": "merge", "at": now - 60,
                                    "line": "The form was sent twice."]
        let watering: [String: Any] = ["id": "job:m1/b1", "place": "Garden", "title": "Watering plan", "state": "working", "began": now - 60,
                                       "line": "Reading the notes", "chat_title": "Garden plan"]
        let sorting: [String: Any] = ["id": "job:s1/c1", "place": "Photos", "title": "Sort by year", "state": "working", "began": now - 90,
                                      "line": "Reading the folders", "chat_title": "Photo library", "machine": "cccc3333", "computer": "Studio"]
        let board: [String: Any] = ["needs": [merge.merging(pc) { $1 }], "working": [watering.merging(mini) { $1 }, sorting], "background": [], "done": []]
        try call("_scene", sharedScene(board: board, cards: [merge.merging(pc) { $1 }]))
        let garden: [String: Any] = [
            "chats": [["chat": "k0", "title": "Conductor", "conductor": true, "pinned": true, "busy": false, "history_id": "h0"],
                      ["chat": "m1", "title": "Garden plan", "busy": false, "history_id": "m1", "updated": 3]],
            "history": ["k0": [["role": "user", "text": "How is the garden?"], ["role": "assistant", "text": "The watering plan is on its way."]],
                        "m1": [["role": "user", "text": "Plan it"], ["role": "assistant", "text": "Beans at the back."]]],
            "agents": [:],
        ]
        try call("_scene", sharedScene(onMac: true, garden, board: board), on: mac)
        let app = launch(["--no-push", "-activeChatID", "k0"] + alsoPaired(mac))
        XCTAssertTrue(conductorCard(app, "Website · PC: Login bug").waitForExistence(timeout: 10), "a card says whose it is")
        let strip = app.buttons["conductor-strip"]
        XCTAssertTrue(waitUntilHittable(strip))
        strip.tap()
        let there = inSight(app, containing: "Watering plan")
        XCTAssertTrue(there.label.contains("Garden · Mac mini"), "so does a row: \(there.label)")
        XCTAssertFalse(app.descendants(matching: .any)["conductor-offer"].exists, "they are linked already")
        shoot(app, "conductor-two-computers")

        inSight(app, containing: "Sort by year").tap()
        let told = text(app, containing: "That chat is on Studio. Add Studio in Settings to open it here.")
        XCTAssertTrue(told.waitForExistence(timeout: 5))
        let clear = expectation(for: NSPredicate { _, _ in told.exists && told.frame.minY >= strip.frame.maxY }, evaluatedWith: nil)
        XCTAssertEqual(XCTWaiter.wait(for: [clear], timeout: 2.5), .completed, "under the top bar, not on the clock")
        XCTAssertTrue(app.navigationBars["Activity"].waitForNonExistence(timeout: 5))

        XCTAssertTrue(waitUntilHittable(strip))
        strip.tap()
        inSight(app, containing: "Watering plan").tap()
        XCTAssertTrue(text(app, containing: "Beans at the back.").waitForExistence(timeout: 15), "on the Mac, with that chat open")
        app.buttons["Chats"].tap()
        let row = app.buttons["conductor-row"]
        XCTAssertTrue(waitUntilHittable(row))
        XCTAssertEqual(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Conductor'")).count, 1, "the same one, not a second")
        XCTAssertFalse(row.label.contains("Mac mini") || row.label.contains("PC"), "which is no computer's own: \(row.label)")
        row.tap()
        XCTAssertTrue(text(app, containing: "The watering plan is on its way.").waitForExistence(timeout: 10), "its chat, read from the Mac")
    }

    /// The app goes to the other computer with Conductor on screen: it stays there. Let go, that computer has a Conductor of
    /// its own again, which takes its place on screen.
    func testConductorStaysOnScreenAsTheAppChangesComputers() throws {
        let mac = try secondComputer()
        try call("_scene", sharedScene())
        try call("_scene", sharedScene(onMac: true), on: mac)
        let app = launch(["--no-push", "-activeChatID", "k0"] + alsoPaired(mac))
        XCTAssertTrue(waitUntilHittable(app.buttons["conductor-strip"]))
        app.terminate()
        // The Mac is the one in use from the start of the next launch, as it is once a chat of its has been opened.
        let again = ["-savedConnections", "<5b5d>", "--also-pair", "{\"url\": \"\(base.absoluteString)\", \"token\": \"fake\", \"name\": \"PC\"}"]
        let mine = base
        base = mac
        app.launchArguments = ["-serverURL", mac.absoluteString, "--no-push", "-activeChatID", "k0"] + again
        app.launch()
        base = mine
        XCTAssertTrue(waitUntilHittable(app.buttons["conductor-strip"]), "still on Conductor")
        XCTAssertTrue(text(app, containing: "The login bug is fixed and ready.").exists)

        // As the real one does it: the list names another chat first, then everything is told anew.
        let own: [String: Any] = ["type": "conductor", "chat": "k9", "home": ["machine": "bbbb2222", "name": "Mac mini", "here": true, "online": true],
                                  "computers": [], "needs": [], "working": [], "background": [], "done": []]
        try call("_push", own, on: mac)
        let changes: [String: Any] = ["chats": [["chat": "k9", "title": "Conductor", "conductor": true, "pinned": true, "busy": false, "history_id": "m9"]],
                                      "history": ["k9": [["role": "user", "text": "Hello again"], ["role": "assistant", "text": "Back on the Mac alone."]]], "agents": [:]]
        var alone = aloneScene("Mac mini", "bbbb2222", changes)
        alone["conductor"] = own
        try call("_scene", alone, on: mac)
        try call("_push", ["type": "hello"], on: mac)
        XCTAssertTrue(text(app, containing: "Back on the Mac alone.").waitForExistence(timeout: 10), "its own Conductor, where the other was")
        app.buttons["Chats"].tap()
        XCTAssertTrue(waitUntilHittable(app.buttons["conductor-row"]))
        XCTAssertTrue(app.buttons["conductor-row"].label.contains("Mac mini"), app.buttons["conductor-row"].label)
        XCTAssertTrue(app.buttons["conductor-row-PC"].waitForExistence(timeout: 10), "and the PC's, which is another one now")
        XCTAssertEqual(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Conductor'")).count, 2)
    }

    /// From the offer in Activity: what it means is said before anything is sent, a computer that is too old or won't yet
    /// says so and can be tried again, and then what joined is named.
    func testComputersAreLinkedFromTheOfferInActivity() throws {
        let mac = try secondComputer()
        let why = "Mac mini runs a job for Conductor. Let it finish first."
        try call("_scene", aloneScene("PC", "aaaa1111", ["joins": ["machine": "bbbb2222", "places": 12, "decisions": 3], "refuse": ["link": why]]))
        try call("_scene", conductorScene(["name": "Mac mini", "machine": "bbbb2222"]), on: mac)   // a Vision from before this
        let app = launch(["--no-push", "-activeChatID", "k0", "--offer-linking"] + alsoPaired(mac))
        XCTAssertTrue(waitUntilHittable(app.buttons["conductor-strip"]))
        app.buttons["conductor-strip"].tap()
        XCTAssertTrue(text(app, containing: "Let Conductor work on Mac mini too").waitForExistence(timeout: 5))
        shoot(app, "conductor-offer")
        app.buttons["Set it up"].tap()

        let agreed = app.staticTexts["conductor-agreement"]
        XCTAssertTrue(agreed.waitForExistence(timeout: 5))
        XCTAssertTrue(agreed.label.hasPrefix("Conductor on PC can then start work, run commands and read files on Mac mini"), agreed.label)
        let link = app.buttons["conductor-link"]
        XCTAssertEqual(link.label, "Link Mac mini")
        shoot(app, "conductor-link")
        XCTAssertTrue(try sent("_conductor_link").isEmpty, "nothing before the user says so")
        link.tap()
        XCTAssertTrue(anything(app, containing: "Update Vision on Mac mini first.").waitForExistence(timeout: 10))
        XCTAssertTrue(try sent("_conductor_link").isEmpty)

        try call("_scene", aloneScene("Mac mini", "bbbb2222"), on: mac)
        XCTAssertEqual(link.label, "Try again")
        link.tap()
        XCTAssertTrue(anything(app, containing: why).waitForExistence(timeout: 10), "the computer's own words")
        shoot(app, "conductor-link-refused")
        link.tap()
        XCTAssertTrue(anything(app, containing: "12 projects and 3 decisions from Mac mini").waitForExistence(timeout: 10))
        XCTAssertTrue(app.buttons["Unlink Mac mini"].waitForExistence(timeout: 5), "and it is one of its computers")
        shoot(app, "conductor-linked")
        let asked = try sent("_conductor_link")
        XCTAssertEqual(asked.count, 2)
        XCTAssertEqual(asked.last?["token"] as? String, "fake")
        XCTAssertEqual(asked.last?["name"] as? String, "Mac mini")
        XCTAssertEqual(asked.last?["urls"] as? [String], ["https://mac-mini.example", "http://192.0.2.7:8787"], "none that only works on the Mac itself")

        app.navigationBars["Computers"].buttons.firstMatch.tap()
        XCTAssertTrue(app.navigationBars["Activity"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.staticTexts["Let Conductor work on Mac mini too"].exists, "nothing left to offer")
    }

    /// From Settings, with Conductor to live on the other computer: that one is asked, with the key of the one in use.
    func testComputersAreLinkedFromSettingsOnTheOtherOne() throws {
        let mac = try secondComputer()
        try call("_scene", aloneScene("PC", "aaaa1111"))
        try call("_scene", aloneScene("Mac mini", "bbbb2222", ["joins": ["machine": "aaaa1111", "places": 2]]), on: mac)
        let app = launch(["--no-push", "--open", "settings"] + alsoPaired(mac))
        let row = reach(app, app.buttons["conductor-computers"], timeout: 15)
        XCTAssertTrue(row.label.contains("One each"), row.label)
        row.tap()
        XCTAssertTrue(text(app, containing: "Where should Conductor live?").waitForExistence(timeout: 5))
        XCTAssertTrue(onScreen(app.buttons.matching(NSPredicate(format: "label == 'PC'"))).isSelected, "the one in use, unless another is picked")
        onScreen(app.buttons.matching(NSPredicate(format: "label == 'Mac mini'"))).tap()
        let agreed = app.staticTexts["conductor-agreement"]
        expectation(for: NSPredicate(format: "label BEGINSWITH 'Conductor on Mac mini can then start work, run commands and read files on PC'"), evaluatedWith: agreed)
        waitForExpectations(timeout: 5)
        shoot(app, "conductor-settings")
        app.buttons["conductor-link"].tap()
        XCTAssertTrue(anything(app, containing: "2 projects from PC").waitForExistence(timeout: 10))
        let asked = (try call("_frames", on: mac) as? [[String: Any]] ?? []).first { $0["type"] as? String == "_conductor_link" }
        XCTAssertEqual(asked?["name"] as? String, "PC")
        XCTAssertEqual(asked?["token"] as? String, "fake")
        XCTAssertTrue(try sent("_conductor_link").isEmpty, "not asked of the one in use")
    }

    /// A computer is let go: asked once, a refusal says why, and then each has its own again.
    func testAComputerIsUnlinked() throws {
        let mac = try secondComputer()
        try call("_scene", sharedScene(["refuse": ["unlink": "Mac mini is just merging something. Try again when it is done."]]))
        try call("_scene", sharedScene(onMac: true), on: mac)
        let app = launch(["--no-push", "--open", "settings"] + alsoPaired(mac))
        let row = reach(app, app.buttons["conductor-computers"], timeout: 15)
        XCTAssertTrue(row.label.contains("Shared"), row.label)
        row.tap()
        func unlink() {
            app.buttons["Unlink Mac mini"].tap()
            let asks = app.alerts["Unlink Mac mini?"]
            XCTAssertTrue(asks.waitForExistence(timeout: 5))
            asks.buttons["Unlink"].tap()
        }
        XCTAssertTrue(app.buttons["Unlink Mac mini"].waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Unlink PC"].exists, "Conductor lives there")
        shoot(app, "conductor-computers")
        unlink()
        XCTAssertTrue(anything(app, containing: "Mac mini is just merging something. Try again when it is done.").waitForExistence(timeout: 10))
        unlink()
        XCTAssertTrue(text(app, containing: "Where should Conductor live?").waitForExistence(timeout: 10))
        XCTAssertEqual(try sent("_conductor_unlink").compactMap { $0["machine"] as? String }, ["bbbb2222", "bbbb2222"])
    }

    /// What is on a computer that is off: its buttons are off too and it says why. A job that hasn't begun there can be closed.
    func testAJobOnAComputerThatIsOffWaitsForIt() throws {
        let now = Date().timeIntervalSince1970
        let away: [String: Any] = mini.merging(["away": true]) { $1 }
        let merge: [String: Any] = ["id": "job:k0/a1", "place": "Website", "title": "Login bug", "state": "merge", "at": now - 60,
                                    "line": "Ready to merge once Mac mini is back", "files": ["n": 2, "added": 18, "removed": 4]].merging(away) { $1 }
        let waits: [String: Any] = ["id": "job:k0/a2", "place": "Notes", "title": "Faster search", "state": "queued", "began": now - 60,
                                    "line": "Waits for Mac mini to be back"].merging(away) { $1 }
        let agents: [String: Any] = ["k0/a2": ["title": "Faster search", "state": "working", "queued": true, "task": "Make search answer as you type."]]
        try call("_scene", sharedScene(macOnline: false, ["agents": agents], board: ["needs": [merge], "working": [waits], "background": [], "done": []], cards: [merge]))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        let card = conductorCard(app, "Website · Mac mini: Login bug")
        XCTAssertTrue(card.waitForExistence(timeout: 10))
        XCTAssertFalse(card.buttons["Merge"].isEnabled)
        XCTAssertFalse(card.buttons["See the changes"].isEnabled)
        XCTAssertTrue(card.buttons["Not yet"].isEnabled, "that is between the user and Conductor")
        XCTAssertTrue(anything(app, containing: "Ready to merge once Mac mini is back").exists)
        shoot(app, "conductor-away-card")

        app.buttons["conductor-strip"].tap()
        let row = inSight(app, containing: "Faster search")
        XCTAssertTrue(row.label.contains("Waits for Mac mini to be back"), row.label)
        shoot(app, "conductor-away-activity")
        row.tap()
        let close = app.buttons["Close the job"]
        XCTAssertTrue(close.waitForExistence(timeout: 5))
        XCTAssertFalse(app.buttons["Stop"].exists && app.buttons["Stop"].isHittable, "it isn't at work, so there is nothing to stop")
        XCTAssertFalse(app.descendants(matching: .any)["conductor-tell"].firstMatch.isEnabled, "nobody there to tell")
        shoot(app, "conductor-away-job")
        close.tap()
        XCTAssertEqual(try frame { $0["type"] as? String == "_agent_close" }?["agent"] as? String, "a2")
    }

    /// Conductor lives on a computer the one in use can't reach: the row and the chat say so, and a message stays in the
    /// composer. Once it is back, so is the chat.
    func testConductorSaysThatItsComputerCannotBeReached() throws {
        let words = "Mac mini can't be reached right now, and Conductor is there."
        func home(_ online: Bool) -> [String: Any] {
            let it: [String: Any] = ["machine": "bbbb2222", "name": "Mac mini", "here": false, "online": online]
            let computers: [[String: Any]] = [["machine": "bbbb2222", "name": "Mac mini", "home": true, "online": online, "trouble": "", "places": 1],
                                              ["machine": "aaaa1111", "name": "PC", "home": false, "online": true, "trouble": "", "places": 2]]
            return ["home": it, "computers": computers]
        }
        try call("_scene", conductorScene(["name": "PC", "machine": "aaaa1111"], board: home(false)))
        let app = launch(["--no-push", "-activeChatID", "k0"])
        XCTAssertTrue(app.descendants(matching: .any)["conductor-away-bar"].firstMatch.waitForExistence(timeout: 10))
        XCTAssertTrue(anything(app, containing: words).exists)
        let input = app.textViews["messageInput"]
        input.tap()
        input.typeText("How far are you?")
        app.buttons["Send"].firstMatch.tap()
        Thread.sleep(forTimeInterval: 1)
        XCTAssertEqual(input.value as? String, "How far are you?", "kept for when it can be sent")
        XCTAssertNil(try frame(timeout: 1) { ($0["text"] as? String)?.contains("How far") ?? false })
        input.clearText()
        shoot(app, "conductor-unreachable")
        app.buttons["Chats"].tap()
        let row = app.buttons["conductor-row"]
        XCTAssertTrue(waitUntilHittable(row))
        XCTAssertTrue(row.label.contains("Mac mini can't be reached") && !row.label.contains("need"), row.label)
        shoot(app, "conductor-unreachable-row")
        row.tap()

        var back = home(true)
        back["type"] = "conductor"
        try call("_push", back)
        XCTAssertTrue(app.descendants(matching: .any)["conductor-away-bar"].firstMatch.waitForNonExistence(timeout: 5))
        XCTAssertTrue(text(app, containing: "The login bug is fixed and ready.").waitForExistence(timeout: 10), "read as soon as it can be")
    }

    /// The offer is put away once and for all. A Vision from before this is never offered anything, in Activity or Settings.
    func testTheOfferToLinkIsPutAwayAndAnOlderVisionHasNone() throws {
        let mac = try secondComputer()
        func activity(_ app: XCUIApplication) {
            XCTAssertTrue(waitUntilHittable(app.buttons["conductor-strip"]))
            app.buttons["conductor-strip"].tap()
            XCTAssertTrue(app.staticTexts["Working"].waitForExistence(timeout: 5))
        }
        let offer = "Let Conductor work on Mac mini too"
        try call("_scene", aloneScene("PC", "aaaa1111"))
        try call("_scene", aloneScene("Mac mini", "bbbb2222"), on: mac)
        var app = launch(["--no-push", "-activeChatID", "k0", "--offer-linking"] + alsoPaired(mac))
        activity(app)
        XCTAssertTrue(text(app, containing: offer).waitForExistence(timeout: 5))
        app.descendants(matching: .any)["conductor-offer"].firstMatch.buttons["Don't offer this again"].tap()   // the drawer's line has one too
        XCTAssertTrue(text(app, containing: offer).waitForNonExistence(timeout: 5))
        app.terminate()
        app = launch(["--no-push", "-activeChatID", "k0"] + alsoPaired(mac))
        activity(app)
        XCTAssertFalse(text(app, containing: offer).exists, "for good")
        app.terminate()

        try call("_scene", conductorScene(["name": "PC", "machine": "aaaa1111"]))
        app = launch(["--no-push", "-activeChatID", "k0", "--offer-linking"] + alsoPaired(mac))
        activity(app)
        XCTAssertFalse(text(app, containing: offer).exists)
        app.terminate()
        app = launch(["--no-push", "--open", "settings"] + alsoPaired(mac))
        reach(app, app.buttons["coming-up"], timeout: 15)
        XCTAssertFalse(app.buttons["conductor-computers"].exists)
    }

    /// For those who never open Activity: a line under Conductor's row in the drawer. Looked into once it is gone, and Activity
    /// keeps the offer; put away, it is gone from both.
    func testTheLineUnderConductorLeadsToLinking() throws {
        let mac = try secondComputer()
        try call("_scene", aloneScene("PC", "aaaa1111"))
        try call("_scene", aloneScene("Mac mini", "bbbb2222"), on: mac)
        var app = launch(["--no-push", "-activeChatID", "k0", "--offer-linking"] + alsoPaired(mac))
        let line = { app.buttons["conductor-offer-line"] }, offer = "Let Conductor work on Mac mini too"
        func drawer() {
            XCTAssertTrue(app.buttons["conductor-strip"].waitForExistence(timeout: 10))
            app.buttons["Chats"].tap()
            XCTAssertTrue(waitUntilHittable(app.buttons["conductor-row"]))
        }
        drawer()
        XCTAssertTrue(waitUntilHittable(line()))
        XCTAssertEqual(line().label, "Use one Conductor for all your computers")
        XCTAssertGreaterThanOrEqual(line().frame.minY, app.buttons["conductor-row"].frame.maxY)
        XCTAssertLessThan(line().frame.height, 40, "on one line")
        shoot(app, "conductor-line")
        line().tap()
        XCTAssertTrue(text(app, containing: "Where should Conductor live?").waitForExistence(timeout: 5))
        app.navigationBars["Computers"].buttons.firstMatch.tap()
        XCTAssertTrue(text(app, containing: offer).waitForExistence(timeout: 5), "Activity still has it")
        app.terminate()
        app = launch(["--no-push", "-activeChatID", "k0"] + alsoPaired(mac))
        drawer()
        Thread.sleep(forTimeInterval: 2)
        XCTAssertFalse(line().exists, "it has done its work")
        app.terminate()

        app = launch(["--no-push", "-activeChatID", "k0", "--offer-linking"] + alsoPaired(mac))
        drawer()
        XCTAssertTrue(waitUntilHittable(line()))
        app.buttons["Don't offer this again"].firstMatch.tap()
        XCTAssertTrue(line().waitForNonExistence(timeout: 5))
        XCTAssertTrue(app.buttons["conductor-row"].isHittable, "only the line went")
        app.terminate()
        app = launch(["--no-push", "-activeChatID", "k0"] + alsoPaired(mac))
        XCTAssertTrue(waitUntilHittable(app.buttons["conductor-strip"]))
        app.buttons["conductor-strip"].tap()
        XCTAssertTrue(app.staticTexts["Working"].waitForExistence(timeout: 5))
        Thread.sleep(forTimeInterval: 2)
        XCTAssertFalse(text(app, containing: offer).exists, "nor does Activity offer it")
    }

    /// The page another computer is added on, by way of the only one's.
    private func openAdding(_ app: XCUIApplication) {
        let row = app.buttons["computer-PC"]
        XCTAssertTrue(waitUntilHittable(row, timeout: 15))
        row.tap()
        reach(app, app.buttons["add-computer"]).tap()
        XCTAssertTrue(app.navigationBars["Add a computer"].waitForExistence(timeout: 5))
    }

    /// A second computer was scanned, which is when this first matters: Settings asks there and then, once.
    func testScanningAnotherComputerAsksForOneConductor() throws {
        let mac = try secondComputer()
        try call("_scene", aloneScene("PC", "aaaa1111"))
        try call("_scene", aloneScene("Mac mini", "bbbb2222"), on: mac)
        let app = launch(["--no-push", "--open", "settings", "--offer-linking", "-savedConnections", "<5b5d>",
                          "--scan", "{\"url\": \"\(mac.absoluteString)\", \"token\": \"fake\", \"name\": \"Mac mini\", \"machine\": \"bbbb2222\"}"])
        openAdding(app)
        XCTAssertFalse(app.alerts.firstMatch.exists, "one computer is nothing to ask about")
        onScreen(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Scan pairing code'"))).tap()
        let ask = app.alerts.firstMatch
        XCTAssertTrue(ask.waitForExistence(timeout: 15))
        XCTAssertEqual(ask.label, "Use one Conductor for PC and Mac mini?", "it is added, not switched to")
        shoot(app, "conductor-ask")
        ask.buttons["Not now"].tap()
        XCTAssertTrue(ask.waitForNonExistence(timeout: 5))
        Thread.sleep(forTimeInterval: 2)
        XCTAssertFalse(app.alerts.firstMatch.exists, "asked once")
        XCTAssertTrue(app.buttons["computer-PC"].exists && app.buttons["computer-Mac mini"].exists, "both are listed")
    }

    /// The same for one typed in by hand; yes leads to the page where it is set up.
    func testTypingInAnotherComputerAsksForOneConductor() throws {
        let mac = try secondComputer()
        try call("_scene", aloneScene("PC", "aaaa1111"))
        try call("_scene", aloneScene("Mac mini", "bbbb2222"), on: mac)
        let app = launch(["--no-push", "--open", "settings", "--offer-linking", "-savedConnections", "<5b5d>"])
        openAdding(app)
        onScreen(app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Enter address manually'"))).tap()
        let address = app.textFields["https://vision.example.com"]
        XCTAssertTrue(address.waitForExistence(timeout: 5))
        address.tap()
        address.typeText(mac.absoluteString)
        app.textFields["Access key"].tap()
        app.textFields["Access key"].typeText("fake")
        onScreen(app.buttons.matching(identifier: "Save")).tap()
        let ask = app.alerts.firstMatch
        XCTAssertTrue(ask.waitForExistence(timeout: 15))
        XCTAssertTrue(ask.label.hasPrefix("Use one Conductor for PC and "), ask.label)
        ask.buttons["Set it up"].tap()
        XCTAssertTrue(text(app, containing: "Where should Conductor live?").waitForExistence(timeout: 5))
        XCTAssertTrue(app.navigationBars["Conductor"].exists)
    }

    /// A Vision from before Conductor: no row, no strip, no switch, and everything else as it was.
    func testAVisionWithoutConductorShowsNoneOfIt() throws {
        try call("_scene", ["chats": [["chat": "c2", "title": "Footer ideas", "busy": false, "history_id": "h2"]],
                            "history": ["c2": [["role": "user", "text": "Ideas for a footer"], ["role": "assistant", "text": "Three plain columns."]]]])
        var app = launch(["--no-push", "-activeChatID", "c2"])
        XCTAssertTrue(text(app, containing: "Three plain columns.").waitForExistence(timeout: 10))
        XCTAssertFalse(app.buttons["conductor-strip"].exists)
        app.buttons["Chats"].tap()
        XCTAssertTrue(waitUntilHittable(app.buttons["Library"].firstMatch))
        XCTAssertFalse(app.buttons["conductor-row"].exists)
        app.terminate()
        app = launch(["--no-push", "--open", "notifications"])
        XCTAssertTrue(app.switches.matching(NSPredicate(format: "label CONTAINS 'Reminders'")).firstMatch.waitForExistence(timeout: 10))
        XCTAssertFalse(app.switches.matching(NSPredicate(format: "label CONTAINS 'Conductor'")).firstMatch.exists)
    }

    /// Its screens in light, in dark and in the largest type, for looking at (/tmp/conductor-<look>-….png): twenty jobs,
    /// a title that runs on, and in every look a Merge that can be reached and tapped.
    /// (The switch to dark does nothing on some Macs: for dark pictures, `xcrun simctl ui <id> appearance dark` from outside.)
    func testConductorsScreensInEveryLook() throws {
        let now = Date().timeIntervalSince1970
        let title = "Rework how the shopping list is put together when two recipes ask for the same thing"
        var many: [[String: Any]] = []
        for i in 0..<18 {
            let queued = i > 14
            var job: [String: Any] = ["id": "job:k0/w\(i)", "kind": "job", "mine": true, "chat": "k0", "agent": "w"]
            job["place"] = i % 3 == 0 ? "Recipes app" : "Notes"
            job["title"] = i == 0 ? title : "Job number \(i)"
            job["state"] = queued ? "queued" : "working"
            job["line"] = queued ? "Waiting its turn" : "Reading list.py"
            job["began"] = now - Double(i * 400)
            many.append(job)
        }
        let looks: [(name: String, style: XCUIDevice.Appearance, extra: [String])] = [
            ("light", .light, []), ("dark", .dark, []),
            ("large", .light, ["-UIPreferredContentSizeCategoryName", "UICTContentSizeCategoryAccessibilityXL"]),
        ]
        defer { XCUIDevice.shared.appearance = .light }
        for look in looks {
            XCUIDevice.shared.appearance = look.style
            try call("_scene", conductorScene(["refuse": ["merge": "the folder has changes of its own"]]))
            let app = launch(["--no-push", "-activeChatID", "k0"] + look.extra)
            let strip = app.buttons["conductor-strip"]
            XCTAssertTrue(waitUntilHittable(strip), look.name)
            Thread.sleep(forTimeInterval: 1)
            shoot(app, "conductor-\(look.name)-chat")
            let merge = app.buttons["Merge"].firstMatch
            // Under the title and the strip it counts as hittable, but a tap there isn't one on it.
            func inTheClear() -> Bool { merge.isHittable && merge.frame.minY > strip.frame.maxY }
            for _ in 0..<4 where !inTheClear() { app.swipeDown(velocity: .slow) }
            XCTAssertTrue(inTheClear(), "\(look.name): Merge can be reached")
            merge.tap()
            XCTAssertTrue(app.staticTexts["Not merged: the folder has changes of its own."].waitForExistence(timeout: 8), look.name)
            strip.tap()
            XCTAssertTrue(app.navigationBars["Activity"].waitForExistence(timeout: 5))
            Thread.sleep(forTimeInterval: 1)
            shoot(app, "conductor-\(look.name)-activity")
            inSight(app, containing: "Website: Login bug").tap()
            XCTAssertTrue(app.descendants(matching: .any)["conductor-job-state"].firstMatch.waitForExistence(timeout: 5))
            Thread.sleep(forTimeInterval: 1)
            shoot(app, "conductor-\(look.name)-job")
            app.buttons["Close"].firstMatch.tap()
            try call("_push", ["type": "conductor", "chat": "k0", "counts": ["needs": 0, "working": 18], "needs": [],
                               "working": many, "background": [], "done": []])
            XCTAssertTrue(waitUntilHittable(strip))
            strip.tap()
            XCTAssertTrue(button(app, containing: "Rework how the shopping list").waitForExistence(timeout: 5))
            Thread.sleep(forTimeInterval: 1)
            shoot(app, "conductor-\(look.name)-twenty")
            app.buttons["Close"].firstMatch.tap()
            app.buttons["Chats"].tap()
            XCTAssertTrue(waitUntilHittable(app.buttons["conductor-row"]))
            Thread.sleep(forTimeInterval: 1)
            shoot(app, "conductor-\(look.name)-drawer")
            app.terminate()
        }
    }

    /// How long switching into a heavy chat takes, from the drawer tap until its whole transcript is drawn and the
    /// app is idle. A benchmark, not a check: it plays a scene saved from a real chat, so it runs only when given
    /// one (TEST_RUNNER_VISION_PERF_SCENE=<scene.json>: two chats, the heavy one second, and a `marker`, words from the
    /// heavy chat's opening rows that appear nowhere else).
    func testSwitchingIntoAHeavyChat() throws {
        guard let path = ProcessInfo.processInfo.environment["VISION_PERF_SCENE"],
              let data = FileManager.default.contents(atPath: path),
              let scene = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let chats = scene["chats"] as? [[String: Any]], chats.count == 2,
              let light = chats[0]["title"] as? String, let heavy = chats[1]["title"] as? String,
              let marker = scene["marker"] as? String else {
            throw XCTSkip("VISION_PERF_SCENE isn't set to a saved scene")
        }
        try call("_scene", scene)
        let app = launch()
        XCTAssertTrue(app.textViews["messageInput"].waitForExistence(timeout: 10))
        let dontAllow = XCUIApplication(bundleIdentifier: "com.apple.springboard").buttons["Don’t Allow"]
        if dontAllow.waitForExistence(timeout: 3) { dontAllow.tap() }
        func open(_ title: String) {
            app.buttons["Chats"].firstMatch.tap()
            let row = text(app, containing: String(title.prefix(20)))
            XCTAssertTrue(row.waitForExistence(timeout: 5), title)
            row.tap()
        }
        // The opening line is drawn only once the held-back part of the transcript has landed: the end of the switch.
        let opening = text(app, containing: marker)
        let options = XCTMeasureOptions()
        options.invocationOptions = [.manuallyStart, .manuallyStop]
        options.iterationCount = 6
        let signpost = { (name: String) in
            XCTOSSignpostMetric(subsystem: "VisionRemote", category: "perf", name: name)
        }
        measure(metrics: [XCTClockMetric(), signpost("Open chat"), signpost("Land history")], options: options) {
            open(light)
            XCTAssertTrue(opening.waitForNonExistence(timeout: 10))
            startMeasuring()
            open(heavy)
            XCTAssertTrue(opening.waitForExistence(timeout: 20))
            stopMeasuring()
        }
        // The chats drawer pulled out over the heavy chat and pushed back, for the profiler to watch the slide.
        guard ProcessInfo.processInfo.environment["VISION_PERF_SWIPES"] != nil else { return }
        for _ in 0..<8 {
            let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.2, dy: 0.45))
            start.press(forDuration: 0.05, thenDragTo: start.withOffset(CGVector(dx: 260, dy: 0)), withVelocity: 300, thenHoldForDuration: 0)
            let back = app.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.45))
            back.press(forDuration: 0.05, thenDragTo: back.withOffset(CGVector(dx: -260, dy: 0)), withVelocity: 300, thenHoldForDuration: 0)
        }
    }

}

private extension XCUIElement {
    func clearText() {
        guard let text = value as? String, !text.isEmpty else { return }
        tap()
        typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: text.count))
    }

}
