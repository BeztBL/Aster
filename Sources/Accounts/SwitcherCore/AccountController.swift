import Foundation

private struct QuotaObservation: Sendable {
    let profile: AccountProfile
    let usage: WeeklyUsage?
    let error: String?
}

/// A revoked session must not be fed back to the CLI. A bare HTTP 401 can
/// instead be an expired access token, so allow a bounded recovery attempt.
private enum LoginRejection {
    case revoked, unauthorized

    init?(_ error: Error) {
        let detail: String
        let status: Int?
        switch error {
        case let CodexClientError.remoteError(code, message):
            (status, detail) = (code, message)
        case let CodexClientError.connectionClosedWithDetails(message), let CodexClientError.loginFailed(message):
            (status, detail) = (nil, message)
        case LiveSubscriptionError.unauthenticated:
            self = .unauthorized
            return
        default:
            return nil
        }
        // Use the text only for classification. It can contain URLs or tokens.
        let reason = detail.lowercased().replacingOccurrences(of: "_", with: " ")
        let unauthorized = status == 401 || reason.contains("unauthorized") || reason.contains("invalid token")
            || reason.range(of: #"\b401\b"#, options: .regularExpression) != nil
        if ["revoked", "refresh token reused", "refresh token expired", "already been used",
            "invalid grant", "invalid session", "session expired", "sign in again", "log in again"]
            .contains(where: reason.contains)
            || (reason.contains("invalidated") && (unauthorized || reason.contains("token") || reason.contains("session")))
            || (unauthorized && reason.contains("refresh")) {
            self = .revoked
        } else if unauthorized {
            self = .unauthorized
        } else {
            return nil
        }
    }
}

private struct RejectedLogin: Equatable {
    let version: LoginVersion
    let retryAt: Date
}

@MainActor
open class AccountController {
    public var onWillChange: (@MainActor () -> Void)?
    public var onChange: (@MainActor () -> Void)?
    public var onLowUsage: (@MainActor (_ title: String, _ message: String) -> Void)?

    private var batchDepth = 0
    private var didSendWillChangeInBatch = false
    private var hasChangedInBatch = false

    public private(set) var accounts: [AccountProfile] = [] {
        willSet { if newValue != accounts { prepareForMutation() } }
        didSet { if accounts != oldValue { finishMutation() } }
    }
    public private(set) var activeAccountID: UUID? {
        willSet { if newValue != activeAccountID { prepareForMutation() } }
        didSet { if activeAccountID != oldValue { finishMutation() } }
    }
    public private(set) var usageStates: [UUID: UsageViewState] = [:] {
        willSet { if newValue != usageStates { prepareForMutation() } }
        didSet { if usageStates != oldValue { finishMutation() } }
    }
    // A failure never advances the last successful sample. A successful
    // read still publishes its time even when both percentages are unchanged.
    public private(set) var usageFetchedAt: [UUID: Date] = [:] {
        willSet { if newValue != usageFetchedAt { prepareForMutation() } }
        didSet { if usageFetchedAt != oldValue { finishMutation() } }
    }
    public private(set) var refreshingQuotaIDs: Set<UUID> = [] {
        willSet { if newValue != refreshingQuotaIDs { prepareForMutation() } }
        didSet { if refreshingQuotaIDs != oldValue { finishMutation() } }
    }
    public private(set) var subscriptionStates: [UUID: LiveSubscriptionState] = [:] {
        willSet { if newValue != subscriptionStates { prepareForMutation() } }
        didSet { if subscriptionStates != oldValue { finishMutation() } }
    }
    public private(set) var subscriptionSnapshots: [UUID: SubscriptionSnapshot] = [:] {
        willSet { if newValue != subscriptionSnapshots { prepareForMutation() } }
        didSet { if subscriptionSnapshots != oldValue { finishMutation() } }
    }
    public private(set) var settings: AppSettings = .default {
        willSet { if newValue != settings { prepareForMutation() } }
        didSet { if settings != oldValue { finishMutation() } }
    }
    public private(set) var isMutating = false {
        willSet {
            if newValue { cancelPanelRefresh() }
            if newValue != isMutating { prepareForMutation() }
        }
        didSet { if isMutating != oldValue { finishMutation() } }
    }
    public private(set) var isAddingAccount = false {
        willSet {
            if newValue { cancelPanelRefresh() }
            if newValue != isAddingAccount { prepareForMutation() }
        }
        didSet { if isAddingAccount != oldValue { finishMutation() } }
    }
    public var visibleError: OperationError? {
        willSet { if newValue != visibleError { prepareForMutation() } }
        didSet { if visibleError != oldValue { finishMutation() } }
    }
    public private(set) var activeIdentityConfirmed = true {
        willSet { if newValue != activeIdentityConfirmed { prepareForMutation() } }
        didSet { if activeIdentityConfirmed != oldValue { finishMutation() } }
    }

