// Run tests/macos/run-quota-smoke.sh. Only the temporary AccountStore touches disk.
import Foundation
import SwitcherCore

private struct CheckFailure: Error {
    let message: String
}

private func check(_ condition: Bool, _ message: String) throws {
    if !condition { throw CheckFailure(message: message) }
}

private struct NoSwitch: SwitchServicing {
    func switchAccount(to targetID: UUID, progress: SwitchProgress?) async throws {
        fatalError("A quota read must never switch accounts")
    }
}

private func fixture(_ name: String, _ state: String, refreshed: String = "2024-01-01T00:00:00Z") -> Data {
    Data("""
        {"last_refresh":"\(refreshed)","tokens":{"account_id":"fixture-\(name)",
         "access_token":"\(state)","refresh_token":"\(name)-\(state)"}}
        """.utf8)
}

private actor LoginClient: AccountClient, SubscriptionClient {
    private var calls: [String: Int] = [:]
    private var browserAccount = "wrong"
    private let usage: WeeklyUsage

    init(_ usage: WeeklyUsage) { self.usage = usage }
    func count(_ name: String) -> Int { calls[name] ?? 0 }
    func signIn(as name: String) { browserAccount = name }

    private func token(_ data: Data) throws -> String {
        guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let tokens = json["tokens"] as? [String: String], let state = tokens["access_token"] else {
            throw CheckFailure(message: "Expected a synthetic credential")
        }
        return state
    }

    func readIdentity(profileHome: URL) async throws -> AccountIdentity {
        try await CredentialIdentity().readIdentity(profileHome: profileHome)
    }

    func login(profileHome: URL) async throws -> AccountIdentity {
        try fixture(browserAccount, "replaced").write(to: profileHome.appending(path: "auth.json"))
        return try await readIdentity(profileHome: profileHome)
    }

    func readWeeklyUsage(profileHome: URL) async throws -> WeeklyUsage {
        let state = try token(Data(contentsOf: profileHome.appending(path: "auth.json")))
        calls["quota-" + state, default: 0] += 1
        switch state {
        case "revoked":
            throw CodexClientError.remoteError(code: -32603, message: "401 Unauthorized: token_invalidated [sensitive]")
        case "expired", "active401", "renewalDenied", "unchanged":
            throw CodexClientError.remoteError(code: 401, message: "Auth required")
        case "timeout":
            throw CodexClientError.timeout
        case "disconnect":
            throw CodexClientError.connectionClosedWithDetails("Connection invalidated")
        default:
            return usage
        }
    }

    func refreshIdentity(profileHome: URL) async throws -> AccountIdentity {
        let file = profileHome.appending(path: "auth.json")
        let state = try token(Data(contentsOf: file))
        calls["renew-" + state, default: 0] += 1
        switch state {
        case "expired":
            try fixture("second", "renewed").write(to: file)
        case "renewalDenied":
            throw CodexClientError.remoteError(code: -32603, message: "Session revoked. Sign in again.")
        case "unchanged": break
        default: throw CheckFailure(message: "Unexpected renewal")
        }
        return try await readIdentity(profileHome: profileHome)
    }

    func readSubscription(credential: Data, expectedAccountID: String?,
                          expectedEmail: String?) async throws -> LiveSubscription {
        let state = try token(credential)
        calls["billing-" + state, default: 0] += 1
        if state == "timeout" { throw LiveSubscriptionError.serverUnavailable }
        if ["expired", "billingOnly", "revoked", "active401", "renewalDenied", "unchanged"].contains(state) {
            throw LiveSubscriptionError.unauthenticated
        }
        return LiveSubscription(activeUntil: Date().addingTimeInterval(86400), planType: "plus",
                                isActive: true, willRenew: true, isDelinquent: false, fetchedAt: Date())
    }

    func consumeResetCredit(profileHome: URL, creditID: String,
                            idempotencyKey: String) async throws -> ResetCreditOutcome {
        fatalError("Login recovery must not consume credits")
    }
}

