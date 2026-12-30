#if os(macOS)
import Foundation

/// Decode and switch previously saved profiles. New API profiles always use CustomAPI.
public enum APIProviderPreset: String, CaseIterable, Sendable {
    case miaoCN = "miaoapi"
    case miaoGlobal = "miaoapi-global"
    case miaoCNSecondary = "miaoapi-cn-2"
    case miaoGlobalSecondary = "miaoapi-global-2"

    public var displayName: String {
        switch self {
        case .miaoCN: "MiaoAPI (CN)"
        case .miaoCNSecondary: "MiaoAPI (CN 2)"
        case .miaoGlobal: "MiaoAPI"
        case .miaoGlobalSecondary: "MiaoAPI (Global 2)"
        }
    }

    // Keep the original TOML marker so existing provider configurations can be restored.
    public var marker: String {
        switch self {
        case .miaoCN: "# Codex Account Switcher: MiaoAPI"
        case .miaoCNSecondary: "# Codex Account Switcher: MiaoAPI (CN 2)"
        case .miaoGlobal: "# Codex Account Switcher: MiaoAPI (Global)"
        case .miaoGlobalSecondary: "# Codex Account Switcher: MiaoAPI (Global 2)"
        }
    }

    public var tomlProviderID: String { "miaoapi" }
    public var providerName: String { "MiaoAPI" }

    public var baseURL: String {
        switch self {
        case .miaoCN, .miaoCNSecondary: "https://cn.miaoapi.site/v1"
        case .miaoGlobal, .miaoGlobalSecondary: "https://miaoapi.site"
        }
    }

    public var modelCatalogURL: String {
        switch self {
        case .miaoCN, .miaoCNSecondary: "https://cn.miaoapi.site/v1/models"
        case .miaoGlobal, .miaoGlobalSecondary: "https://miaoapi.site/models"
        }
    }

    public var endpointLabel: String {
        switch self {
        case .miaoCN, .miaoCNSecondary: "cn.miaoapi.site/v1"
        case .miaoGlobal, .miaoGlobalSecondary: "miaoapi.site"
        }
    }
}

struct APIProfileConfig: Codable {
    let original: Data?
    let activated: Data
    // Older activations have no binding. An explicit nil owner means the
    // API was selected while Codex was signed out.
    struct LoginBinding: Codable { let owner: UUID? }
    var loginBinding: LoginBinding?

    private static func selection(_ config: [String: Any]) throws -> [String: Any] {
        guard let name = config["profile"] as? String else { return config }
        guard let profiles = config["profiles"] as? [String: Any],
              let overrides = profiles[name] as? [String: Any] else {
            throw APIProfileError.configurationConflict
        }
        return config.merging(overrides) { root, scoped in scoped is NSNull ? root : scoped }
    }

    /// Read a private copy of the settings through Codex.
    /// No login file, user environment or network access is needed for this.
    static func validateRoute(_ data: Data, profile: AccountProfile?, token: String?,
                              scratch: URL, codex: URL) throws {
        try data.write(to: scratch.appendingPathComponent("config.toml"), options: .atomic)
        let editor = try CodexConfigEditor(executable: codex, codexHome: scratch)
        let values = try selection(editor.initialConfig())
        if let profile, let token {
            try validateProvider(values, profile: profile, token: token)
            return
        }
        let providers = values["model_providers"] as? [String: Any]
        let openAI = values["openai_base_url"] as? String
        let chatGPT = values["chatgpt_base_url"] as? String
        guard profile == nil,
              (values["model_provider"] as? String ?? "openai") == "openai",
              providers?["openai"] == nil,
              (values["cli_auth_credentials_store"] as? String ?? "file") == "file",
              (values["forced_login_method"] as? String ?? "chatgpt") == "chatgpt",
              openAI == nil || openAI == "https://api.openai.com/v1" || openAI == "https://api.openai.com/v1/",
              chatGPT == nil || chatGPT == "https://chatgpt.com/backend-api" || chatGPT == "https://chatgpt.com/backend-api/"
        else { throw APIProfileError.configurationConflict }
    }