    private let store: AccountStore
    private let codex: any AccountClient
    private let subscriptionClient: (any SubscriptionClient)?
    private let switchService: any SwitchServicing
    private var rejectedLogins: [UUID: RejectedLogin] = [:] {
        willSet { if newValue != rejectedLogins { prepareForMutation() } }
        didSet { if rejectedLogins != oldValue { finishMutation() } }
    }
    public var reauthenticationRequiredIDs: Set<UUID> { Set(rejectedLogins.keys) }
    private var subscriptionAuthAttempts: [UUID: RejectedLogin] = [:]
    private var renewingLoginIDs: Set<UUID> = []
    private var hasStarted = false
    private var startTask: Task<Void, Never>?
    private var usageRefreshTask: Task<Void, Never>?
    private var panelRefreshTask: Task<Void, Never>?
    private var pendingPanelRefresh: (all: Bool, minimumAge: TimeInterval)?
    private var subscriptionRefreshTask: Task<Void, Never>?
    private var usageTeardownTask: Task<Void, Never>?
    private var backgroundPollTask: Task<Void, Never>?
    private var backgroundPollGeneration = UUID()
    private var quotaReads: [UUID: Task<QuotaObservation?, Never>] = [:]
    private var lastQuotaAttempt: [UUID: Date] = [:]
    private var isBackgroundUsageRefreshEnabled = false
    private var addAccountTask: Task<Void, Never>?
    private var settingsSaveTail: Task<Void, Never>?
    private var autoReset: AutoReset?
    private var resetExpiryTask: Task<Void, Never>?
    private var hasPendingResetCheck = false

    public var resetExpiryLogURL: URL { store.resetExpiryLogURL }

    public init(
        store: AccountStore,
        codex: any AccountClient,
        switchService: any SwitchServicing,
        subscriptionClient: (any SubscriptionClient)? = nil
    ) {
        self.store = store
        self.codex = codex
        self.switchService = switchService
        self.subscriptionClient = subscriptionClient
    }

    private func prepareForMutation() {
        if batchDepth == 0 {
            onWillChange?()
        } else if !didSendWillChangeInBatch {
            didSendWillChangeInBatch = true
            onWillChange?()
        }
    }

    private func finishMutation() {
        if batchDepth == 0 {
            onChange?()
        } else {
            hasChangedInBatch = true
        }
    }

    private func withBatchedUpdates<T>(_ body: () throws -> T) rethrows -> T {
        batchDepth += 1
        defer {
            batchDepth -= 1
            if batchDepth == 0 {
                let changed = hasChangedInBatch
                didSendWillChangeInBatch = false
                hasChangedInBatch = false
                if changed { onChange?() }
            }
        }
        return try body()
    }

    public func text(_ key: String) -> String {
        L10n.string(key, language: settings.language)
    }

    public func format(_ key: String, _ argument: String) -> String {
        String(format: text(key), argument)
    }

    public var activeRemainingPercent: Int? {
        let now = Date()
        guard let activeAccountID, !quotaIsStale(activeAccountID, at: now),
              let usage = usageStates[activeAccountID]?.displayedUsage else { return nil }
        guard let reading = quotaReading(for: usage) else { return nil }
        let reset = reading.window == .fiveHour ? usage.fiveHourResetsAt : usage.resetsAt
        return reset.map { $0 <= now } == true ? nil : reading.percent
    }

    public func quotaIsStale(_ id: UUID, at now: Date) -> Bool {
        guard let sample = usageFetchedAt[id], usageStates[id]?.refreshError == nil else { return true }
        return now.timeIntervalSince(sample) > 90 || sample.timeIntervalSince(now) > 5
    }

    private func quotaReading(for usage: WeeklyUsage) -> (window: StatusBarUsageWindow, percent: Int)? {
        if settings.statusBarUsageWindow == .fiveHour, let percent = usage.fiveHourRemainingPercent {
            return (.fiveHour, percent)
        }
        return usage.remainingPercent.map { (.weekly, $0) }
    }

    private func notifyIfLowUsage(for account: AccountProfile, previous: WeeklyUsage?) {
        guard !Task.isCancelled, account.id == activeAccountID,
              let threshold = settings.lowUsageThreshold,
              let previous, let current = usageStates[account.id]?.displayedUsage else { return }
        guard let before = quotaReading(for: previous), let now = quotaReading(for: current),
              before.window == now.window, before.percent > threshold, now.percent <= threshold else { return }

        let window = text(now.window == .fiveHour ? "five_hour" : "weekly")
        onLowUsage?(
            text("low_usage_title"),
            String(format: text("low_usage_message"), account.preferredTitle, "\(now.percent)%", window)
        )
    }

    public func start() async {
        if let startTask {
            await startTask.value
            return
        }
        guard !hasStarted else { return }
        hasStarted = true
        let task = Task { @MainActor [weak self] in
            guard let self else { return }
            await self.performStart()
        }
        startTask = task
        await task.value
        startTask = nil
    }

    private func performStart() async {
        isMutating = true
        defer { isMutating = false }
        do {
            let loadedSettings = try await store.loadSettings()
            let loadedRegistry = try await store.loadRegistry()
            withBatchedUpdates {
                settings = loadedSettings
                apply(loadedRegistry)
            }
            try await syncActiveIdentity()
            await refreshSubscriptionSnapshots()
            do {
                let cache = try await store.loadUsageCache()
                let cachedSubs = subscriptionClient != nil ? try await store.loadLiveSubscriptions() : [:]
                withBatchedUpdates {
                    apply(cache)
                    for (id, value) in cachedSubs {
                        subscriptionStates[id] = .cached(value)
                    }
                }
            } catch {
                reportError(error)
            }
            if settings.autoResetEnabled {
                try await beginAutoReset(event: "resumed")
            }
        } catch {
            reportError(error)
        }
    }

    private func cancelPanelRefresh() {
        panelRefreshTask?.cancel()
        panelRefreshTask = nil
        pendingPanelRefresh = nil
    }

