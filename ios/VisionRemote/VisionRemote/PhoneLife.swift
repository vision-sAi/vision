import CoreLocation
import EventKit
import Foundation
import MapKit
#if canImport(FoundationModels)
import FoundationModels
#endif

// The phone model's tools for the user's own day: Reminders, Calendar, and where the phone is (with the time
// there). iOS asks for each permission the first time its tool is used. Times go to and from the model as
// local wall-clock text, "2026-12-10 15:00" (a date alone for a whole day), which a small model writes
// reliably; it works them out from the time it is told.

enum PhoneTime {
    /// "Wednesday 9 December 2026, 14:32 (America/Chicago)": what the model is told it is now.
    static func now() -> String {
        "\(Date().formatted(date: .complete, time: .shortened)) (\(TimeZone.current.identifier))"
    }

    /// A model's "2026-12-10 15:00" / "2026-12-10T15:00" / "2026-12-10": the moment, and whether it named a time of day.
    static func parse(_ text: String) -> (date: Date, timed: Bool)? {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: "T", with: " ")
        guard !t.isEmpty else { return nil }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = .current
        for (format, timed) in [("yyyy-MM-dd HH:mm:ss", true), ("yyyy-MM-dd HH:mm", true), ("yyyy-MM-dd", false)] {
            f.dateFormat = format
            if let d = f.date(from: String(t.prefix(format.count))) { return (d, timed) }
        }
        return nil
    }

    /// The time of day alone, "21:00".
    static func clock(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.dateFormat = "HH:mm"
        return f.string(from: date)
    }

    /// How a moment reads back to the model: "Thu 10 Dec 15:00", or "Thu 10 Dec" for a whole day.
    static func show(_ date: Date, timed: Bool = true) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.dateFormat = timed ? "EEE d MMM yyyy HH:mm" : "EEE d MMM yyyy"
        return f.string(from: date)
    }
}

enum PhoneLife {
    private static let store = EKEventStore()

    // MARK: reminders

    static func addReminder(title: String, due: String) async throws -> String {
        let title = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !title.isEmpty else { throw PhoneError.unavailable("A reminder needs something to remind you of") }
        try await access(reminders: true)
        let reminder = EKReminder(eventStore: store)
        reminder.title = title
        guard let list = store.defaultCalendarForNewReminders() else { throw PhoneError.unavailable("There's no Reminders list to add it to") }
        reminder.calendar = list
        var when = ""
        if let (date, timed) = PhoneTime.parse(due) {
            let parts: Set<Calendar.Component> = timed ? [.year, .month, .day, .hour, .minute] : [.year, .month, .day]
            reminder.dueDateComponents = Calendar.current.dateComponents(parts, from: date)
            if timed { reminder.addAlarm(EKAlarm(absoluteDate: date)) }   // so it actually goes off
            when = ", due \(PhoneTime.show(date, timed: timed))"
        } else if !due.trimmingCharacters(in: .whitespaces).isEmpty {
            throw PhoneError.unavailable("Couldn't read the time \"\(due)\": write it as 2026-12-10 15:00")
        }
        try store.save(reminder, commit: true)
        return "Added \"\(title)\" to \(list.title)\(when)."
    }

    static func listReminders() async throws -> String {
        try await access(reminders: true)
        let predicate = store.predicateForIncompleteReminders(withDueDateStarting: nil, ending: nil, calendars: nil)
        let rows: [(String, Date?, Bool)] = await withCheckedContinuation { done in
            store.fetchReminders(matching: predicate) { found in
                let rows = (found ?? []).map { r -> (String, Date?, Bool) in
                    let parts = r.dueDateComponents
                    return (r.title ?? "", parts.flatMap { Calendar.current.date(from: $0) }, parts?.hour != nil)
                }
                done.resume(returning: rows)
            }
        }
        guard !rows.isEmpty else { return "No reminders left to do." }
        // Soonest due first, then the ones with no date; enough to answer with, not the whole list.
        let sorted = rows.sorted { ($0.1 ?? .distantFuture) < ($1.1 ?? .distantFuture) }
        let lines = sorted.prefix(15).map { title, due, timed in
            "- \(title)" + (due.map { " (due \(PhoneTime.show($0, timed: timed)))" } ?? "")
        }
        return "\(rows.count) to do:\n" + lines.joined(separator: "\n") + (rows.count > 15 ? "\n…and \(rows.count - 15) more." : "")
    }

    // MARK: calendar

    static func addEvent(title: String, start: String, minutes: Int) async throws -> String {
        let title = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !title.isEmpty else { throw PhoneError.unavailable("An event needs a name") }
        guard let (date, timed) = PhoneTime.parse(start) else {
            throw PhoneError.unavailable("Couldn't read the start \"\(start)\": write it as 2026-12-10 15:00")
        }
        try await access(reminders: false)
        guard let calendar = store.defaultCalendarForNewEvents else { throw PhoneError.unavailable("There's no calendar to add it to") }
        let event = EKEvent(eventStore: store)
        event.title = title
        event.calendar = calendar
        event.startDate = date
        if timed {
            event.endDate = date.addingTimeInterval(TimeInterval(max(5, minutes > 0 ? minutes : 60) * 60))
        } else {
            event.isAllDay = true
            event.endDate = date
        }
        try store.save(event, span: .thisEvent)
        let length = timed ? " for \(minutes > 0 ? minutes : 60) minutes" : ", all day"
        return "Added \"\(title)\" to \(calendar.title): \(PhoneTime.show(date, timed: timed))\(length)."
    }

