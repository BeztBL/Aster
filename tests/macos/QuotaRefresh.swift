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
    }
}
