import Foundation

/// Process-local comparison only. Never persist credentials or their fingerprints in retry state.
struct LoginVersion: Equatable, Sendable {
    private let accessFingerprint: Int?
    private let refreshFingerprint: Int?
    var canRenew: Bool { refreshFingerprint != nil }

    init(access: String?, refresh: String?) {
        accessFingerprint = access?.hashValue
        refreshFingerprint = refresh?.hashValue
    }

    func sharesRefreshToken(with other: Self) -> Bool {
        canRenew && refreshFingerprint == other.refreshFingerprint
    }

    func hasNewAccessToken(comparedTo other: Self) -> Bool {
        accessFingerprint != nil && accessFingerprint != other.accessFingerprint
    }
}

enum ISO8601Timestamp {
    static func parse(_ text: String) -> Date? {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = formatter.date(from: text) { return date }
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.date(from: text)
    }
}

/// Decodes an `auth.json` payload and its embedded `id_token` claims once so
/// identity recognition, historical snapshots, and live subscription queries
/// share one parsing pass while enforcing their distinct validation rules.
struct ParsedCredential: Sendable {
    static let maximumCredentialBytes = 1_048_576

    let hasTokens: Bool
    let hasAPIKey: Bool
    let selectedAccountID: String?
    let tokenAccountID: String?
    let email: String?
    let rawEmail: String?
    let rawAccessToken: String?
    let loginVersion: LoginVersion
    private let lastRefreshText: String?
    var lastRefresh: Date? { lastRefreshText.flatMap(ISO8601Timestamp.parse) }
    let planType: String?
    let subscriptionActiveUntilText: String?
    let subscriptionLastCheckedText: String?

    var localIdentity: AccountIdentity? {
        guard hasTokens, let accountID = selectedAccountID ?? tokenAccountID else { return nil }
        return AccountIdentity(accountID: accountID, email: email)
    }

    /// Decodable ignores unknown fields. Only a known, empty Codex placeholder
    /// can safely stand in for a missing file when deciding whether to switch.
    static func isSignedOutPlaceholder(_ data: Data) -> Bool {
        func empty(_ value: Any?) -> Bool {
            guard let value, !(value is NSNull) else { return true }
            return (value as? String)?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == true
        }
        guard data.count <= maximumCredentialBytes,
              let payload = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              Set(payload.keys).isSubset(of: ["OPENAI_API_KEY", "tokens", "auth_mode", "last_refresh"]),
              ["auth_mode", "last_refresh"].allSatisfy({
                  payload[$0] == nil || payload[$0] is NSNull || payload[$0] is String
              }),
              empty(payload["OPENAI_API_KEY"]) else { return false }
        guard let tokens = payload["tokens"], !(tokens is NSNull) else { return true }
        guard let fields = tokens as? [String: Any],
              Set(fields.keys).isSubset(of: ["account_id", "id_token", "access_token", "refresh_token"]) else {
            return false
        }
        return fields.values.allSatisfy(empty)
    }

    static func decode(_ data: Data) throws -> ParsedCredential {
        let credential = try JSONDecoder().decode(CredentialPayload.self, from: data)
        let hasAPIKey = nonempty(credential.apiKey) != nil
        guard let tokens = credential.tokens,
              [tokens.account_id, tokens.id_token, tokens.access_token, tokens.refresh_token].contains(where: { nonempty($0) != nil }) else {
            return ParsedCredential(
                hasTokens: false,
                hasAPIKey: hasAPIKey,
                selectedAccountID: nil,
                tokenAccountID: nil,
                email: nil,
                rawEmail: nil,
                rawAccessToken: nil,
                loginVersion: LoginVersion(access: nil, refresh: nil),
                lastRefreshText: nil,
                planType: nil,
                subscriptionActiveUntilText: nil,
                subscriptionLastCheckedText: nil
            )
        }
        let claims = try tokens.id_token.map(decodeClaims)
        let auth = claims?.auth
        return ParsedCredential(
            hasTokens: true,
            hasAPIKey: hasAPIKey,
            selectedAccountID: nonempty(tokens.account_id),
            tokenAccountID: nonempty(auth?.chatgpt_account_id),
            email: nonempty(claims?.email),
            rawEmail: claims?.email,
            rawAccessToken: tokens.access_token,
            loginVersion: LoginVersion(access: nonempty(tokens.access_token), refresh: nonempty(tokens.refresh_token)),
            lastRefreshText: credential.lastRefresh,
            planType: auth?.chatgpt_plan_type,
            subscriptionActiveUntilText: auth?.chatgpt_subscription_active_until,
            subscriptionLastCheckedText: auth?.chatgpt_subscription_last_checked
        )
    }

