import CryptoKit
import Foundation
import Security

/// The key the machine seals notifications and the chats' card with (vision/push.py,
/// vision/liveactivity.py). The app makes it once, hands it to `vision serve` over the paired connection,
/// and keeps it in a keychain group the notification extension shares, so a push can be unsealed while the
/// app is shut. A Live Activity is drawn where there is no keychain at all, so the app also leaves a copy in
/// the app group's container for the card. Apple, and a relay if one is used, carry them but never have it.
enum PushKey {
    private static let service = "vision.push"
    private static let account = "key"
    /// `<team>.<bundle id>.push`, written into each target's Info.plist at build time.
    private static var group: String? { Bundle.main.object(forInfoDictionaryKey: "VisionKeychainGroup") as? String }
    /// `group.<bundle id>`: the app's and the card's shared container, which holds the copy.
    private static var shared: URL? {
        guard let id = Bundle.main.object(forInfoDictionaryKey: "VisionAppGroup") as? String, !id.isEmpty else { return nil }
        return FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: id)?.appendingPathComponent("push.key")
    }

    private static var query: [String: Any] {
        var q: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        if let group, !group.isEmpty { q[kSecAttrAccessGroup as String] = group }
        return q
    }

    static func load() -> SymmetricKey? { stored() ?? copied() }

    /// The keychain's, the only one the notification extension can read.
    private static func stored() -> SymmetricKey? {
        var q = query
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &item) == errSecSuccess, let data = item as? Data, data.count == 32 else { return nil }
        return SymmetricKey(data: data)
    }

    /// The app group's copy.
    private static func copied() -> SymmetricKey? {
        guard let shared, let data = try? Data(contentsOf: shared), data.count == 32 else { return nil }
        return SymmetricKey(data: data)
    }

    /// The key, made on first use. Readable after the first unlock, so a push that lands on a locked phone opens.
    /// A phone restored from a backup can have the copy and no keychain entry: the copy goes back into the
    /// keychain, or the extension could open nothing and every notification would be the stand-in.
    static func loadOrCreate() -> SymmetricKey {
        if let key = stored() {
            share(key)
            return key
        }
        let key = copied() ?? SymmetricKey(size: .bits256)
        var q = query
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        q[kSecValueData as String] = key.withUnsafeBytes { Data($0) }
        SecItemDelete(query as CFDictionary)
        SecItemAdd(q as CFDictionary, nil)
        share(key)
        return key
    }

    /// The copy for the card, rewritten only when it differs; readable after the first unlock, like the keychain's.
    private static func share(_ key: SymmetricKey) {
        guard let shared else { return }
        let data = key.withUnsafeBytes { Data($0) }
        guard (try? Data(contentsOf: shared)) != data else { return }
        try? data.write(to: shared, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    static func base64(_ key: SymmetricKey) -> String {
        key.withUnsafeBytes { Data($0) }.base64EncodedString()
    }

    struct Message: Decodable {
        var title: String
        var body: String
        var chat: String
        /// The computer that sent it (its machine id), so a phone paired with several opens it there; nil from an older Vision.
        var machine: String?
        /// A project thread's news: a tap opens that thread (absent from everything else, and from an older Vision).
        var project: String?
        var thread: String?
        /// Buttons on it: "land" (Land `thread`) or "permission" (Allow /
        /// Allow for this turn / Deny on `chat`'s Run this?, `approval` saying which asking).
        var category: String?
        var approval: String?
        /// "passive" (quiet hours: no sound, the screen stays dark) or "timeSensitive" (through a Focus); nil: as usual.
        var level: String?
        /// Shown Time Sensitive, through Focus and the summary: a reminder, a watch that fired (nil from an older Vision).
        var urgent: Bool?
        /// A picture on the computer to show on it (GET /image): what a thread that stopped showed last.
        var picture: String?
    }

    /// A sealed notification opened.
    static func open(_ enc: String) -> Message? {
        guard let plain = unseal(enc) else { return nil }
        return try? JSONDecoder().decode(Message.self, from: plain)
    }

    /// What the machine sealed: base64 of nonce + ciphertext + tag (AES-256-GCM), holding JSON.
    static func unseal(_ enc: String) -> Data? {
        guard let key = load(), let raw = Data(base64Encoded: enc),
              let box = try? AES.GCM.SealedBox(combined: raw) else { return nil }
        return try? AES.GCM.open(box, using: key)
    }
}

/// The app's pairing (the computer's addresses, main one first, and the key), copied where the widgets and the
/// notification extension can read it: the keychain group the app shares with its extensions (VisionKeychainGroup in each Info.plist, as PushKey).
/// Readable after the first unlock, so a widget refreshing on a locked phone still can.
enum SharedPairing {
    struct Pairing: Codable, Equatable {
        var addresses: [String]
        var token: String
    }

    private static let service = "vision.pairing"
    private static var group: String? { Bundle.main.object(forInfoDictionaryKey: "VisionKeychainGroup") as? String }

    private static func query(_ account: String = "current") -> [String: Any] {
        var q: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                kSecAttrService as String: service,
                                kSecAttrAccount as String: account]
        if let group, !group.isEmpty { q[kSecAttrAccessGroup as String] = group }
        return q
    }

    private static func read(_ account: String) -> Data? {
        var q = query(account)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &item) == errSecSuccess else { return nil }
        return item as? Data
    }

    private static func write(_ data: Data?, _ account: String) {
        SecItemDelete(query(account) as CFDictionary)
        guard let data else { return }
        var q = query(account)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        q[kSecValueData as String] = data
        SecItemAdd(q as CFDictionary, nil)
    }

    static func load() -> Pairing? {
        read("current").flatMap { try? JSONDecoder().decode(Pairing.self, from: $0) }
    }

    /// Kept in step with the app's pairing; nil (unpaired) takes it away.
    static func save(_ pairing: Pairing?) {
        guard pairing != load() else { return }
        guard let pairing, !pairing.token.isEmpty, !pairing.addresses.isEmpty else { write(nil, "current"); return }
        write(try? JSONEncoder().encode(pairing), "current")
    }

    /// Every paired computer that has said its machine id, by that id: a notification's buttons answer the
    /// computer that sent it (ScoutActions), whichever is in use.
    static func loadMachines() -> [String: Pairing] {
        read("machines").flatMap { try? JSONDecoder().decode([String: Pairing].self, from: $0) } ?? [:]
    }

    static func saveMachines(_ machines: [String: Pairing]) {
        guard machines != loadMachines() else { return }
        write(machines.isEmpty ? nil : try? JSONEncoder().encode(machines), "machines")
    }
}

