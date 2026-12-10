import CoreLocation
import Foundation
#if canImport(FoundationModels)
import FoundationModels
#endif

// Tools the phone's own model can call mid-reply: the weather (Open-Meteo: no key, nothing to set up on an
// Apple account) and the web (DuckDuckGo's plain results page, and a page read as text). Apple's model calls
// them through Foundation Models; each call shows in the reply as a tool row, like the computer's.
// What they return is kept short: Apple's model reads about 4,000 tokens in all.

/// A call a phone model made, for its row in the reply.
struct PhoneToolEvent: Sendable {
    let id: String
    let name: String       // "Weather", "WebSearch", "WebFetch": the names the rows already know
    let detail: String
    var done = false
    var output = ""
    var isError = false
}

enum PhoneTools {
    /// Calls, one per tool use, to the chat whose reply made them (PhoneRunner hands them to VisionClient).
    static func report(_ chat: String, _ event: PhoneToolEvent) {
        Task { @MainActor in PhoneRunner.shared.onTool?(chat, event) }
    }

    /// Run `work` as a tool call shown in chat `chat`: its row opens, then closes with what came back. A failure
    /// becomes words for the model to pass on, not an error that ends the reply.
    static func run(_ chat: String, name: String, detail: String, _ work: () async throws -> String) async -> String {
        var event = PhoneToolEvent(id: UUID().uuidString, name: name, detail: detail)
        report(chat, event)
        do {
            let output = try await work()
            event.done = true
            event.output = output
            report(chat, event)
            return output
        } catch {
            event.done = true
            event.isError = true
            event.output = error.localizedDescription
            report(chat, event)
            return "That didn't work: \(error.localizedDescription)"
        }
    }

    static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral   // no cookies kept between searches
        config.timeoutIntervalForRequest = 15
        config.httpAdditionalHeaders = ["User-Agent": browserAgent, "Accept-Language": Locale.preferredLanguages.first ?? "en"]
        return URLSession(configuration: config)
    }()

    /// An ordinary Safari's: some sites turn away anything that looks like a script.
    static let browserAgent = "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1"

    static func get(_ url: URL, limit: Int = 2_000_000) async throws -> (Data, HTTPURLResponse) {
        let (data, response) = try await session.data(from: url)
        guard let http = response as? HTTPURLResponse else { throw PhoneError.unavailable("No answer from \(url.host() ?? "the site")") }
        guard (200..<300).contains(http.statusCode) else { throw PhoneError.unavailable("\(url.host() ?? "The site") answered \(http.statusCode)") }
        return (data.prefix(limit), http)
    }
}

// MARK: - weather

enum PhoneWeather {
    private struct Place: Decodable {
        let name: String
        let latitude: Double
        let longitude: Double
        let admin1: String?
        let country: String?
        let country_code: String?
    }

    /// The weather now, the next hours and the next two days, in words for the model. `place` empty: where the
    /// phone is (it asks for location the first time).
    static func report(place: String) async throws -> String {
        let trimmed = place.trimmingCharacters(in: .whitespacesAndNewlines)
        let spot: (name: String, lat: Double, lon: Double)
        if trimmed.isEmpty || ["here", "my location", "current location", "where i am"].contains(trimmed.lowercased()) {
            let here = try await LocationOnce.current()
            let name = (try? await PhoneLife.placeName(here)).map { "\($0) (where you are)" } ?? "where you are"
            spot = (name, here.coordinate.latitude, here.coordinate.longitude)
        } else {
            let found = try await geocode(trimmed)
            spot = ([found.name, found.admin1, found.country].compactMap { $0 }.joined(separator: ", "), found.latitude, found.longitude)
        }
        return try await forecast(spot.name, lat: spot.lat, lon: spot.lon)
    }

