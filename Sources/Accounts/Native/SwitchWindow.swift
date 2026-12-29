import SwiftUI
import SwitcherCore

/// One native review per request. A dashboard can present this review but
/// has no route to accept it. Keep the two reviewed identities stable.
@MainActor
final class SwitchReview: ObservableObject {
    enum Phase: Equatable {
        case review, working(SwitchStage?), complete, failed(OperationError?)
    }

    let original: AccountProfile?
    let originalConfirmed: Bool
    let target: AccountProfile
    @Published private(set) var phase: Phase = .review

    init(model: AppModel, target: AccountProfile) {
        self.target = target
        originalConfirmed = model.activeIdentityConfirmed
        original = model.activeIdentityConfirmed ? model.accounts.first { $0.id == model.activeAccountID } : nil
    }

    var working: Bool {
        if case .working = phase { return true }
        return false
    }

    private func originMatches(_ model: AppModel) -> Bool {
        guard model.activeIdentityConfirmed == originalConfirmed else { return false }
        let current = model.activeIdentityConfirmed ? model.activeAccountID : nil
        return current == original?.id || (original?.isAPIProfile == false && current == nil)
    }

    func confirm(model: AppModel, finished: @escaping @MainActor () -> Void) {
        guard phase == .review, !model.isMutating, !model.isAddingAccount else { return }
        guard model.accounts.contains(where: {
                  $0.id == target.id && $0.apiProvider == target.apiProvider &&
                  $0.apiBaseURL == target.apiBaseURL && $0.apiModel == target.apiModel
              }), !target.isAPIProfile || target.apiEndpoint != nil,
              model.activeAccountID != target.id,
              originMatches(model) else {
            phase = .failed(nil)
            finished()
            return
        }
        phase = .working(nil)
        model.dismissError()
        Task {
            // An already pending foreground read can finish between the click and this task.
            guard originMatches(model) else {
                phase = .failed(nil)
                finished()
                return
            }
            await model.switchAccount(to: target.id) { [weak self] stage in
                self?.phase = .working(stage)
            }
            if let error = model.visibleError {
                phase = .failed(error)
                model.dismissError()
            } else {
                phase = model.activeIdentityConfirmed && model.activeAccountID == target.id ? .complete : .failed(nil)
            }
            finished()
        }
    }
}

struct SwitchWindow: View {
    @ObservedObject var model: AppModel
    @ObservedObject var review: SwitchReview
    let accept: () -> Void
    let close: () -> Void

    var body: some View {
        AsterSurface(clarity: model.clarity) {
            VStack(alignment: .leading, spacing: 17) {
                HStack(spacing: 10) {
                    Image(systemName: glyph)
                        .font(.system(size: 17, weight: .semibold))
                        .foregroundStyle(accent)
                        .frame(width: 36, height: 36).background(accent.opacity(0.14), in: Circle())
                    Text(title).font(.system(size: 21, weight: .semibold))
                }
                VStack(alignment: .leading, spacing: 15) {
                    HStack(spacing: 12) {
                        identity(review.original, target: false)
                        Image(systemName: "arrow.right").font(.system(size: 15, weight: .semibold))
                            .foregroundStyle(AsterStyle.muted)
                        identity(review.target, target: true)
                    }
                    if review.target.isAPIProfile {
                        Divider().overlay(Color.white.opacity(0.10))
                        Label {
                            Text(verbatim: provider).lineLimit(2).truncationMode(.middle).help(provider)
                        } icon: {
                            Image(systemName: "network")
                        }
                        .font(.system(size: 12.5, weight: .medium)).foregroundStyle(AsterStyle.violet)
                    } else {
                        VStack(spacing: 10) {
                            HStack(spacing: 10) {
                                Text(model.copy("目标账号剩余额度", "Quota left on the selected account", "Quota residua del profilo scelto"))
                                    .font(.system(size: 11.5, weight: .medium)).foregroundStyle(AsterStyle.muted)
                                Rectangle().fill(Color.white.opacity(0.16)).frame(height: 1)
                            }
                            AccountQuotas(model: model, profile: review.target, showBoth: true, now: Date())
                        }
                    }
                }
                .padding(17).asterGlass(17, accent: AsterStyle.blue)
                message
                    .font(.system(size: 13))
                    .lineSpacing(3)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                HStack(spacing: 10) {
                    if review.working {
                        ProgressView().controlSize(.small)
                        Text(stageLabel).font(.system(size: 13, weight: .medium)).foregroundStyle(AsterStyle.blue)
                        Spacer()
                    } else {
                        Spacer()
                        if review.phase == .review {
                            Button(model.text("cancel"), action: close)
                                .buttonStyle(AsterButton(.secondary)).keyboardShortcut(.cancelAction)
                            Button(model.copy("切换并重启 Codex", "Switch and restart Codex", "Cambia e riavvia Codex"), action: accept)
                                .buttonStyle(AsterButton(.primary))
                                .disabled(model.isMutating || model.isAddingAccount)
                        } else {
                            Button(model.copy("完成", "Done", "Fine"), action: close)
                                .buttonStyle(AsterButton(.primary)).keyboardShortcut(.cancelAction)
                        }
                    }
                }
                .frame(minHeight: 34)
            }
            .padding(.horizontal, 24).padding(.top, 9).padding(.bottom, 22)
        }
    }

