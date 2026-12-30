import Foundation
import SwitcherCore

private actor MockDesktop: DesktopControlling {
    private(set) var events = [String]()
    func closeDesktop() { events.append("close") }
    func reopenDesktop() { events.append("open") }
}

private struct TestFailure: Error {
    let reason: String
}

private func check(_ condition: Bool, _ reason: String) throws {
    guard condition else { throw TestFailure(reason: reason) }
}

@main
private enum CustomAPISmoke {
    static let firstKey = "fixture-first-key"
    static let secondKey = "fixture-second-key"
    static let movedKey = "fixture-moved-key"
    static let endpoint = "http://127.0.0.1:18999/v1"
    static let other = "http://localhost:18999/v1"
    static let originalModel = "gpt-5"
    static let customModel = "studio/example:local"

    static func main() async {
        do { try await run() }
        catch let error as TestFailure {
            print("FAIL", error.reason)
            exit(1)
        } catch let error as OperationError {
            print("FAIL  Switch stage:", error.stage?.rawValue ?? "unknown", error.titleKey)
            exit(1)
        } catch {
            print("FAIL", type(of: error))
            exit(1)
        }
    }

    private static func run() async throws {
        let files = FileManager.default
        let root = URL(fileURLWithPath: files.currentDirectoryPath, isDirectory: true)
        let env = ProcessInfo.processInfo.environment
        let home = root.appending(path: "active", directoryHint: .isDirectory)
        let base = root.appending(path: "Accounts", directoryHint: .isDirectory)
        try check(root.lastPathComponent.hasPrefix("aster-custom-api.") &&
                  env["HOME"] == root.path && env["CODEX_HOME"] == home.path &&
                  !files.fileExists(atPath: base.path), "Use the isolated test runner")
        try files.createDirectory(at: home, withIntermediateDirectories: false)
        let auth = home.appending(path: "auth.json")
        let config = home.appending(path: "config.toml")
        let registry = base.appending(path: "accounts.json")
        let login = Data(#"{"tokens":{"account_id":"fixture-original"}}"#.utf8)
        let original = """
        model = "\(originalModel)"
        model_reasoning_effort = "medium"

        [tui]
        notifications = false

        """
        try login.write(to: auth)
        try original.write(to: config, atomically: true, encoding: .utf8)
        let store = AccountStore(baseURL: base, activeHomeURL: home)
        let desktop = MockDesktop()
        let service = SwitchService(desktop: desktop, store: store, codex: CredentialIdentity())
        guard let owner = try await store.syncActiveCredential().activeAccountID else {
            throw TestFailure(reason: "Could not seed synthetic login")
        }

        func save(_ id: UUID?, _ name: String, _ url: String, _ key: String,
                  _ model: String = "") async throws -> AccountProfile {
            let result = try await store.saveCustomAPI(id: id, name: name, baseURL: url, token: key, modelID: model)
            guard let profile = result.accounts.first(where: { $0.note == name && $0.isCustomAPI }) else {
                throw TestFailure(reason: "Missing custom profile")
            }
            return profile
        }
        for badURL in ["file:///tmp/api", "http://user:pass@localhost/v1", endpoint + "?key=bad",
                       endpoint + "#bad", endpoint + "/chat/completions", "http://localhost:99999"] {
            do {
                _ = try await save(nil, "Bad URL", badURL, firstKey)
                throw TestFailure(reason: "Accepted an unsafe or unsupported URL")
            } catch CustomAPIError.invalidURL {}
        }
        do {
            _ = try await save(nil, "Bad Key", endpoint, "not a printable key")
            throw TestFailure(reason: "Accepted a key with spaces")
        } catch CustomAPIError.invalidToken {}
        // Entering a previously preset URL must create only one generic profile.
        // No switch is attempted with this URL.
        let oldURL = APIProviderPreset.miaoCN.baseURL
        let manual = try await save(nil, "Manual", oldURL, "fixture-manual")
        let manualRegistry = try await store.loadRegistry()
        try check(manual.isCustomAPI && manual.apiEndpoint == oldURL && manualRegistry.accounts.count == 2,
                  "Entering a URL triggered special provider creation")
        try await store.removeAccount(id: manual.id)
        print("PASS  Manual address always creates a single generic profile")
        let initial = try await save(nil, "First", endpoint + "/responses/", firstKey)
        let first = try await save(initial.id, "Renamed", endpoint, "", customModel)
        let second = try await save(nil, "Second", endpoint, secondKey)
        try check(first.apiProvider != second.apiProvider && first.id != second.id, "Shared endpoint merged two API keys")
        try check(first.apiBaseURL == endpoint && first.apiModel == customModel && second.apiModel == nil,
                  "Wrong saved endpoint or model")
        let firstKeyURL = await store.profileHome(id: first.id).appending(path: "api-key")
        let permissions = try files.attributesOfItem(atPath: firstKeyURL.path)[.posixPermissions] as? NSNumber
        try check(permissions?.intValue == 0o600, "Key file permissions")
        let record = try JSONSerialization.jsonObject(with: Data(contentsOf: firstKeyURL)) as? [String: String]
        try check(record?["baseURL"] == endpoint && record?["token"] == firstKey, "Missing destination binding")
        let saved = try String(contentsOf: registry, encoding: .utf8)
        try check(!saved.contains(firstKey) && !saved.contains(secondKey), "Registry exposed a key")
        do {
            _ = try await save(first.id, "First", other, "")
            throw TestFailure(reason: "Previous key was reused for another endpoint")
        } catch CustomAPIError.keyRequired {}
        try check(try String(contentsOf: registry, encoding: .utf8) == saved, "Rejected edit modified the registry")
        try check(try String(contentsOf: config, encoding: .utf8) == original, "Save modified Codex configuration")
        print("PASS  Separate profiles, protected keys, address binding and inactive edits")

        func verify(_ account: AccountProfile, _ url: String, _ key: String, _ model: String) async throws {
            let text = try String(contentsOf: config, encoding: .utf8)
            let id = "aster-" + account.id.uuidString.lowercased().replacingOccurrences(of: "-", with: "")
            try check(account.apiProvider == id, "Unstable provider ID")
            let lines = text.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
            for line in ["model_provider = \"\(id)\"", "model = \"\(model)\"", "[model_providers.\(id)]",
                         "base_url = \"\(url)\"", "experimental_bearer_token = \"\(key)\"",
                         "wire_api = \"responses\"", "requires_openai_auth = false"] {
                try check(lines.contains(line), "Wrong TOML field: " + String(line.prefix(while: { $0 != " " })))
            }
            let forbidden = ["miaoapi", "model_catalog_json", "x-openai-actor-authorization", "local-image-extension",
                             "network_access", "show-ultra-in-model-picker-slider", "gpt-6.1-sol"]
                + [firstKey, secondKey, movedKey].filter { $0 != key }
            try check(!forbidden.contains(where: { text.lowercased().contains($0) }),
                      "Unexpected provider override or stale key")
            let fresh = AccountStore(baseURL: base, activeHomeURL: home)
            try check(try await fresh.syncActiveCredential().activeAccountID == account.id, "Marker sync selected wrong profile")
        }
        try await service.switchAccount(to: first.id)
        try await verify(first, endpoint, firstKey, customModel)
        do {
            _ = try await save(first.id, "Overwrite", other, "fixture-overwrite")
            throw TestFailure(reason: "Active profile overwritten")
        } catch CustomAPIError.active {}
        try await service.switchAccount(to: second.id)
        try await verify(second, endpoint, secondKey, originalModel)
        try await service.switchAccount(to: owner)
        try check(try String(contentsOf: config, encoding: .utf8) == original, "Original settings were not restored byte-for-byte")
        try check(try Data(contentsOf: auth) == login, "Original login was not restored")
        try check(try await store.syncActiveCredential().activeAccountID == owner, "Incorrect subscription after restore")
        print("PASS  Isolated CLI configuration, API-to-API switch, active edit guard and login restoration")

        let placeholder = Data(#"{"OPENAI_API_KEY":null,"tokens":{"access_token":""}}"#.utf8)
        try placeholder.write(to: auth)
        try check(try await store.syncActiveCredential().activeAccountID == nil, "Sign-out was not recognized")
        try await service.switchAccount(to: first.id)
        try await verify(first, endpoint, firstKey, customModel)
        try check(try Data(contentsOf: auth) == placeholder, "API switch changed the sign-out placeholder")
        try await service.switchAccount(to: owner)
        try check(try Data(contentsOf: auth) == login, "Sign-out overwrote the saved login")
        try check(try String(contentsOf: config, encoding: .utf8) == original, "Sign-out changed original config")
        print("PASS  Signed-out login to custom API and back to saved subscription")

        let moved = try await save(first.id, "Moved", other, movedKey)
        try await service.switchAccount(to: moved.id)
        try await verify(moved, other, movedKey, originalModel)
        print("PASS  Moved endpoint activated with new key")
        let current = try String(contentsOf: config, encoding: .utf8)
        let amended = current.replacingOccurrences(of: "notifications = false", with: "notifications = true")
        try check(current != amended, "Missing unrelated setting")
        try amended.write(to: config, atomically: true, encoding: .utf8)
        try await service.switchAccount(to: owner)
        let restored = try String(contentsOf: config, encoding: .utf8)
        try check(restored.contains("notifications = true") && !restored.contains(movedKey) && !restored.contains("aster-"),
                  "Unrelated edits lost or API settings persisted after restore")
        try check(await desktop.events == Array(repeating: ["close", "open"], count: 7).flatMap { $0 },
                  "Unexpected simulated desktop handoff order")
        print("PASS  Changed endpoint, retained independent settings and restored the original account")

        // If the provider section itself changed, preserve it and stop,
        // rather than moving those options to the adjacent TOML section.
        try await service.switchAccount(to: moved.id)
        let baseline = try String(contentsOf: config, encoding: .utf8)
        let conflict = baseline + "\nrequest_max_retries = 2\n"
        try conflict.write(to: config, atomically: true, encoding: .utf8)
        do {
            try await service.switchAccount(to: owner)
            throw TestFailure(reason: "Ignored a manual edit to the active provider")
        } catch let error as OperationError {
            try check(error.stage == .activateTargetCredential, "Incorrect stage for local settings conflict")
        }
        try check(try String(contentsOf: config, encoding: .utf8) == conflict, "Overwrote manual provider edits")
        try baseline.write(to: config, atomically: true, encoding: .utf8)
        try await service.switchAccount(to: owner)
        try check(try String(contentsOf: config, encoding: .utf8) == restored, "Could not recover after resolving conflict")
        print("PASS  Preserved conflicting provider edits and recovered after resolution")

        // Simulate an incomplete edit that left the previous address in the
        // key file. Never install this key under the new destination.
        let validKey = try Data(contentsOf: firstKeyURL)
        let stale = try JSONSerialization.data(withJSONObject: ["baseURL": endpoint, "token": firstKey])
        try stale.write(to: firstKeyURL)
        do {
            try await service.switchAccount(to: moved.id)
            throw TestFailure(reason: "Activated a key bound to a different address")
        } catch let error as OperationError {
            try check(error.stage == .activateTargetCredential, "Wrong stage for a destination mismatch")
        }
        try check(try String(contentsOf: config, encoding: .utf8) == restored, "Rejected key changed the configuration")
        try check(try await store.syncActiveCredential().activeAccountID == owner, "Rejected key changed login")
        try validKey.write(to: firstKeyURL)
        print("PASS  Rejected mismatched key without changing the active profile")

        let alternate = AccountProfile(id: UUID(), displayName: "Alternate", email: nil,
                                       accountID: "fixture-alternate", createdAt: Date())
        let alternateHome = try await store.createProfileDirectory(id: alternate.id)
        let alternateLogin = Data(#"{"tokens":{"account_id":"fixture-alternate"}}"#.utf8)
        try alternateLogin.write(to: alternateHome.appending(path: "auth.json"))
        try await store.addProfile(alternate)
        let ownerFile = await store.profileHome(id: owner).appending(path: "auth.json")

        func expectBlocked(_ id: UUID, _ reason: String) async throws {
            let before = try [auth, config, registry, ownerFile].map { try Data(contentsOf: $0) }
            do {
                try await service.switchAccount(to: id)
                throw TestFailure(reason: reason)
            } catch is OperationError {}
            let after = try [auth, config, registry, ownerFile].map { try Data(contentsOf: $0) }
            try check(before == after, "A rejected switch changed credentials, configuration or registration")
        }
        func expectUnconfirmed() async throws {
            let disk = AccountStore(baseURL: base, activeHomeURL: home)
            do { _ = try await disk.syncActiveCredential() }
            catch { return }
            throw TestFailure(reason: "Claimed an active account from a mismatched route")
        }
        for unsafe in [
            #"openai_base_url = "http://127.0.0.1:18999/v1""#,
            #"chatgpt_base_url = "http://127.0.0.1:18999/backend-api/""#,
            #"cli_auth_credentials_store = "keyring""#,
            #"forced_login_method = "api""#,
            "profile = \"work\"\n[profiles.work]\nmodel_provider = \"other\"",
            "[model_providers.openai]\nname = \"Override\"\nbase_url = \"\(endpoint)\"",
            "model_provider = \"other\"\n[model_providers.other]\nname = \"Other\"\nbase_url = \"\(endpoint)\""
        ] {
            try (unsafe + "\n").write(to: config, atomically: true, encoding: .utf8)
            try await expectUnconfirmed()
            let events = await desktop.events
            try await expectBlocked(alternate.id, "Installed a subscription through a conflicting provider")
            try check(await desktop.events == events, "Closed the desktop despite a known route conflict")
        }
        try restored.write(to: config, atomically: true, encoding: .utf8)
        print("PASS  Refused redirected subscriptions, credential-store overrides and conflicting CLI profiles before closing")

        try await service.switchAccount(to: moved.id)
        let applied = try String(contentsOf: config, encoding: .utf8)
        do {
            try await store.removeAccount(id: moved.id)
            throw TestFailure(reason: "Removed the active API without confirming restoration")
        } catch AccountStoreError.cannotRemoveActiveAccount {}
        func expectRemovalBlocked() async throws {
            let before = try [config, registry, firstKeyURL, auth].map { try Data(contentsOf: $0) }
            do {
                try await store.removeAccount(id: moved.id, restoreActiveAPI: true)
            } catch {
                let after = try [config, registry, firstKeyURL, auth].map { try Data(contentsOf: $0) }
                try check(before == after, "Rejected API removal changed a file")
                return
            }
            throw TestFailure(reason: "Removed an API after its route changed")
        }
        guard let providerID = moved.apiProvider else { throw TestFailure(reason: "Missing provider ID") }
        for invalid in [
            applied.replacingOccurrences(of: other, with: endpoint),
            applied.replacingOccurrences(of: movedKey, with: "different-fixture"),
            applied.replacingOccurrences(of: "requires_openai_auth = false", with: "requires_openai_auth = true"),
            applied.replacingOccurrences(of: "model_provider = \"\(providerID)\"", with: "model_provider = \"openai\""),
            applied + "\nhttp_headers = {Authorization = \"other-fixture\"}\n",
            String(applied.drop(while: { !$0.isNewline }).dropFirst())
        ] {
            try check(invalid != applied, "Invalid provider drift fixture")
            try invalid.write(to: config, atomically: true, encoding: .utf8)
            try await expectUnconfirmed()
            try await expectBlocked(owner, "Accepted provider drift on return to a subscription")
            try await expectRemovalBlocked()
        }
        let redirect = "chatgpt_base_url = \"\(endpoint)\"\n" + applied
        try redirect.write(to: config, atomically: true, encoding: .utf8)
        try await expectBlocked(owner, "Restored a redirected subscription login")
        try await expectRemovalBlocked()
        try applied.write(to: config, atomically: true, encoding: .utf8)
        for invalid in [alternateLogin, Data(#"{"OPENAI_API_KEY":"fixture-manual"}"#.utf8),
                        Data(#"{"OPENAI_API_KEY":"manual","tokens":{"account_id":"fixture-original"}}"#.utf8)] {
            try invalid.write(to: auth)
            try await expectBlocked(owner, "Overwrote an unexpected login while an API was active")
        }
        print("PASS  Verified active API provider, endpoint, login binding, key and subscription restoration route")

        let rotated = Data(#"{"last_refresh":"2025-01-01T00:00:00Z","tokens":{"account_id":"fixture-original","access_token":"fresh-login","refresh_token":"refresh-1"}}"#.utf8)
        try rotated.write(to: auth)
        let inserted = "model_verbosity = \"low\"\n"
        try (inserted + applied).write(to: config, atomically: true, encoding: .utf8)
        try check(try await store.syncActiveCredential().activeAccountID == moved.id, "Root edit hid the API marker")
        try await service.switchAccount(to: second.id)
        try check(try Data(contentsOf: ownerFile) == rotated, "Lost a token rotation on API-to-API switch")
        // A pre-upgrade activation has no recorded login owner. Verify its
        // actual login against the existing registry when restoring it.
        let activation = base.appending(path: "miaoapi-activation.json")
        guard var legacy = try JSONSerialization.jsonObject(with: Data(contentsOf: activation)) as? [String: Any],
              legacy.removeValue(forKey: "loginBinding") != nil else {
            throw TestFailure(reason: "No login binding to migrate")
        }
        try JSONSerialization.data(withJSONObject: legacy).write(to: activation)
        try await service.switchAccount(to: owner)
        try check(try Data(contentsOf: auth) == rotated, "Reinstalled a stale subscription login")
        try check(try String(contentsOf: config, encoding: .utf8).contains(inserted), "Lost a new root setting")
        try await service.switchAccount(to: second.id)
        let newer = Data(#"{"last_refresh":"2025-02-01T00:00:00Z","tokens":{"account_id":"fixture-original","access_token":"newer-login","refresh_token":"refresh-2"}}"#.utf8)
        try newer.write(to: ownerFile)
        try await service.switchAccount(to: owner)
        try check(try Data(contentsOf: auth) == newer, "Older live login replaced a newer saved login")
        try await service.switchAccount(to: alternate.id)
        try check(try Data(contentsOf: auth) == alternateLogin, "Wrong second subscription")
        try await service.switchAccount(to: owner)
        let disk = AccountStore(baseURL: base, activeHomeURL: home)
        try check(try await disk.syncActiveCredential().activeAccountID == owner, "Restarted Codex read the wrong subscription")
        try check(try Data(contentsOf: auth) == newer, "Subscription round trip lost the newer login")
        print("PASS  Preserved independent root edits and token rotations across API and subscription round trips")

        try await service.switchAccount(to: moved.id)
        let custom = try String(contentsOf: config, encoding: .utf8)
        try ("# Keep this setting\n" + custom).write(to: config, atomically: true, encoding: .utf8)
        try await store.removeAccount(id: moved.id, restoreActiveAPI: true)
        let returned = try String(contentsOf: config, encoding: .utf8)
        let afterRemoval = try await store.loadRegistry()
        try check(afterRemoval.activeAccountID == owner && !afterRemoval.accounts.contains(where: { $0.id == moved.id }),
                  "Active API removal kept the entry or selected another subscription")
        try check(returned.contains("# Keep this setting") && !returned.contains(movedKey) && !returned.contains(providerID),
                  "Restoration lost an independent edit or left the API key in config.toml")
        try check(!files.fileExists(atPath: firstKeyURL.path) && !files.fileExists(atPath: activation.path),
                  "Managed API secret or activation backup left behind")
        try check(try Data(contentsOf: auth) == newer, "API removal changed the live Codex login")
        print("PASS  Confirmed API removal restores configuration and preserves independent edits and the live login")

        try await service.switchAccount(to: second.id)
        let secondHome = await store.profileHome(id: second.id)
        try await store.removeAccount(id: owner)
        try check(try await store.syncActiveCredential().activeAccountID == second.id, "Underlying login removal changed provider")
        try files.removeItem(at: secondHome)
        let recovered = AccountStore(baseURL: base, activeHomeURL: home)
        try check(try await recovered.syncActiveCredential().activeAccountID == second.id,
                  "Identical activation with missing private profile could not be identified")
        try await recovered.removeAccount(id: second.id, restoreActiveAPI: true)
        let clean = try await AccountStore(baseURL: base, activeHomeURL: home).syncActiveCredential()
        try check(clean.activeAccountID == nil && clean.accounts.map(\.id) == [alternate.id],
                  "Restoring the API silently re-imported a removed login or switched subscriptions")
        try check(try String(contentsOf: config, encoding: .utf8) == returned && Data(contentsOf: auth) == newer,
                  "Restoring a missing API profile changed unrelated settings or credentials")
        print("PASS  Removed underlying subscription and missing API directory without reimporting or changing login")
    }
}
