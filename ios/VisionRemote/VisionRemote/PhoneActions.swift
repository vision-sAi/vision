import Foundation
import MusicKit
import SwiftUI
import UIKit
#if canImport(AlarmKit)
import AlarmKit
#endif
#if canImport(FoundationModels)
import FoundationModels
#endif

// The phone model's tools that do things on the phone: play music (Apple Music, else a YouTube Music search),
// set a timer or an alarm (AlarmKit, iOS 26: it rings like the Clock app's, even on silent), and open one of the
// user's Shortcuts or an app.

// MARK: - music

enum PhoneMusic {
    /// Which app plays what the model is asked for (Settings › Models on this iPhone › Music).
    enum App: String, CaseIterable, Identifiable {
        case auto, spotify, youtube, shortcut
        var id: String { rawValue }
        var label: String {
            switch self {
            case .auto: "Apple Music"
            case .spotify: "Spotify"
            case .youtube: "YouTube Music"
            case .shortcut: "A shortcut"
            }
        }
    }

    static var app: App {
        get { App(rawValue: UserDefaults.standard.string(forKey: "musicApp") ?? "") ?? .auto }
        set { UserDefaults.standard.set(newValue.rawValue, forKey: "musicApp") }
    }

    /// The shortcut "A shortcut" runs, given what to play as its input (made with Amperfy's search-and-play, say).
    static var shortcut: String {
        get { UserDefaults.standard.string(forKey: "musicShortcut").flatMap { $0.isEmpty ? nil : $0 } ?? "Vision Play" }
        set { UserDefaults.standard.set(newValue, forKey: "musicShortcut") }
    }

    /// Play what `query` names: a song, an album, an artist or a playlist, in the music app picked in Settings.
    /// Apple Music plays it outright (a YouTube Music search opens when this phone can't); Spotify and YouTube Music
    /// open on a search for it; a shortcut gets it as its input and plays it itself.
    static func play(_ query: String) async throws -> String {
        let query = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { throw PhoneError.unavailable("Say what to play") }
        switch app {
        case .auto:
            if let played = try? await appleMusic(query) { return played }
            return try await youTubeMusic(query)
        case .spotify: return try await spotify(query)
        case .youtube: return try await youTubeMusic(query)
        case .shortcut: return try await runShortcut(query)
        }
    }

    /// Spotify on its search for it (the app if installed, else its website): the user taps the one to play.
    @MainActor
    private static func spotify(_ query: String) async throws -> String {
        let term = query.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed.subtracting(CharacterSet(charactersIn: ":/"))) ?? query
        if let app = URL(string: "spotify:search:\(term)"), await UIApplication.shared.open(app) {
            return "Spotify is open on a search for \(query): the user taps the one to play."
        }
        guard let web = URL(string: "https://open.spotify.com/search/\(term)"), await UIApplication.shared.open(web) else {
            throw PhoneError.unavailable("Couldn't open Spotify")
        }
        return "Spotify's website is open on a search for \(query)."
    }

    /// The user's own shortcut, given what to play as its text input.
    @MainActor
    private static func runShortcut(_ query: String) async throws -> String {
        var url = URLComponents(string: "shortcuts://run-shortcut")!
        url.queryItems = [.init(name: "name", value: shortcut), .init(name: "input", value: "text"), .init(name: "text", value: query)]
        guard await UIApplication.shared.open(url.url!) else { throw PhoneError.unavailable("Couldn't open Shortcuts") }
        return "Asked the shortcut \(shortcut) to play \(query)."
    }

    private static func appleMusic(_ query: String) async throws -> String? {
        let status = MusicAuthorization.currentStatus == .notDetermined ? await MusicAuthorization.request() : MusicAuthorization.currentStatus
        guard status == .authorized, try await MusicSubscription.current.canPlayCatalogContent else { return nil }
        var request = MusicCatalogSearchRequest(term: query, types: [Song.self, Album.self, Playlist.self, Artist.self])
        request.limit = 3
        let found = try await request.response()
        let player = SystemMusicPlayer.shared   // the Music app plays it, so it carries on with Vision closed
        // A query naming a playlist or album wants that; otherwise the top song.
        let lower = query.lowercased()
        if lower.contains("playlist"), let list = found.playlists.first {
            player.queue = [list]
            try await player.play()
            return "Playing the playlist \(list.name) in Apple Music."
        }
        if lower.contains("album"), let album = found.albums.first {
            player.queue = [album]
            try await player.play()
            return "Playing the album \(album.title) by \(album.artistName) in Apple Music."
        }
        if let song = found.songs.first {
            player.queue = [song]
            try await player.play()
            return "Playing \(song.title) by \(song.artistName) in Apple Music."
        }
        if let album = found.albums.first {
            player.queue = [album]
            try await player.play()
            return "Playing the album \(album.title) by \(album.artistName) in Apple Music."
        }
        return nil
    }

    /// No Apple Music here: YouTube Music's search for it, which its app takes over when it is installed.
    @MainActor
    private static func youTubeMusic(_ query: String) async throws -> String {
        var url = URLComponents(string: "https://music.youtube.com/search")!
        url.queryItems = [.init(name: "q", value: query)]
        guard await UIApplication.shared.open(url.url!) else { throw PhoneError.unavailable("Couldn't open YouTube Music") }
        return "Apple Music isn't available here, so YouTube Music is open on a search for \(query): the user taps the one to play."
    }

    /// Pause, carry on, skip forward or back, in the Music app.
    static func control(_ action: String) async throws -> String {
        guard app == .auto else {
            throw PhoneError.unavailable("Pausing and skipping work with Apple Music only: use \(app == .shortcut ? "the music app" : app.label)'s own controls")
        }
        let player = SystemMusicPlayer.shared
        switch action {
        case "pause": player.pause(); return "Paused."
        case "resume": try await player.play(); return "Playing again."
        case "next": try await player.skipToNextEntry(); return "Skipped to the next one."
        case "previous": try await player.skipToPreviousEntry(); return "Back to the previous one."
        default: throw PhoneError.unavailable("Can't do \(action) to the music")
        }
    }
}

