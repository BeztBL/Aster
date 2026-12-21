import SwitcherCore
import SwiftUI

struct SettingsView: View {
    @ObservedObject var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(model.copy("账号设置", "Account settings", "Impostazioni account"))
                .font(.system(size: 22, weight: .semibold))
            group("settings_general", symbol: "slider.horizontal.3") {
                settingRow("show_menu_bar_percentage") {
                    settingSwitch("show_menu_bar_percentage", isOn: Binding(
                        get: { model.settings.showsMenuBarPercentage },
                        set: { enabled in Task { await model.setShowsMenuBarPercentage(enabled) } }
                    ))
                }
                rowDivider
                settingRow("status_bar_usage_window") {
                    Picker(model.text("status_bar_usage_window"), selection: Binding(
                        get: { model.settings.statusBarUsageWindow },
                        set: { window in Task { await model.setStatusBarUsageWindow(window) } }
                    )) {
                        Text(model.text("five_hour")).tag(StatusBarUsageWindow.fiveHour)
                        Text(model.text("weekly")).tag(StatusBarUsageWindow.weekly)
                    }
                    .labelsHidden()
                    .pickerStyle(.menu)
                    .buttonStyle(.borderless)
                    .foregroundStyle(AsterStyle.blue)
                    .fixedSize()
                }
                rowDivider
                settingRow("show_five_hour_usage") {
                    settingSwitch("show_five_hour_usage", isOn: Binding(
                        get: { model.settings.showsFiveHourUsage },
                        set: { enabled in Task { await model.setShowsFiveHourUsage(enabled) } }
                    ))
                }
                rowDivider
                settingRow("popover_account_rows") {
                    Picker(model.text("popover_account_rows"), selection: Binding(
                        get: { model.settings.popoverAccountRows },
                        set: { rows in Task { await model.setPopoverAccountRows(rows) } }
                    )) {
                        ForEach(PopoverAccountRows.allCases, id: \.self) { rows in
                            Text(rows.rawValue.formatted()).tag(rows)
                        }
                    }
                    .labelsHidden()
                    .pickerStyle(.menu)
                    .buttonStyle(.borderless)
                    .foregroundStyle(AsterStyle.blue)
                    .fixedSize()
                }
                rowDivider
                settingRow("language") {
                    Picker(model.text("language"), selection: Binding(
                        get: { model.settings.language },
                        set: { language in Task { await model.setLanguage(language) } }
                    )) {
                        Text(model.text("system_default")).tag(AppLanguage.system)
                        Text(model.text("english")).tag(AppLanguage.english)
                        Text(model.text("simplified_chinese")).tag(AppLanguage.simplifiedChinese)
                        Text(model.text("italian")).tag(AppLanguage.italian)
                    }
                    .labelsHidden()
                    .pickerStyle(.menu)
                    .buttonStyle(.borderless)
                    .foregroundStyle(AsterStyle.blue)
                    .fixedSize()
                }
            }
            group("settings_automation", symbol: "clock.arrow.circlepath") {
                settingRow("auto_reset") {
                    settingSwitch("auto_reset", isOn: Binding(
                        get: { model.settings.autoResetEnabled },
                        set: { enabled in Task { await model.setAutoResetEnabled(enabled) } }
                    ))
                }
                VStack(alignment: .leading, spacing: 6) {
                    Text(model.copy("所有已保存账号的重置次数将在到期前 10 分钟自动使用。此时需保持 Aster 运行，且 Mac 处于唤醒状态。", model.text("auto_reset_hint"), model.text("auto_reset_hint")))
                        .foregroundStyle(AsterStyle.muted)
                    Button(model.text("open_reset_log")) { model.revealResetExpiryLog() }
                        .buttonStyle(AsterButton(.subtle))
                }
                .modifier(SettingsDetail())

                rowDivider
                settingRow("low_usage_reminder") {
                    Picker(model.text("low_usage_reminder"), selection: Binding(
                        get: { model.settings.lowUsageThreshold },
                        set: { threshold in Task { await model.chooseLowUsageThreshold(threshold) } }
                    )) {
                        Text(model.text("low_usage_off")).tag(nil as Int?)
                        ForEach(AppSettings.lowUsageThresholdRange, id: \.self) { percent in
                            Text("\(percent)%").tag(Optional(percent))
                        }
                    }
                    .labelsHidden()
                    .pickerStyle(.menu)
                    .buttonStyle(.borderless)
                    .foregroundStyle(AsterStyle.blue)
                    .fixedSize()
                }
            }
        }
        .padding(.bottom, 6)
        .font(.system(size: 13))
        .controlSize(.small)
    }

    private var rowDivider: some View {
        Divider().padding(.horizontal, 14)
    }

    private func group<Content: View>(_ key: String, symbol: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Label(model.text(key), systemImage: symbol)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(AsterStyle.blue)
                .padding(.horizontal, 14).padding(.top, 9).padding(.bottom, 2)
            content()
        }
        .padding(6).asterGlass()
    }

    private func settingRow<Control: View>(
        _ key: String, @ViewBuilder control: () -> Control
    ) -> some View {
        HStack(spacing: 12) {
            Text(key == "auto_reset" ? model.copy("到期前自动使用重置次数", model.text(key), model.text(key)) : model.text(key))
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            control()
        }
        .modifier(SettingsRowLayout())
    }

    private func settingSwitch(_ key: String, isOn: Binding<Bool>) -> some View {
        Toggle(model.text(key), isOn: isOn)
            .labelsHidden()
            .toggleStyle(.switch)
            .tint(AsterStyle.mint.opacity(0.8))
            .fixedSize()
    }
}

private struct SettingsRowLayout: ViewModifier {
    func body(content: Content) -> some View {
        content
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .frame(minHeight: 44)
    }
}

private struct SettingsDetail: ViewModifier {
    func body(content: Content) -> some View {
        content
            .font(.system(size: 11))
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 14)
            .padding(.bottom, 10)
    }
}