/// Where a request that carries the pairing key may really go.
///
/// HTTPS says who answers, so such an address is used as it is. Plain http (the computer's Wi-Fi address, used when the
/// main one doesn't answer) says nothing: on somebody else's Wi-Fi the same address is another machine, and on the home
/// one anything between the phone and the computer reads what crosses. So before the key goes anywhere, whatever
/// answers proves it holds the key without being told it: the app sends a random nonce (POST /prove) and it must come
/// back signed with the key. With the proof comes, signed the same way, where that computer answers over HTTPS and the
/// fingerprint of its certificate (vision/tls.py). The request then goes there, to what presents exactly that
/// certificate (`Pinned`), and neither the key nor anything else crosses in the clear. A proof is good for a short
/// while, then asked for again.
///
/// A Vision from before /prove can't answer (404). It is taken on trust, over plain http as before, only until the
/// computer has proved itself once or has said over HTTPS that it can (`proves`): after that, "I can't prove it" from
/// its address is a no.
enum Proven {
    private static let goodFor: TimeInterval = 120
    private static let lock = NSLock()
    private static var good: [String: (until: Date, port: Int, pin: String)] = [:]   // origin + key → …, port 0: no HTTPS there
    private static var pins: [String: String] = [:]                                   // host:port → its certificate's fingerprint

    /// A session that takes a computer's own certificate where, and only where, its fingerprint is the one it signed.
    static let session = URLSession(configuration: .default, delegate: Pinned(), delegateQueue: nil)

    private static func plain(_ url: URL) -> String? {
        guard let scheme = url.scheme?.lowercased(), let host = url.host?.lowercased() else { return nil }
        let bare = host.contains(":") ? "[\(host)]" : host
        return "http://\(bare):\(url.port ?? (scheme == "https" || scheme == "wss" ? 443 : 80))"
    }

    static func tag(_ token: String) -> String {
        SHA256.hash(data: Data(token.utf8)).prefix(8).map { String(format: "%02x", $0) }.joined()
    }

    private static func hex(_ mac: HMAC<SHA256>.MAC) -> String { mac.map { String(format: "%02x", $0) }.joined() }

    private static func signed(_ text: String, _ token: String) -> String {
        hex(HMAC<SHA256>.authenticationCode(for: Data(text.utf8), using: SymmetricKey(data: Data(token.utf8))))
    }

    /// Compared whole, in time that doesn't depend on where they differ.
    private static func same(_ a: String, _ b: String) -> Bool {
        a.utf8.count == b.utf8.count && zip(a.utf8, b.utf8).reduce(0) { $0 | ($1.0 ^ $1.1) } == 0
    }