    /// "Austin, TX" → Austin in Texas: the name before the comma is looked up, the rest picks among the matches.
    private static func geocode(_ place: String) async throws -> Place {
        let parts = place.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }
        var query = URLComponents(string: "https://geocoding-api.open-meteo.com/v1/search")!
        query.queryItems = [.init(name: "name", value: parts[0]), .init(name: "count", value: "10"),
                            .init(name: "language", value: "en"), .init(name: "format", value: "json")]
        struct Found: Decodable { let results: [Place]? }
        let (data, _) = try await PhoneTools.get(query.url!)
        let places = try JSONDecoder().decode(Found.self, from: data).results ?? []
        guard !places.isEmpty else { throw PhoneError.unavailable("No place called \(place)") }
        guard parts.count > 1 else { return places[0] }
        let hint = parts[1...].joined(separator: " ").lowercased()
        let states = ["al": "alabama", "ak": "alaska", "az": "arizona", "ar": "arkansas", "ca": "california", "co": "colorado",
                      "ct": "connecticut", "de": "delaware", "fl": "florida", "ga": "georgia", "hi": "hawaii", "id": "idaho",
                      "il": "illinois", "in": "indiana", "ia": "iowa", "ks": "kansas", "ky": "kentucky", "la": "louisiana",
                      "me": "maine", "md": "maryland", "ma": "massachusetts", "mi": "michigan", "mn": "minnesota",
                      "ms": "mississippi", "mo": "missouri", "mt": "montana", "ne": "nebraska", "nv": "nevada",
                      "nh": "new hampshire", "nj": "new jersey", "nm": "new mexico", "ny": "new york", "nc": "north carolina",
                      "nd": "north dakota", "oh": "ohio", "ok": "oklahoma", "or": "oregon", "pa": "pennsylvania",
                      "ri": "rhode island", "sc": "south carolina", "sd": "south dakota", "tn": "tennessee", "tx": "texas",
                      "ut": "utah", "vt": "vermont", "va": "virginia", "wa": "washington", "wv": "west virginia",
                      "wi": "wisconsin", "wy": "wyoming", "dc": "district of columbia", "uk": "united kingdom"]
        let wanted = states[hint] ?? hint
        return places.first { p in
            [p.admin1, p.country, p.country_code].compactMap { $0?.lowercased() }.contains { $0 == wanted || $0.hasPrefix(wanted) }
        } ?? places[0]
    }

    private static func forecast(_ name: String, lat: Double, lon: Double) async throws -> String {
        let us = Locale.current.measurementSystem == .us
        var query = URLComponents(string: "https://api.open-meteo.com/v1/forecast")!
        query.queryItems = [
            .init(name: "latitude", value: String(lat)), .init(name: "longitude", value: String(lon)),
            .init(name: "current", value: "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation"),
            .init(name: "hourly", value: "temperature_2m,precipitation_probability,weather_code"),
            .init(name: "daily", value: "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"),
            .init(name: "timezone", value: "auto"), .init(name: "forecast_days", value: "3"),
            .init(name: "temperature_unit", value: us ? "fahrenheit" : "celsius"),
            .init(name: "wind_speed_unit", value: us ? "mph" : "kmh"),
        ]
        struct Answer: Decodable {
            struct Now: Decodable {
                let time: String
                let temperature_2m: Double
                let apparent_temperature: Double
                let weather_code: Int
                let wind_speed_10m: Double
                let precipitation: Double
            }
            struct Hours: Decodable {
                let time: [String]
                let temperature_2m: [Double?]
                let precipitation_probability: [Int?]
                let weather_code: [Int?]
            }
            struct Days: Decodable {
                let time: [String]
                let weather_code: [Int?]
                let temperature_2m_max: [Double?]
                let temperature_2m_min: [Double?]
                let precipitation_probability_max: [Int?]
            }
            let current: Now
            let hourly: Hours
            let daily: Days
        }
        let (data, _) = try await PhoneTools.get(query.url!)
        let a = try JSONDecoder().decode(Answer.self, from: data)
        let deg = us ? "°F" : "°C", wind = us ? "mph" : "km/h"
        let t = { (v: Double?) in v.map { "\(Int($0.rounded()))\(deg)" } ?? "?" }
        var lines = ["\(name), local time \(a.current.time.suffix(5)).",
                     "Now: \(t(a.current.temperature_2m)) (feels like \(t(a.current.apparent_temperature))), "
                     + "\(words(a.current.weather_code)), wind \(Int(a.current.wind_speed_10m.rounded())) \(wind)"
                     + (a.current.precipitation > 0 ? ", raining now" : "") + "."]
        // The next twelve hours, every three, from the hour it is there now.
        if let start = a.hourly.time.firstIndex(where: { $0 >= a.current.time.prefix(13) + ":00" }) {
            let hours = stride(from: start + 3, to: min(start + 15, a.hourly.time.count), by: 3).map { i in
                "\(a.hourly.time[i].suffix(5)) \(t(a.hourly.temperature_2m[i])) \(words(a.hourly.weather_code[i] ?? 0)) \(a.hourly.precipitation_probability[i] ?? 0)% rain"
            }
            if !hours.isEmpty { lines.append("Next hours: " + hours.joined(separator: "; ") + ".") }
        }
        for (i, label) in ["Today", "Tomorrow", "The day after"].enumerated() where i < a.daily.time.count {
            lines.append("\(label): \(words(a.daily.weather_code[i] ?? 0)), high \(t(a.daily.temperature_2m_max[i])), "
                         + "low \(t(a.daily.temperature_2m_min[i])), rain chance \(a.daily.precipitation_probability_max[i] ?? 0)%.")
        }
        return lines.joined(separator: "\n")
    }

    /// The WMO weather code in plain words.
    static func words(_ code: Int) -> String {
        switch code {
        case 0: "clear"
        case 1: "mostly clear"
        case 2: "partly cloudy"
        case 3: "cloudy"
        case 45, 48: "fog"
        case 51, 53, 55: "drizzle"
        case 56, 57: "freezing drizzle"
        case 61: "light rain"
        case 63: "rain"
        case 65: "heavy rain"
        case 66, 67: "freezing rain"
        case 71: "light snow"
        case 73: "snow"
        case 75: "heavy snow"
        case 77: "snow grains"
        case 80, 81: "showers"
        case 82: "heavy showers"
        case 85, 86: "snow showers"
        case 95: "thunderstorms"
        case 96, 99: "thunderstorms with hail"
        default: "unsettled"
        }
    }
}

