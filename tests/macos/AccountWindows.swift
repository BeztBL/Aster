import AppKit
import SwiftUI
import SwitcherCore

/// Render the actual native screens against invented profiles in an isolated
/// app bundle. The fixture has no desktop, network or browser login client.
@main @MainActor
private enum AccountWindows {
    enum Failure: Error { case render, behavior }
    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        app.appearance = NSAppearance(named: .darkAqua)
        Task {
            do {
                try await verify()
                print("PASS  Account screens, privacy, explicit confirmation, duplicate suppression and simulated switch")
                exit(0)
            } catch {
                print("FAIL", type(of: error), error)
                exit(1)
            }
        }
        app.run()
    }

    static func verify() async throws {
        let folder = URL(fileURLWithPath: CommandLine.arguments[1])
        let model = try await AccountFixture.make(in: folder)
        let personal = model.accounts[0]
        guard model.profileLabel(personal) == "Personal", model.plan(personal) == "Plus",
              model.plan(model.accounts[1]) == "Pro100",
              AccountLabels.plan("Pro") == "Pro", AccountLabels.plan("proMax") == "Pro Max",
              AccountLabels.plan(" Pro_Lite ") == "Pro100", AccountLabels.plan("unknown").isEmpty
        else { throw Failure.behavior }
        let first = model.activeAccountID
        let review = SwitchReview(model: model, target: personal)
        let api = SwitchReview(model: model, target: model.accounts[3])
        let width: CGFloat = 610
        func list(_ page: AccountWindow.Page) -> AccountWindow {
            AccountWindow(model: model, onSwitch: { _ in preconditionFailure() }, page: page)
        }
        func dialog(_ request: SwitchReview) -> SwitchWindow {
            SwitchWindow(model: model, review: request, accept: { preconditionFailure() }, close: {})
        }
        try await snapshot("manage", width, 770, list(.list))
        try await snapshot("settings", width, 714, list(.settings))
        try await snapshot("add", width, 525, list(.form(.add)))
        try await snapshot("renew", 528, 390, list(.form(.renew(personal.id))))
        let keyForm = ManageAccountsView(model: model, form: .add, onDone: {}, editingKey: true)
        try await snapshot("keyForm", width, 655, AsterSurface(clarity: model.clarity) {
            keyForm.padding(22)
            Spacer()
        })
        try await snapshot("edit", width, 440, list(.form(.edit(personal.id))))
        let removePersonal = AccountRemoval(profile: personal, activeID: first)
        let removeCurrent = AccountRemoval(profile: model.accounts[1], activeID: first)
        let removeAPI = AccountRemoval(profile: model.accounts[3], activeID: first)
        let staleAPI = AccountRemoval(profile: model.accounts[3], activeID: model.accounts[3].id)
        guard !removePersonal.current, removeCurrent.current, !removeCurrent.restoresAPI,
              !removeAPI.restoresAPI, staleAPI.restoresAPI, !staleAPI.stillMatches(model),
              !(await staleAPI.confirm(model)), model.accounts.count == 7 else { throw Failure.behavior }
        try await snapshot("remove", width, 440, list(.form(.remove(removePersonal))))
        try await snapshot("removeCurrent", 528, 390, list(.form(.remove(removeCurrent))))
        try await snapshot("removeAPI", width, 440, list(.form(.remove(removeAPI))))
        try await snapshot("review", 522, 383, dialog(review))
        try await snapshot("provider", 522, 383, dialog(api))
        model.privateLabels = true
        guard !model.profileLabel(personal).contains("Personal"), model.plan(personal) != "Plus",
              model.plan(model.accounts[1]) != "Pro100" else { throw Failure.behavior }
        try await snapshot("private", 522, 383, dialog(review))
        model.privateLabels = false
        guard review.phase == .review, model.activeAccountID == first else { throw Failure.behavior }
        var count = 0
        review.confirm(model: model) { count += 1 }
        review.confirm(model: model) { count += 1 }
        for _ in 0..<150 where review.phase != .working(.closeDesktop) {
            try await Task.sleep(for: .milliseconds(10))
        }
        guard review.phase == .working(.closeDesktop) else { throw Failure.behavior }
        try await snapshot("progress", 522, 383, dialog(review))
        for _ in 0..<300 where review.working { try await Task.sleep(for: .milliseconds(10)) }
        guard review.phase == .complete, count == 1, model.activeAccountID == personal.id else { throw Failure.behavior }
        try await snapshot("complete", 522, 383, dialog(review))
        guard !(await removePersonal.confirm(model)), model.accounts.count == 7 else { throw Failure.behavior }
        try await snapshot("removeChanged", width, 440, list(.form(.remove(removePersonal))))
        // The API review still refers to the previous active account. Reject the stale request.
        api.confirm(model: model) { count += 1 }
        guard api.phase == .failed(nil), count == 2, model.activeAccountID == personal.id else { throw Failure.behavior }
        try await snapshot("changed", 522, 383, dialog(api))

        // If the currently signed-in GPT account expires and Codex removes auth.json before or during review,
        // confirming a switch to another account must still complete instead of deadlocking.
        let studio = model.accounts[1]
        let expiredReview = SwitchReview(model: model, target: studio)
        try FileManager.default.removeItem(at: folder.appendingPathComponent("active/auth.json"))
        expiredReview.confirm(model: model) { count += 1 }
        for _ in 0..<300 where expiredReview.working { try await Task.sleep(for: .milliseconds(10)) }
        guard expiredReview.phase == .complete, count == 3, model.activeAccountID == studio.id,
              model.activeIdentityConfirmed else { throw Failure.behavior }
        // Switch back to Personal so subsequent assertions observe the same active account.
        let backReview = SwitchReview(model: model, target: personal)
        backReview.confirm(model: model) { count += 1 }
        for _ in 0..<300 where backReview.working { try await Task.sleep(for: .milliseconds(10)) }
        guard backReview.phase == .complete, count == 4, model.activeAccountID == personal.id else { throw Failure.behavior }
        let legacy = model.accounts.filter(\.isAPIProfile)
        guard legacy.count == 4, legacy.allSatisfy({ !$0.isCustomAPI && $0.apiEndpoint != nil }) else { throw Failure.behavior }
        // Custom entries never borrow a prior destination's key or the legacy preset settings.
        let countBefore = model.accounts.count
        let activeBefore = model.activeAccountID
        let alias = "研究工作室"
        let sample = "https://api.example.org/gateway/v1"
        let key = "sample-synthetic-profile-key"
        for bad in ["", "missing-scheme", "https:///v1", "http://api.example.org/v1", "file:///tmp/file",
                    "https://name:password@example.org", "https://example.org:99999", sample + "?secret=1",
                    sample + "#fragment", sample + "/chat/completions", sample + "/%2E%2E/x", sample + "/sk-secret"] {
            do {
                try await model.saveCustomAPI(id: nil, name: alias, baseURL: bad, token: key, modelID: "")
                throw Failure.behavior
            } catch CustomAPIError.invalidURL {}
        }
        try await model.saveCustomAPI(id: nil, name: alias, baseURL: sample + "/responses/", token: key, modelID: "studio-v2")
        guard let custom = model.accounts.last, custom.isCustomAPI, custom.apiEndpoint == sample, custom.apiModel == "studio-v2",
              model.profileLabel(custom) == alias, model.activeAccountID == activeBefore,
              model.accounts.count == countBefore + 1 else { throw Failure.behavior }
        try await snapshot("customEdit", width, 590, list(.form(.api(custom.id))))
        let draft = SwitchReview(model: model, target: custom)
        try await snapshot("customReview", 522, 383, dialog(draft))
        try await model.saveCustomAPI(id: custom.id, name: "", baseURL: sample, token: "", modelID: "")
        draft.confirm(model: model) { count += 1 }
        guard draft.phase == .failed(nil), count == 5, model.activeAccountID == activeBefore,
              let edited = model.accounts.last, model.profileLabel(edited) == "Custom API" else { throw Failure.behavior }
        let customRemoval = AccountRemoval(profile: edited, activeID: model.activeAccountID)
        guard !customRemoval.restoresAPI, await customRemoval.confirm(model),
              model.accounts.count == countBefore, model.activeAccountID == activeBefore else { throw Failure.behavior }
        let isolated = AccountStore(baseURL: folder.appendingPathComponent("Accounts"),
                                    activeHomeURL: folder.appendingPathComponent("active"))
        let saved = try await isolated.loadRegistry()
        guard model.accounts.filter(\.isAPIProfile) == legacy,
              saved.accounts.filter(\.isAPIProfile) == legacy else { throw Failure.behavior }
        for profile in legacy {
            let key = await isolated.profileHome(id: profile.id).appendingPathComponent("api-key")
            guard let provider = profile.apiProvider, try Data(contentsOf: key) == Data("fixture-\(provider)".utf8)
            else { throw Failure.behavior }
        }
        print("PASS  Existing API profiles and keys unchanged after custom profile edits")
        print("PASS  Custom API URL validation, save, edit, stale confirmation rejection and removal")
        await model.setLanguage(.english)
        try await snapshot("english", 522, 383, dialog(SwitchReview(model: model, target: model.accounts[2])))
        await model.setLanguage(.italian)
        try await snapshot("italian", 528, 530, list(.list))

        // Confirm through the same native review used by the visible delete action.
        // The active login is synthetic and lives under the fixture folder.
        await model.waitForWeeklyUsageRefresh()
        let activeURL = folder.appendingPathComponent("active/auth.json")
        let liveLogin = try Data(contentsOf: activeURL)
        guard let active = model.accounts.first(where: { $0.id == model.activeAccountID }),
              active.id == personal.id else { throw Failure.behavior }
        let deletion = AccountRemoval(profile: active, activeID: model.activeAccountID)
        guard deletion.current, !deletion.restoresAPI, await deletion.confirm(model) else { throw Failure.behavior }
        await model.waitForWeeklyUsageRefresh()
        guard !model.accounts.contains(where: { $0.id == personal.id }), !deletion.stillMatches(model),
              !(await deletion.confirm(model)), try Data(contentsOf: activeURL) == liveLogin else { throw Failure.behavior }
        print("PASS  Native removal review rejects stale identities, deletes saved profiles and preserves the active Codex session")
    }

    static func snapshot<V: View>(_ file: String, _ width: CGFloat, _ height: CGFloat, _ content: V) async throws {
        let host = NSHostingController(rootView: content)
        host.sizingOptions = []
        let panel = NSWindow(contentViewController: host)
        panel.styleMask = [.borderless]
        panel.appearance = NSAppearance(named: .darkAqua)
        panel.isReleasedWhenClosed = false
        panel.backgroundColor = NSColor(red: 0.04, green: 0.06, blue: 0.12, alpha: 1)
        panel.setContentSize(NSSize(width: width, height: height))
        panel.setFrameOrigin(NSPoint(x: -10000, y: -10000))
        panel.orderBack(nil)
        defer { panel.close() }
        try await Task.sleep(for: .milliseconds(150))
        let view = host.view
        view.layoutSubtreeIfNeeded()
        view.displayIfNeeded()
        guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { throw Failure.render }
        view.cacheDisplay(in: view.bounds, to: bitmap)
        guard let data = bitmap.representation(using: .png, properties: [:]), data.count > 2500 else { throw Failure.render }
        let output = URL(fileURLWithPath: CommandLine.arguments[2]).appendingPathComponent(file + ".png")
        try data.write(to: output)
    }
}