// MARK: - timers and alarms

#if canImport(AlarmKit)
@available(iOS 26.0, *)
struct VisionAlarm: AlarmMetadata {}

@available(iOS 26.0, *)
enum PhoneAlarms {
    /// A countdown of `minutes` (a timer), or an alarm at a time (written 2026-12-10 07:30, or 07:30 for the next one).
    static func set(minutes: Double, at time: String, label: String) async throws -> String {
        let manager = AlarmManager.shared
        if manager.authorizationState == .notDetermined { _ = try await manager.requestAuthorization() }
        guard manager.authorizationState == .authorized else {
            throw PhoneError.unavailable("Vision can't set alarms. Turn it on in Settings › Apps › Vision › Alarms & Timers.")
        }
        let name = label.trimmingCharacters(in: .whitespacesAndNewlines)
        let title = LocalizedStringResource(stringLiteral: name.isEmpty ? (minutes > 0 ? "Timer" : "Alarm") : name)
        let stop = AlarmButton(text: "Stop", textColor: .white, systemImageName: "stop.circle")
        let attributes = AlarmAttributes<VisionAlarm>(presentation: AlarmPresentation(alert: .init(title: title, stopButton: stop)),
                                                      tintColor: .purple)
        if minutes > 0 {
            let seconds = minutes * 60
            _ = try await manager.schedule(id: UUID(), configuration: .timer(duration: seconds, attributes: attributes))
            let ends = Date().addingTimeInterval(seconds)
            return "Timer set for \(PhoneAlarms.length(seconds)); it goes off at \(PhoneTime.clock(ends))."
        }
        guard let when = PhoneAlarms.moment(time) else {
            throw PhoneError.unavailable("Couldn't read the time \"\(time)\": write it as 07:30 or 2026-12-10 07:30")
        }
        _ = try await manager.schedule(id: UUID(), configuration: .alarm(schedule: .fixed(when), attributes: attributes))
        return "Alarm set for \(PhoneTime.show(when))."
    }

    /// "07:30" is the next 07:30 to come; a full date and time is that moment.
    private static func moment(_ text: String) -> Date? {
        if let (date, timed) = PhoneTime.parse(text), timed { return date > Date() ? date : nil }
        let parts = text.trimmingCharacters(in: .whitespaces).split(separator: ":").compactMap { Int($0) }
        guard parts.count == 2, (0..<24).contains(parts[0]), (0..<60).contains(parts[1]) else { return nil }
        return Calendar.current.nextDate(after: Date(), matching: DateComponents(hour: parts[0], minute: parts[1]), matchingPolicy: .nextTime)
    }

    private static func length(_ seconds: Double) -> String {
        let f = DateComponentsFormatter()
        f.allowedUnits = seconds >= 3600 ? [.hour, .minute] : [.minute, .second]
        f.unitsStyle = .full
        return f.string(from: seconds) ?? "\(Int(seconds / 60)) minutes"
    }
}
#endif

// MARK: - opening things

