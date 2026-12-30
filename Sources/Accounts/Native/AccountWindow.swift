import AppKit
import SwiftUI
import SwitcherCore

struct AccountWindow: View {
    @ObservedObject var model: AppModel
    let onSwitch: (UUID) -> Void
    enum Page: Equatable { case list, settings, form(AccountForm) }
    @ViewState var page: Page = .list

    private var blocked: Bool { model.isMutating || model.isAddingAccount }

    private func feedback(_ error: OperationError) -> String {
        if case .form(.remove) = page { return model.removalFeedback(error) }
        return model.safeFeedback(error)
    }

    var body: some View {
        AsterSurface(clarity: model.clarity) {
            VStack(alignment: .leading, spacing: 12) {
                if page == .list {
                    header
                } else {
                    Button { page = .list } label: {
                        Label(model.text("back"), systemImage: "chevron.left")
                    }
                    .buttonStyle(AsterButton(.subtle)).disabled(blocked)
                }
                if let error = model.visibleError, !model.reviewingSwitch {
                    HStack(spacing: 10) {
                        Image(systemName: "exclamationmark.triangle")
                        Text(feedback(error)).fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        AsterIconButton(symbol: "xmark", title: model.text("ok"), action: model.dismissError)
                    }
                    .foregroundStyle(AsterStyle.warm).font(.system(size: 12.5))
                    .padding(.horizontal, 12).padding(.vertical, 6).asterGlass(12, accent: AsterStyle.warm)
                }
                ScrollView {
                    Group {
                        switch page {
                        case .list: rows
                        case .settings: SettingsView(model: model)
                        case .form(let form):
                            ManageAccountsView(model: model, form: form) { page = .list }
                        }
                    }
                    .padding(.bottom, 20)
                }
                .id(pageID)
                .scrollIndicators(.never)
            }
            .padding(.horizontal, 22).padding(.top, 5)
            .disabled(model.reviewingSwitch)
        }
        .frame(minWidth: 528, minHeight: 390)
        .onExitCommand {
            guard !model.reviewingSwitch, !blocked else { return }
            if page != .list { page = .list }
            else { NSApp.keyWindow?.performClose(nil) }
        }
        .onAppear { if model.isAddingAccount { page = .form(.add) } }
    }

    private var pageID: Int {
        switch page {
        case .list: return 0
        case .settings: return 1
        case .form: return 2
        }
    }

    private var header: some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 6) {
                Text(model.text("manage")).font(.system(size: 22, weight: .semibold))
                let count = model.accounts.count
                let apis = model.accounts.filter(\.isAPIProfile).count
                Text(model.copy("\(count - apis) 个订阅账号  ·  \(apis) 个 API 配置", "\(count - apis) plans  ·  \(apis) API profiles",
                                "\(count - apis) abbonamenti  ·  \(apis) profili API"))
                    .foregroundStyle(AsterStyle.muted).font(.system(size: 12))
            }
            Spacer()
            if !model.refreshingQuotaIDs.isEmpty {
                ProgressView().controlSize(.small).frame(width: 30, height: 30)
            } else {
                AsterIconButton(symbol: "arrow.clockwise", title: model.copy("刷新额度", "Refresh quotas", "Aggiorna quote")) {
                    model.refreshQuotas(all: true, minimumAge: 0, checkIdentity: true)
                }
            }
            AsterIconButton(symbol: "slider.horizontal.3", title: model.text("settings")) { page = .settings }
            Button { page = .form(.add) } label: {
                Label(model.text("add_account"), systemImage: "plus")
            }
            .buttonStyle(AsterButton(.primary))
        }
        .padding(.bottom, 4)
        .disabled(blocked)
    }

    private var rows: some View {
        TimelineView(.periodic(from: .now, by: 5)) { context in
            VStack(spacing: 10) {
                if !model.activeIdentityConfirmed {
                    Label(model.text("active_unconfirmed"), systemImage: "person.crop.circle.badge.questionmark")
                        .foregroundStyle(AsterStyle.warm).font(.callout)
                }
                if model.accounts.isEmpty {
                    VStack(spacing: 12) {
                        Image(systemName: "person.crop.circle.badge.plus").font(.system(size: 26))
                        Text(model.text("no_accounts"))
                    }
                    .foregroundStyle(AsterStyle.muted)
                    .frame(maxWidth: .infinity).padding(.vertical, 54).asterGlass()
                }
                ForEach(model.accounts) { account in
                    AccountRow(model: model, account: account, now: context.date, onSwitch: onSwitch) { page = .form($0) }
                }
            }
            .disabled(blocked)
        }
    }
}