private actor QuotaClient: AccountClient, SubscriptionClient {
    private(set) var reads: [UUID] = []
    private(set) var sideEffects: [String] = []
    private var blocked: Set<UUID> = []
    private var pending: [UUID: CheckedContinuation<Void, Never>] = [:]
    private var failure: UUID?
    private let usage: WeeklyUsage

    init(usage: WeeklyUsage) { self.usage = usage }

    func hold(_ ids: Set<UUID>, failing id: UUID) {
        blocked = ids
        failure = id
    }

    func release(_ ids: Set<UUID>) {
        blocked.subtract(ids)
        for id in ids { pending.removeValue(forKey: id)?.resume() }
    }

    func recover() { failure = nil }

    func readWeeklyUsage(profileHome: URL) async throws -> WeeklyUsage {
        guard let id = UUID(uuidString: profileHome.lastPathComponent) else {
            throw CheckFailure(message: "Expected a saved profile directory")
        }
        reads.append(id)
        if blocked.contains(id) {
            precondition(pending[id] == nil, "Duplicate in-flight quota read")
            await withCheckedContinuation { pending[id] = $0 }
        }
        if id == failure { throw CheckFailure(message: "Offline test account") }
        return usage
    }

    func readIdentity(profileHome: URL) async throws -> AccountIdentity {
        try await CredentialIdentity().readIdentity(profileHome: profileHome)
    }

    func login(profileHome: URL) async throws -> AccountIdentity {
        sideEffects.append("login")
        throw CheckFailure(message: "Unexpected login")
    }

    func readSubscription(credential: Data, expectedAccountID: String?,
                          expectedEmail: String?) async throws -> LiveSubscription {
        sideEffects.append("subscription")
        throw CheckFailure(message: "Unexpected billing request")
    }

    func consumeResetCredit(profileHome: URL, creditID: String,
                            idempotencyKey: String) async throws -> ResetCreditOutcome {
        sideEffects.append("reset")
        throw CheckFailure(message: "Unexpected reset attempt")
    }
}