    /// Recheck the displayed identity before selecting quota readers. Keep this
    /// read independent of slow billing/usage jobs and coalesce concurrent opens.
    public func refreshQuotas(all: Bool, minimumAge: TimeInterval = 5, checkIdentity: Bool = false) {
        guard !isMutating, !isAddingAccount, hasStarted else { return }
        if checkIdentity || panelRefreshTask != nil {
            let pending = pendingPanelRefresh
            pendingPanelRefresh = (all || pending?.all == true, min(minimumAge, pending?.minimumAge ?? minimumAge))
            guard panelRefreshTask == nil else { return }
            panelRefreshTask = Task { [weak self] in
                guard let self, !Task.isCancelled else { return }
                let observed: UUID?
                let confirmed: Bool
                do {
                    observed = try await self.store.observedActiveAccountID(in: self.accounts)
                    confirmed = true
                } catch {
                    observed = nil
                    confirmed = false
                }
                guard !Task.isCancelled, let request = self.pendingPanelRefresh else { return }
                self.panelRefreshTask = nil
                self.pendingPanelRefresh = nil
                self.withBatchedUpdates {
                    self.activeAccountID = observed
                    self.activeIdentityConfirmed = confirmed
                }
                self.refreshQuotas(all: request.all, minimumAge: request.minimumAge)
            }
            return
        }
        guard usageRefreshTask == nil else { return }
        let now = Date()
        for account in accounts where !account.isAPIProfile && (all || account.id == activeAccountID) {
            let id = account.id
            guard quotaReads[id] == nil, !renewingLoginIDs.contains(id) else { continue }
            if minimumAge > 0, let last = lastQuotaAttempt[id] ?? usageFetchedAt[id] {
                let age = now.timeIntervalSince(last)
                let usage = usageStates[id]?.displayedUsage
                let resetDue = [usage?.fiveHourResetsAt, usage?.resetsAt].compactMap { $0 }.contains {
                    last < $0 && $0 <= now
                }
                if !resetDue && age >= 0 && age < minimumAge { continue }
            }
            _ = readQuota(account)
        }
    }

    /// Concurrent requests for the same profile share a single CLI read. Other
    /// profiles can finish and publish independently of a slow connection.
    private func readQuota(_ profile: AccountProfile) -> Task<QuotaObservation?, Never> {
        let id = profile.id
        if let existing = quotaReads[id] { return existing }
        lastQuotaAttempt[id] = Date()
        let read = Task<QuotaObservation?, Never> { [weak self, store, codex] in
            guard let self else { return nil }
            defer {
                self.quotaReads[id] = nil
                self.refreshingQuotaIDs.remove(id)
            }
            let home = await store.profileHome(id: id)
            let usage: WeeklyUsage
            var version: LoginVersion?
            do {
                try Task.checkCancellation()
                let login = try await store.parsedSubscriptionCredential(profile: profile, isActive: false)
                version = login.loginVersion
                self.checkLoginVersion(id, login.loginVersion)
                if let denied = self.rejectedLogins[id], denied.retryAt > Date() {
                    return QuotaObservation(profile: profile, usage: nil, error: self.text("sign_in_again"))
                }
                try Task.checkCancellation()
                usage = try await codex.readWeeklyUsage(profileHome: home)
                // A rotation is fine, but a changed owner cannot receive this result.
                _ = try await store.parsedSubscriptionCredential(profile: profile, isActive: false)
            } catch {
                guard !Task.isCancelled, self.accounts.contains(where: { $0.id == id && $0.accountID == profile.accountID }) else { return nil }
                let message: String
                if let version, let rejection = LoginRejection(error),
                   let current = try? await store.parsedSubscriptionCredential(profile: profile, isActive: false),
                   current.loginVersion == version {
                    guard !Task.isCancelled else { return nil }
                    self.rejectLogin(id, version: version, rejection: rejection)
                    message = self.text("sign_in_again")
                } else {
                    guard !Task.isCancelled else { return nil }
                    message = self.text("usage_unavailable")
                    self.recordQuotaError(id, message)
                }
                return QuotaObservation(profile: profile, usage: nil, error: message)
            }
            guard !Task.isCancelled, self.accounts.contains(where: { $0.id == id && $0.accountID == profile.accountID }) else { return nil }
            let previous = self.usageStates[id]?.displayedUsage
            let now = Date()
            self.withBatchedUpdates {
                self.rejectedLogins[id] = nil
                self.usageFetchedAt[id] = now
                self.usageStates[id] = .loaded(usage)
            }
            self.notifyIfLowUsage(for: profile, previous: previous)
            do { try await store.cacheWeeklyUsage(usage, profileID: id, fetchedAt: now) }
            catch { if !Task.isCancelled { self.reportError(error) } }
            return QuotaObservation(profile: profile, usage: usage, error: nil)
        }
        quotaReads[id] = read
        refreshingQuotaIDs.insert(id)
        return read
    }

    private func checkLoginVersion(_ id: UUID, _ version: LoginVersion) {
        if let rejected = rejectedLogins[id], rejected.version != version { rejectedLogins[id] = nil }
        if let denied = subscriptionAuthAttempts[id], denied.version != version { subscriptionAuthAttempts[id] = nil }
    }

    private func recordQuotaError(_ id: UUID, _ message: String) {
        usageStates[id] = usageStates[id]?.displayedUsage.map { .stale($0, message) } ?? .unavailable(message)
    }