    private static func validateProvider(_ values: [String: Any], profile: AccountProfile, token: String) throws {
        let preset = profile.apiProvider.flatMap(APIProviderPreset.init(rawValue:))
        let providerID = preset?.tomlProviderID ?? profile.customProviderID
        let headers = preset.map { _ in ["x-openai-actor-authorization": "local-image-extension"] }
        guard let endpoint = profile.apiEndpoint,
              values["model_provider"] as? String == providerID,
              let providers = values["model_providers"] as? [String: Any],
              let route = providers[providerID] as? [String: Any],
              route["base_url"] as? String == endpoint,
              route["wire_api"] as? String == "responses",
              route["requires_openai_auth"] as? Bool == false,
              route["experimental_bearer_token"] as? String == token,
              route["model_catalog_url"] as? String == preset?.modelCatalogURL,
              route["http_headers"] as? [String: String] == headers,
              ["env_key", "auth", "gateway_oauth", "credential_file", "usage_url", "env_http_headers",
               "query_params", "aws"].allSatisfy({
                  route[$0] == nil || route[$0] is NSNull
              }) else { throw APIProfileError.configurationConflict }
    }

    static func build(
        profile: AccountProfile,
        original: Data?,
        token: String,
        scratch: URL,
        codex: URL
    ) throws -> Self {
        let config = scratch.appendingPathComponent("config.toml")
        if let original { try original.write(to: config, options: .atomic) }

        let preset = profile.apiProvider.flatMap(APIProviderPreset.init(rawValue:))
        guard let endpoint = profile.apiEndpoint, profile.isCustomAPI || preset != nil else {
            throw APIProfileError.invalidConfiguration
        }
        let providerID = preset?.tomlProviderID ?? profile.customProviderID
        let marker = preset?.marker ?? (CustomAPI.markerPrefix + providerID)
        let model = try preset == nil ? CustomAPI.model(profile.apiModel ?? "") : "gpt-6.1-sol"
        var provider: [String: Any] = [
            "name": preset?.providerName ?? "Custom API",
            "base_url": endpoint,
            "wire_api": "responses",
            "requires_openai_auth": false,
            "experimental_bearer_token": token
        ]
        var settings: [(String, Any)] = [("model_provider", providerID)]
        if let model {
            settings += [("model", model), ("review_model", model)]
        }
        // Preset-specific discovery, headers and capability overrides are
        // never inherited by a user-defined service.
        if let preset {
            provider["model_catalog_url"] = preset.modelCatalogURL
            provider["http_headers"] = ["x-openai-actor-authorization": "local-image-extension"]
            settings += [
                ("web_search", "live"),
                ("sandbox_workspace_write.network_access", true),
                ("features.api_key_model_discovery", true),
                ("features.image_generation", true),
                ("features.goals", true),
                ("desktop.show-ultra-in-model-picker-slider", true)
            ]
        }
        settings.append(("model_providers.\(providerID)", provider))
        let editor = try CodexConfigEditor(executable: codex, codexHome: scratch)
        let initial = try editor.initialConfig()
        guard (initial["model_providers"] as? [String: Any])?[providerID] == nil else {
            throw APIProfileError.configurationConflict
        }
        let desktop = initial["desktop"] as? [String: Any]
        if preset != nil, let efforts = desktop?["enabled-reasoning-efforts"] as? [String], !efforts.contains("ultra") {
            settings.append(("desktop.enabled-reasoning-efforts", efforts + ["ultra"]))
        }
        let edits = settings.map { ["keyPath": $0.0, "value": $0.1, "mergeStrategy": "replace"] }
        _ = try editor.request(3, "config/batchWrite", ["edits": edits])
        let result = try editor.request(4, "config/read", [:])
        guard let raw = result["config"] as? [String: Any] else { throw APIProfileError.invalidConfiguration }
        let values = try selection(raw)
        try validateProvider(values, profile: profile, token: token)
        guard model == nil || values["model"] as? String == model else {
            throw APIProfileError.invalidConfiguration
        }
        if preset != nil {
            guard let apiDesktop = values["desktop"] as? [String: Any],
                  apiDesktop["show-ultra-in-model-picker-slider"] as? Bool == true,
                  (apiDesktop["enabled-reasoning-efforts"] as? [String])?.contains("ultra") != false else {
                throw APIProfileError.invalidConfiguration
            }
        }
        var activated = Data((marker + "\n").utf8)
        activated.append(try Data(contentsOf: config))
        return Self(original: original, activated: activated)
    }

    // Override only the model metadata. Keep the provider's routes and model identifiers.
    static func astraCatalog(_ data: Data) throws -> Data? {
        guard let root = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              var models = root["models"] as? [[String: Any]],
              let index = models.firstIndex(where: { $0["slug"] as? String == "gpt-6.3-astra" }) else { return nil }
        let levels = models[index]["supported_reasoning_levels"] as? [[String: String]] ?? []
        let names = ["low", "medium", "high", "xhigh", "max", "ultra"]
        let existing = Set(levels.compactMap { $0["effort"] })
        let fallback = existing.isSubset(of: ["none"])
        var revised = fallback ? [] : levels
        let reference = models.first { $0["slug"] as? String == "gpt-6.2-astra" }?["supported_reasoning_levels"] as? [[String:String]] ?? []
        for name in names where !existing.contains(name) && (fallback || name == "ultra") {
            revised.append(reference.first { $0["effort"] == name } ?? ["effort": name, "description": name.capitalized])
        }
        guard revised != levels else { return nil }
        models[index]["supported_reasoning_levels"] = revised
        if fallback { models[index]["default_reasoning_level"] = "low" }
        return try JSONSerialization.data(withJSONObject: ["models": models], options: [.sortedKeys])
    }

