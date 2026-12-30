import SwiftUI
import SwitcherCore

enum AccountForm: Equatable {
    case add, renew(UUID), edit(UUID), api(UUID), remove(AccountRemoval)
}

/// Freeze the effect shown at review time. A background identity refresh must
/// never silently turn a local deletion into approval to restore Codex settings.
struct AccountRemoval: Equatable {
    let profile: AccountProfile
    let current: Bool
    var restoresAPI: Bool { current && profile.isAPIProfile }

    init(profile: AccountProfile, activeID: UUID?) {
        self.profile = profile
        self.current = profile.id == activeID
    }

    @MainActor func stillMatches(_ model: AppModel) -> Bool {
        model.accounts.contains(profile) && (profile.id == model.activeAccountID) == current
    }

    @MainActor func confirm(_ model: AppModel) async -> Bool {
        guard stillMatches(model), !model.reviewingSwitch else { return false }
        return await model.removeAccount(id: profile.id, restoreActiveAPI: restoresAPI)
    }
}

/// The web dashboard only requests an account action. All form state, including
/// the masked key field and private note, stays in this native view.
struct ManageAccountsView: View {
    @ObservedObject var model: AppModel
    let form: AccountForm
    let onDone: () -> Void

    @ViewState private var note = ""
    @ViewState private var apiKey = ""
    @ViewState var editingKey = false
    @ViewState private var baseURL = ""
    @ViewState private var modelID = ""
    @ViewState private var issue: String?
    @ViewState private var loginIDs: Set<UUID>?
    @ViewState private var removing = false
    @ViewState private var restoredAPI = false

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            switch form {
            case .add:
                if editingKey {
                    title(model.copy("添加 API", "Add API", "Aggiungi API"))
                    customAPI(nil)
                } else {
                    title(model.text("add_account"))
                    addOptions
                }
            case let .renew(id):
                title(model.copy("重新登录", "Sign in again", "Accedi di nuovo"))
                if let account = model.accounts.first(where: { $0.id == id }) {
                    VStack(alignment: .leading, spacing: 14) {
                        heading("person.crop.circle.badge.checkmark", color: AsterStyle.blue,
                                name: model.profileLabel(account),
                                hint: model.isAddingAccount ? loginHint : model.copy(
                                    "请在浏览器中登录这个账号。验证成功后将恢复额度刷新，当前账号保持不变。",
                                    "Sign in to this account in your browser to resume quota updates. Your current account stays selected.",
                                    "Accedi a questo account nel browser per aggiornare la quota. L’account attivo rimane invariato."))
                        HStack {
                            Spacer()
                            if model.isAddingAccount {
                                ProgressView().controlSize(.small)
                                Button(model.text("cancel"), action: model.cancelAddingAccount)
                                    .buttonStyle(AsterButton(.secondary))
                            } else {
                                Button(model.copy("打开登录页", "Open sign-in page", "Apri accesso")) {
                                    model.addAccount(replacing: id)
                                }
                                .buttonStyle(AsterButton(.primary))
                                .disabled(model.isMutating || !model.reauthenticationRequiredIDs.contains(id))
                            }
                        }
                    }
                    .padding(18).asterGlass()
                    .onChange(of: model.reauthenticationRequiredIDs.contains(id)) { _, required in
                        if !required { onDone() }
                    }
                }
            case let .api(id):
                title(model.copy("编辑 API", "Edit API", "Modifica API"))
                if let account = model.accounts.first(where: { $0.id == id && $0.isCustomAPI }) {
                    if account.id == model.activeAccountID {
                        apiErrorNotice(.active)
                    } else {
                        customAPI(account)
                            .onAppear {
                                baseURL = account.apiBaseURL ?? ""
                                modelID = account.apiModel ?? ""
                                note = account.note ?? ""
                            }
                    }
                } else {
                    apiErrorNotice(.missing)
                }
            case let .remove(request):
                remove(request)
            case let .edit(id):
                if let account = model.accounts.first(where: { $0.id == id }) {
                    editNote(account, label: model.profileLabel(account))
                } else {
                    Text(model.copy("该账号已移除。", "This profile was removed.", "Profilo già rimosso."))
                        .foregroundStyle(AsterStyle.muted)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onDisappear { clearForm() }
    }

    private func clearForm() {
        apiKey = ""
        note = ""
        baseURL = ""
        modelID = ""
        issue = nil
    }

    private var busy: Bool { model.isMutating || model.isAddingAccount }

    private var loginHint: String {
        model.isAddingAccount
            ? model.copy("等待浏览器完成登录。关闭了登录页也可以在这里取消。",
                         "Complete sign-in in your browser or cancel here.",
                         "Completa l’accesso nel browser o annulla qui.")
            : model.text("sign_in_hint")
    }

    private var addOptions: some View {
        VStack(spacing: 12) {
            HStack(spacing: 14) {
                heading("globe", color: AsterStyle.blue,
                        name: model.copy("登录 Codex", "Sign in to Codex", "Accedi a Codex"),
                        hint: loginHint)
                if model.isAddingAccount {
                    ProgressView().controlSize(.small)
                    Button(model.text("cancel"), action: model.cancelAddingAccount)
                        .buttonStyle(AsterButton(.secondary))
                } else {
                    Button {
                        loginIDs = Set(model.accounts.map(\.id))
                        model.addAccount()
                    } label: {
                        Label(model.copy("登录", "Sign in", "Accedi"), systemImage: "arrow.up.right")
                    }
                    .buttonStyle(AsterButton(.primary))
                    .disabled(model.isMutating)
                }
            }
            .padding(18)
            .asterGlass()
            .onChange(of: model.isAddingAccount) { _, active in
                guard !active, let previous = loginIDs else { return }
                loginIDs = nil
                if model.accounts.contains(where: { !previous.contains($0.id) }) { onDone() }
            }

            HStack(spacing: 14) {
                heading("person.crop.circle.badge.checkmark", color: AsterStyle.mint,
                        name: model.text("register_current_account"),
                        hint: model.copy("读取这台 Mac 上的 Codex 登录信息，无需重新登录。",
                                         "Use the existing Codex sign-in on this Mac.",
                                         "Usa l’accesso a Codex già presente su questo Mac."))
                Button(model.copy("登记", "Register", "Registra")) {
                    Task {
                        await model.registerCurrentAccount()
                        if model.visibleError == nil { onDone() }
                    }
                }
                .buttonStyle(AsterButton(.secondary))
            }
            .padding(18)
            .asterGlass()
            .disabled(busy)

            HStack(spacing: 14) {
                heading("key.fill", color: AsterStyle.violet,
                        name: model.copy("自定义 API", "Custom API", "API personalizzata"),
                        hint: model.copy("输入服务地址和密钥，名称和模型 ID 可选。",
                                         "Enter a base URL and API key. Name and model ID are optional.",
                                         "Inserisci URL di base e chiave. Nome e ID modello sono facoltativi."))
                Button(model.copy("配置", "Set up", "Configura")) { editingKey = true }
                    .buttonStyle(AsterButton(.secondary))
            }
            .padding(18)
            .asterGlass()
            .disabled(busy)
        }
    }

    private func cancelAPI() {
        clearForm()
        if form == .add { editingKey = false } else { onDone() }
    }

    private func customAPI(_ account: AccountProfile?) -> some View {
        let editing = account != nil
        let keep = model.copy("同一地址留空可保留原密钥", "Leave blank to keep the key for this URL",
                              "Lascia vuoto per conservare la chiave per lo stesso URL")
        return VStack(alignment: .leading, spacing: 16) {
            heading("chevron.left.forwardslash.chevron.right", color: AsterStyle.violet,
                    name: model.copy("兼容 OpenAI Responses API", "OpenAI Responses API compatible", "Compatibile con OpenAI Responses API"),
                    hint: model.copy("仅连接受信任的服务。切换后，Codex 会将请求发送到下方地址。",
                                     "Use a trusted service. After switching, Codex sends requests to this URL.",
                                     "Usa un servizio fidato. Dopo il cambio, Codex invierà le richieste a questo URL."))
            apiField(model.copy("服务地址 · Base URL", "Base URL", "URL di base"),
                     prompt: "https://api.example.com/v1", value: $baseURL)
            apiField(model.copy("密钥 · API Key", "API key", "Chiave API"),
                     prompt: editing ? keep : model.copy("粘贴密钥", "Paste your key", "Incolla la chiave"),
                     value: $apiKey, secure: true)
            HStack(alignment: .top, spacing: 12) {
                apiField(model.copy("名称 · 可选", "Name · optional", "Nome · facoltativo"),
                         prompt: model.copy("例如，工作账号", "e.g. Work", "Es. Lavoro"), value: $note)
                apiField(model.copy("模型 ID · 可选", "Model ID · optional", "ID modello · facoltativo"),
                         prompt: model.copy("沿用 Codex 配置", "Use Codex settings", "Usa impostazioni Codex"), value: $modelID)
            }
            inlineError
            HStack(spacing: 10) {
                Label(model.copy("密钥仅保存在本机", "Key stored locally", "Chiave salvata in locale"),
                      systemImage: "lock.fill")
                    .font(.system(size: 11.5))
                    .foregroundStyle(AsterStyle.muted)
                Spacer(minLength: 0)
                Button(model.text("cancel"), action: cancelAPI)
                    .buttonStyle(AsterButton(.secondary))
                Button(model.copy("保存配置", "Save profile", "Salva profilo")) {
                    Task { await saveAPI(id: account?.id) }
                }
                .buttonStyle(AsterButton(.primary))
                .disabled(baseURL.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ||
                          (!editing && apiKey.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty))
            }
        }
        .padding(18)
        .asterGlass()
        .disabled(busy)
    }

    private func apiField(_ label: String, prompt: String, value: Binding<String>, secure: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(label)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(AsterStyle.muted)
            Group {
                if secure {
                    SecureField(prompt, text: value)
                } else {
                    TextField(prompt, text: value)
                }
            }
            .textFieldStyle(.plain)
            .autocorrectionDisabled()
            .font(.system(size: 13.5))
            .accessibilityLabel(label)
            .padding(.horizontal, 12)
            .frame(maxWidth: .infinity, minHeight: 39)
            .asterGlass(10)
            .onChange(of: value.wrappedValue) { _, _ in issue = nil }
        }
    }

