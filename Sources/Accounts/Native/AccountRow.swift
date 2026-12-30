import SwiftUI
import SwitcherCore

struct AccountQuotas: View {
    @ObservedObject var model: AppModel
    let profile: AccountProfile
    var showBoth = false
    let now: Date

    var body: some View {
        let state = model.usageStates[profile.id] ?? .idle
        let needsLogin = model.reauthenticationRequiredIDs.contains(profile.id)
        let usage = needsLogin ? nil : state.displayedUsage
        HStack(spacing: 14) {
            if showBoth || model.settings.showsFiveHourUsage {
                meter("5h", usage?.fiveHourRemainingPercent, usage?.fiveHourResetsAt, AsterStyle.mint)
            }
            meter("7d", usage?.remainingPercent, usage?.resetsAt, AsterStyle.blue)
            let fetched = model.usageFetchedAt[profile.id]
            let stale = needsLogin || model.quotaIsStale(profile.id, at: now)
            let updating = model.refreshingQuotaIDs.contains(profile.id)
            VStack(alignment: .trailing, spacing: 2) {
                if needsLogin {
                    Text(model.copy("需重新登录", "Sign in again", "Accedi di nuovo"))
                } else if updating {
                    Text(model.copy("刷新中", "Updating", "Aggiorno"))
                } else if state.refreshError != nil {
                    Text(fetched == nil ? model.copy("刷新失败", "Failed", "Errore") : model.copy("缓存 · 刷新失败", "Cached · Failed", "Cache · Errore"))
                } else if stale {
                    Text(model.copy("缓存", "Cached", "Cache"))
                } else {
                    Text(model.copy("已更新", "Updated", "Aggiornato"))
                }
                if let fetched {
                    Text(fetched, format: .dateTime.hour(.twoDigits(amPM: .omitted)).minute().second())
                } else {
                    Text("—")
                }
            }
            .font(.system(size: 10.5, weight: .medium).monospacedDigit())
            .foregroundStyle(stale && !updating ? AsterStyle.warm : AsterStyle.muted)
            .help(fetched?.formatted(date: .abbreviated, time: .standard) ?? model.copy("暂无额度记录", "No sample yet", "Nessun dato"))
            .fixedSize()
        }
    }

    private func meter(_ period: String, _ value: Int?, _ date: Date?, _ tint: Color) -> some View {
        let percent = date.map { $0 <= now } == true ? nil : value.map { min(100, max(0, $0)) }
        let color = (percent ?? 100) <= 10 ? AsterStyle.warm : tint
        return VStack(spacing: 6) {
            HStack(spacing: 6) {
                Text(showBoth ? period : model.copy(period + " 剩余", period + " left", period + " residuo")).fontWeight(.medium)
                if let date {
                    Text(resetTime(date)).font(.system(size: 10.5)).lineLimit(1).minimumScaleFactor(0.8)
                }
                Spacer(minLength: 2)
                Text(percent.map { "\($0)%" } ?? "—")
                    .fontWeight(.semibold).foregroundStyle((percent ?? 100) <= 10 ? color : AsterStyle.ink)
            }
            .font(.system(size: 12).monospacedDigit()).foregroundStyle(AsterStyle.muted)
            GeometryReader { g in
                Capsule().fill(Color.white.opacity(0.125))
                    .overlay(alignment: .leading) {
                        Capsule().fill(color.gradient)
                            .frame(width: g.size.width * CGFloat(percent ?? 0) / 100)
                    }
            }
            .frame(height: 4)
        }
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
    }

    private func resetTime(_ date: Date) -> String {
        if date <= now { return model.copy("待刷新", "Refresh due", "Da aggiornare") }
        let clock = date.formatted(.dateTime.hour(.twoDigits(amPM: .omitted)).minute(.twoDigits).locale(Locale(identifier: "en_GB")))
        let cal = Calendar.current
        let day = cal.isDate(date, inSameDayAs: now) ? "" : "\(cal.component(.month, from: date))/\(cal.component(.day, from: date)) "
        return model.copy("\(day)\(clock) 重置", "Resets \(day)\(clock)", "Reset \(day)\(clock)")
    }
}

struct AccountRow: View {
    @ObservedObject var model: AppModel
    let account: AccountProfile
    let now: Date
    let onSwitch: (UUID) -> Void
    let openForm: (AccountForm) -> Void
    @ViewState private var expanded = false
    @ViewState private var targeted = false

    private var active: Bool { model.activeIdentityConfirmed && account.id == model.activeAccountID }
    private var needsLogin: Bool { model.reauthenticationRequiredIDs.contains(account.id) }
    private var index: Int { model.accounts.firstIndex(where: { $0.id == account.id }) ?? 0 }
    private var name: String { model.profileLabel(account) }