    private func rejectLogin(_ id: UUID, version: LoginVersion, rejection: LoginRejection) {
        withBatchedUpdates {
            let retryAt: Date = rejection == .revoked ? .distantFuture : Date().addingTimeInterval(900)
            rejectedLogins[id] = RejectedLogin(version: version, retryAt: retryAt)
            recordQuotaError(id, text("sign_in_again"))
            if rejection == .revoked {
                subscriptionAuthAttempts[id] = rejectedLogins[id]
                recordSubscriptionError(id, text("sign_in_again"))
            }
        }
    }

    private func recordSubscriptionError(_ id: UUID, _ message: String) {
        subscriptionStates[id] = subscriptionStates[id]?.displayedSubscription.map { .stale($0, message) }
            ?? .unavailable(message)
    }

    public func refreshWeeklyUsage() {
        guard !isMutating, usageRefreshTask == nil else { return }
        hasPendingResetCheck = false
        let teardown = usageTeardownTask
        usageRefreshTask = Task { [weak self] in
            guard let self else { return }
            await teardown?.value
            guard !Task.isCancelled else { self.usageRefreshTask = nil; return }
            await self.cancelLiveSubscriptionRefresh()
            await self.performWeeklyUsageRefresh()
            self.usageRefreshTask = nil
            self.completeRefreshCycle()
        }
    }

    public func waitForWeeklyUsageRefresh() async {
        await panelRefreshTask?.value
        await usageRefreshTask?.value
        for task in Array(quotaReads.values) { _ = await task.value }
        await subscriptionRefreshTask?.value
        await usageTeardownTask?.value
    }

    private func refreshSubscriptionSnapshots() async {
        var snapshots: [UUID: SubscriptionSnapshot] = [:]
        for account in accounts where !account.isAPIProfile {
            if let snapshot = await store.readSubscriptionSnapshot(
                profile: account, isActive: account.id == activeAccountID
            ) {
                snapshots[account.id] = snapshot
            }
        }
        subscriptionSnapshots = snapshots
    }

    public func startBackgroundUsageRefresh(every interval: Duration = .seconds(300)) async {
        let generation = UUID()
        backgroundPollGeneration = generation
        isBackgroundUsageRefreshEnabled = true
        backgroundPollTask?.cancel()
        backgroundPollTask = nil
        await start()
        guard !Task.isCancelled, isBackgroundUsageRefreshEnabled, backgroundPollGeneration == generation else { return }
        refreshWeeklyUsage()
        backgroundPollTask = Task { [weak self] in
            while !Task.isCancelled {
                do {
                    try await Task.sleep(for: interval)
                } catch {
                    return
                }
                guard !Task.isCancelled, let self,
                      self.isBackgroundUsageRefreshEnabled,
                      self.backgroundPollGeneration == generation else { return }
                self.refreshWeeklyUsage()
            }
        }
    }

    public func stopBackgroundUsageRefresh() {
        cancelPanelRefresh()
        isBackgroundUsageRefreshEnabled = false
        backgroundPollGeneration = UUID()
        hasPendingResetCheck = false
        backgroundPollTask?.cancel()
        backgroundPollTask = nil
        resetExpiryTask?.cancel()
        resetExpiryTask = nil
        subscriptionRefreshTask?.cancel()
        let usage = usageRefreshTask
        let subscription = subscriptionRefreshTask
        let previous = usageTeardownTask
        usage?.cancel()
        let reads = Array(quotaReads.values)
        reads.forEach { $0.cancel() }
        usageTeardownTask = Task { [weak self, codex] in
            await previous?.value
            await subscription?.value
            await usage?.value
            for read in reads { _ = await read.value }
            do { try await codex.stopUsageSessions() }
            catch { self?.reportError(error) }
        }
    }

    private func performWeeklyUsageRefresh() async {
        guard !Task.isCancelled else { return }
        do {
            try await syncActiveIdentity()
        } catch {
            guard !Task.isCancelled else { return }
            reportError(error)
            // An unreadable live login must not block independent saved profiles.
        }
        guard !Task.isCancelled else { return }
        await refreshSubscriptionSnapshots()
        guard !Task.isCancelled else { return }
        let reads = accounts.filter { !$0.isAPIProfile }.map(readQuota)
        for read in reads {
            guard let result = await read.value, !Task.isCancelled else { continue }
            await observeResetExpiry(profile: result.profile, usage: result.usage, error: result.error)
        }
        guard !Task.isCancelled, let subscriptionClient else { return }
        subscriptionRefreshTask = Task { [weak self] in
            guard let self else { return }
            await self.refreshLiveSubscriptions(using: subscriptionClient)
            self.subscriptionRefreshTask = nil
        }
    }

    private func refreshLiveSubscriptions(using client: any SubscriptionClient) async {
        for account in accounts where !account.isAPIProfile {
            guard !Task.isCancelled else { return }
            do {
                let value = try await readLiveSubscription(account, using: client)
                try Task.checkCancellation()
                guard accounts.contains(where: { $0.id == account.id && $0.accountID == account.accountID }) else { continue }
                subscriptionStates[account.id] = .loaded(value)
                try await store.cacheLiveSubscription(value, profile: account)
            } catch is CancellationError {
                return
            } catch {
                guard !Task.isCancelled else { return }
                let message = error is LiveSubscriptionError
                    ? error.localizedDescription : text("subscription_refresh_failed")
                recordSubscriptionError(account.id, message)
            }
        }
    }