/// One location fix, asking for permission the first time.
@MainActor
final class LocationOnce: NSObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private var waiting: CheckedContinuation<CLLocation, Error>?
    private static var current: LocationOnce?

    static func current() async throws -> CLLocation {
        let finder = LocationOnce()
        current = finder
        defer { current = nil }
        return try await withCheckedThrowingContinuation { continuation in
            finder.waiting = continuation
            finder.manager.delegate = finder
            finder.manager.desiredAccuracy = kCLLocationAccuracyKilometer   // a town is plenty for the weather
            switch finder.manager.authorizationStatus {
            case .notDetermined: finder.manager.requestWhenInUseAuthorization()
            case .denied, .restricted: finder.finish(.failure(PhoneError.unavailable("Location is off for Vision. Name a place instead.")))
            default: finder.manager.requestLocation()
            }
        }
    }

    private func finish(_ result: Result<CLLocation, Error>) {
        waiting?.resume(with: result)
        waiting = nil
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        Task { @MainActor in
            switch manager.authorizationStatus {
            case .authorizedWhenInUse, .authorizedAlways: manager.requestLocation()
            case .denied, .restricted: self.finish(.failure(PhoneError.unavailable("Location is off for Vision. Name a place instead.")))
            default: break
            }
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let last = locations.last else { return }
        Task { @MainActor in self.finish(.success(last)) }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        Task { @MainActor in self.finish(.failure(PhoneError.unavailable("Couldn't find where you are. Name a place instead."))) }
    }
}

// MARK: - web

enum PhoneWeb {
    struct Hit {
        let title: String
        let url: String
        let snippet: String
    }

