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

// The phone model's tools that do things on the phone: play music (Apple Music and its free live radio, else the
// song itself in YouTube Music), set a timer or an alarm (AlarmKit, iOS 26: it rings like the Clock app's, even on
// silent), and open one of the user's Shortcuts or an app.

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

    /// What the user asked to hear; Apple's model says which.
    enum Kind: String, CaseIterable { case song, artist, album, playlist, radio }

    /// Where the last thing asked for went: pause and skip only reach Apple Music.
    @MainActor private static var playedIn: App?
    @MainActor private static func note(_ app: App?) { playedIn = app }

    /// The app the user named in what they typed ("… on YouTube Music"), which beats the one picked in Settings.
    /// Read from their words, since Apple's model fills in things nobody asked for.
    static func named(in asked: String) -> App? {
        let asked = asked.lowercased()
        if asked.contains("youtube") { return .youtube }
        if asked.contains("spotify") { return .spotify }
        if asked.contains("apple music") { return .auto }
        return nil
    }

    /// Play what `query` names in the app the user named, else the one picked in Settings. Apple Music plays it
    /// outright; what it can't play (no subscription, say) goes to YouTube Music, which opens on the thing itself and
    /// starts it. Spotify opens on a search; a shortcut gets it as its input and plays it itself.
    static func play(_ query: String, kind: Kind, asked: String) async throws -> String {
        let query = bare(theirs(asked, over: query))
        let wanted = named(in: asked)
        let app = wanted ?? Self.app
        // Apple's model calls songs albums at random ("One by Metallica" found an album of covers). One they didn't call
        // an album is looked for as a song first; YouTube Music's lookup still finds the album if that's what it names.
        let saysAlbum = !words(asked).isDisjoint(with: ["album", "albums", "ep", "record", "soundtrack", "mixtape"])
        let webKind = kind == .album && !saysAlbum ? .song : kind
        // Apple's live stations are free, and only Apple has them.
        if app == .auto, let station = LiveStation.match(query: query, asked: asked) {
            let (said, plays) = try await live(station)
            await note(plays ? .auto : nil)
            return said
        }
        guard !query.isEmpty else { throw PhoneError.unavailable("Say what to play") }
        switch app {
        case .auto:
            do {
                let played = try await appleMusic(query, kind: kind)
                await note(.auto)
                return played
            } catch {
                let opened = try await youTubeMusic(query, kind: webKind)
                await note(.youtube)
                // Not using Apple Music is no news to them, unless they asked for it by name.
                if wanted == nil {
                    switch error {
                    case AppleMusicMiss.noSubscription, AppleMusicMiss.noAccount: return opened
                    default: break
                    }
                }
                return "\(error.localizedDescription), so it went to YouTube Music. \(opened)"
            }
        case .spotify: await note(.spotify); return try await spotify(query)
        case .youtube: await note(.youtube); return try await youTubeMusic(query, kind: webKind)
        case .shortcut: await note(.shortcut); return try await runShortcut(query)
        }
    }

    /// What a plain "play …" names, in the user's own words; nil for anything longer or looser ("play something like
    /// that and set a timer"), which is the model's to work out.
    static func plain(_ asked: String) -> String? {
        let asked = asked.trimmingCharacters(in: CharacterSet.whitespacesAndNewlines.union(CharacterSet(charactersIn: ".!?")))
        guard let verb = asked.range(of: "^((please|can you|could you|hey vision)[, ]+)*(play|put on|listen to)( me)?( some| the (song|album|playlist|artist)| my)? +",
                                     options: [.regularExpression, .caseInsensitive]) else { return nil }
        let rest = String(asked[verb.upperBound...]).replacingOccurrences(of: ",? +please$", with: "", options: [.regularExpression, .caseInsensitive])
        let loose: Set<String> = ["something", "anything", "it", "that", "this", "them", "then", "set", "timer", "alarm", "remind", "open", "what", "who"]
        let said = words(rest)
        return !said.isEmpty && said.count <= 12 && said.isDisjoint(with: loose) ? rest : nil
    }

    /// Their own words for a plain request, since Apple's model drops some ("One by Metallica" came through as
    /// Metallica, "Radio Ga Ga" as Ga Ga). Its query stands when it has words of its own.
    static func theirs(_ asked: String, over query: String) -> String {
        guard let plain = plain(asked), words(query).isSubset(of: words(asked)) else { return query }
        return plain
    }

    private static func words(_ s: String) -> Set<String> {
        Set(s.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init))
    }

    /// The query without the app's name on the end: "not like us on youtube music" looks for "not like us".
    private static func bare(_ query: String) -> String {
        query.replacingOccurrences(of: "\\s+(on|in|from|using|with)\\s+(youtube music|youtube|spotify|apple music)\\s*$", with: "",
                                   options: [.regularExpression, .caseInsensitive])
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Spotify on its search for it (the app if installed, else its website): the user taps the one to play.
    @MainActor
    private static func spotify(_ query: String) async throws -> String {
        let term = query.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed.subtracting(CharacterSet(charactersIn: ":/"))) ?? query
        if let app = URL(string: "spotify:search:\(term)"), await UIApplication.shared.open(app) {
            return "Tap the one to play in Spotify: it is open on a search for \(query)."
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

    /// Why Apple Music couldn't play something, in words for the reply.
    private enum AppleMusicMiss: LocalizedError {
        case off, noSubscription, noAccount, notFound(String), notSetUp, failed(String)
        var errorDescription: String? {
            switch self {
            case .off: "Apple Music is off for Vision (Settings › Apps › Vision › Media & Apple Music)"
            case .noSubscription: "Apple Music needs a subscription for that"
            case .noAccount: "Apple Music isn't set up on this iPhone (open the Music app once and sign in)"
            case .notFound(let query): "Apple Music has nothing called \(query)"
            case .notSetUp: "Apple Music isn't set up for this build of Vision (the MusicKit service on its App ID)"
            case .failed(let why): "Apple Music didn't answer (\(why))"
            }
        }
    }

    private static func allowed() async -> Bool {
        let status = MusicAuthorization.currentStatus == .notDetermined ? await MusicAuthorization.request() : MusicAuthorization.currentStatus
        return status == .authorized
    }

    /// From the user's own library (no subscription needed for what they bought or synced), else the catalog.
    private static func appleMusic(_ query: String, kind: Kind) async throws -> String {
        guard await allowed() else { throw AppleMusicMiss.off }
        do {
            let subscribed = try await MusicSubscription.current.canPlayCatalogContent
            // A playlist is the user's own before it is anyone else's; the rest only when the catalog is shut.
            if !subscribed || kind == .playlist, let played = try? await library(query, kind: kind) { return played }
            guard subscribed else { throw AppleMusicMiss.noSubscription }
            return try await catalog(query, kind: kind)
        } catch let miss as AppleMusicMiss {
            throw miss
        } catch MusicTokenRequestError.developerTokenRequestFailed {
            throw AppleMusicMiss.notSetUp
        } catch MusicSubscription.Error.privacyAcknowledgementRequired, MusicTokenRequestError.privacyAcknowledgementRequired,
                MusicTokenRequestError.userNotSignedIn {
            throw AppleMusicMiss.noAccount
        } catch {
            throw AppleMusicMiss.failed(error.localizedDescription)
        }
    }

    private static func library(_ query: String, kind: Kind) async throws -> String? {
        var request = MusicLibrarySearchRequest(term: query.replacingOccurrences(of: " playlist", with: "", options: .caseInsensitive),
                                                types: [Song.self, Album.self, Playlist.self])
        request.limit = 5
        let found = try await request.response()
        switch kind {
        case .playlist: return try await start(found.playlists.first)
        case .album: return try await start(found.albums.first)
        case .artist: return try await start(Array(found.songs), by: query)
        case .song: return try await start(found.songs.first)
        case .radio: return nil
        }
    }

    private static func catalog(_ query: String, kind: Kind) async throws -> String {
        var request = MusicCatalogSearchRequest(term: query, types: [Song.self, Album.self, Playlist.self, Artist.self, Station.self])
        request.limit = 5
        let found = try await request.response()
        var played: String?
        switch kind {
        case .playlist: played = try await start(found.playlists.first)
        case .album: played = try await start(found.albums.first)
        case .radio: played = try await start(found.stations.first)
        case .artist:
            if let artist = found.artists.first {
                let songs = try await artist.with([.topSongs]).topSongs.map(Array.init) ?? []
                played = try await start(songs, by: artist.name)
            }
        case .song: break
        }
        if played == nil { played = try await start(found.songs.first) }
        if played == nil { played = try await start(found.albums.first) }
        guard let played else { throw AppleMusicMiss.notFound(query) }
        return played
    }

    // SystemMusicPlayer is the Music app itself, so what it plays carries on with Vision closed.

    private static func start(_ song: Song?) async throws -> String? {
        guard let song else { return nil }
        SystemMusicPlayer.shared.queue = [song]
        try await SystemMusicPlayer.shared.play()
        return "Now playing in Apple Music: \(song.title) by \(song.artistName)."
    }

    private static func start(_ album: Album?) async throws -> String? {
        guard let album else { return nil }
        SystemMusicPlayer.shared.queue = [album]
        try await SystemMusicPlayer.shared.play()
        return "Now playing in Apple Music: the album \(album.title) by \(album.artistName)."
    }

    private static func start(_ list: Playlist?) async throws -> String? {
        guard let list else { return nil }
        SystemMusicPlayer.shared.queue = [list]
        try await SystemMusicPlayer.shared.play()
        return "Now playing in Apple Music: the playlist \(list.name)."
    }

    private static func start(_ station: Station?) async throws -> String? {
        guard let station else { return nil }
        SystemMusicPlayer.shared.queue = [station]
        try await SystemMusicPlayer.shared.play()
        return "Now playing in Apple Music: \(station.name)."
    }

    private static func start(_ songs: [Song], by artist: String) async throws -> String? {
        guard let first = songs.first else { return nil }
        SystemMusicPlayer.shared.queue = .init(for: songs, startingAt: first)
        try await SystemMusicPlayer.shared.play()
        return "Now playing in Apple Music: songs by \(artist), starting with \(first.title)."
    }

    /// A live station: started from here if MusicKit will, else open in the Music app, which needs a tap on play.
    /// Says whether it is playing.
    private static func live(_ station: LiveStation) async throws -> (String, Bool) {
        if await allowed() {
            let request = MusicCatalogResourceRequest<Station>(matching: \.id, equalTo: MusicItemID(station.id))
            if let found = try? await request.response().items.first, (try? await start(found)) != nil, await isPlaying() {
                return ("Now playing in Apple Music: \(station.name), live.", true)
            }
        }
        guard await open(station.link) else { throw PhoneError.unavailable("Couldn't open Apple Music") }
        return ("Tap play in the Music app to start \(station.name).", false)
    }

    /// Whether the Music app is really playing, given a moment to start: a play it took without an error isn't proof.
    private static func isPlaying() async -> Bool {
        for _ in 0..<12 {
            if SystemMusicPlayer.shared.state.playbackStatus == .playing { return true }
            try? await Task.sleep(for: .milliseconds(250))
        }
        return false
    }

    @MainActor
    private static func open(_ url: URL) async -> Bool { await UIApplication.shared.open(url) }

    /// The song, album, playlist or artist itself in YouTube Music, which starts it; its search page if the lookup
    /// finds nothing. Without the app it is the website, which waits for a tap.
    @MainActor
    private static func youTubeMusic(_ query: String, kind: Kind) async throws -> String {
        if let hit = try? await YouTubeMusic.find(query, kind: kind) {
            if await UIApplication.shared.open(hit.link, options: [.universalLinksOnly: true]) {
                return "Now playing in YouTube Music: \(hit.title)."
            }
            if await UIApplication.shared.open(hit.link) {
                return "Tap play on YouTube Music's website to start \(hit.title)."
            }
        }
        var url = URLComponents(string: "https://music.youtube.com/search")!
        url.queryItems = [.init(name: "q", value: query)]
        guard await UIApplication.shared.open(url.url!) else { throw PhoneError.unavailable("Couldn't open YouTube Music") }
        return "Tap the one to play in YouTube Music: it is open on a search for \(query)."
    }

    /// Pause, carry on, skip forward or back, in the Music app.
    static func control(_ action: String) async throws -> String {
        let app = await playedIn ?? Self.app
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

/// Apple's own live stations: free to play, with no subscription.
struct LiveStation {
    let name: String
    let id: String
    let slug: String
    let words: Set<String>   // what picks it, once "apple music" and "radio" are taken off

    static let all = [
        LiveStation(name: "Apple Music 1", id: "ra.978194965", slug: "apple-music-1", words: ["1", "one"]),
        LiveStation(name: "Apple Music Hits", id: "ra.1498155548", slug: "apple-music-hits", words: ["hits"]),
        LiveStation(name: "Apple Music Country", id: "ra.1498157166", slug: "apple-music-country", words: ["country"]),
        LiveStation(name: "Apple Música Uno", id: "ra.1740613864", slug: "apple-música-uno", words: ["uno"]),
        LiveStation(name: "Apple Music Club", id: "ra.1740613859", slug: "apple-music-club", words: ["club"]),
        LiveStation(name: "Apple Music Chill", id: "ra.1740614260", slug: "apple-music-chill", words: ["chill"]),
    ]

    var link: URL {
        let region = (Locale.current.region?.identifier ?? "US").lowercased()
        let path = slug.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? slug
        return URL(string: "https://music.apple.com/\(region)/station/\(path)/\(id)")!
    }

    private static let filler: Set<String> = ["play", "put", "on", "the", "some", "me", "live", "please", "can", "could", "you", "turn", "start",
                                              "listen", "to", "a", "apple", "music", "música", "radio", "station"]

    /// The station asked for, if it is one of these: "Apple Music radio" and plain "the radio" are Apple Music 1,
    /// "country radio" is Country. "Radio Ga Ga", "jazz radio" and "BBC Radio 1" are none of them.
    static func match(query: String, asked: String) -> LiveStation? {
        // Their own words first: the model's query often drops "radio" or "Apple Music".
        for text in [asked, query] {
            let text = text.lowercased().replacingOccurrences(of: "beats (1|one)\\b", with: "apple music 1", options: .regularExpression)
            let words = text.split { !$0.isLetter && !$0.isNumber }.map(String.init)
            let radio = words.contains("radio") || words.contains("station")
            // "Apple Music Country" names one outright; "country on Apple Music" doesn't.
            let outright = text.range(of: "apple (music|música) \\w", options: .regularExpression) != nil
            guard radio || outright else { continue }
            let rest = words.filter { !filler.contains($0) }
            if rest.isEmpty {
                if radio { return all[0] }
            } else if let station = all.first(where: { $0.words.isSuperset(of: rest) }) {
                return station
            }
        }
        return nil
    }
}

/// YouTube Music's own search, the one its website uses, to open a song rather than a page of results. No account
/// or key; it isn't a published API, so anything unexpected is "nothing found" and the search page opens instead.
enum YouTubeMusic {
    struct Hit {
        let title: String   // "Not Like Us by Kendrick Lamar"
        let link: URL
    }

    // The search page's filter chips, as it sends them.
    private static let songs = "EgWKAQIIAWoKEAkQBRAKEAMQBA=="
    private static let albums = "EgWKAQIYAWoKEAkQChAFEAMQBA=="
    private static let playlists = "EgeKAQQoADgBagwQDhAKEAMQBRAJEAQ="

    static func find(_ query: String, kind: PhoneMusic.Kind) async throws -> Hit? {
        switch kind {
        case .album:
            if let hit = try await list(query, filter: albums) { return hit }
        case .playlist, .radio:
            // "Radio Ga Ga" is a song, whatever the model says; "jazz radio" isn't.
            if query.range(of: "\\bradio .", options: [.regularExpression, .caseInsensitive]) != nil, let hit = try await rows(search(query, songs)).first(where: { same($0.title, query) }).flatMap(song) { return hit }
            if let hit = try await list(query, filter: playlists) { return hit }
        case .artist:
            if let hit = try await artist(query) { return hit }
        case .song:
            let found = try await rows(search(query, songs))
            if let hit = found.first(where: { named($0.title, in: query) }).flatMap(song) { return hit }
            // "GNX by Kendrick" is an album the model took for a song.
            if let hit = try await list(query, filter: albums, exact: true) { return hit }
            return found.lazy.compactMap(song).first
        }
        return try await rows(search(query, songs)).lazy.compactMap(song).first
    }

    /// One result: its title, the line under it ("Kendrick Lamar • GNX • 3:41"), and what its play button starts.
    private struct Row {
        let title: String
        let line: [String]
        let video: String?
        let list: String?
    }

    private static func song(_ row: Row) -> Hit? {
        guard let video = row.video else { return nil }
        return Hit(title: row.line.first.map { "\(row.title) by \($0)" } ?? row.title, link: watch(video))
    }

    /// The first album or playlist found, opened on its first song: a link to the list alone only shows it.
    private static func list(_ query: String, filter: String, exact: Bool = false) async throws -> Hit? {
        let found = try await rows(search(query, filter)).filter { $0.list != nil }
        guard let row = exact ? found.first(where: { named($0.title, in: query) }) : found.first, let id = row.list,
              let first = try await firstSong(of: id) else { return nil }
        let by = filter == albums && row.line.count > 1 ? " by \(row.line[1])" : ""
        return Hit(title: "the \(filter == albums ? "album" : "playlist") \(row.title)\(by)", link: watch(first, list: id))
    }

    /// The artist card at the top of a plain search: its button plays a shuffle of them.
    private static func artist(_ query: String) async throws -> Hit? {
        guard let card = all("musicCardShelfRenderer", in: try await search(query, nil)).first as? [String: Any],
              text(card["subtitle"]).hasPrefix("Artist"),
              let id = all("playlistId", in: card["buttons"] ?? []).first as? String,
              let first = try await firstSong(of: id) else { return nil }
        return Hit(title: "songs by \(text(card["title"]))", link: watch(first, list: id))
    }

    private static func firstSong(of list: String) async throws -> String? {
        let page = try await ask("next", ["playlistId": list])
        return all("playlistPanelVideoRenderer", in: page).lazy.compactMap { ($0 as? [String: Any])?["videoId"] as? String }.first
    }

    private static func watch(_ video: String, list: String? = nil) -> URL {
        var url = URLComponents(string: "https://music.youtube.com/watch")!
        url.queryItems = [.init(name: "v", value: video)] + (list.map { [.init(name: "list", value: $0)] } ?? [])
        return url.url!
    }

    /// Whether every word of `title` (without its "(feat. …)") is in what was asked for.
    private static func named(_ title: String, in query: String) -> Bool {
        let plain = words(title)
        return !plain.isEmpty && plain.isSubset(of: words(query))
    }

    private static func same(_ title: String, _ query: String) -> Bool { words(title) == words(query) }

    private static func words(_ s: String) -> Set<String> {
        Set(s.lowercased().replacingOccurrences(of: "\\s[(\\[].*|['’]", with: "", options: .regularExpression)
            .split { !$0.isLetter && !$0.isNumber }.map(String.init))
    }

    private static func search(_ query: String, _ filter: String?) async throws -> Any {
        var fields = ["query": query]
        fields["params"] = filter
        return try await ask("search", fields)
    }

    private static func ask(_ what: String, _ fields: [String: String]) async throws -> Any {
        var request = URLRequest(url: URL(string: "https://music.youtube.com/youtubei/v1/\(what)?prettyPrint=false")!)
        request.httpMethod = "POST"
        request.timeoutInterval = 8
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("https://music.youtube.com", forHTTPHeaderField: "Origin")
        // Not the iPhone Safari the other tools go as: told that, it leaves the songs' ids out.
        request.setValue("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15",
                         forHTTPHeaderField: "User-Agent")
        var body: [String: Any] = fields
        body["context"] = ["client": ["clientName": "WEB_REMIX", "clientVersion": "1.20250101.01.00", "hl": "en"]]
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, response) = try await PhoneTools.session.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw PhoneError.unavailable("YouTube Music didn't answer") }
        return try JSONSerialization.jsonObject(with: data)
    }

    private static func rows(_ page: Any) -> [Row] {
        all("musicResponsiveListItemRenderer", in: page).compactMap { item in
            guard let item = item as? [String: Any], let columns = item["flexColumns"] as? [[String: Any]] else { return nil }
            let lines = columns.map { text(($0["musicResponsiveListItemFlexColumnRenderer"] as? [String: Any])?["text"]) }
            guard let title = lines.first, !title.isEmpty else { return nil }
            let play = all("playNavigationEndpoint", in: item["overlay"] ?? []).first ?? []
            return Row(title: title, line: lines.count > 1 ? lines[1].components(separatedBy: " • ") : [],
                       video: (all("videoId", in: play) + all("videoId", in: item)).first as? String, list: all("playlistId", in: play).first as? String)
        }
    }

    /// The text of one of YouTube's {"runs": [{"text": …}]}.
    private static func text(_ value: Any?) -> String {
        ((value as? [String: Any])?["runs"] as? [[String: Any]] ?? []).compactMap { $0["text"] as? String }.joined()
    }

    /// Every value under `key`, however deep. Lists keep their order, which is the results' order.
    private static func all(_ key: String, in value: Any) -> [Any] {
        if let object = value as? [String: Any] {
            return (object[key].map { [$0] } ?? [])
                + object.filter { $0.key != key }.sorted { $0.key < $1.key }.flatMap { all(key, in: $0.value) }
        }
        return (value as? [Any])?.flatMap { all(key, in: $0) } ?? []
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

    /// "07:30" is the next 07:30 to come; a full date and time is that moment. Asked in the afternoon to wake someone
    /// at 7, Apple's model writes 07:00 today: a time gone by in the last day means the next one.
    private static func moment(_ text: String) -> Date? {
        if let (date, timed) = PhoneTime.parse(text), timed {
            if date > Date() { return date }
            guard date > Date().addingTimeInterval(-86_400) else { return nil }
            return Calendar.current.date(byAdding: .day, value: 1, to: date)
        }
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

    /// Whether a request is for a Shortcut: the user says so. Left to Apple's model, "open Spotify" ran a shortcut
    /// called Spotify. "Open Shortcuts" is the app.
    static func isShortcut(_ what: String, asked: String) -> Bool {
        let name = what.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return apps[name] == nil && "\(asked) \(what)".range(of: "\\bshortcut\\b", options: [.regularExpression, .caseInsensitive]) != nil
    }

    /// Run one of the user's Shortcuts by its name, or open an app or a web address.
    @MainActor
    static func open(_ what: String, shortcut: Bool) async throws -> String {
        var name = what.trimmingCharacters(in: .whitespacesAndNewlines)
        if shortcut {   // "morning shortcut" is the one called morning
            name = name.replacingOccurrences(of: "\\s+shortcut$", with: "", options: [.regularExpression, .caseInsensitive])
        }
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
        throw PhoneError.unavailable("Vision doesn't know how to open \(name). A Shortcut that opens it would work: ask for it as a shortcut.")
    }
}

// MARK: - for the computer

/// What the computer's model can have done here (`vision phone …`, vision/phoneactions.py): the same code Apple's model uses.
enum PhoneRemote {
    /// The actions, as the computer names them. Not reminders, the calendar or where the phone is: those would leave it.
    static var can: [String] {
        var can = ["play", "music", "open", "shortcut"]
        #if canImport(AlarmKit)
        if #available(iOS 26.0, *) { can += ["timer", "alarm"] }
        #endif
        return can
    }

    static func run(_ action: String, _ args: [String: Any]) async throws -> String {
        func text(_ key: String) -> String { args[key] as? String ?? "" }
        do {
            switch action {
            case "play": return try await play(text("query"), kind: PhoneMusic.Kind(rawValue: text("kind")) ?? .song, app: text("app"))
            case "music": return try await PhoneMusic.control(text("control"))
            case "open": return try await PhoneOpen.open(text("name"), shortcut: false)
            case "shortcut": return try await PhoneOpen.open(text("name"), shortcut: true)
            case "timer":
                let minutes = (args["minutes"] as? NSNumber)?.doubleValue ?? 0
                guard minutes > 0 else { throw PhoneError.unavailable("A timer needs some time on it") }
                return try await ring(minutes: minutes, at: "", label: text("label"))
            case "alarm": return try await ring(minutes: 0, at: text("time"), label: text("label"))
            default: throw PhoneError.unavailable("This iPhone's Vision can't do that: the app needs updating")
            }
        } catch {
            // iOS opens nothing for an app that isn't in front, and says only that it didn't.
            guard await UIApplication.shared.applicationState == .background else { throw error }
            throw PhoneError.unavailable("\(error.localizedDescription). The iPhone is locked or in another app, and iOS only opens apps from Vision while it's on screen.")
        }
    }

    /// PhoneMusic reads what kind of thing and which app out of the user's words; here they come already worked out.
    private static func play(_ query: String, kind: PhoneMusic.Kind, app: String) async throws -> String {
        var asked = query
        if kind == .album || kind == .radio { asked += " \(kind.rawValue)" }
        if let name = ["youtube": "youtube music", "spotify": "spotify", "apple": "apple music"][app] { asked += " on \(name)" }
        return try await PhoneMusic.play(query, kind: kind, asked: asked)
    }

    private static func ring(minutes: Double, at time: String, label: String) async throws -> String {
        #if canImport(AlarmKit)
        if #available(iOS 26.0, *) { return try await PhoneAlarms.set(minutes: minutes, at: time, label: label) }
        #endif
        throw PhoneError.unavailable("Timers and alarms need iOS 26")
    }
}

// MARK: - as Foundation Models tools

#if canImport(FoundationModels)
@available(iOS 26.0, *)
struct MusicTool: Tool {
    let chat: String
    let name = "music"
    let description = "Plays music on this iPhone: a song, artist, album, playlist or radio station. Also pauses, resumes and skips it. Use it whenever the user says play, put on, pause or skip; it finds the music itself, so never search the web first. Not for questions about music."

    @Generable
    struct Arguments {
        @Guide(description: "play: start something. pause: stop the music. resume: carry on. next: skip this song. previous: go back a song",
               .anyOf(["play", "pause", "resume", "next", "previous"]))
        var action: String
        @Guide(description: "For play: what the user asked for, in their words, with the artist if they named one, like \"Bohemian Rhapsody Queen\" or \"chill lofi\"; otherwise empty")
        var query: String
        @Guide(description: "What the query names: playlist for a mood or a genre, song if unsure", .anyOf(["song", "artist", "album", "playlist", "radio"]))
        var kind: String
    }

    func call(arguments: Arguments) async throws -> String {
        if arguments.action == "play" {
            let asked = await PhoneRunner.shared.asked[chat] ?? ""
            let kind = PhoneMusic.Kind(rawValue: arguments.kind) ?? .song
            let said = await PhoneTools.run(chat, name: "Music", detail: arguments.query) {
                try await PhoneMusic.play(arguments.query, kind: kind, asked: asked)
            }
            if PhoneMusic.plain(asked) != nil { await PhoneRunner.shared.answer(said, in: chat) }
            return said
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
    let description = "Opens an app or a website, or runs one of the user's Shortcuts. Not for playing music."

    @Generable
    struct Arguments {
        @Guide(description: "The app's name, the web address, or the shortcut's name")
        var name: String
    }

    func call(arguments: Arguments) async throws -> String {
        let shortcut = PhoneOpen.isShortcut(arguments.name, asked: await PhoneRunner.shared.asked[chat] ?? "")
        return await PhoneTools.run(chat, name: shortcut ? "Shortcut" : "Open", detail: arguments.name) {
            try await PhoneOpen.open(arguments.name, shortcut: shortcut)
        }
    }
}
#endif
