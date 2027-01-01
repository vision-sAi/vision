import AVFoundation
import Foundation
import Speech

// A voice call with a phone chat stays on the phone: what you say is turned into words by iOS's on-device
// speech recognition, and the reply is read in an iPhone voice. The call itself (microphone, echo cancelling,
// talking over Vision) is VoiceCall's, as for a call with the computer.

/// What turns dictation into words in a chat with a computer, picked in Settings and kept on this phone. A chat with a
/// model on the phone always uses the phone, and a call with the computer always uses its Whisper.
enum DictationEngine: String {
    case whisper, iphone

    static let key = "dictationEngine"
    static var picked: DictationEngine {
        UserDefaults.standard.string(forKey: key).flatMap(DictationEngine.init) ?? .whisper
    }
}

enum PhoneSpeech {
    /// Whether this phone can recognise speech on the device for the user's language.
    static var canListen: Bool {
        SFSpeechRecognizer(locale: Locale.current)?.supportsOnDeviceRecognition ?? false
    }

    static func requestPermission() async -> Bool {
        switch SFSpeechRecognizer.authorizationStatus() {
        case .authorized: return true
        case .notDetermined:
            return await withCheckedContinuation { done in
                SFSpeechRecognizer.requestAuthorization { done.resume(returning: $0 == .authorized) }
            }
        default: return false
        }
    }

    /// The words in a recorded utterance, recognised on the phone (nothing leaves it). "" when nothing was said.
    static func transcribe(_ url: URL) async throws -> String {
        guard let recognizer = SFSpeechRecognizer(locale: Locale.current), recognizer.isAvailable else {
            throw PhoneError.unavailable("Speech recognition isn't available for this language")
        }
        let request = SFSpeechURLRecognitionRequest(url: url)
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = false
        request.addsPunctuation = true
        return try await withCheckedThrowingContinuation { done in
            var finished = false
            recognizer.recognitionTask(with: request) { result, error in
                guard !finished else { return }
                if let result, result.isFinal {
                    finished = true
                    done.resume(returning: result.bestTranscription.formattedString)
                } else if let error {
                    finished = true
                    // "No speech detected" is an empty utterance, not a failure.
                    let code = (error as NSError).code
                    if code == 1110 || code == 203 { done.resume(returning: "") } else { done.resume(throwing: error) }
                }
            }
        }
    }
}

/// Reads text aloud in the best iPhone voice installed for the user's language, as audio buffers the call's
/// engine plays (so its echo canceller knows what is coming out of the speaker).
@MainActor
final class PhoneVoice {
    private let synthesizer = AVSpeechSynthesizer()

    private static let voice: AVSpeechSynthesisVoice? = {
        let language = AVSpeechSynthesisVoice.currentLanguageCode()
        let voices = AVSpeechSynthesisVoice.speechVoices().filter { $0.language == language }
        // Premium, then enhanced, then the default one every phone has.
        return voices.max { $0.quality.rawValue < $1.quality.rawValue } ?? AVSpeechSynthesisVoice(language: language)
    }()

    /// One sentence as a single buffer (nil for nothing sayable).
    func render(_ text: String) async -> AVAudioPCMBuffer? {
        let spoken = Self.plain(text)
        guard !spoken.isEmpty else { return nil }
        let utterance = AVSpeechUtterance(string: spoken)
        utterance.voice = Self.voice
        var pieces: [AVAudioPCMBuffer] = []
        await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
            var finished = false
            synthesizer.write(utterance) { buffer in
                guard !finished else { return }
                if let pcm = buffer as? AVAudioPCMBuffer, pcm.frameLength > 0 {
                    pieces.append(pcm)
                } else {
                    finished = true   // an empty buffer marks the end
                    done.resume()
                }
            }
        }
        return Self.join(pieces)
    }

    private static func join(_ pieces: [AVAudioPCMBuffer]) -> AVAudioPCMBuffer? {
        guard let first = pieces.first else { return nil }
        let total = pieces.reduce(AVAudioFrameCount(0)) { $0 + $1.frameLength }
        guard let out = AVAudioPCMBuffer(pcmFormat: first.format, frameCapacity: total) else { return nil }
        let bytesPerFrame = Int(first.format.streamDescription.pointee.mBytesPerFrame)
        let channels = Int(first.format.channelCount)
        for piece in pieces {
            let at = Int(out.frameLength), n = Int(piece.frameLength)
            let src = UnsafeMutableAudioBufferListPointer(piece.mutableAudioBufferList)
            let dst = UnsafeMutableAudioBufferListPointer(out.mutableAudioBufferList)
            for c in 0..<min(channels, src.count, dst.count) {
                guard let s = src[c].mData, let d = dst[c].mData else { continue }
                // Interleaved: one buffer, every channel in each frame; deinterleaved: one buffer per channel,
                // and mBytesPerFrame is already one channel's. Either way it is the stride within a buffer.
                memcpy(d.advanced(by: at * bytesPerFrame), s, n * bytesPerFrame)
            }
            out.frameLength += piece.frameLength
        }
        return out
    }

    /// Markdown and links read as words: no asterisks, hashes, list dashes or addresses spoken aloud.
    static func plain(_ text: String) -> String {
        var s = text
        s = s.replacingOccurrences(of: "```[\\s\\S]*?```", with: " ", options: .regularExpression)   // code isn't read out
        s = s.replacingOccurrences(of: "\\[([^\\]]+)\\]\\([^)]+\\)", with: "$1", options: .regularExpression)
        s = s.replacingOccurrences(of: "https?://\\S+", with: "", options: .regularExpression)
        s = s.replacingOccurrences(of: "(?m)^\\s*(#+|[-*•]|\\d+\\.)\\s+", with: "", options: .regularExpression)
        s = s.replacingOccurrences(of: "[*_`#>|]", with: "", options: .regularExpression)
        return s.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

/// Cuts a reply streaming in into whole sentences to read, keeping the unfinished end for later.
struct SentenceCutter {
    private(set) var spoken = 0   // characters of the reply already handed out

    /// The sentences finished since the last call; `final`: the reply is done, so the rest goes too.
    mutating func take(_ reply: String, final: Bool) -> [String] {
        let chars = Array(reply)
        guard spoken < chars.count else { return [] }
        let rest = String(chars[spoken...])
        if final {
            spoken = chars.count
            return rest.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? [] : [rest]
        }
        // The last sentence end (or line break) with a space or newline after it: everything before is safe.
        var cut: Int?
        let restChars = Array(rest)
        for i in restChars.indices.dropLast() where ".!?\n".contains(restChars[i]) && restChars[i + 1].isWhitespace {
            if restChars[i] == ".", i > 0, restChars[i - 1].isNumber, i + 1 < restChars.count, restChars[i + 1].isNumber { continue }
            cut = i + 1
        }
        guard let cut, cut >= 12 || restChars[..<cut].contains("\n") else { return [] }   // not "Hi." then a pause
        spoken += cut
        return [String(restChars[..<cut])]
    }
}