    private func readLiveSubscription(_ account: AccountProfile, using client: any SubscriptionClient,
                                      mayRenew: Bool = true) async throws -> LiveSubscription {
        let id = account.id
        let active = id == activeAccountID
        let credential = try await store.readVerifiedSubscriptionCredential(profile: account, isActive: active)
        let version = credential.parsed.loginVersion
        try Task.checkCancellation()
        checkLoginVersion(id, version)
        if let denied = subscriptionAuthAttempts[id], denied.retryAt > Date() {
            throw LiveSubscriptionError.unauthenticated
        }
        do {
            if let liveClient = client as? LiveSubscriptionClient {
                return try await liveClient.readSubscription(
                    parsed: credential.parsed,
                    expectedAccountID: account.accountID,
                    expectedEmail: account.email
                )
            }
            return try await client.readSubscription(
                credential: credential.bytes, expectedAccountID: account.accountID,
                expectedEmail: account.email
            )
        } catch LiveSubscriptionError.unauthenticated {
            try Task.checkCancellation()
            // Throttle the rejected HTTP request itself, not just the renewal.
            // A billing-only 401 must not disable an otherwise working quota.
            subscriptionAuthAttempts[id] = RejectedLogin(version: version, retryAt: Date().addingTimeInterval(6 * 3600))
            guard mayRenew, !active, activeIdentityConfirmed, id != activeAccountID,
                  rejectedLogins[id]?.version == version, rejectedLogins[id]?.retryAt != .distantFuture,
                  quotaReads[id] == nil, version.canRenew else {
                throw LiveSubscriptionError.unauthenticated
            }
            renewingLoginIDs.insert(id)
            defer { renewingLoginIDs.remove(id) }
            let home = await store.profileHome(id: id)
            guard try await store.permitsSubscriptionCredentialRenewal(profile: account),
                  try await store.parsedSubscriptionCredential(profile: account, isActive: false).loginVersion == version,
                  id != activeAccountID else { throw LiveSubscriptionError.unauthenticated }
            try Task.checkCancellation()
            let identity: AccountIdentity
            do {
                identity = try await codex.refreshIdentity(profileHome: home)
            } catch {
                if Task.isCancelled || error is CancellationError { throw CancellationError() }
                if let rejection = LoginRejection(error) {
                    rejectLogin(id, version: version, rejection: rejection)
                    throw LiveSubscriptionError.unauthenticated
                }
                throw LiveSubscriptionError.requestFailed
            }
            try Task.checkCancellation()
            guard identity.matches(account) else { throw LiveSubscriptionError.invalidCredential }
            let renewed = try await store.parsedSubscriptionCredential(profile: account, isActive: false)
            guard renewed.loginVersion.hasNewAccessToken(comparedTo: version) else {
                throw LiveSubscriptionError.unauthenticated
            }
            try Task.checkCancellation()
            _ = await readQuota(account).value
            try Task.checkCancellation()
            return try await readLiveSubscription(account, using: client, mayRenew: false)
        }
    }

    public func switchAccount(to id: UUID, progress: SwitchProgress? = nil) async {
        guard !isMutating, !isAddingAccount else { return }
        guard rejectedLogins[id] == nil else {
            visibleError = OperationError(stage: nil, titleKey: "switch_failed", messageKey: "sign_in_again",
                                          message: text("sign_in_again"), underlyingDescription: nil)
            return
        }
        let reviewedID = activeIdentityConfirmed ? activeAccountID : nil
        let reviewedLogin = accounts.contains { $0.id == reviewedID && !$0.isAPIProfile }
        isMutating = true
        defer { isMutating = false; refreshWeeklyUsage() }
        do {
            try await cancelUsageRefresh()
            try await syncActiveIdentity()
            // Only a reviewed subscription may expire during confirmation.
            // A different login or a removed API selection requires a new review.
            guard reviewedID == activeAccountID || (reviewedLogin && activeAccountID == nil),
                  id != activeAccountID else { return }
            try await switchService.switchAccount(to: id, progress: progress)
            let registry = try await store.loadRegistry()
            withBatchedUpdates {
                apply(registry)
                activeIdentityConfirmed = true
            }
            await refreshSubscriptionSnapshots()
        } catch let error as OperationError {
            if error.stage == .reopenDesktop {
                do {
                    let registry = try await store.loadRegistry()
                    withBatchedUpdates {
                        apply(registry)
                        activeIdentityConfirmed = true
                    }
                } catch {
                    reportError(error)
                    return
                }
                visibleError = OperationError(
                    stage: .reopenDesktop,
                    titleKey: "switched_reopen_title",
                    messageKey: "switched_reopen_message",
                    message: text("switched_reopen_message"),
                    underlyingDescription: error.underlyingDescription
                )
            } else {
                withBatchedUpdates {
                    if error.stage == .saveCurrentCredential || error.messageKey == "restore_failed" { activeIdentityConfirmed = false }
                    visibleError = error
                }
            }
        } catch {
            reportError(error)
        }
    }

    public func addAccount(replacing target: UUID? = nil) {
        guard !isMutating, !isAddingAccount else { return }
        if let target, target == activeAccountID || rejectedLogins[target] == nil { return }
        withBatchedUpdates {
            visibleError = nil
            isAddingAccount = true
        }
        addAccountTask = Task { [weak self] in
            guard let self else { return }
            await self.performAddAccount(replacing: target)
            self.isAddingAccount = false
            self.addAccountTask = nil
            if !Task.isCancelled { self.refreshQuotas(all: true, minimumAge: target == nil ? 5 : 0) }
        }
    }