    private func identity(_ profile: AccountProfile?, target: Bool) -> some View {
        let active = profile != nil && model.activeIdentityConfirmed && profile?.id == model.activeAccountID
        let caption: String
        if active {
            caption = model.copy("当前账号", "Current", "Attuale")
        } else if target {
            caption = model.copy("目标账号", "Switch to", "Destinazione")
        } else {
            caption = model.copy("原账号", "Previous", "Precedente")
        }
        let label = profile.map(model.profileLabel)
            ?? (review.originalConfirmed
                ? model.copy("未登录", "Signed out", "Disconnesso")
                : model.copy("未确认", "Unconfirmed", "Non confermato"))
        return HStack(spacing: 10) {
            ProfileSymbol(api: profile?.isAPIProfile ?? false, active: active, size: 35)
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    Text(caption)
                    if let profile { Text("·  " + model.plan(profile)) }
                }
                .font(.system(size: 11.5)).foregroundStyle(AsterStyle.muted)
                Text(verbatim: label)
                    .font(.system(size: 15, weight: .semibold)).lineLimit(1).truncationMode(.middle).help(label)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var provider: String {
        if let preset = review.target.apiProvider.flatMap(APIProviderPreset.init(rawValue:)) {
            return "\(preset.displayName)  ·  \(preset.endpointLabel)"
        }
        guard let url = review.target.apiEndpoint else {
            return model.copy("地址无效，请先编辑 API 配置。", "Invalid URL. Edit the API profile first.", "URL non valido. Modifica il profilo API.")
        }
        return url + (review.target.apiModel.map { "  ·  " + $0 } ?? "")
    }

    @ViewBuilder private var message: some View {
        switch review.phase {
        case .review:
            VStack(alignment: .leading, spacing: 7) {
                Text(model.copy("Codex 会退出并重新打开。请先完成或停止正在运行的任务。",
                                "Codex will quit and reopen. Finish or stop running tasks first.",
                                "Codex si chiuderà e riaprirà. Termina o interrompi prima le attività."))
                    .fontWeight(.medium)
                Text(review.target.isAPIProfile
                    ? model.copy("切换后，Codex 将向上方地址发送请求和这条线路的密钥。", "Codex will send requests and this profile’s key to the URL above.",
                                 "Codex invierà richieste e chiave all’indirizzo indicato sopra.")
                    : model.copy("已打开的命令行会话会保留，新会话使用目标账号。", "Existing CLI sessions stay open. New sessions use the selected account.",
                                 "Le sessioni CLI aperte restano attive. Quelle nuove useranno l’account scelto."))
                    .foregroundStyle(AsterStyle.muted)
            }
        case .working(let stage):
            Text(stage == .closeDesktop
                ? model.copy("如果 Codex 提示确认退出，请先处理该提示。等待超过 30 秒会停止切换。", "Confirm any quit prompt in Codex. Switching stops after a 30-second wait.",
                             "Conferma l’uscita in Codex. Dopo 30 secondi il cambio si interrompe.")
                : model.copy("请保持 Aster 运行，等待切换完成。", "Keep Aster open until the switch finishes.", "Lascia aperto Aster fino al termine del cambio."))
                .foregroundStyle(AsterStyle.muted)
        case .complete:
            Text(model.copy("新账号已生效。若旧会话仍提示 401，请新建对话，旧会话可能仍使用之前的服务。",
                            "Account switched. If an older chat returns 401, start a new chat. The old one may still use the previous provider.",
                            "Account attivo. Se una chat precedente mostra 401, aprine una nuova. La vecchia chat potrebbe usare ancora il servizio precedente."))
        case .failed(let error):
            Text(failure(error)).foregroundStyle(AsterStyle.warm)
        }
    }

    private var stageLabel: String {
        guard case .working(let stage) = review.phase else { return "" }
        switch stage {
        case nil: return model.copy("正在核对当前账号…", "Checking the current account…", "Verifica dell’account…")
        case .closeDesktop: return model.copy("正在等待 Codex 退出…", "Waiting for Codex to quit…", "Attendo la chiusura di Codex…")
        case .saveCurrentCredential: return model.copy("正在保存当前登录信息…", "Saving the current sign-in…", "Salvataggio dell’accesso…")
        case .activateTargetCredential: return model.copy("正在应用目标配置…", "Applying the selected profile…", "Applicazione del profilo…")
        case .verifyTargetIdentity: return model.copy("正在核对目标账号…", "Verifying the new account…", "Verifica del nuovo account…")
        case .commitActiveAccountID: return model.copy("正在保存切换结果…", "Saving the selection…", "Salvataggio della selezione…")
        case .restorePreviousCredential: return model.copy("正在恢复原登录信息…", "Restoring the previous sign-in…", "Ripristino dell’accesso precedente…")
        case .reopenDesktop: return model.copy("正在重新打开 Codex…", "Reopening Codex…", "Riapertura di Codex…")
        }
    }

    private func failure(_ error: OperationError?) -> String {
        guard let error else {
            return model.copy("账号状态有变化，请核对当前账号并重新选择。", "Account status changed. Check the active account and select again.",
                              "Stato dell’account cambiato. Verifica l’account e seleziona di nuovo.")
        }
        if error.messageKey != nil { return model.safeFeedback(error) }
        switch error.stage {
        case .closeDesktop:
            return model.copy("Codex 未能正常退出，账号未切换。请先结束任务并退出 Codex，再试一次。", "Codex did not quit. No account change was made. Finish active tasks, quit Codex and retry.",
                              "Codex non si è chiuso. L’account è invariato. Termina le attività, chiudi Codex e riprova.")
        case .verifyTargetIdentity, .commitActiveAccountID:
            return model.copy("未能确认切换，已恢复之前的登录状态。请重新打开 Codex 并检查目标账号。", "The switch could not be verified. Previous sign-in restored. Reopen Codex and check the selected profile.",
                              "Cambio non confermato. Accesso precedente ripristinato. Riapri Codex e controlla il profilo.")
        case .activateTargetCredential where review.target.isAPIProfile:
            return model.copy("未能应用 API 配置，请检查该线路的密钥和本机配置。", "Could not apply this API profile. Check the key and local configuration.", "Controlla la chiave e la configurazione API locale.")
        default: return model.safeFeedback(error)
        }
    }

    private var title: String {
        switch review.phase {
        case .review: return model.copy("切换 Codex 账号", "Switch Codex account", "Cambia account Codex")
        case .working: return model.copy("正在切换账号", "Switching accounts", "Cambio account")
        case .complete: return model.text("switched_reopen_title")
        case .failed(let error): return model.text(error?.titleKey ?? "switch_failed")
        }
    }

    private var glyph: String {
        switch review.phase {
        case .complete: return "checkmark"
        case .failed: return "exclamationmark.triangle"
        default: return "arrow.left.arrow.right"
        }
    }

    private var accent: Color {
        switch review.phase {
        case .complete: return AsterStyle.mint
        case .failed: return AsterStyle.warm
        default: return AsterStyle.blue
        }
    }
}
