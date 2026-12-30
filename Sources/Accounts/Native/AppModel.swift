import SwitcherCore
import Combine
import Foundation
import AppKit
import UserNotifications

@MainActor
final class AppModel: AccountController, @preconcurrency ObservableObject {
    let objectWillChange = ObservableObjectPublisher()
    var privateLabels = true { willSet { if newValue != privateLabels { objectWillChange.send() } } }
    var clarity = 0.92 { willSet { if newValue != clarity { objectWillChange.send() } } }
    var reviewingSwitch = false { willSet { objectWillChange.send() } }
    var onSettledChange: (@MainActor () -> Void)?

    override init(store: AccountStore, codex: any AccountClient, switchService: any SwitchServicing,
                  subscriptionClient: (any SubscriptionClient)? = nil) {
        super.init(store: store, codex: codex, switchService: switchService, subscriptionClient: subscriptionClient)
        onWillChange = { [weak self] in self?.objectWillChange.send() }
        onChange = { [weak self] in self?.onSettledChange?() }
    }

    static func live() -> AppModel {
        let store = AccountStore()
        let codex = CodexClient()
        return AppModel(
            store: store,
            codex: codex,
            switchService: SwitchService(desktop: DesktopController(), store: store, codex: CredentialIdentity()),
            subscriptionClient: LiveSubscriptionClient()
        )
    }

    func chooseLowUsageThreshold(_ threshold: Int?) async {
        do {
            if threshold != nil, settings.lowUsageThreshold == nil {
                guard Bundle.main.bundleIdentifier != nil else {
                    showNotificationError(key: "low_usage_app_bundle")
                    return
                }
                let granted = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert])
                guard granted else {
                    showNotificationError(key: "low_usage_permission")
                    return
                }
            }
            try await setLowUsageThreshold(threshold)
        } catch {
            reportError(error)
        }
    }

    func postLowUsageNotification(title: String, message: String) {
        Task {
            let content = UNMutableNotificationContent()
            content.title = title
            content.body = message
            do {
                try await UNUserNotificationCenter.current().add(
                    UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
                )
            } catch {
                reportError(error)
            }
        }
    }

    private func showNotificationError(key: String) {
        visibleError = OperationError(
            stage: nil,
            titleKey: "operation_failed",
            messageKey: key,
            message: text(key),
            underlyingDescription: nil
        )
    }

    func revealResetExpiryLog() {
        if FileManager.default.fileExists(atPath: resetExpiryLogURL.path) {
            NSWorkspace.shared.activateFileViewerSelecting([resetExpiryLogURL])
        } else {
            NSWorkspace.shared.activateFileViewerSelecting([resetExpiryLogURL.deletingLastPathComponent()])
        }
    }
}

extension AppModel {
    func copy(_ zh: String, _ en: String, _ it: String) -> String {
        let language = settings.language == .system
            ? L10n.systemLanguage(for: Locale.preferredLanguages.first ?? Locale.current.identifier)
            : settings.language
        switch language {
        case .simplifiedChinese: return zh
        case .italian: return it
        default: return en
        }
    }

    func profileLabel(_ profile: AccountProfile) -> String {
        if privateLabels {
            let prefix = profile.isAPIProfile ? "API" : copy("账号", "Account", "Account")
            guard let index = accounts.firstIndex(where: { $0.id == profile.id }) else { return prefix }
            return "\(prefix) \(index + 1)"
        }
        return AccountLabels.labels(accounts)[profile.id] ?? "Codex"
    }

    func plan(_ profile: AccountProfile) -> String {
        if profile.isAPIProfile { return "API" }
        let plan = AccountLabels.plan(subscriptionStates[profile.id]?.displayedSubscription?.planType)
        return privateLabels || plan.isEmpty ? copy("订阅", "Plan", "Piano") : plan
    }

    // Errors from the CLI, file system or provider can contain a path, email or token.
    // Only pass localized, known strings to the UI.
    func removalFeedback(_ error: OperationError) -> String {
        if error.message == AccountStoreError.cannotRemoveActiveAccount.localizedDescription {
            return safeFeedback(error)
        }
        if error.message == AccountStoreError.activeCredentialMismatch.localizedDescription {
            return copy("无法验证当前 Codex 配置。请检查登录状态和 API 设置后重试。",
                        "Couldn’t verify the current Codex configuration. Check your login and API settings before retrying.",
                        "Verifica della configurazione di Codex non riuscita. Controlla l’accesso e le impostazioni API e riprova.")
        }
        return copy("删除未完成。请检查 Codex 配置和本机文件权限后重试。",
                    "Couldn’t finish deleting the profile. Check Codex settings and local file permissions.",
                    "Eliminazione incompleta. Controlla le impostazioni di Codex e le autorizzazioni dei file.")
    }

    func safeFeedback(_ error: OperationError) -> String {
        if let key = error.messageKey { return text(key) }
        switch error.message {
        case AccountStoreError.duplicateAccount.localizedDescription:
            return copy("这个账号已经添加过了。", "This account is already saved.", "Account già salvato.")
        case AccountStoreError.activeCredentialMissing.localizedDescription,
             AccountStoreError.activeCredentialMismatch.localizedDescription,
             AccountStoreError.activeProfileMissing.localizedDescription:
            return copy("请先在 Codex 登录，再从添加账号中登记当前登录账号。",
                        "Sign in to Codex, then register the current login under Add account.",
                        "Accedi a Codex, poi registra l’accesso attuale in Aggiungi account.")
        case AccountStoreError.cannotRemoveActiveAccount.localizedDescription:
            return copy("此 API 正在使用。请返回账号列表，重新确认恢复原配置并删除。",
                        "This API is active. Go back to the list and confirm restoring settings before deleting.",
                        "Questa API è attiva. Torna all’elenco e conferma il ripristino prima di eliminarla.")
        case AccountStoreError.targetCredentialMissing.localizedDescription:
            return copy("找不到目标账号的登录信息，请重新登录。", "Sign in to the selected account again.", "Accedi di nuovo all’account selezionato.")
        default:
            return copy("请检查 Codex 的登录状态和网络连接后重试。", "Check your Codex login and network, then try again.",
                        "Controlla l’accesso a Codex e la connessione, poi riprova.")
        }
    }
}
