import AppKit
import Combine
import CryptoKit
import SwiftUI
import SwitcherCore
import UserNotifications

// A menu-bar accessory has no Edit menu to deliver keyboard shortcuts.
@MainActor
private final class AccountPanel: NSWindow {
    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        if event.modifierFlags.intersection(.deviceIndependentFlagsMask) == .command {
            let key = event.charactersIgnoringModifiers
            if key == "w" { performClose(nil); return true }
            let action = ["a": "selectAll:", "v": "paste:", "c": "copy:", "x": "cut:"]
            if let selector = action[key ?? ""],
               NSApp.sendAction(NSSelectorFromString(selector), to: firstResponder, from: self) { return true }
        }
        return super.performKeyEquivalent(with: event)
    }
}

/// Single owner of the account store, login sessions, quota timer and switch service.
/// The host invokes these selectors on the main thread. No URLs, credentials or
/// arbitrary file paths are accepted from either dashboard.
@MainActor
@objc(AsterAccounts)
public final class AsterAccounts: NSObject, NSWindowDelegate, UNUserNotificationCenterDelegate {
    private let model = AppModel.live()
    private var window: NSWindow?
    private var wakeObservation: AnyCancellable?
    private var changeHandler: ((String) -> Void)?
    private var lastJSON: String?
    private var switchPanel: NSWindow?
    private var review: SwitchReview?
    private var pendingStart: Task<Void, Never>?

    @objc public override init() {
        super.init()
    }

    @objc public var isBusy: Bool {
        review?.working == true || model.isMutating || model.isAddingAccount
    }