    static func discoverAstra(codex: URL, scratch: URL) throws -> Data? {
        let process = Process()
        process.executableURL = codex
        process.arguments = ["debug", "models"]
        process.currentDirectoryURL = scratch
        process.environment = ["CODEX_HOME": scratch.path, "PATH": "/usr/bin:/bin"]
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        try process.run()
        let timeout = DispatchWorkItem { if process.isRunning { process.terminate() } }
        DispatchQueue.global().asyncAfter(deadline: .now() + 8, execute: timeout)
        defer { timeout.cancel() }
        process.waitUntilExit()
        guard process.terminationStatus == 0 else { throw APIProfileError.invalidConfiguration }
        return try astraCatalog(Data(contentsOf: scratch.appendingPathComponent("models_cache.json")))
    }

    func usingCatalog(_ url: URL) throws -> Self {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .withoutEscapingSlashes
        let path = try encoder.encode(url.path)
        guard let newline = activated.firstIndex(of: 10) else { throw APIProfileError.invalidConfiguration }
        var updated = activated
        updated.insert(contentsOf: Data("model_catalog_json = ".utf8) + path + Data([10]), at: newline + 1)
        return Self(original: original, activated: updated, loginBinding: loginBinding)
    }

    // Codex can insert unrelated root settings above our marker. Keep their
    // original order and only move the exact, unique comment for reversal.
    private static func marker(in data: Data) -> (provider: String, range: Range<Data.Index>)? {
        var found: (String, Range<Data.Index>)?
        var start = data.startIndex
        while start < data.endIndex, let end = data[start...].firstIndex(of: 10) {
            let line = data[start..<end]
            if line.drop(while: { $0 == 32 || $0 == 9 }).first == 91 { break }
            if line.first == 35 {
                let text = String(decoding: line.dropLast(line.last == 13 ? 1 : 0), as: UTF8.self)
                let provider: String?
                if text.hasPrefix(CustomAPI.markerPrefix) {
                    let id = String(text.dropFirst(CustomAPI.markerPrefix.count))
                    guard id.range(of: #"^aster-[0-9a-f]{32}$"#, options: .regularExpression) != nil else { return nil }
                    provider = id
                } else {
                    provider = APIProviderPreset.allCases.first(where: { $0.marker == text })?.rawValue
                }
                if let provider {
                    guard found == nil else { return nil }
                    found = (provider, start..<(end + 1))
                }
            }
            start = end + 1
        }
        return found
    }

    static func markedProvider(in data: Data?) -> String? {
        data.flatMap { marker(in: $0)?.provider }
    }

    static func isMarked(_ data: Data?) -> Bool {
        markedProvider(in: data) != nil
    }

    func restoring(current: Data, scratch: URL) throws -> Data? {
        guard let activeProvider = Self.markedProvider(in: activated),
              let marker = Self.marker(in: current), marker.provider == activeProvider else {
            throw APIProfileError.configurationConflict
        }
        if current == activated { return original }
        let current = current[marker.range] + current[..<marker.range.lowerBound] + current[marker.range.upperBound...]
        // Apply the reverse of the activation diff to keep independent edits.
        if !activeProvider.hasPrefix("aster-"),
           let merged = try merge(current: current, activated: activated, scratch: scratch) {
            return original == nil && merged.isEmpty ? nil : merged
        }
        var currentText = String(decoding: current, as: UTF8.self)
        var activatedText = String(decoding: activated, as: UTF8.self)
        currentText = String(currentText.drop(while: { !$0.isNewline }).dropFirst())
        activatedText = String(activatedText.drop(while: { !$0.isNewline }).dropFirst())
        // A change in the last pre-existing section can touch the same
        // diff hunk as the generated provider table. Remove only the exact
        // table we added. Conflicting manual provider edits must stay intact.
        if activeProvider.hasPrefix("aster-") {
            try removeGeneratedTable(provider: activeProvider, current: &currentText, active: &activatedText)
        }
        restoreUnchangedManagedSettings(current: &currentText, activated: &activatedText)
        if let merged = try merge(current: Data(currentText.utf8), activated: Data(activatedText.utf8),
                                  scratch: scratch) {
            return original == nil && merged.isEmpty ? nil : merged
        }
        // Use the ChatGPT model and effort when an API picker change overlaps them.
        let currentWithoutSelection = Self.removingModelSelection(from: currentText)
        let activatedWithoutSelection = Self.removingModelSelection(from: activatedText)
        guard let merged = try merge(current: Data(currentWithoutSelection.utf8),
                                     activated: Data(activatedWithoutSelection.utf8),
                                     scratch: scratch) else {
            throw APIProfileError.configurationConflict
        }
        return original == nil && merged.isEmpty ? nil : merged
    }

    private func removeGeneratedTable(provider: String, current: inout String, active: inout String) throws {
        let header = "[model_providers.\(provider)]"
        let prior = String(decoding: original ?? Data(), as: UTF8.self)
        func section(in text: String) throws -> Range<String.Index> {
            guard let match = text.range(of: header),
                  match.lowerBound == text.startIndex || text[text.index(before: match.lowerBound)].isNewline else {
                throw APIProfileError.configurationConflict
            }
            let next = text[match.upperBound...].range(of: #"(?m)^[ \t]*\["#, options: .regularExpression)
            var end = next?.lowerBound ?? text.endIndex
            while end > match.upperBound, text[text.index(before: end)].isNewline { end = text.index(before: end) }
            return match.lowerBound..<end
        }
        let added = try section(in: active)
        let existing = try section(in: current)
        guard !prior.contains(header), active[added].contains("experimental_bearer_token"),
              current[existing] == active[added] else { throw APIProfileError.configurationConflict }

        func remove(_ range: Range<String.Index>, from text: inout String) {
            var start = range.lowerBound
            var end = range.upperBound
            if end != text.endIndex, text[end].isNewline { end = text.index(after: end) }
            if text[..<start].hasSuffix("\n\n"), !prior.hasSuffix("\n\n") { start = text.index(before: start) }
            text.removeSubrange(start..<end)
        }
        remove(added, from: &active)
        remove(existing, from: &current)
    }

    private static func removingModelSelection(from text: String) -> String {
        let tableStart = text.range(of: #"(?m)^[ \t]*\["#, options: .regularExpression)?.lowerBound
            ?? text.endIndex
        let root = String(text[..<tableStart])
        let selection = #"(?m)^[ \t]*(?:model|model_reasoning_effort)[ \t]*=[ \t]*(?:"[A-Za-z0-9._:/+@-]+"|'[A-Za-z0-9._:/+@-]+')[ \t]*(?:#[^\r\n]*)?\r?(?:\n|$)"#
        let remainingRoot = root.replacingOccurrences(of: selection, with: "", options: .regularExpression)
        return remainingRoot + text[tableStart...]
    }

    private func restoreUnchangedManagedSettings(current: inout String, activated: inout String) {
        // Undo unchanged API settings individually so a neighboring edit can survive.
        let originalText = String(decoding: original ?? Data(), as: UTF8.self)
        let managedSettings: [(String?, [String])] = [
            (nil, ["model_provider", "model", "review_model", "web_search", "model_catalog_json"]),
            ("desktop", ["show-ultra-in-model-picker-slider", "enabled-reasoning-efforts"]),
            ("features", ["api_key_model_discovery", "image_generation", "goals"]),
        ]
        for (table, settings) in managedSettings {
            for setting in settings {
                guard let activeRange = Self.setting(setting, in: activated, table: table),
                      let currentRange = Self.setting(setting, in: current, table: table),
                      activated[activeRange] == current[currentRange] else { continue }
                let originalRange = Self.setting(setting, in: originalText, table: table)
                let originalLine = originalRange.map { String(originalText[$0]) } ?? ""
                activated.replaceSubrange(activeRange, with: originalLine)
                current.replaceSubrange(currentRange, with: originalLine)
            }
        }
    }

    private static func setting(_ setting: String, in text: String, table: String?) -> Range<String.Index>? {
        let start: String.Index
        if let table {
            let tableName = NSRegularExpression.escapedPattern(for: table)
            let headerPattern = #"(?m)^[ \t]*\["# + tableName + #"\][ \t]*(?:#[^\r\n]*)?\r?\n"#
            guard let header = text.range(of: headerPattern, options: .regularExpression) else { return nil }
            start = header.upperBound
        } else {
            start = text.startIndex
        }
        let tail = text[start...]
        let sectionEnd = tail.range(of: #"(?m)^[ \t]*\["#, options: .regularExpression)?.lowerBound
            ?? tail.endIndex
        let key = NSRegularExpression.escapedPattern(for: setting)
        let value = #"(?:true|false|\[[^\r\n]*\]|"[^"\r\n]*"|'[^'\r\n]*')"#
        let field = #"(?m)^[ \t]*"# + key + #"[ \t]*=[ \t]*"# + value + #"[ \t]*(?:#[^\r\n]*)?\r?(?:\n|$)"#
        return text.range(of: field, options: .regularExpression, range: start..<sectionEnd)
    }

    private func merge(current: Data, activated: Data, scratch: URL) throws -> Data? {
        let files = ["current", "activated", "original"].map { scratch.appendingPathComponent($0) }
        for (contents, file) in zip([current, activated, original ?? Data()], files) {
            try contents.write(to: file)
        }
        let command = Process()
        command.executableURL = URL(fileURLWithPath: "/usr/bin/git")
        command.arguments = ["merge-file", "-p", "--diff3"] + files.map(\.path)
        let stdout = Pipe()
        command.standardOutput = stdout
        command.standardError = FileHandle.nullDevice
        try command.run()
        let merged = stdout.fileHandleForReading.readDataToEndOfFile()
        command.waitUntilExit()
        guard command.terminationStatus == 0, !Self.isMarked(merged) else {
            return nil
        }
        return merged
    }
}

private final class CodexConfigEditor {
    private let process = Process()
    private let input = Pipe()
    private let output = Pipe()
    private var pending = Data()
    private let timeout: DispatchWorkItem

    init(executable: URL, codexHome: URL) throws {
        process.executableURL = URL(fileURLWithPath: "/usr/bin/sandbox-exec")
        process.arguments = ["-p", "(version 1)(allow default)(deny network*)",
                             executable.path, "app-server", "--listen", "stdio://"]
        process.currentDirectoryURL = codexHome
        process.environment = [
            "CODEX_HOME": codexHome.path,
            "HOME": codexHome.path,
            "CFFIXED_USER_HOME": codexHome.path,
            "PATH": "/usr/bin:/bin",
        ]
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        let runningProcess = process
        timeout = DispatchWorkItem { if runningProcess.isRunning { runningProcess.terminate() } }
        try process.run()
        DispatchQueue.global().asyncAfter(deadline: .now() + 15, execute: timeout)
    }

    deinit {
        timeout.cancel()
        try? input.fileHandleForWriting.close()
        if process.isRunning { process.terminate() }
        process.waitUntilExit()
    }

    func initialConfig() throws -> [String: Any] {
        _ = try request(1, "initialize", [
            "clientInfo": ["name": "codex-account-switcher", "version": SwitcherVersion.current]
        ])
        try send(["method": "initialized"])
        let result = try request(2, "config/read", [:])
        guard let values = result["config"] as? [String: Any] else { throw APIProfileError.invalidConfiguration }
        return values
    }

    func send(_ message: [String: Any]) throws {
        var bytes = try JSONSerialization.data(withJSONObject: message)
        bytes.append(0x0A)
        try input.fileHandleForWriting.write(contentsOf: bytes)
    }

    func request(_ id: Int, _ method: String, _ params: [String: Any]) throws -> [String: Any] {
        try send(["id": id, "method": method, "params": params])
        while true {
            if let newline = pending.firstIndex(of: 0x0A) {
                let line = Data(pending[..<newline])
                pending.removeSubrange(...newline)
                guard let response = try? JSONSerialization.jsonObject(with: line) as? [String: Any],
                      response["id"] as? Int == id else { continue }
                guard let value = response["result"] as? [String: Any] else {
                    throw APIProfileError.invalidConfiguration
                }
                return value
            }
            let bytes = output.fileHandleForReading.availableData
            guard !bytes.isEmpty, pending.count < 16_000_000 else {
                throw APIProfileError.invalidConfiguration
            }
            pending.append(bytes)
        }
    }
}

enum APIProfileError: LocalizedError {
    case invalidToken, missingCodex, invalidConfiguration, configurationConflict, missingActivation, configSymlink

    var errorDescription: String? {
        switch self {
        case .invalidToken: "Enter a valid API key."
        case .missingCodex: "Codex Desktop or the Codex CLI is required to edit the API configuration."
        case .invalidConfiguration: "Codex could not validate the API configuration."
        case .configurationConflict: "Codex settings changed in a section managed by Aster. Resolve the conflicting edits before switching."
        case .missingActivation: "The API configuration backup is missing."
        case .configSymlink: "The Codex configuration is a symbolic link. Use a regular config.toml file to switch providers."
        }
    }
}
#endif