    /// The first results for `query` from DuckDuckGo's plain HTML page.
    static func search(_ query: String) async throws -> [Hit] {
        var url = URLComponents(string: "https://html.duckduckgo.com/html/")!
        url.queryItems = [.init(name: "q", value: query)]
        let (data, _) = try await PhoneTools.get(url.url!)
        let page = String(decoding: data, as: UTF8.self)
        // Each result: <a class="result__a" href="URL">title</a> … <a class="result__snippet" …>snippet</a>
        let links = matches(#"class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>"#, in: page)
        let snippets = matches(#"class="result__snippet"[^>]*>(.*?)</a>"#, in: page).map { $0[0] }
        var hits: [Hit] = []
        for (i, link) in links.enumerated() {
            guard let target = resolve(link[0]), !target.contains("duckduckgo.com/y.js") else { continue }   // ads go through y.js
            hits.append(Hit(title: text(link[1]), url: target, snippet: i < snippets.count ? text(snippets[i]) : ""))
            if hits.count == 5 { break }
        }
        if hits.isEmpty && page.contains("anomaly") { throw PhoneError.unavailable("DuckDuckGo wants a check that it isn't a robot. Try again in a minute.") }
        return hits
    }

    /// The results as the model reads them.
    static func describe(_ hits: [Hit], for query: String) -> String {
        guard !hits.isEmpty else { return "No results for \(query)." }
        return hits.enumerated().map { i, hit in
            "\(i + 1). \(hit.title)\n\(hit.url)\n\(hit.snippet)"
        }.joined(separator: "\n\n")
    }

    /// A web page as plain text: its title and the start of what it says.
    static func read(_ address: String, characters: Int = 2_500) async throws -> String {
        var address = address.trimmingCharacters(in: .whitespacesAndNewlines)
        if !address.contains("://") { address = "https://" + address }
        guard let url = URL(string: address), ["http", "https"].contains(url.scheme?.lowercased() ?? "") else {
            throw PhoneError.unavailable("That isn't a web address")
        }
        let (data, response) = try await PhoneTools.get(url)
        let kind = (response.value(forHTTPHeaderField: "Content-Type") ?? "").lowercased()
        let raw = String(decoding: data, as: UTF8.self)
        guard kind.isEmpty || kind.contains("html") || kind.contains("text") || kind.contains("json") else {
            throw PhoneError.unavailable("That page is a file (\(kind)), not text")
        }
        guard kind.contains("html") || raw.contains("<html") else { return String(raw.prefix(characters)) }
        let title = matches(#"<title[^>]*>(.*?)</title>"#, in: raw).first.map { text($0[0]) } ?? ""
        var body = raw
        for tag in ["script", "style", "noscript", "svg", "nav", "header", "footer", "form", "aside"] {
            body = body.replacingOccurrences(of: "<\(tag)\\b[^>]*>.*?</\(tag)>", with: " ", options: [.regularExpression, .caseInsensitive])
        }
        if let main = matches(#"<(?:main|article)\b[^>]*>(.*)</(?:main|article)>"#, in: body).first?[0], main.count > 500 { body = main }
        body = body.replacingOccurrences(of: "<(br|/p|/h[1-6]|/li|/tr|/div)\\b[^>]*>", with: "\n", options: [.regularExpression, .caseInsensitive])
        var plain = text(body, keepLines: true)
        if plain.count > characters { plain = String(plain.prefix(characters)) + "…" }
        return (title.isEmpty ? "" : title + "\n\n") + plain
    }

    /// DuckDuckGo's own redirect (//duckduckgo.com/l/?uddg=…) unwrapped to where it goes.
    private static func resolve(_ href: String) -> String? {
        let decoded = entities(href)
        let full = decoded.hasPrefix("//") ? "https:" + decoded : decoded
        guard let parts = URLComponents(string: full) else { return nil }
        if parts.host?.hasSuffix("duckduckgo.com") == true, let target = parts.queryItems?.first(where: { $0.name == "uddg" })?.value {
            return target
        }
        return full.hasPrefix("http") ? full : nil
    }

    private static func matches(_ pattern: String, in text: String) -> [[String]] {
        guard let regex = try? NSRegularExpression(pattern: pattern, options: [.dotMatchesLineSeparators, .caseInsensitive]) else { return [] }
        let range = NSRange(text.startIndex..., in: text)
        return regex.matches(in: text, range: range).map { m in
            (1..<m.numberOfRanges).map { i in Range(m.range(at: i), in: text).map { String(text[$0]) } ?? "" }
        }
    }

    /// Markup out, entities decoded, whitespace squeezed (blank lines kept short when `keepLines`).
    private static func text(_ html: String, keepLines: Bool = false) -> String {
        var s = html.replacingOccurrences(of: "<[^>]+>", with: " ", options: .regularExpression)
        s = entities(s)
        if keepLines {
            s = s.replacingOccurrences(of: "[ \t\u{00A0}]+", with: " ", options: .regularExpression)
            s = s.replacingOccurrences(of: "\\s*\n\\s*", with: "\n", options: .regularExpression)
            s = s.replacingOccurrences(of: "\n{2,}", with: "\n", options: .regularExpression)
        } else {
            s = s.replacingOccurrences(of: "\\s+", with: " ", options: .regularExpression)
        }
        return s.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private static func entities(_ s: String) -> String {
        var out = s
        for (name, char) in [("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", "\""), ("&#39;", "'"), ("&#x27;", "'"),
                             ("&apos;", "'"), ("&nbsp;", " "), ("&ndash;", "-"), ("&mdash;", "-"), ("&hellip;", "…"),
                             ("&rsquo;", "'"), ("&lsquo;", "'"), ("&rdquo;", "\""), ("&ldquo;", "\""),
                             ("&middot;", "·"), ("&bull;", "•"), ("&copy;", "©"), ("&reg;", "®"), ("&trade;", "™"), ("&deg;", "°"),
                             ("&euro;", "€"), ("&pound;", "£"), ("&times;", "×"), ("&laquo;", "«"), ("&raquo;", "»")] {
            out = out.replacingOccurrences(of: name, with: char)
        }
        // Numbered ones: &#8217; and &#x2019;
        let regex = try! NSRegularExpression(pattern: "&#(x?)([0-9a-fA-F]+);")
        for m in regex.matches(in: out, range: NSRange(out.startIndex..., in: out)).reversed() {
            guard let whole = Range(m.range, in: out), let hexMark = Range(m.range(at: 1), in: out), let digits = Range(m.range(at: 2), in: out),
                  let value = UInt32(out[digits], radix: out[hexMark].isEmpty ? 10 : 16), let scalar = Unicode.Scalar(value) else { continue }
            out.replaceSubrange(whole, with: String(Character(scalar)))
        }
        return out
    }
}

// MARK: - as Foundation Models tools

#if canImport(FoundationModels)
@available(iOS 26.0, *)
struct WeatherTool: Tool {
    let chat: String
    let name = "weather"
    let description = "Gets the current weather and the forecast for the next three days. With no place named, it uses where the user is: call it with an empty place rather than asking them."

    @Generable
    struct Arguments {
        @Guide(description: "The town or city the user named, with its state or country, like \"Austin, TX\" or \"Lisbon, Portugal\". Leave it empty when they named none: that means where they are now.")
        var place: String
    }

    func call(arguments: Arguments) async throws -> String {
        let place = arguments.place.trimmingCharacters(in: .whitespacesAndNewlines)
        return await PhoneTools.run(chat, name: "Weather", detail: place.isEmpty ? "here" : place) {
            try await PhoneWeather.report(place: place)
        }
    }
}

@available(iOS 26.0, *)
struct WebSearchTool: Tool {
    let chat: String
    let name = "search_web"
    let description = "Searches the web. Use it for news, prices, opening hours, sports results and anything recent or that you aren't sure of. Returns the top results with their addresses."

    @Generable
    struct Arguments {
        @Guide(description: "What to search for, in a few words")
        var query: String
    }

    func call(arguments: Arguments) async throws -> String {
        await PhoneTools.run(chat, name: "WebSearch", detail: arguments.query) {
            PhoneWeb.describe(try await PhoneWeb.search(arguments.query), for: arguments.query)
        }
    }
}

@available(iOS 26.0, *)
struct ReadPageTool: Tool {
    let chat: String
    let name = "read_page"
    let description = "Reads a web page as text, usually one from search_web's results, when its snippet isn't enough."

    @Generable
    struct Arguments {
        @Guide(description: "The page's full address, starting https://")
        var url: String
    }

    func call(arguments: Arguments) async throws -> String {
        await PhoneTools.run(chat, name: "WebFetch", detail: arguments.url) {
            try await PhoneWeb.read(arguments.url)
        }
    }
}

@available(iOS 26.0, *)
extension PhoneTools {
    static func apple(chat: String) -> [any Tool] {
        [WeatherTool(chat: chat), WebSearchTool(chat: chat), ReadPageTool(chat: chat),
         RemindersTool(chat: chat), CalendarTool(chat: chat), WhereTool(chat: chat),
         MusicTool(chat: chat), AlarmTool(chat: chat), OpenTool(chat: chat)]
    }
}
#endif