    public func cancelAddingAccount() {
        addAccountTask?.cancel()
    }

    private func performAddAccount(replacing target: UUID?) async {
        let id = UUID()
        let reviewed = rejectedLogins
        do {
            let home = try await store.createProfileDirectory(id: id)
            try Task.checkCancellation()
            let identity = try await codex.login(profileHome: home)
            try Task.checkCancellation()
            let profile = AccountProfile(
                id: id,
                displayName: identity.suggestedDisplayName,
                email: identity.email,
                accountID: identity.accountID,
                createdAt: Date(),
                lastUsedAt: nil
            )
            if let target = target ?? accounts.first(where: { reviewed[$0.id] != nil && identity.matches($0) })?.id {
                guard let existing = accounts.first(where: { $0.id == target && !$0.isAPIProfile }),
                      let rejected = reviewed[target], rejected.version == rejectedLogins[target]?.version,
                      target != activeAccountID, identity.matches(existing) else {
                    throw AccountStoreError.activeCredentialMismatch
                }
                isMutating = true
                defer { isMutating = false }
                try await cancelUsageRefresh()
                try Task.checkCancellation()
                try await store.replaceRejectedLogin(profile: existing, version: rejected.version, from: id)
                rejectedLogins[target] = nil
                subscriptionAuthAttempts[target] = nil
                lastQuotaAttempt[target] = nil
                try await store.discardUnregisteredProfile(id: id)
            } else {
                try await store.addProfile(profile)
            }
            let registry = try await store.loadRegistry()
            withBatchedUpdates { apply(registry) }
            await refreshSubscriptionSnapshots()
        } catch {
            let loginError = error
            do {
                try await store.discardUnregisteredProfile(id: id)
            } catch {
                reportError(NSError(domain: "CodexAccountSwitcher.Login", code: 1, userInfo: [
                    NSLocalizedDescriptionKey: "\(loginError.localizedDescription) Removing the incomplete profile also failed: \(error.localizedDescription)",
                ]))
                return
            }
            if case AccountStoreError.activeCredentialMismatch = loginError {
                visibleError = OperationError(stage: nil, titleKey: "operation_failed", messageKey: "login_mismatch",
                                              message: text("login_mismatch"), underlyingDescription: nil)
            } else if !(loginError is CancellationError) { reportError(loginError) }
        }
    }

    #if os(macOS)
    public func saveCustomAPI(id: UUID?, name: String, baseURL: String, token: String, modelID: String) async throws {
        guard !isMutating, !isAddingAccount else { throw AccountStoreError.accountOperationInProgress }
        isMutating = true
        defer { isMutating = false; completePendingResetCheckIfNeeded() }
        let registry = try await store.saveCustomAPI(id: id, name: name, baseURL: baseURL, token: token, modelID: modelID)
        withBatchedUpdates {
            apply(registry)
            visibleError = nil
        }
    }
    #endif

    public func registerCurrentAccount() async {
        guard !isMutating, !isAddingAccount else { return }
        isMutating = true
        defer { isMutating = false; refreshWeeklyUsage() }
        do {
            try await cancelUsageRefresh()
            guard await store.activeCredentialExists() else { throw AccountStoreError.activeCredentialMissing }
            try await syncActiveIdentity(registeringCurrent: true)
            await refreshSubscriptionSnapshots()
            visibleError = nil
        } catch { reportError(error) }
    }

    @discardableResult
    public func removeAccount(id: UUID, restoreActiveAPI: Bool = false) async -> Bool {
        guard !isMutating, !isAddingAccount else { return false }
        isMutating = true
        defer { isMutating = false; refreshWeeklyUsage() }
        do {
            try await cancelUsageRefresh()
            // A revoked or missing saved login must be removable without
            // refreshing it or importing the current Desktop login first.
            let home = await store.profileHome(id: id)
            try await codex.forgetUsageSession(profileHome: home)
            try await store.removeAccount(id: id, restoreActiveAPI: restoreActiveAPI)
            let registry = try await store.loadRegistry()
            withBatchedUpdates {
                apply(registry)
                visibleError = nil
            }
            return true
        } catch {
            reportError(error)
            return false
        }
    }

    public func setAccountNote(id: UUID, note: String) async throws {
        guard !isMutating, !isAddingAccount else { throw AccountStoreError.accountOperationInProgress }
        isMutating = true
        defer { isMutating = false; completePendingResetCheckIfNeeded() }
        let registry = try await store.setAccountNote(id: id, note: note)
        withBatchedUpdates {
            apply(registry)
            visibleError = nil
        }
    }

    public func moveAccount(id: UUID, to targetID: UUID) async {
        guard !isMutating, !isAddingAccount else { return }
        isMutating = true
        defer { isMutating = false; completePendingResetCheckIfNeeded() }
        do {
            let registry = try await store.moveAccount(id: id, to: targetID)
            withBatchedUpdates {
                apply(registry)
                visibleError = nil
            }
        } catch {
            reportError(error)
        }
    }

    public func setLanguage(_ language: AppLanguage) async {
        await enqueueSettingsUpdate { $0.language = language }
    }

    public func setShowsMenuBarPercentage(_ enabled: Bool) async {
        await enqueueSettingsUpdate { $0.showsMenuBarPercentage = enabled }
    }

    public func setShowsFiveHourUsage(_ enabled: Bool) async {
        await enqueueSettingsUpdate { $0.showsFiveHourUsage = enabled }
    }

