import Foundation
#if canImport(Darwin)
import Darwin
#endif
#if os(Windows)
import SwitcherPlatform
#endif

public protocol AccountStoring: Sendable {
    func loadRegistry() async throws -> AccountRegistry
    func profile(id: UUID) async throws -> AccountProfile
    func activeCredentialExists() async -> Bool
    func clearActiveCredential() async throws
    func activeCodexHome() async -> URL
    func saveCurrentCredential() async throws
    func activateTargetCredential(id: UUID) async throws
    func restoreActiveCredential(id: UUID) async throws
    func commitActiveAccountID(_ id: UUID) async throws
}

public actor AccountStore: AccountStoring {
    public let baseURL: URL
    public let activeHomeURL: URL

    private let fileManager: FileManager
    private let legacyBaseURL: URL?
    private var registry: AccountRegistry?
    #if os(macOS)
    private var validatedRoute: (config: Data, profileID: UUID?)?
    #endif
    private var usageCache: UsageCache?

    public init(
        baseURL: URL? = nil,
        legacyBaseURL: URL? = nil,
        activeHomeURL: URL? = nil,
        fileManager: FileManager = .default
    ) {
        self.fileManager = fileManager
        #if os(Windows)
        let applicationSupportURL = URL(fileURLWithPath: ProcessInfo.processInfo.environment["LOCALAPPDATA"]
            ?? fileManager.homeDirectoryForCurrentUser.appendingPathComponent("AppData/Local").path)
        #else
        let applicationSupportURL = fileManager.urls(
            for: .applicationSupportDirectory,
            in: .userDomainMask
        )[0]
        #endif
        self.baseURL = baseURL ?? applicationSupportURL
            .appendingPathComponent("AIUsageHub", isDirectory: true)
            .appendingPathComponent("Accounts", isDirectory: true)
        self.legacyBaseURL = legacyBaseURL
        self.activeHomeURL = activeHomeURL
            ?? ProcessInfo.processInfo.environment["CODEX_HOME"].map { URL(fileURLWithPath: $0) }
            ?? fileManager.homeDirectoryForCurrentUser.appending(path: ".codex", directoryHint: .isDirectory)
    }

    private var accountsURL: URL { baseURL.appending(path: "accounts.json") }
    private var settingsURL: URL { baseURL.appending(path: "settings.json") }
    private var subscriptionCacheURL: URL { baseURL.appending(path: "subscription-cache.json") }
    private var usageCacheURL: URL { baseURL.appending(path: "usage-cache.json") }
    private var profilesURL: URL { baseURL.appending(path: "accounts", directoryHint: .isDirectory) }
    private var legacyResetLogURL: URL { baseURL.appending(path: "reset-expiry-experiment.jsonl") }
    public nonisolated var resetExpiryLogURL: URL { baseURL.appending(path: "auto-reset.jsonl") }

    func loadResetExpiryLog() throws -> [ResetExpiryEvent] {
        try prepareDirectories()
        guard fileManager.fileExists(atPath: resetExpiryLogURL.path) else { return [] }
        // Skip partial or damaged trailing lines rather than permanently bricking automation.
        return try readChecked(resetExpiryLogURL).split(separator: 0x0A).compactMap { line in
            try? Self.decoder.decode(ResetExpiryEvent.self, from: Data(line))
        }
    }

    func appendResetExpiryLog(_ events: [ResetExpiryEvent]) throws {
        guard !events.isEmpty else { return }
        try prepareDirectories()
        try checkPath(resetExpiryLogURL)
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.sortedKeys]

        if fileManager.fileExists(atPath: resetExpiryLogURL.path),
           let size = (try? fileManager.attributesOfItem(atPath: resetExpiryLogURL.path)[.size] as? NSNumber)?.intValue,
           size > 262_144 {
            let existing = (try? loadResetExpiryLog()) ?? []
            let compacted = AutoReset.compactedHistory(existing + events)
            try writeResetLog(compacted, using: encoder)
            return
        }

        if !fileManager.fileExists(atPath: resetExpiryLogURL.path) {
            try secureAtomicWrite(Data(), to: resetExpiryLogURL)
        }
        try restrictPermissions(resetExpiryLogURL, directory: false)
        var bytes = Data()
        for event in events {
            bytes.append(try encoder.encode(event))
            bytes.append(0x0A)
        }
        let handle = try FileHandle(forWritingTo: resetExpiryLogURL)
        do {
            try handle.seekToEnd()
            try handle.write(contentsOf: bytes)
            try handle.synchronize()
        } catch {
            try? handle.close()
            throw error
        }
        try handle.close()
    }

    private func writeResetLog(_ events: [ResetExpiryEvent], using encoder: JSONEncoder) throws {
        var bytes = Data()
        for event in events {
            bytes.append(try encoder.encode(event))
            bytes.append(0x0A)
        }
        try secureAtomicWrite(bytes, to: resetExpiryLogURL)
    }

    public func loadRegistry() throws -> AccountRegistry {
        try prepareDirectories()
        if let registry { return registry }
        guard fileManager.fileExists(atPath: accountsURL.path) else {
            registry = .empty
            return .empty
        }
        var loaded = try Self.decoder.decode(AccountRegistry.self, from: readChecked(accountsURL))
        var changed = false
        for index in loaded.accounts.indices where loaded.accounts[index].accountID == nil && !loaded.accounts[index].isAPIProfile {
            let profile = loaded.accounts[index]
            if let identity = try? CredentialIdentity.read(from: profileHome(id: profile.id)) {
                if let expected = profile.email, let actual = identity.email,
                   expected.caseInsensitiveCompare(actual) != .orderedSame {
                    throw AccountStoreError.activeCredentialMismatch
                }
                loaded.accounts[index].accountID = identity.accountID
                changed = true
            }
        }
        if changed { try saveRegistry(loaded) }
        registry = loaded
        return loaded
    }

    public func loadSettings() throws -> AppSettings {
        try prepareDirectories()
        guard fileManager.fileExists(atPath: settingsURL.path) else { return .default }
        return try Self.decoder.decode(AppSettings.self, from: readChecked(settingsURL))
    }

    public func saveSettings(_ settings: AppSettings) throws {
        try prepareDirectories()
        try writeJSON(settings, to: settingsURL)
    }

    public func updateSettings(_ mutate: @Sendable (inout AppSettings) -> Void) throws -> AppSettings {
        var updated = try loadSettings()
        mutate(&updated)
        try saveSettings(updated)
        return updated
    }

    public func loadUsageCache() throws -> UsageCache {
        try prepareDirectories()
        if let usageCache { return usageCache }
        guard fileManager.fileExists(atPath: usageCacheURL.path) else {
            usageCache = .empty
            return .empty
        }
        let loaded = try Self.decoder.decode(UsageCache.self, from: readChecked(usageCacheURL))
        usageCache = loaded
        return loaded
    }

    public func cacheWeeklyUsage(_ usage: WeeklyUsage, profileID: UUID, fetchedAt: Date = Date()) throws {
        try cacheWeeklyUsage([UsageCacheEntry(profileID: profileID, usage: usage, fetchedAt: fetchedAt)])
    }

    public func cacheWeeklyUsage(_ entries: [UsageCacheEntry]) throws {
        guard !entries.isEmpty else { return }
        let registry = try loadRegistry()
        let accountIDs = Set(registry.accounts.map(\.id))
        var cache = try loadUsageCache()
        var changed = false
        for entry in entries where accountIDs.contains(entry.profileID) {
            if let index = cache.entries.firstIndex(where: { $0.profileID == entry.profileID }) {
                cache.entries[index] = entry
            } else {
                cache.entries.append(entry)
            }
            changed = true
        }
        if changed { try saveUsageCache(cache) }
    }

    private struct SubscriptionCacheEntry: Codable {
        let profileID: UUID
        let accountID: String
        let value: LiveSubscription
    }

    private func readSubscriptionCache() throws -> [SubscriptionCacheEntry] {
        try prepareDirectories()
        guard fileManager.fileExists(atPath: subscriptionCacheURL.path) else { return [] }
        return try Self.decoder.decode([SubscriptionCacheEntry].self, from: readChecked(subscriptionCacheURL))
    }

    public func loadLiveSubscriptions() throws -> [UUID: LiveSubscription] {
        let registry = try loadRegistry()
        var result: [UUID: LiveSubscription] = [:]
        for entry in try readSubscriptionCache() {
            guard registry.accounts.contains(where: {
                $0.id == entry.profileID && $0.accountID == entry.accountID
            }) else { continue }
            result[entry.profileID] = entry.value
        }
        return result
    }

    public func cacheLiveSubscription(_ value: LiveSubscription, profile: AccountProfile) throws {
        let registry = try loadRegistry()
        guard let accountID = profile.accountID, !accountID.isEmpty,
              registry.accounts.contains(where: { $0.id == profile.id && $0.accountID == accountID }) else { return }
        // A corrupt derived cache must not prevent a fresh service result from
        // recovering it. The source credentials and registry are never changed.
        var entries = (try? readSubscriptionCache()) ?? []
        entries.removeAll { entry in
            entry.profileID == profile.id || !registry.accounts.contains(where: {
                $0.id == entry.profileID && $0.accountID == entry.accountID
            })
        }
        entries.append(SubscriptionCacheEntry(profileID: profile.id, accountID: accountID, value: value))
        try writeJSON(entries, to: subscriptionCacheURL)
    }

    public func subscriptionCredential(profile: AccountProfile, isActive: Bool) throws -> Data {
        let (_, bytes) = try readVerifiedSubscriptionCredential(profile: profile, isActive: isActive)
        return bytes
    }

    func parsedSubscriptionCredential(profile: AccountProfile, isActive: Bool) throws -> ParsedCredential {
        let (parsed, _) = try readVerifiedSubscriptionCredential(profile: profile, isActive: isActive)
        return parsed
    }

    /// A CLI quota read may rotate a copy while Desktop still holds its predecessor.
    /// Only prefer a demonstrably newer, usable login belonging to the same profile.
    /// The caller decides whether to save it. Polls never replace Desktop's auth.json.
    func selectCredential(profile: AccountProfile, live: Data?, saved: Data) throws -> Data {
        func matching(_ bytes: Data) -> ParsedCredential? {
            guard !profile.isAPIProfile, bytes.count <= ParsedCredential.maximumCredentialBytes,
                  let parsed = try? ParsedCredential.decode(bytes), !parsed.hasAPIKey,
                  parsed.localIdentity?.matches(profile) == true else { return nil }
            return parsed
        }
        guard let live, let current = matching(live) else {
            guard matching(saved) != nil else { throw AccountStoreError.activeCredentialMismatch }
            return saved
        }
        if live != saved, let local = matching(saved),
           let newer = local.lastRefresh, let older = current.lastRefresh, newer > older,
           newer <= Date().addingTimeInterval(60),
           local.loginVersion.canRenew,
           (try? local.validatedSubscriptionLogin(expectedAccountID: profile.accountID,
                                                   expectedEmail: profile.email)) != nil {
            return saved
        }
        return live
    }

    func readVerifiedSubscriptionCredential(
        profile: AccountProfile,
        isActive: Bool
    ) throws -> (parsed: ParsedCredential, bytes: Data) {
        let saved = profileHome(id: profile.id).appending(path: "auth.json")
        let bytes: Data
        if isActive {
            // A stale active ID must never silently select a different live login.
            guard let live = try readActiveCredential(), live.identity.matches(profile) else {
                throw AccountStoreError.activeCredentialMismatch
            }
            bytes = try selectCredential(profile: profile, live: live.bytes, saved: (try? readChecked(saved)) ?? live.bytes)
        } else {
            bytes = try readChecked(saved)
        }
        guard bytes.count <= ParsedCredential.maximumCredentialBytes else {
            throw AccountStoreError.activeCredentialMismatch
        }
        let parsed: ParsedCredential
        do {
            parsed = try ParsedCredential.decode(bytes)
        } catch {
            throw CodexClientError.identityUnavailable
        }
        guard !parsed.hasAPIKey, let identity = parsed.localIdentity, identity.matches(profile) else {
            throw AccountStoreError.activeCredentialMismatch
        }
        return (parsed, bytes)
    }

    public func permitsSubscriptionCredentialRenewal(profile: AccountProfile) throws -> Bool {
        let saved = try parsedSubscriptionCredential(profile: profile, isActive: false)
        guard saved.loginVersion.canRenew else { return false }
        guard activeCredentialExists() else { return true }
        let live = try ParsedCredential.decode(readChecked(activeHomeURL.appending(path: "auth.json")))
        guard !live.hasAPIKey, !live.loginVersion.sharesRefreshToken(with: saved.loginVersion),
              let current = live.localIdentity else { return false }
        if current.accountID == profile.accountID { return false }
        if let email = current.email, let expected = profile.email,
           email.caseInsensitiveCompare(expected) == .orderedSame { return false }
        return true
    }

    public func profile(id: UUID) throws -> AccountProfile {
        let registry = try loadRegistry()
        guard let profile = registry.accounts.first(where: { $0.id == id }) else {
            throw AccountStoreError.profileNotFound
        }
        return profile
    }

    public func profileHome(id: UUID) -> URL {
        profilesURL.appending(path: id.uuidString, directoryHint: .isDirectory)
    }

    public func readSubscriptionSnapshot(profile: AccountProfile, isActive: Bool) -> SubscriptionSnapshot? {
        func read(_ path: URL) -> SubscriptionSnapshot? {
            guard let credential = try? readChecked(path) else { return nil }
            return SubscriptionSnapshotReader.read(
                credential: credential,
                expectedAccountID: profile.accountID,
                expectedEmail: profile.email
            )
        }

        let saved = read(profileHome(id: profile.id).appending(path: "auth.json"))
        guard isActive else { return saved }
        let current = read(activeHomeURL.appending(path: "auth.json"))
        guard let current else { return saved }
        guard let saved else { return current }
        return current.lastChecked >= saved.lastChecked ? current : saved
    }

    public func activeCodexHome() -> URL { activeHomeURL }

    public func activeCredentialExists() -> Bool {
        let url = activeHomeURL.appending(path: "auth.json")
        guard fileManager.fileExists(atPath: url.path) else { return false }
        guard let bytes = try? readChecked(url) else { return true }
        return !ParsedCredential.isSignedOutPlaceholder(bytes)
    }

    public func createProfileDirectory(id: UUID) throws -> URL {
        try prepareDirectories()
        let directory = profileHome(id: id)
        try checkPath(directory)
        try fileManager.createDirectory(at: directory, withIntermediateDirectories: false)
        try restrictPermissions(directory, directory: true)
        return directory
    }

    @available(*, deprecated, message: "Use syncActiveCredential or createProfileDirectory and addProfile instead")
    public func importCurrentProfile(_ profile: AccountProfile) throws {
        try seedActiveProfile(profile)
    }

    func seedActiveProfile(_ profile: AccountProfile) throws {
        let source = activeHomeURL.appending(path: "auth.json")
        guard fileManager.fileExists(atPath: source.path) else {
            throw AccountStoreError.activeCredentialMissing
        }
        try importProfile(profile, credential: readChecked(source))
    }

    private func importProfile(_ profile: AccountProfile, credential: Data) throws {
        let home = try createProfileDirectory(id: profile.id)
        try secureAtomicWrite(credential, to: home.appending(path: "auth.json"))

        var current = try loadRegistry()
        #if os(macOS)
        current.setExcluded(false, identity: AccountIdentity(accountID: profile.accountID, email: profile.email))
        #endif
        current.accounts.append(profile)
        current.activeAccountID = profile.id
        try saveRegistry(current)
    }

    public func addProfile(_ profile: AccountProfile) throws {
        let authURL = profileHome(id: profile.id).appending(path: "auth.json")
        guard fileManager.fileExists(atPath: authURL.path) else {
            throw AccountStoreError.targetCredentialMissing
        }
        try restrictPermissions(authURL, directory: false)
        var current = try loadRegistry()
        let identity = AccountIdentity(accountID: profile.accountID, email: profile.email)
        guard !current.accounts.contains(where: { identity.matches($0) }) else {
            throw AccountStoreError.duplicateAccount
        }
        #if os(macOS)
        current.setExcluded(false, identity: identity)
        #endif
        current.accounts.append(profile)
        try saveRegistry(current)
    }

    public func discardUnregisteredProfile(id: UUID) throws {
        guard try !loadRegistry().accounts.contains(where: { $0.id == id }) else { return }
        let directory = profileHome(id: id)
        if fileManager.fileExists(atPath: directory.path) { try removeProfileDirectory(directory) }
    }

    /// Replace only the rejected login reviewed before browser sign-in. Preserve
    /// local notes, UUID, usage history, and the current Desktop account.
    func replaceRejectedLogin(profile: AccountProfile, version: LoginVersion, from temporaryID: UUID) throws {
        let registry = try loadRegistry()
        guard registry.activeAccountID != profile.id, !profile.isAPIProfile,
              registry.accounts.contains(profile), !registry.accounts.contains(where: { $0.id == temporaryID }),
              try readActiveCredential()?.identity.matches(profile) != true else {
            throw AccountStoreError.activeCredentialMismatch
        }
        let bytes = try readChecked(profileHome(id: temporaryID).appending(path: "auth.json"))
        guard bytes.count <= ParsedCredential.maximumCredentialBytes,
              let parsed = try? ParsedCredential.decode(bytes), !parsed.hasAPIKey,
              parsed.localIdentity?.matches(profile) == true,
              (try? parsed.validatedSubscriptionLogin(expectedAccountID: profile.accountID,
                                                       expectedEmail: profile.email)) != nil,
              parsed.loginVersion != version,
              try parsedSubscriptionCredential(profile: profile, isActive: false).loginVersion == version else {
            throw AccountStoreError.activeCredentialMismatch
        }
        try Task.checkCancellation()
        try secureAtomicWrite(bytes, to: profileHome(id: profile.id).appending(path: "auth.json"))
    }

    private func registerActiveIdentity(_ identity: AccountIdentity, credential bytes: Data, registeringCurrent: Bool = false) throws {
        let current = try loadRegistry()
        #if os(macOS)
        if !registeringCurrent, current.excludes(identity) {
            _ = try clearActiveAccountIfMissing()
            return
        }
        #endif
        if let profile = current.accounts.first(where: { !$0.isAPIProfile && identity.matches($0) }) {
            let destination = profileHome(id: profile.id).appending(path: "auth.json")
            let saved = try readChecked(destination)
            if saved != bytes, try selectCredential(profile: profile, live: bytes, saved: saved) == bytes {
                try secureAtomicWrite(bytes, to: destination)
            }
            if current.activeAccountID != profile.id { try commitActiveAccountID(profile.id) }
        } else {
            let candidate = AccountProfile(id: UUID(), displayName: identity.suggestedDisplayName,
                email: identity.email, accountID: identity.accountID, createdAt: Date(), lastUsedAt: Date())
            try importProfile(candidate, credential: bytes)
        }
    }

    private func readActiveCredential() throws -> (bytes: Data, identity: AccountIdentity)? {
        let url = activeHomeURL.appending(path: "auth.json")
        guard fileManager.fileExists(atPath: url.path) else { return nil }
        let bytes = try readChecked(url)
        guard bytes.count <= ParsedCredential.maximumCredentialBytes,
              let parsed = try? ParsedCredential.decode(bytes) else {
            throw CodexClientError.identityUnavailable
        }
        if !parsed.hasAPIKey, let identity = parsed.localIdentity { return (bytes, identity) }
        guard ParsedCredential.isSignedOutPlaceholder(bytes) else { throw CodexClientError.identityUnavailable }
        return nil
    }

    /// A foreground check must never import a login or replace a saved profile
    /// while its quota reader is running. Full synchronization happens separately.
    func observedActiveAccountID(in profiles: [AccountProfile]) throws -> UUID? {
        #if os(macOS)
        if let api = try checkedActiveAPI(in: profiles) { return api.id }
        #endif
        guard let (_, identity) = try readActiveCredential() else { return nil }
        #if os(macOS)
        try validateSubscriptionRoute()
        #endif
        guard let profile = profiles.first(where: { !$0.isAPIProfile && identity.matches($0) }) else {
            #if os(macOS)
            if try loadRegistry().excludes(identity) { return nil }
            #endif
            throw AccountStoreError.activeProfileMissing
        }
        return profile.id
    }

    private func clearActiveAccountIfMissing() throws -> AccountRegistry {
        var current = try loadRegistry()
        if current.activeAccountID != nil {
            current.activeAccountID = nil
            try saveRegistry(current)
        }
        return current
    }

    /// The live login determines the active profile. Identify and save the same credential bytes.
    public func syncActiveCredential() throws -> AccountRegistry {
        #if os(macOS)
        if let apiRegistry = try syncAPIProfile() { return apiRegistry }
        #endif
        guard let (bytes, identity) = try readActiveCredential() else {
            return try clearActiveAccountIfMissing()
        }
        try registerActiveIdentity(identity, credential: bytes)
        return try loadRegistry()
    }

    /// Stop the matching resident reader before replacing its credential. Recheck
    /// the live login after suspension so a newer Desktop login is never lost.
    public func syncActiveCredential(registeringCurrent: Bool = false,
                                     beforeUpdatingProfile: @Sendable (URL) async throws -> Void) async throws -> AccountRegistry {
        while true {
            #if os(macOS)
            if let apiRegistry = try syncAPIProfile() { return apiRegistry }
            #endif
            let current = try loadRegistry()
            guard let (bytes, identity) = try readActiveCredential() else {
                return try clearActiveAccountIfMissing()
            }
            if let profile = current.accounts.first(where: { !$0.isAPIProfile && identity.matches($0) }) {
                let home = profileHome(id: profile.id)
                let saved = try readChecked(home.appending(path: "auth.json"))
                if saved != bytes, try selectCredential(profile: profile, live: bytes, saved: saved) == bytes {
                    try await beforeUpdatingProfile(home)
                    try Task.checkCancellation()
                    guard activeCredentialExists(),
                          try readChecked(activeHomeURL.appending(path: "auth.json")) == bytes else { continue }
                    let latest = try loadRegistry()
                    guard latest.accounts.first(where: { !$0.isAPIProfile && identity.matches($0) })?.id == profile.id else { continue }
                }
            }
            try registerActiveIdentity(identity, credential: bytes, registeringCurrent: registeringCurrent)
            return try loadRegistry()
        }
    }

    public func removeAccount(id: UUID, restoreActiveAPI: Bool = false) throws {
        #if os(macOS)
        try removeLocalProfile(id: id, restoreActiveAPI: restoreActiveAPI)
        #else
        var current = try loadRegistry()
        guard current.activeAccountID != id else {
            throw AccountStoreError.cannotRemoveActiveAccount
        }
        guard let removing = current.accounts.first(where: { $0.id == id }) else {
            throw AccountStoreError.profileNotFound
        }
        // An API overlay can retain the underlying Desktop subscription.
        // Removing its owner would strand that login on the next switch.
        if !removing.isAPIProfile,
           current.accounts.contains(where: { $0.id == current.activeAccountID && $0.isAPIProfile }),
           try readActiveCredential()?.identity.matches(removing) == true {
            throw AccountStoreError.cannotRemoveActiveAccount
        }
        var cache = try loadUsageCache()
        if cache.entries.contains(where: { $0.profileID == id }) {
            cache.entries.removeAll(where: { $0.profileID == id })
            try saveUsageCache(cache)
        }
        if fileManager.fileExists(atPath: subscriptionCacheURL.path) {
            var subscriptions = (try? readSubscriptionCache()) ?? []
            subscriptions.removeAll(where: { $0.profileID == id })
            try writeJSON(subscriptions, to: subscriptionCacheURL)
        }
        let original = current
        current.accounts.removeAll(where: { $0.id == id })
        try saveRegistry(current)
        do {
            try removeProfileDirectory(profileHome(id: id))
        } catch {
            let removalError = error
            do {
                try saveRegistry(original)
            } catch {
                throw NSError(domain: "CodexAccountSwitcher.AccountStore", code: 1, userInfo: [
                    NSLocalizedDescriptionKey: "\(removalError.localizedDescription) Restoring the account list also failed: \(error.localizedDescription)",
                ])
            }
            throw removalError
        }
        #endif
    }

    public func setAccountNote(id: UUID, note: String) throws -> AccountRegistry {
        var current = try loadRegistry()
        guard let index = current.accounts.firstIndex(where: { $0.id == id }) else {
            throw AccountStoreError.profileNotFound
        }
        let trimmed = note.trimmingCharacters(in: .whitespacesAndNewlines)
        current.accounts[index].note = trimmed.isEmpty ? nil : trimmed
        try saveRegistry(current)
        return current
    }

    public func moveAccount(id: UUID, to targetID: UUID) throws -> AccountRegistry {
        var current = try loadRegistry()
        guard let source = current.accounts.firstIndex(where: { $0.id == id }),
              let destination = current.accounts.firstIndex(where: { $0.id == targetID }) else {
            throw AccountStoreError.profileNotFound
        }
        guard source != destination else { return current }
        let profile = current.accounts.remove(at: source)
        current.accounts.insert(profile, at: destination)
        try saveRegistry(current)
        return current
    }

    public func saveCurrentCredential() throws {
        let current = try loadRegistry()
        guard let activeID = current.activeAccountID else {
            throw AccountStoreError.activeProfileMissing
        }
        guard let profile = current.accounts.first(where: { $0.id == activeID }) else {
            throw AccountStoreError.activeProfileMissing
        }
        let source = activeHomeURL.appending(path: "auth.json")
        guard fileManager.fileExists(atPath: source.path) else {
            throw AccountStoreError.activeCredentialMissing
        }
        let live = try readChecked(source)
        guard try CredentialIdentity.decode(live)?.matches(profile) == true else {
            throw AccountStoreError.activeCredentialMismatch
        }
        let destination = profileHome(id: activeID).appending(path: "auth.json")
        let saved = (try? readChecked(destination)) ?? Data()
        let selected = try selectCredential(profile: profile, live: live, saved: saved)
        if saved != selected { try secureAtomicWrite(selected, to: destination) }
    }

    public func activateTargetCredential(id: UUID) throws {
        try installCredential(id: id)
    }

    public func clearActiveCredential() throws {
        try checkPath(activeHomeURL.appending(path: "auth.json"))
        try fileManager.removeItem(at: activeHomeURL.appending(path: "auth.json"))
    }

    public func restoreActiveCredential(id: UUID) throws {
        try installCredential(id: id)
    }

    private func installCredential(id: UUID) throws {
        _ = try profile(id: id)
        let source = profileHome(id: id).appending(path: "auth.json")
        guard fileManager.fileExists(atPath: source.path) else {
            throw AccountStoreError.targetCredentialMissing
        }

        try checkPath(activeHomeURL)
        try fileManager.createDirectory(at: activeHomeURL, withIntermediateDirectories: true)
        let destination = activeHomeURL.appending(path: "auth.json")
        try copyCredential(from: source, to: destination)
    }

    public func commitActiveAccountID(_ id: UUID) throws {
        var current = try loadRegistry()
        guard let index = current.accounts.firstIndex(where: { $0.id == id }) else {
            throw AccountStoreError.profileNotFound
        }
        current.activeAccountID = id
        current.accounts[index].lastUsedAt = Date()
        try saveRegistry(current)
    }

    private func saveRegistry(_ value: AccountRegistry) throws {
        try writeJSON(value, to: accountsURL)
        registry = value
    }

    private func saveUsageCache(_ value: UsageCache) throws {
        try writeJSON(value, to: usageCacheURL)
        usageCache = value
    }

    private func prepareDirectories() throws {
        try checkPath(baseURL)
        try checkPath(profilesURL)
        if !fileManager.fileExists(atPath: baseURL.path),
           let legacyBaseURL,
           fileManager.fileExists(atPath: legacyBaseURL.path) {
            try checkPath(legacyBaseURL)
            try fileManager.moveItem(at: legacyBaseURL, to: baseURL)
        }
        try fileManager.createDirectory(at: baseURL, withIntermediateDirectories: true)
        try restrictPermissions(baseURL, directory: true)
        try fileManager.createDirectory(at: profilesURL, withIntermediateDirectories: true)
        try restrictPermissions(profilesURL, directory: true)
        if !fileManager.fileExists(atPath: resetExpiryLogURL.path),
           fileManager.fileExists(atPath: legacyResetLogURL.path) {
            try checkPath(legacyResetLogURL)
            try? fileManager.moveItem(at: legacyResetLogURL, to: resetExpiryLogURL)
        }
    }

    private func copyCredential(from source: URL, to destination: URL) throws {
        let bytes = try readChecked(source)
        try secureAtomicWrite(bytes, to: destination)
    }

    private func checkPath(_ path: URL) throws {
        #if os(Windows)
        let error = switcher_check_path(path.path)
        guard error == 0 else { throw windowsError(error) }
        #endif
    }

    private func readChecked(_ path: URL) throws -> Data {
        try checkPath(path)
        return try Data(contentsOf: path)
    }

    private func removeProfileDirectory(_ path: URL) throws {
        #if os(Windows)
        let error = switcher_remove_directory(path.path)
        guard error == 0 else { throw windowsError(error) }
        #else
        try fileManager.removeItem(at: path)
        #endif
    }

    private func secureAtomicWrite(_ bytes: Data, to destination: URL) throws {
        #if os(Windows)
        let error = bytes.withUnsafeBytes { buffer in
            switcher_atomic_write(destination.path, buffer.baseAddress, buffer.count)
        }
        guard error == 0 else { throw windowsError(error) }
        #else
        let temporary = destination
            .deletingLastPathComponent()
            .appending(path: "\(destination.lastPathComponent).switcher-\(UUID().uuidString).tmp")
        let descriptor = Darwin.open(
            temporary.path,
            O_WRONLY | O_CREAT | O_EXCL,
            S_IRUSR | S_IWUSR
        )
        guard descriptor >= 0 else { throw currentPOSIXError() }

        do {
            try bytes.withUnsafeBytes { rawBuffer in
                guard let baseAddress = rawBuffer.baseAddress else { return }
                var offset = 0
                while offset < rawBuffer.count {
                    let count = Darwin.write(
                        descriptor,
                        baseAddress.advanced(by: offset),
                        rawBuffer.count - offset
                    )
                    guard count > 0 else { throw currentPOSIXError() }
                    offset += count
                }
            }
            guard Darwin.fsync(descriptor) == 0 else { throw currentPOSIXError() }
            guard Darwin.close(descriptor) == 0 else { throw currentPOSIXError() }
        } catch {
            _ = Darwin.close(descriptor)
            try? fileManager.removeItem(at: temporary)
            throw error
        }

        if Darwin.rename(temporary.path, destination.path) != 0 {
            let error = currentPOSIXError()
            try? fileManager.removeItem(at: temporary)
            throw error
        }
        #endif
    }

    private func restrictPermissions(_ path: URL, directory: Bool) throws {
        #if os(Windows)
        let error = switcher_restrict_path(path.path, directory ? 1 : 0)
        guard error == 0 else { throw windowsError(error) }
        #else
        try fileManager.setAttributes([.posixPermissions: directory ? 0o700 : 0o600], ofItemAtPath: path.path)
        #endif
    }

    #if os(Windows)
    private func windowsError(_ code: UInt32) -> NSError {
        NSError(domain: "CodexAccountSwitcher.Windows", code: Int(code), userInfo: [
            NSLocalizedDescriptionKey: "Windows could not access private account storage (error \(code)).",
        ])
    }
    #else
    private func currentPOSIXError() -> POSIXError {
        POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
    }
    #endif

    private func writeJSON<T: Encodable>(_ value: T, to destination: URL) throws {
        let bytes = try Self.encoder.encode(value)
        try secureAtomicWrite(bytes, to: destination)
    }

    private static let encoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        return encoder
    }()

    private static let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }()
}

