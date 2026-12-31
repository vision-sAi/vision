import CryptoKit
import Foundation
import Security

/// The key the machine seals notifications and the threads' card with (vision/push.py,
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