    public func setStatusBarUsageWindow(_ window: StatusBarUsageWindow) async {
        await enqueueSettingsUpdate { $0.statusBarUsageWindow = window }
    }

    public func setPopoverAccountRows(_ rows: PopoverAccountRows) async {
        await enqueueSettingsUpdate { $0.popoverAccountRows = rows }
    }

    public func setLowUsageThreshold(_ threshold: Int?) async throws {
        if let threshold, !AppSettings.lowUsageThresholdRange.contains(threshold) {
            throw AccountStoreError.invalidUsageThreshold
        }
        try await enqueueThrowingSettingsUpdate { $0.lowUsageThreshold = threshold }
    }

    public func setAutoResetEnabled(_ enabled: Bool) async {
        await enqueueSettingsUpdate({ $0.autoResetEnabled = enabled }) { [weak self] updated in
            guard let self else { return }
            self.resetExpiryTask?.cancel()
            self.resetExpiryTask = nil
            self.hasPendingResetCheck = false
            self.autoReset = nil
            if updated.autoResetEnabled {
                try await self.beginAutoReset(event: "enabled")
                self.refreshWeeklyUsage()
            } else {
                try await self.store.appendResetExpiryLog([ResetExpiryEvent(timestamp: Date(), event: "disabled")])
            }
        }
    }

    private func enqueueSettingsUpdate(
        _ mutate: @escaping @Sendable (inout AppSettings) -> Void,
        afterSave: (@MainActor (AppSettings) async throws -> Void)? = nil
    ) async {
        do {
            try await enqueueThrowingSettingsUpdate(mutate, afterSave: afterSave)
        } catch {
            reportError(error)
        }
    }

    private func enqueueThrowingSettingsUpdate(
        _ mutate: @escaping @Sendable (inout AppSettings) -> Void,
        afterSave: (@MainActor (AppSettings) async throws -> Void)? = nil
    ) async throws {
        let previous = settingsSaveTail
        let task = Task<Void, any Error> { @MainActor [weak self] in
            await previous?.value
            guard let self else { return }
            let updated = try await self.store.updateSettings(mutate)
            self.settings = updated
            try await afterSave?(updated)
        }
        settingsSaveTail = Task<Void, Never> {
            _ = try? await task.value
        }
        try await task.value
    }

    private func beginAutoReset(event: String) async throws {
        let history = try await store.loadResetExpiryLog()
        guard settings.autoResetEnabled else { return }
        try await store.appendResetExpiryLog([ResetExpiryEvent(timestamp: Date(), event: event)])
        guard settings.autoResetEnabled else { return }
        autoReset = AutoReset(history: history)
    }

    private func observeResetExpiry(profile: AccountProfile, usage: WeeklyUsage?, error: String? = nil) async {
        guard settings.autoResetEnabled else { return }
        if autoReset == nil {
            autoReset = AutoReset(history: (try? await store.loadResetExpiryLog()) ?? [])
        }
        guard var tracker = autoReset else { return }
        let events = tracker.observe(profile: profile, usage: usage, error: error, at: Date())
        autoReset = tracker
        do {
            try await store.appendResetExpiryLog(events)
            var latestUsage = usage
            for checkpoint in events where checkpoint.decision == "attempt" {
                guard settings.autoResetEnabled, autoReset?.generation == tracker.generation,
                      !Task.isCancelled else { return }
                guard let creditID = checkpoint.creditID, let expiry = checkpoint.expiresAt,
                      expiry > Date(),
                      latestUsage?.resetCredits?.contains(where: { $0.id == creditID && $0.status == "available" }) == true
                else { continue }
                let key = UUID().uuidString
                let attempt = ResetExpiryEvent(resetAttempted: true, timestamp: Date(), event: "reset_attempt",
                    profileID: profile.id, account: profile.displayName, usage: latestUsage,
                    creditID: creditID, expiresAt: expiry, checkpointMinutes: checkpoint.checkpointMinutes,
                    scheduledAt: checkpoint.scheduledAt, idempotencyKey: key)
                // Persist intent before network mutation so interrupted attempts are never replayed.
                try await store.appendResetExpiryLog([attempt])
                autoReset?.recordAttempt(attempt)
                var result = ResetExpiryEvent(resetAttempted: true, timestamp: Date(), event: "reset_result",
                    profileID: profile.id, account: profile.displayName, creditID: creditID,
                    expiresAt: expiry, checkpointMinutes: checkpoint.checkpointMinutes, idempotencyKey: key)
                let home = await store.profileHome(id: profile.id)
                do {
                    try Task.checkCancellation()
                    guard settings.autoResetEnabled, autoReset?.generation == tracker.generation else { return }
                    result.outcome = try await codex.consumeResetCredit(profileHome: home, creditID: creditID, idempotencyKey: key)
                } catch {
                    result.timestamp = Date()
                    result.error = error.localizedDescription
                    try? await store.appendResetExpiryLog([result])
                    reportError(AutoResetError(message: "\(profile.displayName) · \(creditID): \(error.localizedDescription)"))
                    continue
                }
                result.timestamp = Date()
                try await store.appendResetExpiryLog([result])
                autoReset?.recordAttempt(result)
                guard result.outcome != .nothingToReset else { continue }
                var readback: WeeklyUsage?
                do {
                    let refreshed = try await codex.readWeeklyUsage(profileHome: home)
                    readback = refreshed
                    if result.outcome == .reset {
                        guard let credits = refreshed.resetCredits,
                              !credits.contains(where: { $0.id == creditID && $0.status == "available" }) else {
                            throw AutoResetError(message: "\(profile.displayName) · \(creditID): reset returned success, but the usage read did not confirm credit consumption.")
                        }
                    }
                    latestUsage = refreshed
                    autoReset?.updateUsage(refreshed, profileID: profile.id)
                    try await store.appendResetExpiryLog([ResetExpiryEvent(timestamp: Date(), event: "reset_verified",
                        profileID: profile.id, account: profile.displayName, usage: refreshed,
                        creditID: creditID, expiresAt: expiry, idempotencyKey: key, outcome: result.outcome)])
                    let fetchedAt = Date()
                    withBatchedUpdates {
                        usageFetchedAt[profile.id] = fetchedAt
                        usageStates[profile.id] = .loaded(refreshed)
                    }
                    try await store.cacheWeeklyUsage(refreshed, profileID: profile.id, fetchedAt: fetchedAt)
                } catch {
                    let message = error.localizedDescription
                    try? await store.appendResetExpiryLog([ResetExpiryEvent(timestamp: Date(), event: "reset_verification_failed",
                        profileID: profile.id, account: profile.displayName, usage: readback, error: message,
                        creditID: creditID, expiresAt: expiry, idempotencyKey: key, outcome: result.outcome)])
                    reportError(error)
                }
            }
        } catch {
            reportError(error)
        }
    }

