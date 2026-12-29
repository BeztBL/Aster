import Foundation
import SwitcherCore

/// A synthetic account library for native UI snapshots. Never creates a live
/// desktop controller, browser login, API provider configuration or HTTP client.
@MainActor
enum AccountFixture {
    private enum Failure: Error { case unsafeDirectory, unsupportedOperation, invalidFixture }

    static func make(in directory: URL) async throws -> AppModel {
        let files = FileManager.default
        let root = directory.standardizedFileURL.resolvingSymlinksInPath()
        let temporaryRoots = [files.temporaryDirectory, URL(fileURLWithPath: "/tmp")]
        guard root.lastPathComponent.hasPrefix("aster-preview."),
              temporaryRoots.contains(where: {
                  let path = $0.standardizedFileURL.resolvingSymlinksInPath().path
                  return root.path == path || root.path.hasPrefix(path + "/")
              }),
              try files.contentsOfDirectory(atPath: root.path).isEmpty else { throw Failure.unsafeDirectory }

        let home = root.appendingPathComponent("active", isDirectory: true)
        let base = root.appendingPathComponent("Accounts")
        let seed = AccountStore(baseURL: base, activeHomeURL: home)
        try await seed.saveSettings(AppSettings(language: .simplifiedChinese, showsFiveHourUsage: true,
                                                 popoverAccountRows: .eight))
        for name in ["Personal", "Studio", "Research"] {
            let profile = AccountProfile(id: UUID(), displayName: name, email: nil,
                                         accountID: "fixture-" + name, createdAt: Date(), note: name)
            let folder = try await seed.createProfileDirectory(id: profile.id)
            let metadata = try JSONSerialization.data(withJSONObject: ["tokens": ["account_id": "fixture-" + name]])
            try metadata.write(to: folder.appendingPathComponent("auth.json"))
            try await seed.addProfile(profile)
            if name == "Studio" {
                try await seed.activateTargetCredential(id: profile.id)
                try await seed.commitActiveAccountID(profile.id)
            }
        }
        // Emulate a registry saved by a previous release, including its raw key files.
        var registry = try await seed.loadRegistry()
        let legacy = [
            ("miaoapi", "API · CN"), ("miaoapi-global", "API · Global"),
            ("miaoapi-cn-2", "API · CN 2"), ("miaoapi-global-2", "API · Global 2")
        ]
        for (provider, label) in legacy {
            let profile = AccountProfile(id: UUID(), displayName: label, email: nil, accountID: nil,
                                         createdAt: Date(), note: label, apiProvider: provider)
            let folder = try await seed.createProfileDirectory(id: profile.id)
            try Data("fixture-\(provider)".utf8).write(to: folder.appendingPathComponent("api-key"))
            registry.accounts.append(profile)
        }
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        try encoder.encode(registry).write(to: base.appendingPathComponent("accounts.json"), options: .atomic)

        // A fresh store reads the legacy registry from disk rather than the seed's cache.
        let store = AccountStore(baseURL: base, activeHomeURL: home)
        let client = Client()
        let model = AppModel(store: store, codex: client, switchService: PreviewSwitch(store: store),
                             subscriptionClient: client)
        model.privateLabels = false
        await model.start()
        model.refreshWeeklyUsage()
        await model.waitForWeeklyUsageRefresh()
        guard model.visibleError == nil, model.accounts.count == 7,
              model.usageStates.count == 3, model.subscriptionStates.count == 3,
              model.accounts.first(where: { $0.id == model.activeAccountID })?.note == "Studio"
        else { throw Failure.invalidFixture }
        return model
    }

    private struct Client: AccountClient, SubscriptionClient {
        func readIdentity(profileHome: URL) async throws -> AccountIdentity {
            try await CredentialIdentity().readIdentity(profileHome: profileHome)
        }

        func readWeeklyUsage(profileHome: URL) async throws -> WeeklyUsage {
            let remaining: (Int, Int)
            switch try await readIdentity(profileHome: profileHome).accountID {
            case "fixture-Personal": remaining = (88, 8)
            case "fixture-Studio": remaining = (75, 84)
            case "fixture-Research": remaining = (44, 39)
            default: throw Failure.invalidFixture
            }
            return WeeklyUsage(remainingPercent: remaining.1, resetsAt: Date().addingTimeInterval(111_600),
                               fiveHourRemainingPercent: remaining.0,
                               fiveHourResetsAt: Date().addingTimeInterval(7_200), resetCreditsRemaining: 2)
        }

        func readSubscription(credential: Data, expectedAccountID: String?,
                              expectedEmail: String?) async throws -> LiveSubscription {
            LiveSubscription(activeUntil: Date().addingTimeInterval(14 * 86_400),
                             planType: expectedAccountID == "fixture-Studio" ? "prolite" : "plus",
                             isActive: true, willRenew: true, isDelinquent: false, fetchedAt: Date())
        }

        func login(profileHome: URL) async throws -> AccountIdentity { throw Failure.unsupportedOperation }
        func consumeResetCredit(profileHome: URL, creditID: String, idempotencyKey: String) async throws
            -> ResetCreditOutcome { throw Failure.unsupportedOperation }
    }

    private struct PreviewSwitch: SwitchServicing, DesktopControlling {
        let store: AccountStore
        func closeDesktop() async throws {
            // Keep the simulated exit stage visible for a single UI snapshot.
            try await Task.sleep(for: .milliseconds(650))
        }
        func reopenDesktop() async throws {}

        func switchAccount(to targetID: UUID, progress: SwitchProgress?) async throws {
            // The API handoff requires a real Codex executable. Keep API profiles display-only.
            let registry = try await store.loadRegistry()
            let active = registry.activeAccountID
            guard active == nil || registry.accounts.contains(where: { $0.id == active && !$0.isAPIProfile }),
                  registry.accounts.contains(where: { $0.id == targetID && !$0.isAPIProfile })
            else { throw Failure.unsupportedOperation }
            try await SwitchService(desktop: self, store: store, codex: Client())
                .switchAccount(to: targetID, progress: progress)
        }
    }
}