enum PhoneOpen {
    /// Apps opened by name, through the links they answer to.
    private static let apps: [String: String] = [
        "music": "music://", "apple music": "music://", "spotify": "spotify://", "youtube": "youtube://",
        "youtube music": "youtubemusic://", "maps": "maps://", "apple maps": "maps://", "google maps": "comgooglemaps://",
        "camera": "camera://", "photos": "photos-redirect://", "messages": "sms://", "mail": "message://",
        "phone": "tel://", "facetime": "facetime://", "calendar": "calshow://", "reminders": "x-apple-reminderkit://",
        "notes": "mobilenotes://", "clock": "clock-alarm://", "weather": "weather://", "settings": "App-prefs:",
        "safari": "x-web-search://", "app store": "itms-apps://", "shortcuts": "shortcuts://", "files": "shareddocuments://",
        "home": "com.apple.home://", "wallet": "shoebox://", "podcasts": "podcasts://", "books": "ibooks://",
        "whatsapp": "whatsapp://", "instagram": "instagram://", "uber": "uber://", "netflix": "nflx://",
    ]

    /// Run one of the user's Shortcuts by its name, or open an app or a web address.
    @MainActor
    static func open(_ what: String, shortcut: Bool) async throws -> String {
        let name = what.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { throw PhoneError.unavailable("Say what to open") }
        if shortcut {
            var url = URLComponents(string: "shortcuts://run-shortcut")!
            url.queryItems = [.init(name: "name", value: name)]
            guard await UIApplication.shared.open(url.url!) else { throw PhoneError.unavailable("Couldn't open Shortcuts") }
            return "Running the shortcut \(name). If there's no shortcut by that name, Shortcuts says so."
        }
        let key = name.lowercased().replacingOccurrences(of: " app", with: "")
        if let link = apps[key], let url = URL(string: link) {
            guard await UIApplication.shared.open(url) else { throw PhoneError.unavailable("\(name) isn't on this iPhone") }
            return "Opened \(name)."
        }
        if name.contains("."), let url = URL(string: name.contains("://") ? name : "https://" + name), url.host() != nil {
            guard await UIApplication.shared.open(url) else { throw PhoneError.unavailable("Couldn't open \(name)") }
            return "Opened \(url.host() ?? name)."
        }
        throw PhoneError.unavailable("Vision doesn't know how to open \(name). A Shortcut named for it would work.")
    }
}

// MARK: - as Foundation Models tools

#if canImport(FoundationModels)
@available(iOS 26.0, *)
struct MusicTool: Tool {
    let chat: String
    let name = "music"
    let description = "Plays a song, album, artist or playlist, or pauses, resumes or skips the music."

    @Generable
    struct Arguments {
        @Guide(description: "\"play\", \"pause\", \"resume\", \"next\" or \"previous\"", .anyOf(["play", "pause", "resume", "next", "previous"]))
        var action: String
        @Guide(description: "For play: what to play, like \"Bohemian Rhapsody Queen\" or \"lofi playlist\"")
        var query: String
    }

    func call(arguments: Arguments) async throws -> String {
        if arguments.action == "play" {
            return await PhoneTools.run(chat, name: "Music", detail: arguments.query) { try await PhoneMusic.play(arguments.query) }
        }
        return await PhoneTools.run(chat, name: "Music", detail: arguments.action) { try await PhoneMusic.control(arguments.action) }
    }
}

@available(iOS 26.0, *)
struct AlarmTool: Tool {
    let chat: String
    let name = "timer_or_alarm"
    let description = "Sets a timer for some minutes, or an alarm for a time. It rings like the Clock app's."

    @Generable
    struct Arguments {
        @Guide(description: "For a timer: how many minutes; 0 for an alarm")
        var minutes: Double
        @Guide(description: "For an alarm: the local time, like 07:30 or 2026-12-10 07:30; empty for a timer")
        var time: String
        @Guide(description: "What it's for, short, like \"Pasta\"; may be empty")
        var label: String
    }

    func call(arguments: Arguments) async throws -> String {
        let detail = arguments.minutes > 0 ? "\(Int(arguments.minutes.rounded())) min" : arguments.time
        return await PhoneTools.run(chat, name: arguments.minutes > 0 ? "Timer" : "Alarm", detail: detail) {
            #if canImport(AlarmKit)
            return try await PhoneAlarms.set(minutes: arguments.minutes, at: arguments.time, label: arguments.label)
            #else
            throw PhoneError.unavailable("Timers need iOS 26")
            #endif
        }
    }
}

@available(iOS 26.0, *)
struct OpenTool: Tool {
    let chat: String
    let name = "open"
    let description = "Runs one of the user's Shortcuts by name, or opens an app or a website."

    @Generable
    struct Arguments {
        @Guide(description: "The shortcut's name, the app's name, or the web address")
        var name: String
        @Guide(description: "true to run a Shortcut, false to open an app or a website")
        var shortcut: Bool
    }

    func call(arguments: Arguments) async throws -> String {
        await PhoneTools.run(chat, name: arguments.shortcut ? "Shortcut" : "Open", detail: arguments.name) {
            try await PhoneOpen.open(arguments.name, shortcut: arguments.shortcut)
        }
    }
}
#endif