    private func saveAPI(id: UUID?) async {
        guard !busy else { return }
        if let id, id == model.activeAccountID {
            issue = apiError(.active)
            return
        }
        do {
            try await model.saveCustomAPI(id: id, name: note, baseURL: baseURL, token: apiKey, modelID: modelID)
            clearForm()
            onDone()
        } catch let error as CustomAPIError {
            issue = apiError(error)
        } catch {
            issue = model.copy("保存失败，请检查本地配置后重试。",
                               "Couldn’t save the profile. Check your local settings and retry.",
                               "Salvataggio non riuscito. Controlla le impostazioni locali e riprova.")
        }
    }

    private func apiErrorNotice(_ error: CustomAPIError) -> some View {
        Label(apiError(error), systemImage: "info.circle")
            .foregroundStyle(AsterStyle.muted)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(18).asterGlass()
    }

    private func apiError(_ error: CustomAPIError) -> String {
        switch error {
        case .invalidURL:
            return model.copy("请输入服务的 HTTPS 基础地址，不含密钥、参数或片段。本机地址可使用 HTTP。",
                              "Use HTTPS without credentials, query or fragment. HTTP is for localhost only.",
                              "Usa HTTPS senza credenziali, parametri o frammenti. HTTP solo in locale.")
        case .invalidToken:
            return model.copy("密钥须为单行，不含空格，最长 2048 个字符。",
                              "Use a single-line key of up to 2,048 characters without spaces.",
                              "Chiave su una riga, senza spazi, fino a 2048 caratteri.")
        case .invalidName:
            return model.copy("请使用 26 字以内的简短名称，不要填写网址、账号 ID 或密钥。",
                              "Use a short name of up to 26 characters. Keep keys out of the name.",
                              "Usa un nome di massimo 26 caratteri, senza chiavi.")
        case .invalidModel:
            return model.copy("模型 ID 最长 128 个字符，不含空格或中文。",
                              "Use a model ID of up to 128 ASCII characters without spaces.",
                              "ID modello fino a 128 caratteri ASCII, senza spazi.")
        case .keyRequired:
            return model.copy("请为这个地址输入密钥。", "Enter a key for this URL.", "Inserisci una chiave per questo URL.")
        case .active:
            return model.copy("请先切换到其他账号，再编辑此配置。", "Switch accounts before editing this profile.",
                              "Cambia account prima di modificare il profilo.")
        case .missing:
            return model.copy("该配置已移除。", "This profile was removed.", "Profilo già rimosso.")
        }
    }

