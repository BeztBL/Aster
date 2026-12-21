#if os(macOS)
import Foundation

public enum CustomAPIError: Error, Equatable {
    case invalidURL, invalidToken, invalidName, invalidModel, keyRequired, active, missing
}

extension AccountProfile {
    var customProviderID: String {
        "aster-" + id.uuidString.lowercased().replacingOccurrences(of: "-", with: "")
    }

    public var isCustomAPI: Bool { apiProvider == customProviderID }

    public var apiEndpoint: String? {
        if isCustomAPI { return apiBaseURL.flatMap { try? CustomAPI.address($0) } }
        return apiProvider.flatMap(APIProviderPreset.init(rawValue:))?.baseURL
    }

    public static func safeAPIName(_ value: String) -> Bool {
        guard value.count <= 26,
              value.range(of: #"^[\p{L}\p{N} ._·()（）+-]+$"#, options: .regularExpression) != nil,
              value.range(of: #"(?i)(sk-|gh[opsu]_|github_pat_|eyJ|token|secret|password|bearer|api[ _-]?key|^acct-|[a-z0-9_\-]{16}|\d{8}|\w\.[a-z]{2,}\b|(?:\d{1,3}\.){3}\d{1,3})"#,
                          options: .regularExpression) == nil else { return false }
        return true
    }
}

/// Only non-secret routing information is stored in accounts.json. The
/// address in the separate key record binds it to the reviewed destination.
struct CustomAPIKey: Codable {
    let baseURL: String
    let token: String

    func checked(for address: String) throws -> String {
        guard baseURL == address else { throw CustomAPIError.keyRequired }
        guard CustomAPI.validToken(token) else { throw CustomAPIError.invalidToken }
        return token
    }
}

enum CustomAPI {
    static let markerPrefix = "# Aster API: "

    static func address(_ raw: String) throws -> String {
        let value = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard value.utf8.count <= 2048, !value.contains("\\"),
              value.rangeOfCharacter(from: .whitespacesAndNewlines.union(.controlCharacters)) == nil,
              var parts = URLComponents(string: value),
              let scheme = parts.scheme?.lowercased(), let host = parts.host?.lowercased(), !host.isEmpty,
              parts.user == nil, parts.password == nil, parts.query == nil, parts.fragment == nil,
              parts.percentEncodedHost?.contains("%") == false,
              parts.port.map({ (1...65535).contains($0) }) ?? true,
              scheme == "https" || (scheme == "http" && ["localhost", "127.0.0.1", "[::1]", "::1"].contains(host))
        else { throw CustomAPIError.invalidURL }
        parts.scheme = scheme
        parts.host = host
        var path = parts.percentEncodedPath
        while path.hasSuffix("/") { path.removeLast() }
        if path.hasSuffix("/responses") { path.removeLast("/responses".count) }
        while path.hasSuffix("/") { path.removeLast() }
        parts.percentEncodedPath = path
        let decoded = parts.path
        guard !decoded.contains("\\"), decoded.rangeOfCharacter(from: .controlCharacters) == nil,
              !decoded.split(separator: "/").contains(where: { $0 == ".." || $0 == "." }),
              !decoded.hasSuffix("/chat/completions"),
              decoded.range(of: #"(?i)(?:^|/)(?:sk-|gh[opsu]_|github_pat_|eyJ)"#, options: .regularExpression) == nil,
              let url = parts.url, url.host != nil else { throw CustomAPIError.invalidURL }
        return url.absoluteString
    }

    static func model(_ raw: String) throws -> String? {
        let value = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if value.isEmpty { return nil }
        guard value.range(of: #"^[A-Za-z0-9][A-Za-z0-9.:_/@+\-]{0,127}$"#, options: .regularExpression) != nil,
              !value.lowercased().hasPrefix("sk-") else { throw CustomAPIError.invalidModel }
        return value
    }

    static func validToken(_ token: String) -> Bool {
        !token.isEmpty && token.utf8.count <= 2048 && token.utf8.allSatisfy { (33...126).contains($0) }
    }
}
#endif
