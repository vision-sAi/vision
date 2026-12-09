import CryptoKit
import DeviceCheck
import Foundation

/// The push relay of the account this copy of the app was built under (relay/ in the repository): the server
/// that holds that account's APNs key, so the machine this phone is paired with can notify it without ever
/// holding the key.
///
/// The phone signs itself up there with App Attest, which proves to the relay that this is a genuine copy of
/// the app, and gets a secret back. It tells the relay which push tokens are its own, signed with the attested
/// key, and hands the relay's address and the secret to the machine with each token it registers there
/// (VisionClient.registerPush). The secret reaches this phone's tokens and no others.
///
/// A build with no relay (PUSH_RELAY_HOST empty: one's own copy, pushed to with one's own key) does none of it.
actor PushRelay {
    static let shared = PushRelay()

    /// `https://<PUSH_RELAY_HOST>`, from the build; nil in a build without a relay.
    static var base: URL? {
        let host = (Bundle.main.object(forInfoDictionaryKey: "VisionPushRelay") as? String ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        return host.isEmpty ? nil : URL(string: "https://\(host)")
    }

    private enum Failure: Error {
        /// The relay does not know this phone (its records are gone), or iOS no longer has the key: sign up afresh.
        case unknown
        case refused
    }

    private enum Keys {
        static let keyId = "relayKeyId"       // keychain: the App Attest key the relay knows this phone by
        static let secret = "relaySecret"     // keychain: what the machine sends with each push
        static let held = "relayTokens"       // defaults: this phone's push tokens, by kind
        static let accepted = "relayAccepted" // defaults: the ones the relay last took
    }

    /// The tokens Apple has given this phone, newest last: "device" (notifications), "start" and "card" (the
    /// threads' Lock Screen card). The relay holds the whole list, replaced each time it changes.
    private var held = (UserDefaults.standard.dictionary(forKey: Keys.held) as? [String: [String]]) ?? [:]
    private var accepted = UserDefaults.standard.stringArray(forKey: Keys.accepted) ?? []
    /// The last call in line: one at a time, so two tokens arriving together make one sign-up, and their
    /// signatures reach the relay in the order they were made (it refuses one older than the last it saw).
    private var last: Task<[String: String]?, Never>?

    /// What the machine needs to reach `token` through the relay, `["url": …, "secret": …]`, once the relay
    /// knows the token as this phone's. Nil in a build without a relay, where App Attest is missing (the
    /// simulator), or when the relay cannot be reached: the next launch asks again.
    func grant(kind: String, token: String) async -> [String: String]? {
        guard let base = Self.base, DCAppAttestService.shared.isSupported else { return nil }
        remember(kind, token)
        let before = last
        let mine: Task<[String: String]?, Never> = Task {
            _ = await before?.value
            return await self.settle(base)
        }
        last = mine
        return await mine.value
    }

    private func remember(_ kind: String, _ token: String) {
        var list = (held[kind] ?? []).filter { $0 != token } + [token]
        let keep = kind == "card" ? 4 : 1   // one device token and one start token; a few cards, as old ones end
        if list.count > keep { list.removeFirst(list.count - keep) }
        guard held[kind] != list else { return }
        held[kind] = list
        UserDefaults.standard.set(held, forKey: Keys.held)
    }

    private func settle(_ base: URL) async -> [String: String]? {
        for attempt in 0..<2 {
            do {
                let (keyId, secret) = try await identity(base)
                let wanted = held.values.flatMap { $0 }.sorted()
                if wanted != accepted {
                    try await own(wanted, keyId: keyId, at: base)
                    accepted = wanted
                    UserDefaults.standard.set(wanted, forKey: Keys.accepted)
                }
                return ["url": base.absoluteString, "secret": secret]
            } catch Failure.unknown where attempt == 0 {
                forget()
            } catch {
                return nil
            }
        }
        return nil
    }

    private func forget() {
        Keychain.delete(Keys.keyId)
        Keychain.delete(Keys.secret)
        accepted = []
        UserDefaults.standard.removeObject(forKey: Keys.accepted)
    }

    /// This phone's App Attest key and its secret at the relay, signing up the first time.
    private func identity(_ base: URL) async throws -> (keyId: String, secret: String) {
        if let keyId = Keychain.get(Keys.keyId), let secret = Keychain.get(Keys.secret) { return (keyId, secret) }
        let said = try await signable(base, [:])   // before a key is made: a relay out of reach costs nothing
        let service = DCAppAttestService.shared
        let keyId = try await service.generateKey()
        let attestation = try await service.attestKey(keyId, clientDataHash: Data(SHA256.hash(data: said)))
        let answer = try await post(base, "register", [
            "key_id": keyId, "attestation": attestation.base64EncodedString(), "client_data": String(decoding: said, as: UTF8.self),
        ])
        guard let secret = answer["secret"] as? String, !secret.isEmpty else { throw Failure.refused }
        Keychain.set(keyId, for: Keys.keyId)
        Keychain.set(secret, for: Keys.secret)
        accepted = []
        UserDefaults.standard.removeObject(forKey: Keys.accepted)
        return (keyId, secret)
    }

    /// Tell the relay these are this phone's tokens, and all of them.
    private func own(_ tokens: [String], keyId: String, at base: URL) async throws {
        let said = try await signable(base, ["tokens": tokens])
        let assertion: Data
        do {
            assertion = try await DCAppAttestService.shared.generateAssertion(keyId, clientDataHash: Data(SHA256.hash(data: said)))
        } catch let error as DCError where error.code == .invalidKey {
            throw Failure.unknown   // a phone restored from another's backup: the key stayed on the old one
        }
        _ = try await post(base, "tokens", [
            "key_id": keyId, "assertion": assertion.base64EncodedString(), "client_data": String(decoding: said, as: UTF8.self),
        ])
    }

    /// What App Attest signs: JSON holding a challenge fresh from the relay, and `more`.
    private func signable(_ base: URL, _ more: [String: Any]) async throws -> Data {
        guard let challenge = try await post(base, "challenge", [:])["challenge"] as? String else { throw Failure.refused }
        var said = more
        said["challenge"] = challenge
        return try JSONSerialization.data(withJSONObject: said)
    }

    private func post(_ base: URL, _ path: String, _ body: [String: Any]) async throws -> [String: Any] {
        var req = URLRequest(url: base.appendingPathComponent(path))
        req.httpMethod = "POST"
        req.timeoutInterval = 10
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, response) = try await URLSession.shared.data(for: req)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        if status == 401 { throw Failure.unknown }
        guard status == 200, let answer = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw Failure.refused
        }
        return answer
    }
}