    private func editNote(_ account: AccountProfile, label: String) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            title(model.text("edit_account_note"))
            VStack(alignment: .leading, spacing: 14) {
                heading("pencil", color: AsterStyle.blue, name: label, hint: model.text("account_note_hint"))
                TextField(model.text("account_note"), text: $note)
                    .textFieldStyle(.plain)
                    .accessibilityLabel(model.text("account_note"))
                    .font(.system(size: 14))
                    .padding(12)
                    .asterGlass(10)
                    .onAppear { note = account.note ?? "" }
                inlineError
                HStack(spacing: 10) {
                    Spacer()
                    Button(model.text("cancel"), action: onDone)
                        .buttonStyle(AsterButton(.secondary))
                    Button(model.text("save_account_note")) {
                        Task {
                            do {
                                try await model.setAccountNote(id: account.id, note: note)
                                onDone()
                            } catch {
                                issue = model.copy("备注保存失败，请重试。", "Couldn’t save the note. Try again.",
                                                   "Impossibile salvare la nota. Riprova.")
                            }
                        }
                    }
                    .buttonStyle(AsterButton(.primary))
                }
            }
            .padding(18)
            .asterGlass()
            .disabled(busy)
        }
    }

    private func removalHint(_ request: AccountRemoval) -> String {
        if request.restoresAPI {
            return model.copy(
                "将恢复启用此 API 前的 Codex 配置，并删除 Aster 保存的配置和密钥。服务商处的密钥仍然有效。完成后请手动重启 Codex。",
                "Restore the previous Codex settings and delete the profile and key saved in Aster. This does not revoke the provider’s key. Restart Codex manually afterwards.",
                "Ripristina la configurazione precedente di Codex ed elimina il profilo e la chiave salvati in Aster. La chiave non verrà revocata presso il fornitore. Poi riavvia Codex.")
        }
        if request.profile.isAPIProfile {
            return model.copy(
                "只删除 Aster 在本机保存的 API 配置和密钥。当前 Codex 配置保持不变，也不会撤销服务商处的密钥。",
                "Delete the API profile and key saved in Aster on this Mac. Codex settings stay unchanged. The provider’s key is not revoked.",
                "Elimina il profilo API e la chiave da Aster su questo Mac. La configurazione di Codex resta invariata e la chiave non viene revocata presso il fornitore.")
        }
        if request.current {
            return model.copy(
                "只删除 Aster 保存的账号和登录副本。Codex 将保持登录，订阅不变。之后可在「添加账号」中重新登记当前账号。",
                "Delete the saved account and its local login copy from Aster. Codex stays signed in and the subscription continues. Register this login again under Add account.",
                "Elimina da Aster il profilo e la copia locale delle credenziali. L’accesso a Codex e l’abbonamento restano attivi. Puoi registrare di nuovo l’accesso da Aggiungi account.")
        }
        return model.copy(
            "只删除 Aster 在本机保存的账号和登录副本。不会退出 Codex、注销线上账号或取消订阅。",
            "Delete the saved account and its login copy from Aster on this Mac. Your Codex session, online account and subscription stay unchanged.",
            "Elimina il profilo e la copia delle credenziali da Aster su questo Mac. La sessione di Codex, l’account online e l’abbonamento restano invariati.")
    }

    @ViewBuilder private func remove(_ request: AccountRemoval) -> some View {
        if restoredAPI {
            heading("checkmark.circle", color: AsterStyle.mint,
                    name: model.copy("已删除 API 配置", "API profile deleted", "Profilo API eliminato"),
                    hint: model.copy("已恢复原配置，请手动重启 Codex 使其生效。",
                                     "Previous settings restored. Restart Codex to apply them.",
                                     "Configurazione precedente ripristinata. Riavvia Codex per applicarla."))
                .padding(18).asterGlass()
            Button(model.text("ok"), action: onDone).buttonStyle(AsterButton(.primary))
        } else if !removing && !request.stillMatches(model) {
            heading("exclamationmark.circle", color: AsterStyle.warm,
                    name: model.copy("账号状态已变化", "The profile has changed", "Il profilo è cambiato"),
                    hint: model.copy("请返回列表，重新选择要删除的项目。",
                                     "Go back and select the profile again.",
                                     "Torna all’elenco e seleziona di nuovo il profilo."))
                .padding(18).asterGlass()
        } else {
            let label = model.profileLabel(request.profile)
            let api = request.profile.isAPIProfile
            let action = request.restoresAPI
                ? model.copy("恢复并删除", "Restore and delete", "Ripristina ed elimina")
                : model.copy("从 Aster 删除", "Delete from Aster", "Elimina da Aster")
            title(request.restoresAPI
                  ? model.copy("删除当前 API 配置？", "Delete the active API profile?", "Eliminare il profilo API attivo?")
                  : api ? model.copy("删除 API 配置？", "Delete API profile?", "Eliminare il profilo API?")
                  : model.copy("删除本机保存的账号？", "Delete saved account?", "Eliminare l’account salvato?"))
            VStack(alignment: .leading, spacing: 16) {
                heading("trash", color: AsterStyle.rose, name: label, hint: removalHint(request))
                inlineError
                HStack(spacing: 10) {
                    if removing { ProgressView().controlSize(.small) }
                    Spacer()
                    Button(model.text("cancel"), action: onDone)
                        .buttonStyle(AsterButton(.secondary))
                    Button(action, role: .destructive) {
                        guard !removing else { return }
                        removing = true
                        issue = nil
                        Task {
                            defer { removing = false }
                            if await request.confirm(model) {
                                if request.restoresAPI { restoredAPI = true } else { onDone() }
                            } else if model.visibleError == nil {
                                issue = model.copy("删除未完成，请稍后重试。", "Couldn’t delete the profile. Try again.",
                                                   "Eliminazione non riuscita. Riprova.")
                            }
                        }
                    }
                    .buttonStyle(AsterButton(.danger))
                    .accessibilityLabel(action + " · " + label)
                }
            }
            .padding(18)
            .asterGlass()
            .disabled(busy || removing)
        }
    }

    private func title(_ text: String) -> some View {
        Text(verbatim: text)
            .font(.system(size: 23, weight: .semibold))
            .foregroundStyle(AsterStyle.ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func heading(_ symbol: String, color: Color, name: String, hint: String) -> some View {
        HStack(spacing: 13) {
            Image(systemName: symbol)
                .font(.system(size: 17, weight: .medium))
                .foregroundStyle(color)
                .frame(width: 38, height: 38)
                .background(color.opacity(0.12), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 5) {
                Text(verbatim: name)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(AsterStyle.ink)
                Text(verbatim: hint)
                    .font(.system(size: 12))
                    .foregroundStyle(AsterStyle.muted)
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
    }

    @ViewBuilder private var inlineError: some View {
        if let issue {
            Label(issue, systemImage: "exclamationmark.circle")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(AsterStyle.rose)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}