    /// Needs no proof: HTTPS, or this very device (the simulator's test server).
    private static func trusted(_ url: URL) -> Bool {
        guard let scheme = url.scheme?.lowercased(), let host = url.host?.lowercased() else { return false }
        return scheme == "https" || scheme == "wss" || host == "localhost" || host == "127.0.0.1" || host == "::1"
    }

    /// `url` at the computer's HTTPS port (`port` 0: it has none, and the address stays as it is).
    private static func moved(_ url: URL, port: Int, pin: String) -> URL? {
        guard port > 0, var parts = URLComponents(url: url, resolvingAgainstBaseURL: false), let host = url.host?.lowercased() else { return url }
        parts.scheme = parts.scheme?.lowercased() == "ws" ? "wss" : "https"
        parts.port = port
        lock.lock(); pins["\(host):\(port)"] = pin; lock.unlock()
        return parts.url
    }

    /// The fingerprint `host:port` must present, when it is a computer's own HTTPS port.
    static func pin(_ host: String, _ port: Int) -> String? {
        lock.lock(); defer { lock.unlock() }
        return pins["\(host.lowercased()):\(port)"]
    }

    /// The computer with this key has proved itself, or said over HTTPS that it can: no address of its is trusted unproved again.
    static func proves(_ token: String) {
        guard !token.isEmpty else { return }
        UserDefaults.standard.set(true, forKey: "vision.proved.\(tag(token))")
    }

    /// Without asking: where `url` goes if that is known now (HTTPS, or proved a moment ago), else nil. For what can't wait.
    static func known(_ url: URL, token: String) -> URL? {
        if trusted(url) { return url }
        guard let origin = plain(url) else { return nil }
        lock.lock()
        let kept = good["\(origin) \(tag(token))"]
        lock.unlock()
        guard let kept, kept.until > Date() else { return nil }
        return moved(url, port: kept.port, pin: kept.pin)
    }

    /// Where a request for `url` carrying `token` goes, asking for proof when it is due. Nil: nowhere, the key stays here.
    static func route(_ url: URL, token: String) async -> URL? {
        if let known = known(url, token: token) { return known }
        guard !token.isEmpty, let origin = plain(url), let ask = URL(string: origin + "/prove") else { return nil }
        var bytes = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else { return nil }
        let nonce = Data(bytes).base64EncodedString()
        var req = URLRequest(url: ask)
        req.httpMethod = "POST"
        req.timeoutInterval = 6
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["nonce": nonce, "key": tag(token)])   // which key is held, never the key
        guard let (data, response) = try? await URLSession.shared.data(for: req), let http = response as? HTTPURLResponse else { return nil }
        let slot = "\(origin) \(tag(token))"
        if http.statusCode == 404 || http.statusCode == 405 {
            // Taken on trust for as long as a proof is, so that it isn't asked again with every request.
            guard !UserDefaults.standard.bool(forKey: "vision.proved.\(tag(token))") else { return nil }
            lock.lock(); good[slot] = (Date().addingTimeInterval(goodFor), 0, ""); lock.unlock()
            return url
        }
        guard http.statusCode == 200, let said = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let proof = said["proof"] as? String, same(proof, signed("vision prove\n\(nonce)", token)) else { return nil }
        // Where it answers over HTTPS, which only the computer can say: signed with the key, "nowhere" included.
        let tls = said["tls"] as? [String: Any]
        let port = tls?["port"] as? Int ?? 0, pin = (tls?["pin"] as? String ?? "").lowercased()
        if let vouched = said["tls_proof"] as? String {
            guard same(vouched, signed("vision tls\n\(nonce)\n\(port)\n\(pin)", token)) else { return nil }
        } else if port != 0 {
            return nil
        }
        proves(token)
        lock.lock(); good[slot] = (Date().addingTimeInterval(goodFor), port, pin); lock.unlock()
        return moved(url, port: port, pin: pin)
    }

    /// The fingerprint a presented certificate has: SHA-256 of it as sent, in hex (tls.fingerprint).
    static func fingerprint(_ trust: SecTrust) -> String? {
        guard let leaf = (SecTrustCopyCertificateChain(trust) as? [SecCertificate])?.first else { return nil }
        return SHA256.hash(data: SecCertificateCopyData(leaf) as Data).map { String(format: "%02x", $0) }.joined()
    }
}

/// Takes a computer's self-made certificate at its own HTTPS port when its fingerprint is the one it signed, and
/// nothing else there; everywhere else certificates are checked as usual.
final class Pinned: NSObject, URLSessionDelegate {
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust, let trust = space.serverTrust,
              let pin = Proven.pin(space.host, space.port) else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        if Proven.fingerprint(trust) == pin {
            completionHandler(.useCredential, URLCredential(trust: trust))
        } else {
            completionHandler(.cancelAuthenticationChallenge, nil)
        }
    }
}