    @objc(startWithChangeHandler:)
    public func start(withChangeHandler handler: @escaping (String) -> Void) {
        let running = changeHandler != nil
        changeHandler = handler
        lastJSON = nil
        if running {
            publish()
            return
        }
        model.onSettledChange = { [weak self] in self?.publish() }
        if Bundle.main.bundleIdentifier != nil {
            UNUserNotificationCenter.current().delegate = self
            model.onLowUsage = { [weak self] title, message in
                self?.model.postLowUsageNotification(title: title, message: message)
            }
        }
        wakeObservation = NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.didWakeNotification)
            .sink { [weak self] _ in
                Task { @MainActor in self?.refresh() }
            }
        pendingStart = Task { [weak self] in
            guard let self, !Task.isCancelled else { return }
            await model.startBackgroundUsageRefresh()
            guard !Task.isCancelled else { return }
            publish()
        }
    }

    @objc public func stop() {
        wakeObservation = nil
        pendingStart?.cancel()
        pendingStart = nil
        model.onSettledChange = nil
        model.onLowUsage = nil
        changeHandler = nil
        model.cancelAddingAccount()
        model.stopBackgroundUsageRefresh()
        switchPanel?.close()
        window?.close()
        if Bundle.main.bundleIdentifier != nil, UNUserNotificationCenter.current().delegate === self {
            UNUserNotificationCenter.current().delegate = nil
        }
    }

    @objc public func refresh() {
        guard changeHandler != nil, !isBusy, !model.reviewingSwitch else { return }
        model.refreshQuotas(all: true, minimumAge: 0, checkIdentity: true)
    }

    // The host ticks every 25s. A hidden dashboard needs only the active
    // menu-bar quota. An open picker or management window needs all profiles.
    @objc(pollQuotasVisible:picker:opened:)
    public func pollQuotas(visible: Bool, picker: Bool, opened: Bool) {
        guard changeHandler != nil, !isBusy else { return }
        guard !model.reviewingSwitch else {
            publish()
            return
        }
        let manageVisible = window?.isVisible == true && window?.isMiniaturized != true
        let all = picker || manageVisible
        model.refreshQuotas(all: all, minimumAge: opened ? 5 : (all || visible ? 15 : 45),
                            checkIdentity: opened || all || visible)
        // Also re-evaluate expiration after sleep or a missed read.
        publish()
    }

    @objc(setPrivacyMode:glass:)
    public func setPrivacyMode(_ privateLabels: Bool, glass: NSNumber?) {
        model.privateLabels = privateLabels
        model.clarity = min(100, max(0, glass?.doubleValue ?? 92)) / 100
    }

    private func panel<Content: View>(_ content: Content, title: String, size: NSSize, resizable: Bool) -> NSWindow {
        let host = NSHostingController(rootView: content)
        host.sizingOptions = []
        let panel = AccountPanel(contentViewController: host)
        panel.styleMask = [.titled, .closable, .fullSizeContentView]
        if resizable { panel.styleMask.formUnion([.miniaturizable, .resizable]) }
        panel.isReleasedWhenClosed = false
        panel.title = "Aster · " + title
        panel.titleVisibility = .hidden
        panel.titlebarAppearsTransparent = true
        panel.titlebarSeparatorStyle = .none
        panel.appearance = NSAppearance(named: .darkAqua)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.collectionBehavior.insert([.moveToActiveSpace, .fullScreenAuxiliary])
        panel.isMovableByWindowBackground = true
        panel.setContentSize(size)
        panel.center()
        panel.delegate = self
        return panel
    }

    @objc public func manage() {
        guard changeHandler != nil else { return }
        NSApp.activate(ignoringOtherApps: true)
        if model.reviewingSwitch, review?.working == true || review?.phase == .review {
            switchPanel?.orderFrontRegardless()
            switchPanel?.makeKeyAndOrderFront(nil)
            return
        }
        switchPanel?.close()
        model.refreshQuotas(all: true, checkIdentity: true)
        if let window {
            window.orderFrontRegardless()
            window.makeKeyAndOrderFront(nil)
            return
        }
        let content = AccountWindow(model: model) { [weak self] id in
            self?.switchTo(id.uuidString)
        }
        let rows = model.settings.popoverAccountRows.rawValue
        let height = min(NSScreen.main?.visibleFrame.height ?? 740, CGFloat(294 + 84 * rows))
        let panel = panel(content, title: model.text("manage"), size: NSSize(width: 610, height: height), resizable: true)
        panel.minSize = NSSize(width: 528, height: 390)
        window = panel
        panel.makeKeyAndOrderFront(nil)
    }

    public func windowShouldClose(_ sender: NSWindow) -> Bool {
        if sender === switchPanel { return review?.working != true }
        return !model.isMutating && !model.reviewingSwitch
    }

    public func windowWillClose(_ notification: Notification) {
        guard let closing = notification.object as? NSWindow else { return }
        closing.contentViewController = nil
        if closing === window {
            model.cancelAddingAccount()
            window = nil
        } else if closing === switchPanel {
            switchPanel = nil
            review = nil
            model.reviewingSwitch = false
            publish()
        }
    }

    @objc(switchTo:)
    public func switchTo(_ id: String) {
        guard changeHandler != nil, !isBusy, let uuid = UUID(uuidString: id),
              uuid != model.activeAccountID,
              let account = model.accounts.first(where: { $0.id == uuid }) else { return }
        if model.reauthenticationRequiredIDs.contains(uuid) {
            manage()
            return
        }
        switchPanel?.close()
        let request = SwitchReview(model: model, target: account)
        review = request
        model.reviewingSwitch = true
        publish()
        let content = SwitchWindow(model: model, review: request) { [weak self] in
            guard let self, self.review === request, self.changeHandler != nil else { return }
            self.switchPanel?.standardWindowButton(.closeButton)?.isEnabled = false
            request.confirm(model: self.model) { [weak self] in
                guard let self, self.review === request else { return }
                self.switchPanel?.standardWindowButton(.closeButton)?.isEnabled = true
                self.model.reviewingSwitch = false
                self.publish()
            }
        } close: { [weak self] in
            guard let self, self.review === request, !request.working else { return }
            self.switchPanel?.close()
        }
        let panel = panel(content, title: model.text("switch"), size: NSSize(width: 522, height: 383), resizable: false)
        panel.level = .floating
        switchPanel = panel
        NSApp.activate(ignoringOtherApps: true)
        panel.orderFrontRegardless()
        panel.makeKeyAndOrderFront(nil)
    }

    nonisolated public func userNotificationCenter(
        _ center: UNUserNotificationCenter, willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        [.banner, .list]
    }

    private func publish() {
        guard let changeHandler else { return }
        let labels = AccountLabels.labels(model.accounts)
        let now = Date()
        // Match only unambiguous billing accounts to the dashboard's opaque
        // usage keys (codex_attribution.public_account_key).
        let identifiers = model.accounts.compactMap { $0.isAPIProfile ? nil : $0.accountID?.lowercased() }
        let counts = Dictionary(grouping: identifiers, by: { $0 }).mapValues(\.count)
        let rows: [[String: Any]] = model.accounts.map { profile in
            let needsLogin = model.reauthenticationRequiredIDs.contains(profile.id)
            let usage = needsLogin ? nil : model.usageStates[profile.id]?.displayedUsage
            let plan = model.subscriptionStates[profile.id]?.displayedSubscription?.planType
            let account = profile.isAPIProfile ? nil : profile.accountID?.lowercased()
            var row: [String: Any] = [
                "id": profile.id.uuidString,
                "fetchedAt": Self.epoch(model.usageFetchedAt[profile.id]),
                "refreshing": model.refreshingQuotaIDs.contains(profile.id),
                "needsLogin": needsLogin,
                "failed": needsLogin || model.usageStates[profile.id]?.refreshError != nil,
                "stale": needsLogin || model.quotaIsStale(profile.id, at: now),
                "label": labels[profile.id] ?? "Codex",
                "kind": profile.isAPIProfile ? "api" : "account",
                "plan": profile.isAPIProfile ? "API" : AccountLabels.plan(plan),
                "active": model.activeIdentityConfirmed && profile.id == model.activeAccountID,
                "five": Self.percent(usage?.fiveHourRemainingPercent),
                "week": Self.percent(usage?.remainingPercent),
                "reset5": Self.epoch(usage?.fiveHourResetsAt),
                "reset7": Self.epoch(usage?.resetsAt)
            ]
            if let account, !account.isEmpty, counts[account] == 1 {
                let hash = SHA256.hash(data: Data(("acct:" + account).utf8))
                row["usageKey"] = "acct:" + hash.prefix(8).map { String(format: "%02x", $0) }.joined()
            }
            return row
        }
        let snapshot: [String: Any] = [
            "accounts": rows, "busy": isBusy,
            "showFiveHour": model.settings.showsFiveHourUsage,
            "remaining": Self.percent(model.activeIdentityConfirmed ? model.activeRemainingPercent : nil),
            "showRemaining": model.settings.showsMenuBarPercentage
        ]
        guard let bytes = try? JSONSerialization.data(withJSONObject: snapshot, options: [.sortedKeys]),
              let json = String(data: bytes, encoding: .utf8), json != lastJSON else { return }
        lastJSON = json
        changeHandler(json)
    }

    private static func percent(_ value: Int?) -> Any {
        guard let value else { return NSNull() }
        return max(0, min(100, value))
    }

    private static func epoch(_ date: Date?) -> Any {
        guard let time = date?.timeIntervalSince1970, time.isFinite, time > 0 else { return NSNull() }
        return time.rounded(.down)
    }
}