    func subscriptionSnapshot(expectedAccountID: String?, expectedEmail: String?) -> SubscriptionSnapshot? {
        guard hasTokens else { return nil }
        if let expectedAccountID, !expectedAccountID.isEmpty {
            guard tokenAccountID == expectedAccountID else { return nil }
        } else if let expectedEmail, !expectedEmail.isEmpty {
            guard rawEmail?.caseInsensitiveCompare(expectedEmail) == .orderedSame else { return nil }
        } else {
            return nil
        }
        if let expectedEmail, !expectedEmail.isEmpty, let rawEmail,
           rawEmail.caseInsensitiveCompare(expectedEmail) != .orderedSame {
            return nil
        }
        if planType?.lowercased() == "free" { return nil }
        guard let untilText = subscriptionActiveUntilText,
              let checkedText = subscriptionLastCheckedText,
              let activeUntil = ISO8601Timestamp.parse(untilText),
              let lastChecked = ISO8601Timestamp.parse(checkedText)
        else { return nil }
        return SubscriptionSnapshot(activeUntil: activeUntil, lastChecked: lastChecked)
    }

    func validatedSubscriptionLogin(
        expectedAccountID: String?,
        expectedEmail: String?
    ) throws -> (accountID: String, accessToken: String) {
        guard let expectedAccountID, Self.validHeaderValue(expectedAccountID),
              let accessToken = rawAccessToken, Self.validHeaderValue(accessToken),
              let identity = localIdentity, identity.accountID == expectedAccountID else {
            throw LiveSubscriptionError.invalidCredential
        }
        if let expectedEmail, !expectedEmail.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
           identity.email?.caseInsensitiveCompare(expectedEmail) != .orderedSame {
            throw LiveSubscriptionError.invalidCredential
        }
        return (expectedAccountID, accessToken)
    }

    private static func validHeaderValue(_ value: String) -> Bool {
        !value.isEmpty && value.utf8.allSatisfy { $0 > 32 && $0 < 127 }
    }

    private static func nonempty(_ value: String?) -> String? {
        guard let value, !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
        return value
    }

    private static func decodeClaims(_ token: String) throws -> ClaimsPayload {
        let parts = token.split(separator: ".", omittingEmptySubsequences: false)
        guard parts.count == 3 else { throw CodexClientError.identityUnavailable }
        var payload = String(parts[1]).replacingOccurrences(of: "-", with: "+")
            .replacingOccurrences(of: "_", with: "/")
        payload += String(repeating: "=", count: (4 - payload.count % 4) % 4)
        guard let data = Data(base64Encoded: payload) else { throw CodexClientError.identityUnavailable }
        return try JSONDecoder().decode(ClaimsPayload.self, from: data)
    }

    private struct CredentialPayload: Decodable {
        let apiKey: String?
        let tokens: TokensPayload?
        let lastRefresh: String?

        enum CodingKeys: String, CodingKey {
            case apiKey = "OPENAI_API_KEY"
            case lastRefresh = "last_refresh"
            case tokens
        }
    }

    private struct TokensPayload: Decodable {
        let account_id: String?
        let id_token: String?
        let access_token: String?
        let refresh_token: String?
    }

    private struct ClaimsPayload: Decodable {
        let email: String?
        let auth: AuthPayload?

        enum CodingKeys: String, CodingKey {
            case email
            case auth = "https://api.openai.com/auth"
        }
    }

    private struct AuthPayload: Decodable {
        let chatgpt_account_id: String?
        let chatgpt_plan_type: String?
        let chatgpt_subscription_active_until: String?
        let chatgpt_subscription_last_checked: String?
    }
}