    var body: some View {
        VStack(spacing: 12) {
            HStack(spacing: 10) {
                ProfileSymbol(api: account.isAPIProfile, active: active)
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 7) {
                        Text(verbatim: name).font(.system(size: 14, weight: .semibold))
                            .lineLimit(1).truncationMode(.middle).help(name)
                        Text(model.plan(account)).font(.system(size: 10.5, weight: .medium))
                            .foregroundStyle(AsterStyle.muted).padding(.horizontal, 6).padding(.vertical, 2)
                            .background(Color.white.opacity(0.075), in: RoundedRectangle(cornerRadius: 5))
                    }
                    detail
                }
                Spacer(minLength: 3)
                if needsLogin && !active {
                    Button(model.copy("重新登录", "Sign in again", "Accedi di nuovo")) {
                        openForm(.renew(account.id))
                    }
                    .buttonStyle(AsterButton(.secondary))
                } else if active {
                    Label(model.text("active"), systemImage: "checkmark")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(AsterStyle.mint).padding(.horizontal, 8)
                } else {
                    Button(model.copy("切换", "Switch", "Cambia")) { onSwitch(account.id) }
                        .buttonStyle(AsterButton(.secondary))
                        .accessibilityLabel(model.copy("切换到 ", "Switch to ", "Passa a ") + name)
                }
                AsterIconButton(symbol: expanded ? "chevron.up" : "ellipsis",
                                title: name + " · " + model.copy("更多操作", "More options", "Altre azioni")) {
                    expanded.toggle()
                }
                Button(role: .destructive) {
                    model.dismissError()
                    openForm(.remove(AccountRemoval(profile: account, activeID: model.activeAccountID)))
                } label: {
                    Label(model.copy("删除", "Delete", "Elimina"), systemImage: "trash")
                }
                .buttonStyle(AsterButton(.danger))
                .fixedSize()
                .accessibilityLabel(model.copy("删除", "Delete ", "Elimina ") + name)
                .accessibilityHint(model.copy("打开删除确认页", "Review before deleting", "Conferma prima di eliminare"))
                .help(model.copy("从 Aster 删除", "Delete from Aster", "Elimina da Aster"))
            }
            if !account.isAPIProfile {
                AccountQuotas(model: model, profile: account, now: now)
            }
            if expanded {
                Divider().overlay(Color.white.opacity(0.08))
                actions
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 13)
        .asterGlass(15, accent: targeted ? AsterStyle.violet : active ? AsterStyle.blue : nil)
        .dropDestination(for: String.self) { items, _ in
            guard !model.isMutating, !model.reviewingSwitch, let raw = items.first, let id = UUID(uuidString: raw),
                  id != account.id, model.accounts.contains(where: { $0.id == id }) else { return false }
            Task { await model.moveAccount(id: id, to: account.id) }
            return true
        } isTargeted: { targeted = $0 }
    }

    @ViewBuilder private var detail: some View {
        if needsLogin {
            Text(active ? model.copy("请在 Codex 重新登录，再登记当前账号", "Sign in to Codex and register your login again", "Accedi a Codex e registra di nuovo l’account")
                 : model.copy("登录已失效，自动刷新已暂停", "Sign-in expired. Automatic refresh paused.", "Accesso scaduto. Aggiornamento sospeso."))
                .font(.system(size: 11.5)).foregroundStyle(AsterStyle.warm).lineLimit(1)
        } else if account.isAPIProfile {
            let service = account.isCustomAPI ? model.copy("自定义 API", "Custom API", "API personalizzata") : "MiaoAPI"
            let endpoint = account.apiEndpoint ?? service
            let detail = model.privateLabels ? service : endpoint + (account.apiModel.map { "  ·  " + $0 } ?? "")
            Text(verbatim: detail)
                .font(.system(size: 11.5)).foregroundStyle(AsterStyle.muted).lineLimit(1).help(detail)
        } else {
            let presentation = SubscriptionPresentation(state: model.subscriptionStates[account.id] ?? .idle,
                                                        historical: model.subscriptionSnapshots[account.id])
            let until = presentation.primaryText(at: now, language: model.settings.language, formatDay: calendarDay)
            let count = model.usageStates[account.id]?.displayedUsage?.resetCreditsRemaining
            let extra = count.map { "    ·    " + model.text("reset_credits") + " \($0)" } ?? ""
            Text(until + extra)
                .font(.system(size: 11.5).monospacedDigit()).lineLimit(1).minimumScaleFactor(0.85)
                .foregroundStyle(presentation.needsUpdate(at: now) ? AsterStyle.warm : AsterStyle.muted)
                .help(model.privateLabels ? until : presentation.detailText(at: now, language: model.settings.language,
                     formatDay: calendarDay, formatTimestamp: { $0.formatted(date: .numeric, time: .shortened) }))
        }
    }

    private func calendarDay(_ date: Date) -> String {
        date.formatted(Date.ISO8601FormatStyle(timeZone: .current).year().month().day())
    }

    private var actions: some View {
        HStack(spacing: 8) {
            Image(systemName: "line.3.horizontal")
                .foregroundStyle(AsterStyle.muted).frame(width: 24, height: 30)
                .contentShape(Rectangle()).draggable(account.id.uuidString)
                .help(model.text("drag_to_reorder"))
            AsterIconButton(symbol: "arrow.up", title: model.copy("上移", "Move up", "Sposta su")) { move(-1) }
                .disabled(index == 0)
            AsterIconButton(symbol: "arrow.down", title: model.copy("下移", "Move down", "Sposta giù")) { move(1) }
                .disabled(index + 1 >= model.accounts.count)
            Spacer()
            if account.isCustomAPI {
                Button { openForm(.api(account.id)) } label: {
                    Label(model.copy("编辑 API", "Edit API", "Modifica API"), systemImage: "pencil")
                }
                .buttonStyle(AsterButton(.subtle))
                .disabled(account.id == model.activeAccountID)
                .help(model.copy("切换到其他账号后可更改地址和密钥。", "Switch away before editing the URL and key.",
                                 "Cambia account prima di modificare l’URL e la chiave."))
            } else {
                Button { openForm(.edit(account.id)) } label: {
                    Label(model.text("edit_account_note"), systemImage: "pencil")
                }
                .buttonStyle(AsterButton(.subtle))
            }
        }
    }

    private func move(_ offset: Int) {
        guard model.accounts.indices.contains(index + offset) else { return }
        let destination = model.accounts[index + offset].id
        Task { await model.moveAccount(id: account.id, to: destination) }
    }
}
