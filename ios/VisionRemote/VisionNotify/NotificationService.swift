import ImageIO
import UniformTypeIdentifiers
import UserNotifications
import WidgetKit

/// Runs when a push arrives, before it is shown: unseals the machine's words (PushKey) and puts them
/// in place of the stand-in text the machine sends in the clear. If it cannot (no key, a phone since re-paired), the stand-in
/// "Open Vision to read this." is shown as it came. A push that names a picture (a thread that stopped, and
/// what it showed last) has it fetched from the computer and shown on the notification; when it cannot be
/// had in time, the words go without it.
final class NotificationService: UNNotificationServiceExtension {
    private let lock = NSLock()
    private var deliver: ((UNNotificationContent) -> Void)?
    private var content: UNMutableNotificationContent?
    private var fetch: Task<Void, Never>?

    override func didReceive(_ request: UNNotificationRequest,
                             withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void) {
        guard let content = request.content.mutableCopy() as? UNMutableNotificationContent else {
            contentHandler(request.content)
            return
        }
        WidgetCenter.shared.reloadAllTimelines()   // what it tells of is on the widgets too
        lock.lock()
        deliver = contentHandler
        self.content = content
        lock.unlock()
        var picture: (path: String, machine: String?)?
        if let enc = content.userInfo["enc"] as? String, let message = PushKey.open(enc) {
            content.title = message.title
            content.body = message.body
            if !message.chat.isEmpty {
                content.threadIdentifier = message.chat
                content.userInfo["chat"] = message.chat   // a tap opens it (AppDelegate)
            }
            if let machine = message.machine, !machine.isEmpty {
                content.userInfo["machine"] = machine     // …on the computer that sent it, and its buttons go there
            }
            if let project = message.project, !project.isEmpty {
                content.userInfo["project"] = project     // …and a project thread's, that thread
                if let thread = message.thread, !thread.isEmpty { content.userInfo["thread"] = thread }
            }
            // How loud, as the phone's notification settings asked (quiet hours, approvals that break through a Focus).
            switch message.level {
            case "passive":
                content.interruptionLevel = .passive
                content.sound = nil
            case "timeSensitive":
                content.interruptionLevel = .timeSensitive
            default:
                break
            }
            if let category = message.category, !category.isEmpty {
                content.categoryIdentifier = category        // its buttons (ScoutActions, registered by the app)
                if let approval = message.approval { content.userInfo["approval"] = approval }
            }
            if message.urgent == true {
                content.interruptionLevel = .timeSensitive   // the app's time-sensitive entitlement lets it through Focus
            }
            if let path = message.picture, !path.isEmpty { picture = (path, message.machine) }
        }
        guard let picture else {
            finish(with: nil)
            return
        }
        fetch = Task { [weak self] in
            let file = await Self.picture(picture.path, machine: picture.machine)
            self?.finish(with: file)
        }
    }

    /// Out of time (about thirty seconds): the words go as they are, without the picture.
    override func serviceExtensionTimeWillExpire() {
        fetch?.cancel()
        finish(with: nil)
    }

    /// Hand the notification over, once: whichever of the fetch and the time limit comes first.
    private func finish(with picture: URL?) {
        lock.lock()
        let deliver = self.deliver, content = self.content
        self.deliver = nil
        lock.unlock()
        guard let deliver, let content else { return }
        if let picture, let shown = try? UNNotificationAttachment(identifier: "picture", url: picture) {
            content.attachments = [shown]
        }
        deliver(content)
    }

    /// The picture at `path` on the computer that sent the push (the one with that machine id, else the one in
    /// use), its main address first, as a small JPEG in a file: a notification takes PNG, JPEG and GIF of a
    /// few megabytes, a preview may be a 25 MB WebP, and this extension has little memory, so the picture
    /// is scaled down as it is read from disk and never opened whole.
    private static func picture(_ path: String, machine: String?) async -> URL? {
        let sender = machine.flatMap { SharedPairing.loadMachines()[$0] }
        guard let pairing = sender ?? SharedPairing.load(), !pairing.token.isEmpty else { return nil }
        for address in pairing.addresses {
            guard let base = URL(string: address), let routed = await Proven.route(base, token: pairing.token),
                  var parts = URLComponents(url: routed.appendingPathComponent("image"), resolvingAgainstBaseURL: false)
            else { continue }
            parts.queryItems = [URLQueryItem(name: "path", value: path)]
            // URLComponents leaves "+" as it is, which the computer would read as a space.
            parts.percentEncodedQuery = parts.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
            guard let url = parts.url else { continue }
            var req = URLRequest(url: url)
            req.timeoutInterval = 8
            req.setValue("Bearer \(pairing.token)", forHTTPHeaderField: "Authorization")
            guard let (file, response) = try? await Proven.session.download(for: req),
                  let http = response as? HTTPURLResponse else { continue }   // not reachable this way: the next address
            defer { try? FileManager.default.removeItem(at: file) }
            guard (200..<300).contains(http.statusCode) else { return nil }   // reached, and it has no such picture
            return small(file)
        }
        return nil
    }

    /// `file` as a JPEG at most 1024 points a side, in a file of its own (the notification takes it away).
    private static func small(_ file: URL) -> URL? {
        guard let source = CGImageSourceCreateWithURL(file as CFURL, [kCGImageSourceShouldCache: false] as CFDictionary),
              let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                  kCGImageSourceCreateThumbnailFromImageAlways: true,
                  kCGImageSourceCreateThumbnailWithTransform: true,
                  kCGImageSourceThumbnailMaxPixelSize: 1024,
              ] as CFDictionary) else { return nil }
        let out = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".jpg")
        guard let dest = CGImageDestinationCreateWithURL(out as CFURL, UTType.jpeg.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dest, image, [kCGImageDestinationLossyCompressionQuality: 0.85] as CFDictionary)
        return CGImageDestinationFinalize(dest) ? out : nil
    }
}