    static func listEvents(days: Int) async throws -> String {
        try await access(reminders: false)
        let days = min(max(days, 1), 31)
        let start = Calendar.current.startOfDay(for: Date())
        let end = Calendar.current.date(byAdding: .day, value: days, to: start)!
        let events = store.events(matching: store.predicateForEvents(withStart: start, end: end, calendars: nil))
            .sorted { $0.startDate < $1.startDate }
        let span = days == 1 ? "today" : "the next \(days) days"
        guard !events.isEmpty else { return "Nothing on the calendar \(span)." }
        let lines = events.prefix(20).map { e in
            let when = e.isAllDay ? PhoneTime.show(e.startDate, timed: false) + ", all day"
                                  : PhoneTime.show(e.startDate) + "–" + PhoneTime.clock(e.endDate)
            return "- \(when): \(e.title ?? "Untitled")" + ((e.location ?? "").isEmpty ? "" : " at \(e.location!)")
        }
        return "\(events.count) on the calendar \(span):\n" + lines.joined(separator: "\n") + (events.count > 20 ? "\n…and more." : "")
    }

    /// Full access to reminders or events, asked for the first time; a refusal says where to turn it on.
    private static func access(reminders: Bool) async throws {
        let kind: EKEntityType = reminders ? .reminder : .event
        let what = reminders ? "Reminders" : "Calendars"
        switch EKEventStore.authorizationStatus(for: kind) {
        case .fullAccess: return
        case .notDetermined:
            let granted = reminders ? try await store.requestFullAccessToReminders() : try await store.requestFullAccessToEvents()
            if granted { return }
        default: break
        }
        throw PhoneError.unavailable("Vision can't use \(what). Turn it on in Settings › Apps › Vision › \(what).")
    }

    // MARK: where

    /// The town the phone is in and the time there: "Austin, Texas, United States. It's …".
    static func whereAmI() async throws -> String {
        let here = try await LocationOnce.current()
        return "\(try await placeName(here)). It's \(PhoneTime.now())."
    }

    static func placeName(_ location: CLLocation) async throws -> String {
        if #available(iOS 26.0, *) {
            guard let request = MKReverseGeocodingRequest(location: location) else { return "Unknown place" }
            let item = try await request.mapItems.first
            return item?.addressRepresentations?.cityWithContext ?? item?.address?.shortAddress ?? item?.name ?? "Unknown place"
        }
        let mark = try await CLGeocoder().reverseGeocodeLocation(location).first
        return [mark?.locality, mark?.administrativeArea, mark?.country].compactMap { $0 }.joined(separator: ", ")
    }
}

// MARK: - as Foundation Models tools

#if canImport(FoundationModels)
@available(iOS 26.0, *)
struct RemindersTool: Tool {
    let chat: String
    let name = "reminders"
    let description = "Adds a reminder to the user's Reminders app, or lists the ones still to do."

    @Generable
    struct Arguments {
        @Guide(description: "\"add\" for a new reminder, \"list\" to see what's left to do", .anyOf(["add", "list"]))
        var action: String
        @Guide(description: "For add: what to remind them of, short, like \"Call the dentist\"")
        var title: String
        @Guide(description: "For add: when it's due, local time, written 2026-12-10 15:00, or a date alone; empty for no date")
        var due: String
    }

    func call(arguments: Arguments) async throws -> String {
        if arguments.action == "list" {
            return await PhoneTools.run(chat, name: "Reminders", detail: "") { try await PhoneLife.listReminders() }
        }
        return await PhoneTools.run(chat, name: "Add reminder", detail: arguments.title) {
            try await PhoneLife.addReminder(title: arguments.title, due: arguments.due)
        }
    }
}

@available(iOS 26.0, *)
struct CalendarTool: Tool {
    let chat: String
    let name = "calendar"
    let description = "Lists the user's calendar events for the coming days, or adds an event to their calendar."

    @Generable
    struct Arguments {
        @Guide(description: "\"list\" to see what's on, \"add\" for a new event", .anyOf(["list", "add"]))
        var action: String
        @Guide(description: "For list: how many days ahead from today, 1 for today only", .range(1...31))
        var days: Int
        @Guide(description: "For add: the event's name")
        var title: String
        @Guide(description: "For add: when it starts, local time, written 2026-12-10 15:00, or a date alone for all day")
        var start: String
        @Guide(description: "For add: how long it lasts in minutes; 60 if they didn't say")
        var minutes: Int
    }

    func call(arguments: Arguments) async throws -> String {
        if arguments.action == "add" {
            return await PhoneTools.run(chat, name: "Add event", detail: arguments.title) {
                try await PhoneLife.addEvent(title: arguments.title, start: arguments.start, minutes: arguments.minutes)
            }
        }
        let days = max(1, arguments.days)
        return await PhoneTools.run(chat, name: "Calendar", detail: days == 1 ? "today" : "next \(days) days") {
            try await PhoneLife.listEvents(days: days)
        }
    }
}

@available(iOS 26.0, *)
struct WhereTool: Tool {
    let chat: String
    let name = "where_am_i"
    let description = "Says which town the user is in now and the time there."

    @Generable
    struct Arguments {
        @Guide(description: "Leave empty")
        var note: String
    }

    func call(arguments: Arguments) async throws -> String {
        await PhoneTools.run(chat, name: "Location", detail: "") { try await PhoneLife.whereAmI() }
    }
}
#endif
