// Standalone integration fixture. Run tests/macos/run-account-smoke.sh on macOS 14+.
import Foundation
import SwitcherCore

private actor RecordingDesktop: DesktopControlling {
    private(set) var events: [String] = []
    func closeDesktop() { events.append("close") }
    func reopenDesktop() { events.append("open") }
}

private struct CheckFailure: Error {
    let message: String
}

private func check(_ condition: Bool, _ message: String) throws {
    if !condition { throw CheckFailure(message: message) }
}

@main
private struct AccountLifecycle {
    // These files contain only invented local identity metadata.
    static func identity(_ name: String) -> Data {
        Data("{\"tokens\":{\"account_id\":\"fixture-\(name)\"}}".utf8)
    }

    @MainActor static func main() async throws {
        let files = FileManager.default
        let root = URL(fileURLWithPath: files.currentDirectoryPath, isDirectory: true)
        let home = root.appending(path: "active", directoryHint: .isDirectory)
        try check(root.lastPathComponent.hasPrefix("aster-smoke.") &&
                  ProcessInfo.processInfo.environment["CODEX_HOME"] == home.path, "Use the isolated test runner")
        let active = home.appending(path: "auth.json")
        let legacy = root.appending(path: "Legacy", directoryHint: .isDirectory)
        let migrated = root.appending(path: "AIUsageHub/Accounts", directoryHint: .isDirectory)
        let settings = AppSettings(language: .simplifiedChinese, showsFiveHourUsage: true)
        let seed = CommandLine.arguments.last == "migrate"
        if seed {
            try files.createDirectory(at: home, withIntermediateDirectories: false)
            let oldStore = AccountStore(baseURL: legacy, activeHomeURL: home)
            for name in ["first", "second"] {
                let profile = AccountProfile(id: UUID(), displayName: name, email: nil,
                                             accountID: "fixture-" + name, createdAt: Date())
                let folder = try await oldStore.createProfileDirectory(id: profile.id)
                try identity(name).write(to: folder.appending(path: "auth.json"))
                try await oldStore.addProfile(profile)
                if name == "first" {
                    try identity(name).write(to: active)
                    try await oldStore.commitActiveAccountID(profile.id)
                    let usage = WeeklyUsage(remainingPercent: 61, resetsAt: Date().addingTimeInterval(3600))
                    try await oldStore.cacheWeeklyUsage(usage, profileID: profile.id)
                }
            }
            try await oldStore.saveSettings(settings)
            try files.createDirectory(at: migrated.deletingLastPathComponent(), withIntermediateDirectories: true)
            try files.copyItem(at: legacy, to: migrated)
        }
        let store = AccountStore(baseURL: migrated, activeHomeURL: home)
        let desktop = RecordingDesktop()
        let service = SwitchService(desktop: desktop, store: store, codex: CredentialIdentity())
        let registry = try await store.loadRegistry()
        try check(registry.accounts.map(\.displayName) == ["first", "second"], "Profile order changed")
        let first = registry.accounts[0], second = registry.accounts[1]
        try check(try await store.loadSettings() == settings, "Settings lost")
        let entries = try await store.loadUsageCache().entries
        try check(entries.count == 1 && entries.first?.profileID == first.id &&
                  entries.first?.usage.remainingPercent == 61, "Quota cache lost")
        func verify(_ expected: AccountProfile) async throws {
            let disk = AccountStore(baseURL: migrated, activeHomeURL: home)
            try check(try await disk.loadRegistry().activeAccountID == expected.id, "Wrong saved active account")
            try check(try Data(contentsOf: active) == identity(expected.displayName), "Wrong active identity file")
        }
        var stages: [SwitchStage] = []
        if seed {
            try await verify(first)
            try await service.switchAccount(to: second.id) { stages.append($0) }
            try check(stages == [.closeDesktop, .saveCurrentCredential, .activateTargetCredential,
                                 .verifyTargetIdentity, .commitActiveAccountID, .reopenDesktop],
                      "Wrong switch progress order")
            try await verify(second)
            try check(await desktop.events == ["close", "open"], "Desktop handoff out of order")
            print("PASS  Migrated profiles, settings, quota cache and first switch")
        } else {
            try await verify(second)
            let target = await store.profileHome(id: first.id).appending(path: "auth.json")
            try identity("mismatch").write(to: target)
            do {
                try await service.switchAccount(to: first.id) { stages.append($0) }
                throw CheckFailure(message: "Mismatched identity accepted")
            } catch let failure as OperationError {
                try check(failure.stage == .verifyTargetIdentity, "Unexpected failure stage")
            }
            try check(stages == [.closeDesktop, .saveCurrentCredential, .activateTargetCredential,
                                 .verifyTargetIdentity, .restorePreviousCredential, .reopenDesktop],
                      "Missing restoration or premature success during rollback")
            try await verify(second)
            try identity("first").write(to: target)
            try await service.switchAccount(to: first.id)
            try await verify(first)
            print("PASS  Fresh process, rejected mismatched identity, rolled back, switched back")

            // Reject a missing provider key before any CLI or network lookup.
            let providers = try await store.saveCustomAPI(id: nil, name: "Fixture",
                                                          baseURL: "http://127.0.0.1:18999/v1",
                                                          token: "fixture", modelID: "")
            guard let api = providers.accounts.first(where: { $0.isCustomAPI }) else {
                throw CheckFailure(message: "Missing API fixture")
            }
            let key = await store.profileHome(id: api.id).appending(path: "api-key")
            try files.removeItem(at: key)
            stages.removeAll()
            do {
                try await service.switchAccount(to: api.id) { stages.append($0) }
                throw CheckFailure(message: "Missing API key accepted")
            } catch let failure as OperationError {
                try check(failure.stage == .activateTargetCredential, "Unexpected provider error stage")
            }
            try check(stages == [.closeDesktop, .activateTargetCredential, .reopenDesktop],
                      "Wrong provider progress order")
            try await verify(first)
            print("PASS  Provider failure reported, desktop reopened, original account retained")

            // Missing or empty login fields are distinct from an unreadable or unfamiliar format.
            for placeholder in [
                #"{}"#, #"{"tokens":{}}"#,
                #"{"auth_mode":"chatgpt","last_refresh":null,"OPENAI_API_KEY":" ","tokens":null}"#,
                #"{"tokens":{"account_id":null,"id_token":" ","access_token":"","refresh_token":null}}"#
            ] {
                try Data(placeholder.utf8).write(to: active)
                try check(await !store.activeCredentialExists(), "Empty login incorrectly marked in use")
                try check(try await store.syncActiveCredential().activeAccountID == nil, "Empty login kept an active ID")
            }
            try identity("first").write(to: active)
            _ = try await store.syncActiveCredential()
            for sample in [
                #"[]"#, #"{"#, #"{"future":null}"#, #"{"tokens":{"unexpected":""}}"#,
                #"{"tokens":{"refresh_token":"fixture"}}"#, #"{"tokens":false}"#, #"{"OPENAI_API_KEY":1}"#,
                #"{"last_refresh":{}}"#, #"{"auth_mode":false}"#,
                #"{"OPENAI_API_KEY":"fixture","tokens":{"account_id":"fixture-first"}}"#
            ] {
                let bytes = Data(sample.utf8)
                try bytes.write(to: active)
                try check(await store.activeCredentialExists(), "Unrecognized login treated as signed out")
                do {
                    _ = try await store.syncActiveCredential()
                    throw CheckFailure(message: "Unrecognized login was accepted")
                } catch CodexClientError.identityUnavailable {}
                try check(try Data(contentsOf: active) == bytes, "Changed unrecognized login")
                try check(try await store.loadRegistry().activeAccountID == first.id, "Invalid login changed registry")
            }
            try identity("first").write(to: active)
            print("PASS  Empty login placeholders recognized, unrecognized formats left intact")

            // Expired GPT session: Codex logs out (removing or clearing auth.json) before Aster's 5-minute poll.
            struct StubClient: AccountClient {
                func readIdentity(profileHome: URL) async throws -> AccountIdentity {
                    try await CredentialIdentity().readIdentity(profileHome: profileHome)
                }
                func readWeeklyUsage(profileHome: URL) async throws -> WeeklyUsage {
                    WeeklyUsage(remainingPercent: 50, resetsAt: Date().addingTimeInterval(3600))
                }
                func login(profileHome: URL) async throws -> AccountIdentity {
                    throw CodexClientError.identityUnavailable
                }
                func consumeResetCredit(profileHome: URL, creditID: String, idempotencyKey: String) async throws -> ResetCreditOutcome {
                    .noCredit
                }
            }
            let controller = AccountController(store: store, codex: StubClient(), switchService: service)
            await controller.start()
            try check(controller.activeAccountID == first.id && controller.activeIdentityConfirmed, "Controller did not load active account")
            try files.removeItem(at: active)
            await controller.switchAccount(to: second.id)
            try check(controller.visibleError == nil && controller.activeAccountID == second.id && controller.activeIdentityConfirmed,
                      "Switch failed after active GPT account expired and signed out")
            try await verify(second)
            await controller.waitForWeeklyUsageRefresh()

            // Codex leaves a signed-out placeholder auth.json with null/empty tokens.
            try Data("{\"OPENAI_API_KEY\":null,\"tokens\":null}".utf8).write(to: active)
            await controller.switchAccount(to: first.id)
            try check(controller.visibleError == nil && controller.activeAccountID == first.id && controller.activeIdentityConfirmed,
                      "Switch failed when Codex left a signed-out placeholder auth.json")
            try await verify(first)
            await controller.waitForWeeklyUsageRefresh()

            // A manual OPENAI_API_KEY in auth.json must still be protected from silent overwrite.
            try Data("{\"OPENAI_API_KEY\":\"sk-manual-key\",\"tokens\":null}".utf8).write(to: active)
            await controller.switchAccount(to: second.id)
            try check(controller.visibleError != nil && !controller.activeIdentityConfirmed,
                      "Untracked manual API key in auth.json was not protected")
            print("PASS  Expired/logged-out GPT account still switches cleanly while untracked keys stay protected")
            await controller.waitForWeeklyUsageRefresh()
            let manual = try Data(contentsOf: active)
            let ownHome = target.deletingLastPathComponent()
            let nested = ownHome.appending(path: "desktop", directoryHint: .isDirectory)
            try files.createDirectory(at: nested, withIntermediateDirectories: false)
            let alias = root.appending(path: "desktop-alias")
            try files.createSymbolicLink(at: alias, withDestinationURL: nested)
            let lower = ownHome.deletingLastPathComponent().appending(path: first.id.uuidString.lowercased())
            for overlap in [ownHome, nested, alias, lower] {
                let unsafe = AccountStore(baseURL: migrated, activeHomeURL: overlap)
                do {
                    try await unsafe.removeAccount(id: first.id)
                } catch {
                    try check(try Data(contentsOf: target) == identity("first"), "Overlap check modified the live login")
                    continue
                }
                throw CheckFailure(message: "Removed a profile containing the active Codex home")
            }
            print("PASS  Rejected equal, nested, symbolic and differently cased live Codex paths")
            try files.removeItem(at: key.deletingLastPathComponent())
            try check(await controller.removeAccount(id: api.id), "Could not clean up an API whose private directory was missing")
            await controller.waitForWeeklyUsageRefresh()
            try check(try Data(contentsOf: active) == manual, "Removing a missing API profile changed a manual login")
            try identity("first").write(to: active)
            let missingCredential = await store.profileHome(id: second.id).appending(path: "auth.json")
            try files.removeItem(at: missingCredential)
            try check(await controller.removeAccount(id: second.id), "Could not remove an inactive profile with no credential")
            await controller.waitForWeeklyUsageRefresh()
            try check(controller.accounts.map(\.id) == [first.id], "Missing-profile cleanup removed a different account")
            let unrelated = home.appending(path: "unrelated-settings.txt")
            try Data("preserve".utf8).write(to: unrelated)
            try check(await controller.removeAccount(id: first.id), "Could not remove the last active subscription")
            await controller.waitForWeeklyUsageRefresh()
            try check(controller.accounts.isEmpty && controller.activeAccountID == nil,
                      "Automatic refresh imported a login removed from Aster")
            try check(try Data(contentsOf: active) == identity("first") && Data(contentsOf: unrelated) == Data("preserve".utf8),
                      "Local removal modified the live credential or other Codex files")
            try check(!files.fileExists(atPath: target.path), "Saved credential survived removal")
            let fresh = AccountStore(baseURL: migrated, activeHomeURL: home)
            let rotation = Data(#"{"tokens":{"account_id":"fixture-first","access_token":"new-session"}}"#.utf8)
            try rotation.write(to: active)
            try check(try await fresh.syncActiveCredential().accounts.isEmpty, "Restart or token rotation reimported a removed login")
            try check(try await fresh.loadUsageCache().entries.isEmpty, "Usage cache retained removed accounts")
            await controller.registerCurrentAccount()
            await controller.waitForWeeklyUsageRefresh()
            try check(controller.accounts.count == 1 && controller.accounts.first?.id == controller.activeAccountID &&
                      controller.accounts.first?.accountID == first.accountID, "Explicit registration did not restore a removed login")
            let registered = try await AccountStore(baseURL: migrated, activeHomeURL: home).syncActiveCredential()
            try check(registered.accounts.count == 1 && registered.activeAccountID == controller.activeAccountID,
                      "Explicit registration was suppressed on restart")
            print("PASS  Removed missing, inactive and last active accounts; retained Desktop login and allowed explicit registration")
        }
    }
}