@main
private struct QuotaRefresh {
    @MainActor static func main() async throws {
        let files = FileManager.default
        let root = URL(fileURLWithPath: files.currentDirectoryPath, isDirectory: true)
        let home = root.appending(path: "active", directoryHint: .isDirectory)
        try check(root.lastPathComponent.hasPrefix("aster-quota.") &&
                  ProcessInfo.processInfo.environment["CODEX_HOME"] == home.path, "Use the isolated test runner")
        try files.createDirectory(at: home, withIntermediateDirectories: false)
        let base = root.appending(path: "Accounts", directoryHint: .isDirectory)
        let store = AccountStore(baseURL: base, activeHomeURL: home)
        let first = UUID(), second = UUID(), third = UUID()
        let subscribers: Set<UUID> = [first, second, third]
        for (id, name) in [(first, "first"), (second, "second"), (third, "third")] {
            let profile = AccountProfile(id: id, displayName: name, email: nil,
                                         accountID: "fixture-" + name, createdAt: Date())
            let folder = try await store.createProfileDirectory(id: id)
            let identity = Data("{\"tokens\":{\"account_id\":\"fixture-\(name)\"}}".utf8)
            try identity.write(to: folder.appending(path: "auth.json"))
            try await store.addProfile(profile)
            if id == first {
                try identity.write(to: home.appending(path: "auth.json"))
                try await store.commitActiveAccountID(id)
            }
        }
        _ = try await store.saveCustomAPI(id: nil, name: "Fixture", baseURL: "https://example.invalid/v1",
                                          token: "fixture", modelID: "")
        try await store.saveSettings(AppSettings(language: .english, showsFiveHourUsage: true,
                                                 statusBarUsageWindow: .fiveHour, autoResetEnabled: true))

        // Whole seconds allow exact comparisons after an ISO-8601 round trip.
        let now = Date(timeIntervalSince1970: floor(Date().timeIntervalSince1970))
        let old = now.addingTimeInterval(-3600)
        let recent = now.addingTimeInterval(-2)
        let weeklyReset = now.addingTimeInterval(86400)
        let five = RateLimitWindow(usedPercent: 23, windowDurationMins: 300, resetsAt: weeklyReset.timeIntervalSince1970)
        let week = RateLimitWindow(usedPercent: 63, windowDurationMins: 10080, resetsAt: weeklyReset.timeIntervalSince1970)
        let zeroReset = RateLimitWindow(usedPercent: 8, windowDurationMins: 300, resetsAt: 0)
        let shortOnly = try WeeklyUsageNormalizer.normalize([five])
        let longOnly = try WeeklyUsageNormalizer.normalize([week, zeroReset])
        try check(shortOnly.fiveHourRemainingPercent == 77 && shortOnly.remainingPercent == nil,
                  "A five-hour sample must not invent a weekly percentage")
        try check(longOnly.remainingPercent == 37 && longOnly.fiveHourRemainingPercent == nil,
                  "A missing reset must not hide the valid weekly window")
        print("PASS  Independent five-hour and weekly readings, invalid reset ignored")
        let expired = WeeklyUsage(remainingPercent: 61, resetsAt: weeklyReset, fiveHourRemainingPercent: 8,
                                  fiveHourResetsAt: now.addingTimeInterval(-1))
        let credit = BankedResetCredit(id: "fixture", status: "available", resetType: "codexRateLimits",
                                       expiresAt: now.addingTimeInterval(480))
        let fresh = WeeklyUsage(remainingPercent: 61, resetsAt: weeklyReset, fiveHourRemainingPercent: 92,
                                fiveHourResetsAt: now.addingTimeInterval(3600), resetCredits: [credit])
        try await store.cacheWeeklyUsage(expired, profileID: first, fetchedAt: recent)
        try await store.cacheWeeklyUsage(fresh, profileID: second, fetchedAt: old)
        try await store.cacheWeeklyUsage(expired, profileID: third, fetchedAt: old)

        let client = QuotaClient(usage: fresh)
        let controller = AccountController(store: AccountStore(baseURL: base, activeHomeURL: home),
                                           codex: client, switchService: NoSwitch(), subscriptionClient: client)
        await controller.start()
        try check(controller.activeAccountID == first && controller.accounts.count == 4, "Wrong test accounts")
        try check(controller.usageFetchedAt == [first: recent, second: old, third: old], "Startup lost cache dates")
        try check(controller.activeRemainingPercent == nil, "Expired 5h reading still visible in menu bar")
        controller.refreshQuotas(all: false)
        await controller.waitForWeeklyUsageRefresh()
        try check(await client.reads == [first], "Opening the overlay must refresh only the active account")
        try check(controller.activeRemainingPercent == 92, "Wrong active quota window after refresh")
        let firstSample = controller.usageFetchedAt[first] ?? recent
        try check(firstSample > recent, "Missing sample time after active refresh")
        controller.refreshQuotas(all: false)
        await controller.waitForWeeklyUsageRefresh()
        try check(await client.reads == [first], "Reopening the overlay ignored the minimum age")
        print("PASS  Restored timestamps, hidden expired reading, active-only refresh and throttling")

        await client.hold(subscribers, failing: third)
        controller.refreshQuotas(all: true, minimumAge: 0)
        controller.refreshQuotas(all: true, minimumAge: 0)
        controller.refreshQuotas(all: false, minimumAge: 0)
        // A serial implementation cannot enter all three reads while these gates are closed.
        for _ in 0..<200 {
            if await client.reads.count >= 4 { break }
            try await Task.sleep(for: .milliseconds(5))
        }
        let batch = await client.reads.dropFirst()
        try check(batch.count == 3 && Set(batch) == subscribers, "Expected three parallel reads and no API read")
        try check(controller.refreshingQuotaIDs == subscribers, "Incorrect loading indicators")
        await client.release([first, second])
        for _ in 0..<200 {
            if controller.refreshingQuotaIDs == [third] { break }
            try await Task.sleep(for: .milliseconds(5))
        }
        try check(controller.refreshingQuotaIDs == [third], "Slow account blocked successful accounts")
        try check((controller.usageFetchedAt[first] ?? recent) > firstSample, "Manual request skipped fresh account")
        try check((controller.usageFetchedAt[second] ?? old) > old, "Unchanged usage lost new sample date")
        await client.release([third])
        await controller.waitForWeeklyUsageRefresh()
        try check(await client.reads.count == 4, "Duplicate requests queued another read")
        try check(controller.refreshingQuotaIDs.isEmpty, "Finished reads still marked in flight")
        try check(controller.usageStates[first] == .loaded(fresh) && controller.usageStates[second] == .loaded(fresh),
                  "Failed account affected successful accounts")
        try check(controller.usageStates[third]?.refreshError != nil &&
                  controller.usageStates[third]?.displayedUsage == expired &&
                  controller.usageFetchedAt[third] == old, "Failure replaced previous sample or date")
        let cached = try await AccountStore(baseURL: base, activeHomeURL: home).loadUsageCache().entries
        try check(cached.first(where: { $0.profileID == third })?.fetchedAt == old &&
                  (cached.first(where: { $0.profileID == second })?.fetchedAt ?? old) > old,
                  "Incorrect cache timestamps after relaunch")
        print("PASS  Parallel per-account refresh, coalescing, independent failure and persistent dates")

        await client.recover()
        controller.refreshQuotas(all: true, minimumAge: 0)
        await controller.waitForWeeklyUsageRefresh()
        try check(controller.usageStates[third] == .loaded(fresh) && (controller.usageFetchedAt[third] ?? old) > old,
                  "Manual retry did not recover failed account")
        try check(await client.reads.count == 7, "Forced refresh omitted a subscription or included an API")
        try check(await client.sideEffects.isEmpty, "Quota polling triggered billing, login or credit consumption")
        print("PASS  Forced retry, API exclusion and read-only behavior with auto-reset enabled")

        let active = home.appending(path: "auth.json")
        let registry = base.appending(path: "accounts.json")
        let originalRegistry = try Data(contentsOf: registry)
        let originalLogin = try Data(contentsOf: active)
        try files.removeItem(at: active)
        controller.refreshQuotas(all: false, minimumAge: 0, checkIdentity: true)
        await controller.waitForWeeklyUsageRefresh()
        try check(controller.activeAccountID == nil && controller.activeIdentityConfirmed, "Missed sign-out on open")
        try check(await client.reads.count == 7, "Signed-out dashboard read an inactive quota")
        try Data(#"{"tokens":{"other":null}}"#.utf8).write(to: active)
        controller.refreshQuotas(all: false, minimumAge: 0, checkIdentity: true)
        await controller.waitForWeeklyUsageRefresh()
        try check(controller.activeAccountID == nil && !controller.activeIdentityConfirmed, "Unknown login shown as signed out")
        try Data(#"{"tokens":{"account_id":"fixture-new"}}"#.utf8).write(to: active)
        controller.refreshQuotas(all: false, minimumAge: 0, checkIdentity: true)
        await controller.waitForWeeklyUsageRefresh()
        try check(controller.accounts.count == 4 && !controller.activeIdentityConfirmed, "Panel imported a new profile")
        try originalLogin.write(to: active)
        controller.refreshQuotas(all: false, minimumAge: 0, checkIdentity: true)
        controller.refreshQuotas(all: true, checkIdentity: true)
        await controller.waitForWeeklyUsageRefresh()
        try check(controller.activeAccountID == first && controller.activeIdentityConfirmed, "Missed sign-in on reopen")
        try check(await client.reads.count == 10, "Concurrent opens lost the forced or all-profile request")
        try check(try Data(contentsOf: registry) == originalRegistry, "Foreground identity reads changed the registry")
        try check(await client.sideEffects.isEmpty, "Foreground check triggered unrelated work")
        print("PASS  Foreground sign-out, unknown login, reopen and merged read-only checks")

        await client.hold([third], failing: third)
        controller.refreshWeeklyUsage()
        for _ in 0..<200 {
            if await client.reads.count >= 13 { break }
            try await Task.sleep(for: .milliseconds(5))
        }
        try check(controller.refreshingQuotaIDs.contains(third), "Weekly refresh was not in flight")
        try files.removeItem(at: active)
        controller.refreshQuotas(all: false, checkIdentity: true)
        for _ in 0..<200 {
            if controller.activeAccountID == nil { break }
            try await Task.sleep(for: .milliseconds(5))
        }
        try check(controller.activeAccountID == nil && controller.activeIdentityConfirmed, "Slow weekly read blocked sign-out")
        await client.release([third])
        await controller.waitForWeeklyUsageRefresh()
        try check(controller.activeAccountID == nil, "Completed quota read restored a stale selection")
        print("PASS  A slow background quota read cannot hide a sign-out")

        try await exerciseLoginRecovery(store: AccountStore(baseURL: base, activeHomeURL: home),
                                        active: active, usage: fresh, first: first, second: second, third: third)
    }

    @MainActor private static func exerciseLoginRecovery(store: AccountStore, active: URL,
                                                          usage: WeeklyUsage, first: UUID, second: UUID,
                                                          third: UUID) async throws {
        let savedFirst = await store.profileHome(id: first).appending(path: "auth.json")
        let savedSecond = await store.profileHome(id: second).appending(path: "auth.json")
        let savedThird = await store.profileHome(id: third).appending(path: "auth.json")
        let desktop = fixture("first", "live")
        try desktop.write(to: active)
        try fixture("second", "healthy").write(to: savedSecond)
        try fixture("third", "billingOnly").write(to: savedThird)
        try await store.saveSettings(AppSettings(language: .english, autoResetEnabled: false))
        _ = try await store.setAccountNote(id: second, note: "Keep this label")
        let client = LoginClient(usage)
        let controller = AccountController(store: store, codex: client, switchService: NoSwitch(), subscriptionClient: client)
        await controller.start()
        func poll() async {
            controller.refreshWeeklyUsage()
            await controller.waitForWeeklyUsageRefresh()
        }
        func signIn(_ account: String) async throws {
            await client.signIn(as: account)
            controller.addAccount(replacing: second)
            for _ in 0..<300 {
                if !controller.isAddingAccount { break }
                try await Task.sleep(for: .milliseconds(10))
            }
            try check(!controller.isAddingAccount, "Synthetic browser sign-in did not finish")
            await controller.waitForWeeklyUsageRefresh()
        }
        await poll()
        let sample = controller.usageFetchedAt[second]
        let subscription = controller.subscriptionStates[second]?.displayedSubscription
        try check(sample != nil && subscription != nil, "Missing baseline data for rejected login")
        let denied = fixture("second", "revoked")
        try denied.write(to: savedSecond)
        await poll()
        await poll()
        controller.refreshQuotas(all: true, minimumAge: 0)
        await controller.waitForWeeklyUsageRefresh()
        try check(controller.reauthenticationRequiredIDs == [second], "Failed to isolate the revoked login")
        try check(await client.count("quota-revoked") == 1, "Repeated RPC with a revoked login")
        try check(await client.count("billing-revoked") == 0, "Sent a known invalid login to billing")
        try check(await client.count("renew-revoked") == 0, "Forced renewal of a revoked login")
        try check(await client.count("billing-billingOnly") == 1, "Repeated a rejected subscription request")
        try check(await client.count("renew-billingOnly") == 0, "Forced renewal of a usable quota account")
        try check(controller.usageStates[third] == .loaded(usage) && controller.activeRemainingPercent != nil,
                  "One 401 suppressed another profile")
        try check(controller.usageFetchedAt[second] == sample && controller.usageStates[second]?.displayedUsage == usage &&
                  controller.subscriptionStates[second]?.displayedSubscription == subscription &&
                  controller.subscriptionStates[second]?.refreshError != nil &&
                  controller.usageStates[second]?.refreshError == controller.text("sign_in_again"),
                  "Revocation lost the last success, exposed sensitive details or displayed stale data as fresh")
        await controller.switchAccount(to: second)
        try check(controller.visibleError?.messageKey == "sign_in_again", "Revoked switch was not blocked")
        print("PASS  Revoked RPC and billing-only 401 are isolated, suppressed and retain last-good samples")

        let profiles = controller.accounts
        try await signIn("different")
        try check(controller.visibleError?.messageKey == "login_mismatch", "Accepted the wrong browser account")
        try check(try Data(contentsOf: savedSecond) == denied && controller.accounts == profiles, "Wrong login altered a profile")
        try await signIn("second")
        try check(controller.visibleError == nil && controller.accounts == profiles && controller.activeAccountID == first,
                  "Recovery changed identity, note, profile order or active account")
        try check(try Data(contentsOf: active) == desktop && Data(contentsOf: savedSecond) == fixture("second", "replaced"),
                  "Recovery wrote outside the selected saved profile")
        try check(controller.reauthenticationRequiredIDs.isEmpty && controller.usageStates[second] == .loaded(usage),
                  "Recovery did not immediately resume quota reads")
        print("PASS  Browser re-login checks identity, preserves labels and never changes the active login")

        try fixture("second", "expired").write(to: savedSecond)
        await poll()
        try check(await client.count("renew-expired") == 1, "Expired saved login did not get a single bounded renewal")
        try check(await client.count("billing-renewed") == 1, "No attempt with rotated credentials")
        try check(controller.reauthenticationRequiredIDs.isEmpty && controller.usageStates[second] == .loaded(usage),
                  "Successful renewal did not restore quota")
        try fixture("second", "unchanged").write(to: savedSecond)
        await poll()
        await poll()
        try check(await client.count("billing-unchanged") == 1, "Retried a 401 with unchanged credentials")
        try check(await client.count("renew-unchanged") == 1, "Reused a refresh token")
        try fixture("second", "renewalDenied").write(to: savedSecond)
        await poll()
        await poll()
        try check(await client.count("renew-renewalDenied") == 1, "Repeated a rejected renewal")
        try check(controller.reauthenticationRequiredIDs == [second], "Did not detect a revoked refresh token")
        print("PASS  Eligible renewal is bounded, skipped for unchanged tokens and recoverable after credential change")

        try fixture("second", "timeout").write(to: savedSecond)
        try fixture("first", "active401").write(to: active)
        await poll()
        await poll()
        try check(controller.reauthenticationRequiredIDs == [first] && controller.activeRemainingPercent == nil,
                  "Transient failure was classified as re-login or stale active quota remained visible")
        try check(await client.count("quota-timeout") == 2, "Timeout prevented a later quota retry")
        try check(await client.count("billing-timeout") == 2, "Server failures prevented a later billing retry")
        try check(await client.count("renew-active401") == 0, "Renewed an active login from a backup")
        try fixture("second", "disconnect").write(to: savedSecond)
        await poll()
        await poll()
        try check(await client.count("quota-disconnect") == 2, "A dropped connection was treated as revoked login")
        try desktop.write(to: active)
        let shared = Data(#"{"tokens":{"account_id":"fixture-second","access_token":"other","refresh_token":"first-live"}}"#.utf8)
        try shared.write(to: savedSecond)
        let secondProfile = try await store.profile(id: second)
        try check(try await !store.permitsSubscriptionCredentialRenewal(profile: secondProfile),
                  "Allowed reuse of an active refresh token under another profile")
        try fixture("second", "valid").write(to: savedSecond)
        await poll()
        try check(controller.reauthenticationRequiredIDs.isEmpty && controller.activeRemainingPercent != nil,
                  "A changed active login did not clear rejection")
        print("PASS  Temporary failures recover independently, Desktop re-login clears rejection")

        let newer = fixture("first", "rotated", refreshed: "2025-01-01T00:00:00Z")
        try newer.write(to: savedFirst)
        await poll()
        try await store.saveCurrentCredential()
        try check(await client.count("billing-rotated") == 1, "Billing used the predecessor of a rotated credential")
        try check(try Data(contentsOf: savedFirst) == newer && Data(contentsOf: active) == desktop,
                  "A newer isolated credential was overwritten or copied to Desktop without a switch")
        try fixture("second", "wrongOwner", refreshed: "2025-02-01T00:00:00Z").write(to: savedFirst)
        await poll()
        try check(try Data(contentsOf: savedFirst) == desktop, "Accepted a newer credential belonging to another profile")
        print("PASS  Newer same-owner CLI rotation survives synchronization without touching the active login")
        try fixture("second", "revoked").write(to: savedSecond)
        await poll()
        try check(controller.reauthenticationRequiredIDs.contains(second), "Revocation fixture did not require re-login")
        try check(await controller.removeAccount(id: second), "Revoked profile required authentication before removal")
        await controller.waitForWeeklyUsageRefresh()
        try check(controller.reauthenticationRequiredIDs.isEmpty &&
                  controller.accounts.map(\.id) == profiles.filter { $0.id != second }.map(\.id),
                  "Removed profile still appeared in accounts or authentication warnings")
        try check(try Data(contentsOf: active) == desktop, "Removing revoked profile altered the active login")
        print("PASS  Revoked profile is removable without reauthentication and its warning is cleared")
    }
}