    private func completeRefreshCycle() {
        let pendingReset = hasPendingResetCheck
        hasPendingResetCheck = false
        guard isBackgroundUsageRefreshEnabled, settings.autoResetEnabled else { return }
        if pendingReset,
           let next = autoReset?.nextCheckpoint(accountIDs: Set(accounts.map(\.id))),
           next <= Date() {
            refreshWeeklyUsage()
            return
        }
        scheduleResetExpiryCheck()
    }

    private func completePendingResetCheckIfNeeded() {
        guard hasPendingResetCheck else { return }
        completeRefreshCycle()
    }

    private func scheduleResetExpiryCheck() {
        resetExpiryTask?.cancel()
        resetExpiryTask = nil
        guard isBackgroundUsageRefreshEnabled, settings.autoResetEnabled,
              let date = autoReset?.nextCheckpoint(accountIDs: Set(accounts.map(\.id))) else { return }
        let delay = max(0, date.timeIntervalSinceNow)
        resetExpiryTask = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(delay)) }
            catch { return }
            guard !Task.isCancelled, let self else { return }
            self.resetExpiryTask = nil
            guard self.isBackgroundUsageRefreshEnabled, self.settings.autoResetEnabled else { return }
            if self.isMutating || self.usageRefreshTask != nil {
                self.hasPendingResetCheck = true
            } else {
                self.refreshWeeklyUsage()
            }
        }
    }

    public func dismissError() {
        visibleError = nil
    }

    private func cancelUsageRefresh() async throws {
        usageRefreshTask?.cancel()
        let reads = Array(quotaReads.values)
        reads.forEach { $0.cancel() }
        await cancelLiveSubscriptionRefresh()
        for read in reads { _ = await read.value }
        await usageRefreshTask?.value
        try await codex.stopUsageSessions()
    }

    private func cancelLiveSubscriptionRefresh() async {
        subscriptionRefreshTask?.cancel()
        await subscriptionRefreshTask?.value
    }

    private func apply(_ registry: AccountRegistry) {
        let validIDs = Set(registry.accounts.map(\.id))
        accounts = registry.accounts
        activeAccountID = registry.activeAccountID
        usageFetchedAt = usageFetchedAt.filter { validIDs.contains($0.key) }
        lastQuotaAttempt = lastQuotaAttempt.filter { validIDs.contains($0.key) }
        rejectedLogins = rejectedLogins.filter { validIDs.contains($0.key) }
        subscriptionAuthAttempts = subscriptionAuthAttempts.filter { validIDs.contains($0.key) }
        usageStates = usageStates.filter { validIDs.contains($0.key) }
        subscriptionStates = subscriptionStates.filter { validIDs.contains($0.key) }
        subscriptionSnapshots = subscriptionSnapshots.filter { validIDs.contains($0.key) }
    }

    private func apply(_ cache: UsageCache) {
        let validAccountIDs = Set(accounts.map(\.id))
        var updated = usageStates
        for entry in cache.entries where validAccountIDs.contains(entry.profileID) {
            usageFetchedAt[entry.profileID] = entry.fetchedAt
            updated[entry.profileID] = .loaded(entry.usage)
        }
        usageStates = updated
    }

    private func syncActiveIdentity(registeringCurrent: Bool = false) async throws {
        do {
            let registry = try await store.syncActiveCredential(registeringCurrent: registeringCurrent, beforeUpdatingProfile: { [codex] home in
                try await codex.stopUsageSession(profileHome: home)
            })
            withBatchedUpdates {
                apply(registry)
                activeIdentityConfirmed = true
            }
        } catch {
            withBatchedUpdates {
                activeAccountID = nil
                activeIdentityConfirmed = false
            }
            throw error
        }
    }

    public func reportError(_ error: any Error) {
        visibleError = OperationError(
            stage: nil,
            titleKey: "operation_failed",
            messageKey: nil,
            message: error.localizedDescription,
            underlyingDescription: String(describing: error)
        )
    }
}

private struct AutoResetError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}