/// Restrict the web-facing data to short aliases, masked mailboxes and known
/// plans. Raw profile names, account identifiers and error strings stay native.
enum AccountLabels {
    static func labels(_ profiles: [AccountProfile]) -> [UUID: String] {
        var used = Set<String>()
        var result: [UUID: String] = [:]
        for account in profiles {
            let name = label(account)
            var unique = name
            var ordinal = 1
            while !used.insert(unique.lowercased()).inserted {
                ordinal += 1
                unique = "\(name) · \(ordinal)"
            }
            result[account.id] = unique
        }
        return result
    }

    private static func label(_ profile: AccountProfile) -> String {
        if profile.isCustomAPI {
            guard let note = profile.note, AccountProfile.safeAPIName(note) else { return "Custom API" }
            return note
        }
        let preset = profile.apiProvider.flatMap(APIProviderPreset.init(rawValue:))
        let fallback = profile.isAPIProfile ? (preset?.displayName ?? "API") : maskedMail(profile.email)
        guard let note = profile.note?.trimmingCharacters(in: .whitespacesAndNewlines),
              !note.isEmpty, note.count <= 26, note != profile.accountID,
              note.range(of: #"^[\p{L}\p{N} ._·()（）+-]+$"#, options: .regularExpression) != nil,
              note.range(of: #"(?i)(sk-|gh[opsu]_|github_pat_|eyJ|token|secret|password|[a-z0-9_\-]{16}|\d{8})"#,
                         options: .regularExpression) == nil else { return fallback }
        return note
    }

    private static func maskedMail(_ email: String?) -> String {
        guard let email, let at = email.firstIndex(of: "@") else { return "Codex" }
        let local = email[..<at]
        let domain = email[email.index(after: at)...]
        guard let initial = local.first, initial.isLetter || initial.isNumber,
              let mail = domain.first, mail.isLetter || mail.isNumber else { return "Codex" }
        let tail = local.count > 3 && local.last?.isLetter == true ? String(local.suffix(1)) : ""
        return "\(initial)•••\(tail)@\(mail)•••"
    }

    static func plan(_ value: String?) -> String {
        switch value?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
        case "free": return "Free"
        case "go": return "Go"
        case "plus": return "Plus"
        case "pro": return "Pro"
        case "prolite", "pro_lite", "pro-lite", "pro lite", "pro100", "pro_100", "pro-100", "pro 100": return "Pro100"
        case "promax", "pro_max", "pro-max", "pro max": return "Pro Max"
        case "team": return "Team"
        case "business": return "Business"
        case "enterprise": return "Enterprise"
        case "edu": return "Edu"
        default: return ""
        }
    }
}