#if os(macOS)
extension AccountStore {
    private var configURL: URL { activeHomeURL.appending(path: "config.toml") }
    private var activationURL: URL { baseURL.appending(path: "miaoapi-activation.json") }

    /// Removing an entry affects Aster's files. Only an explicitly reviewed
    /// active API removal also reverses its config.toml overlay. The Desktop
    /// login is read for identification, never written or removed.
    private func removeLocalProfile(id: UUID, restoreActiveAPI: Bool) throws {
        var current = try loadRegistry()
        guard let profile = current.accounts.first(where: { $0.id == id }) else {
            throw AccountStoreError.profileNotFound
        }
        let directory = profileHome(id: id)
        var isDirectory: ObjCBool = false
        let exists = fileManager.fileExists(atPath: directory.path, isDirectory: &isDirectory)
        // A custom CODEX_HOME may use a symlink or a differently cased
        // spelling of an Aster profile. Never remove that home or its parent.
        func resolvedPath(_ url: URL) -> String {
            url.resolvingSymlinksInPath().standardizedFileURL.path.precomposedStringWithCanonicalMapping.lowercased()
        }
        let homePath = resolvedPath(activeHomeURL)
        let privatePath = resolvedPath(directory)
        guard homePath != privatePath, !homePath.hasPrefix(privatePath + "/"),
              (!exists || isDirectory.boolValue),
              (try? fileManager.destinationOfSymbolicLink(atPath: profilesURL.path)) == nil,
              (try? fileManager.destinationOfSymbolicLink(atPath: directory.path)) == nil else {
            throw APIProfileError.configurationConflict
        }
        let registryData = try readChecked(accountsURL)
        guard try Self.encoder.encode(Self.decoder.decode(AccountRegistry.self, from: registryData)) ==
                  Self.encoder.encode(current) else { throw APIProfileError.configurationConflict }

        typealias Edit = (path: URL, before: Data?, after: Data?)
        var edits: [Edit] = []
        let isSelected = current.activeAccountID == id
        if profile.isAPIProfile {
            let config = try optionalContents(configURL)
            let backup = try optionalContents(activationURL)
            let activation = try backup.map { try Self.decoder.decode(APIProfileConfig.self, from: $0) }
            let marked = APIProfileConfig.markedProvider(in: config) == profile.apiProvider
            let backedUp = APIProfileConfig.markedProvider(in: activation?.activated) == profile.apiProvider
            if isSelected || marked || backedUp {
                guard restoreActiveAPI else { throw AccountStoreError.cannotRemoveActiveAccount }
                guard isSelected, marked, backedUp, let activation, let config, let backup else {
                    throw APIProfileError.configurationConflict
                }
                let authURL = activeHomeURL.appending(path: "auth.json")
                let auth = try optionalContents(authURL)
                let live = try readActiveCredential()?.identity
                let owner = current.accounts.first { !$0.isAPIProfile && live?.matches($0) == true }
                if let live, let binding = activation.loginBinding, !current.excludes(live),
                   owner == nil || binding.owner != owner?.id {
                    throw AccountStoreError.activeCredentialMismatch
                }
                try validateActiveAPI(config, profile: profile, activation: activation)
                let scratch = baseURL.appending(path: ".remove-\(UUID())", directoryHint: .isDirectory)
                try fileManager.createDirectory(at: scratch, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
                defer { try? fileManager.removeItem(at: scratch) }
                let restored = try activation.restoring(current: config, scratch: scratch)
                try validateRoute(restored)
                guard try optionalContents(authURL) == auth else { throw APIProfileError.configurationConflict }
                edits.append((configURL, config, restored))
                edits.append((activationURL, backup, nil))
                current.activeAccountID = owner?.id
            } else if restoreActiveAPI {
                throw APIProfileError.configurationConflict
            }
        } else {
            guard !restoreActiveAPI else { throw APIProfileError.configurationConflict }
            let live = try? readActiveCredential()?.identity
            if let live, live.matches(profile) {
                current.setExcluded(true, identity: live)
            } else if isSelected {
                current.setExcluded(true, identity: AccountIdentity(accountID: profile.accountID, email: profile.email))
            }
            if isSelected { current.activeAccountID = nil }
        }
        current.accounts.removeAll { $0.id == id }
        if let raw = try optionalContents(usageCacheURL),
           var cache = try? Self.decoder.decode(UsageCache.self, from: raw),
           cache.entries.contains(where: { $0.profileID == id }) {
            cache.entries.removeAll { $0.profileID == id }
            edits.append((usageCacheURL, raw, try Self.encoder.encode(cache)))
        }
        if let raw = try optionalContents(subscriptionCacheURL),
           var subscriptions = try? Self.decoder.decode([SubscriptionCacheEntry].self, from: raw),
           subscriptions.contains(where: { $0.profileID == id }) {
            subscriptions.removeAll { $0.profileID == id }
            edits.append((subscriptionCacheURL, raw, try Self.encoder.encode(subscriptions)))
        }
        edits.append((accountsURL, registryData, try Self.encoder.encode(current)))
        var applied: [Edit] = []
        do {
            for edit in edits {
                guard try optionalContents(edit.path) == edit.before else { throw APIProfileError.configurationConflict }
                try restoreAPIFile(edit.after, at: edit.path)
                applied.append(edit)
            }
            // The credential is the last thing removed. A missing private
            // directory is already clean and must not strand a registry row.
            if exists { try removeProfileDirectory(directory) }
            registry = current
            usageCache = nil
            validatedRoute = nil
        } catch {
            registry = nil
            usageCache = nil
            var failed = false
            for edit in applied.reversed() {
                do {
                    guard try optionalContents(edit.path) == edit.after else { failed = true; continue }
                    try restoreAPIFile(edit.before, at: edit.path)
                } catch { failed = true }
            }
            if failed { throw APIProfileError.configurationConflict }
            throw error
        }
    }

    /// Store a new route or update a specific inactive route. Two accounts
    /// may share a host and still have independent credentials and usage.
    public func saveCustomAPI(id: UUID?, name: String, baseURL: String, token: String, modelID: String) throws -> AccountRegistry {
        let endpoint = try CustomAPI.address(baseURL)
        let nickname = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let model = try CustomAPI.model(modelID)
        guard nickname.isEmpty || AccountProfile.safeAPIName(nickname) else { throw CustomAPIError.invalidName }
        var current = try loadRegistry()
        let index: Int
        var previous: Data?
        if let id {
            guard let found = current.accounts.firstIndex(where: { $0.id == id && $0.isCustomAPI }) else {
                throw CustomAPIError.missing
            }
            guard current.activeAccountID != id,
                  try APIProfileConfig.markedProvider(in: optionalContents(configURL)) != current.accounts[found].apiProvider
            else { throw CustomAPIError.active }
            index = found
            previous = try optionalContents(apiKeyURL(for: id))
        } else {
            index = current.accounts.count
            let new = AccountProfile(id: UUID(), displayName: "Custom API", email: nil, accountID: nil, createdAt: Date())
            current.accounts.append(new)
        }
        var profile = current.accounts[index]
        let key = token.trimmingCharacters(in: .whitespacesAndNewlines)
        let effective: String
        if key.isEmpty {
            guard profile.apiBaseURL == endpoint, let previous,
                  let stored = try? Self.decoder.decode(CustomAPIKey.self, from: previous) else { throw CustomAPIError.keyRequired }
            effective = try stored.checked(for: endpoint)
        } else {
            guard CustomAPI.validToken(key) else { throw CustomAPIError.invalidToken }
            effective = key
        }
        guard nickname != effective, effective.count < 8 || !nickname.contains(effective) else { throw CustomAPIError.invalidName }
        guard model != effective, effective.count < 8 || model?.contains(effective) != true else { throw CustomAPIError.invalidModel }
        if effective.count >= 8 && (endpoint.removingPercentEncoding ?? endpoint).contains(effective) { throw CustomAPIError.invalidURL }
        profile.note = nickname.isEmpty ? nil : nickname
        profile.apiProvider = profile.customProviderID
        profile.apiBaseURL = endpoint
        profile.apiModel = model
        current.accounts[index] = profile

        if id == nil { _ = try createProfileDirectory(id: profile.id) }
        let keyFile = apiKeyURL(for: profile.id)
        do {
            if !key.isEmpty { try writeJSON(CustomAPIKey(baseURL: endpoint, token: key), to: keyFile) }
            try saveRegistry(current)
        } catch {
            if id == nil {
                try? discardUnregisteredProfile(id: profile.id)
            } else if !key.isEmpty {
                try restoreAPIFile(previous, at: keyFile)
            }
            throw error
        }
        return current
    }

    private func apiKeyURL(for id: UUID) -> URL {
        profileHome(id: id).appending(path: "api-key")
    }

    private func token(for profile: AccountProfile) throws -> String {
        guard let raw = try optionalContents(apiKeyURL(for: profile.id)) else { throw APIProfileError.invalidToken }
        if profile.isCustomAPI, let endpoint = profile.apiEndpoint {
            return try Self.decoder.decode(CustomAPIKey.self, from: raw).checked(for: endpoint)
        }
        guard profile.apiProvider.flatMap(APIProviderPreset.init(rawValue:)) != nil,
              let key = String(data: raw, encoding: .utf8), CustomAPI.validToken(key) else {
            throw APIProfileError.invalidToken
        }
        return key
    }

    private func validateRoute(_ bytes: Data?, profile: AccountProfile? = nil, codex: URL? = nil) throws {
        guard let bytes, !bytes.isEmpty else {
            if profile != nil { throw APIProfileError.configurationConflict }
            return
        }
        if validatedRoute?.config == bytes, validatedRoute?.profileID == profile?.id { return }
        let scratch = baseURL.appending(path: ".route-\(UUID())", directoryHint: .isDirectory)
        try fileManager.createDirectory(at: scratch, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { try? fileManager.removeItem(at: scratch) }
        try APIProfileConfig.validateRoute(bytes, profile: profile, token: profile.map { try token(for: $0) },
                                           scratch: scratch, codex: codex ?? findCodexConfigEditor())
        validatedRoute = (bytes, profile?.id)
    }

    func validateSubscriptionRoute() throws {
        let bytes = try optionalContents(configURL)
        guard !APIProfileConfig.isMarked(bytes), !fileManager.fileExists(atPath: activationURL.path) else {
            throw APIProfileError.configurationConflict
        }
        try validateRoute(bytes)
        guard try optionalContents(configURL) == bytes else { throw APIProfileError.configurationConflict }
    }

    func checkedActiveAPI(in profiles: [AccountProfile]) throws -> AccountProfile? {
        let config = try optionalContents(configURL)
        guard let provider = APIProfileConfig.markedProvider(in: config) else {
            // A missing marker with a surviving backup must not import an
            // unrelated login or stack a second overlay on the active one.
            guard !fileManager.fileExists(atPath: activationURL.path) else { throw APIProfileError.configurationConflict }
            return nil
        }
        guard let api = profiles.first(where: { $0.apiProvider == provider }) else {
            throw AccountStoreError.activeProfileMissing
        }
        guard let backup = try optionalContents(activationURL) else { throw APIProfileError.missingActivation }
        let activation = try Self.decoder.decode(APIProfileConfig.self, from: backup)
        guard APIProfileConfig.markedProvider(in: activation.activated) == provider else {
            throw APIProfileError.configurationConflict
        }
        guard let config else { throw APIProfileError.configurationConflict }
        try validateActiveAPI(config, profile: api, activation: activation)
        guard try optionalContents(configURL) == config else { throw APIProfileError.configurationConflict }
        return api
    }

    private func validateActiveAPI(_ config: Data, profile: AccountProfile, activation: APIProfileConfig) throws {
        // If the saved key disappeared, an exact match to the original
        // activation still proves which managed overlay can safely be removed.
        if !fileManager.fileExists(atPath: apiKeyURL(for: profile.id).path) {
            guard config == activation.activated,
                  APIProfileConfig.markedProvider(in: config) == profile.apiProvider else {
                throw APIProfileError.configurationConflict
            }
            return
        }
        try validateRoute(config, profile: profile)
    }

    private func syncAPIProfile() throws -> AccountRegistry? {
        let current = try loadRegistry()
        guard let api = try checkedActiveAPI(in: current.accounts) else {
            if activeCredentialExists() { try validateSubscriptionRoute() }
            return nil
        }
        if current.activeAccountID != api.id { try commitActiveAccountID(api.id) }
        return try loadRegistry()
    }

    func switchAPIProfile(to targetID: UUID, codexExecutable: URL? = nil) throws {
        let registry = try loadRegistry()
        let target = try profile(id: targetID)
        let original = registry.accounts.first { $0.id == registry.activeAccountID }
        let beforeConfig = try optionalContents(configURL)
        let authURL = activeHomeURL.appending(path: "auth.json")
        let beforeAuth = try optionalContents(authURL)
        let currentIsAPI = APIProfileConfig.isMarked(beforeConfig)
        let previousActivationBytes = try optionalContents(activationURL)
        let previous = try previousActivationBytes.map { try Self.decoder.decode(APIProfileConfig.self, from: $0) }
        guard currentIsAPI == (previous != nil),
              APIProfileConfig.markedProvider(in: beforeConfig) == original?.apiProvider else {
            throw AccountStoreError.activeCredentialMismatch
        }
        try validateRoute(beforeConfig, profile: currentIsAPI ? original : nil, codex: codexExecutable)

        // Codex may rotate the retained subscription login while an API is
        // selected. Preserve it only for its verified owner, including on
        // API-to-API switches. Never overwrite a different or mixed login.
        var owner: AccountProfile?
        if let beforeAuth, !ParsedCredential.isSignedOutPlaceholder(beforeAuth) {
            guard beforeAuth.count <= ParsedCredential.maximumCredentialBytes,
                  let parsed = try? ParsedCredential.decode(beforeAuth), !parsed.hasAPIKey,
                  let identity = parsed.localIdentity,
                  let match = registry.accounts.first(where: { !$0.isAPIProfile && identity.matches($0) }),
                  currentIsAPI || original?.id == match.id,
                  previous?.loginBinding.map({ $0.owner == match.id }) ?? true else {
                throw AccountStoreError.activeCredentialMismatch
            }
            owner = match
        } else if !currentIsAPI, original != nil {
            throw AccountStoreError.activeCredentialMismatch
        }

        try fileManager.createDirectory(at: activeHomeURL, withIntermediateDirectories: true)
        let scratch = baseURL.appending(path: ".miaoapi-\(UUID())", directoryHint: .isDirectory)
        try fileManager.createDirectory(at: scratch, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { try? fileManager.removeItem(at: scratch) }

        let baseOriginal: Data?
        if let previous, let beforeConfig {
            baseOriginal = try previous.restoring(current: beforeConfig, scratch: scratch)
            try validateRoute(baseOriginal, codex: codexExecutable)
        } else {
            baseOriginal = beforeConfig
        }
        func verifyInputsAndSaveLogin() throws {
            guard try optionalContents(configURL) == beforeConfig,
                  try optionalContents(authURL) == beforeAuth,
                  try optionalContents(activationURL) == previousActivationBytes else { throw APIProfileError.configurationConflict }
            if let owner, let beforeAuth {
                let file = profileHome(id: owner.id).appending(path: "auth.json")
                let saved = try optionalContents(file) ?? Data()
                let selected = try selectCredential(profile: owner, live: beforeAuth, saved: saved)
                if selected != saved { try secureAtomicWrite(selected, to: file) }
            }
        }

        if target.isAPIProfile {
            let token = try token(for: target)
            let codex = try codexExecutable ?? findCodexConfigEditor()

            let buildScratch = scratch.appendingPathComponent("build", isDirectory: true)
            try fileManager.createDirectory(at: buildScratch, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
            var activation = try APIProfileConfig.build(
                profile: target,
                original: baseOriginal,
                token: token,
                scratch: buildScratch,
                codex: codex
            )
            activation.loginBinding = .init(owner: owner?.id)
            // Re-discover per account on activation. Never pin the official profile or replace a custom catalog.
            if !target.isCustomAPI, !String(decoding: activation.activated, as: UTF8.self).contains("model_catalog_json") {
                let catalog = activeHomeURL.appending(path: "miao-\(target.id.uuidString)-models.json")
                do {
                    if let data = try APIProfileConfig.discoverAstra(codex: codex, scratch: buildScratch) {
                        try secureAtomicWrite(data, to: catalog)
                        activation = try activation.usingCatalog(catalog)
                    }
                } catch {
                    // An offline switch can reuse only this account's last successful catalog.
                    if (try? readChecked(catalog)) != nil { activation = try activation.usingCatalog(catalog) }
                }
            }
            try verifyInputsAndSaveLogin()
            try writeJSON(activation, to: activationURL)
            do {
                try secureAtomicWrite(activation.activated, to: configURL)
                try commitActiveAccountID(target.id)
            } catch {
                if (try? optionalContents(configURL)) == activation.activated { try restoreAPIFile(beforeConfig, at: configURL) }
                if let previousActivationBytes {
                    try? secureAtomicWrite(previousActivationBytes, to: activationURL)
                } else {
                    try? fileManager.removeItem(at: activationURL)
                }
                throw error
            }
        } else {
            guard let previousActivationBytes else { throw APIProfileError.missingActivation }
            try verifyInputsAndSaveLogin()
            guard let saved = try optionalContents(profileHome(id: target.id).appending(path: "auth.json")) else {
                throw AccountStoreError.targetCredentialMissing
            }
            let credential = try selectCredential(profile: target, live: beforeAuth, saved: saved)
            do {
                try restoreAPIFile(baseOriginal, at: configURL)
                if beforeAuth != credential { try secureAtomicWrite(credential, to: authURL) }
                try fileManager.removeItem(at: activationURL)
                try commitActiveAccountID(target.id)
            } catch {
                if !fileManager.fileExists(atPath: activationURL.path) {
                    try secureAtomicWrite(previousActivationBytes, to: activationURL)
                }
                try restoreAPIFile(beforeConfig, at: configURL)
                try restoreAPIFile(beforeAuth, at: authURL)
                throw error
            }
        }
    }

    private func optionalContents(_ url: URL) throws -> Data? {
        if (try? fileManager.destinationOfSymbolicLink(atPath: url.path)) != nil {
            throw APIProfileError.configSymlink
        }
        return fileManager.fileExists(atPath: url.path) ? try readChecked(url) : nil
    }

    private func restoreAPIFile(_ bytes: Data?, at url: URL) throws {
        if let bytes {
            try secureAtomicWrite(bytes, to: url)
        } else if fileManager.fileExists(atPath: url.path) {
            try fileManager.removeItem(at: url)
        }
    }

    private func findCodexConfigEditor() throws -> URL {
        let candidates = [
            "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
            "/Applications/Codex.app/Contents/Resources/codex-cli/bin/codex",
            "/Applications/Codex.app/Contents/Resources/codex",
            "/opt/homebrew/bin/codex",
            "/usr/local/bin/codex",
        ]
        guard let path = candidates.first(where: { fileManager.isExecutableFile(atPath: $0) }) else {
            if let installed = try? CodexExecutableLocator().locate() { return installed }
            throw APIProfileError.missingCodex
        }
        return URL(fileURLWithPath: path)
    }
}
#endif
