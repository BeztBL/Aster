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
                                 .verifyTargetIdentity, .restorePreviousCredential],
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
        }
    }
}
