import Foundation

// The same ordered handoff and bounded restoration run on both platforms.

public protocol DesktopControlling: Sendable {
    func closeDesktop() async throws
    func reopenDesktop() async throws
}

public protocol CodexIdentityReading: Sendable {
    func readIdentity(profileHome: URL) async throws -> AccountIdentity
}

/// A stage starts when the callback runs. Completion is reported by the async result.
/// Only stage names reach the UI, never credentials, account identifiers or paths.
public typealias SwitchProgress = @MainActor @Sendable (SwitchStage) -> Void

public protocol SwitchServicing: Sendable {
    func switchAccount(to targetID: UUID, progress: SwitchProgress?) async throws
}

public struct SwitchService: SwitchServicing {
    public let desktop: any DesktopControlling
    public let store: any AccountStoring
    public let codex: any CodexIdentityReading

    public init(desktop: any DesktopControlling, store: any AccountStoring, codex: any CodexIdentityReading) {
        self.desktop = desktop; self.store = store; self.codex = codex
    }

    public func switchAccount(to targetID: UUID, progress: SwitchProgress? = nil) async throws {
        let target: AccountProfile
        let originalProfile: AccountProfile?
        do {
            target = try await store.profile(id: targetID)
        } catch {
            throw OperationError.stage(.activateTargetCredential, error)
        }

        do {
            let registry = try await store.loadRegistry()
            if let activeID = registry.activeAccountID {
                guard let profile = registry.accounts.first(where: { $0.id == activeID }) else {
                    throw AccountStoreError.activeProfileMissing
                }
                originalProfile = profile
            } else {
                guard await !store.activeCredentialExists() else {
                    throw AccountStoreError.activeProfileMissing
                }
                originalProfile = nil
            }
        } catch {
            throw OperationError.stage(.saveCurrentCredential, error)
        }

        #if os(macOS)
        if !target.isAPIProfile, originalProfile?.isAPIProfile != true, let store = store as? AccountStore {
            do { try await store.validateSubscriptionRoute() }
            catch { throw OperationError.stage(.activateTargetCredential, error) }
        }
        #endif

        await progress?(.closeDesktop)
        do {
            try await desktop.closeDesktop()
        } catch {
            throw OperationError.stage(.closeDesktop, error)
        }

        #if os(macOS)
        if target.isAPIProfile || originalProfile?.isAPIProfile == true, let store = store as? AccountStore {
            try await switchProvider(to: targetID, store: store, progress: progress)
            return
        }
        #endif

        do {
            try await switchSubscription(to: target, originalProfile: originalProfile, progress: progress)
        } catch {
            // On validation/commit failure the original login is still in place
            // or has been restored. Do not leave a closed desktop behind.
            if let failure = error as? OperationError, failure.messageKey != "restore_failed" {
                await progress?(.reopenDesktop)
                do { try await desktop.reopenDesktop() }
                catch { throw OperationError.stage(.reopenDesktop, error) }
            }
            throw error
        }
        await progress?(.reopenDesktop)
        do { try await desktop.reopenDesktop() }
        catch { throw OperationError.stage(.reopenDesktop, error) }
    }

    private func switchSubscription(to target: AccountProfile, originalProfile: AccountProfile?,
                                    progress: SwitchProgress?) async throws {
        let targetID = target.id
        let originalActiveID = originalProfile?.id
        await progress?(.saveCurrentCredential)
        do {
            if let originalProfile {
                let identity = try await codex.readIdentity(profileHome: await store.activeCodexHome())
                guard identity.matches(originalProfile) else {
                    throw AccountStoreError.activeCredentialMismatch
                }
                try await store.saveCurrentCredential()
            } else if await store.activeCredentialExists() {
                throw AccountStoreError.activeCredentialMismatch
            }
        } catch {
            throw OperationError.stage(.saveCurrentCredential, error)
        }

        await progress?(.activateTargetCredential)
        do {
            #if os(macOS)
            // Codex can flush configuration edits while it is shutting down.
            if let store = store as? AccountStore { try await store.validateSubscriptionRoute() }
            #endif
            try await store.activateTargetCredential(id: targetID)
        } catch {
            throw OperationError.stage(.activateTargetCredential, error)
        }

        await progress?(.verifyTargetIdentity)
        do {
            let identity = try await codex.readIdentity(profileHome: await store.activeCodexHome())
            guard identity.matches(target) else {
                throw CodexClientError.identityUnavailable
            }
        } catch {
            await progress?(.restorePreviousCredential)
            throw await restoringOriginalCredential(
                originalActiveID: originalActiveID,
                failedStage: .verifyTargetIdentity,
                originalError: error
            )
        }

        await progress?(.commitActiveAccountID)
        do {
            try await store.commitActiveAccountID(targetID)
        } catch {
            await progress?(.restorePreviousCredential)
            throw await restoringOriginalCredential(
                originalActiveID: originalActiveID,
                failedStage: .commitActiveAccountID,
                originalError: error
            )
        }
    }

    #if os(macOS)
    private func switchProvider(to id: UUID, store: AccountStore, progress: SwitchProgress?) async throws {
        await progress?(.activateTargetCredential)
        do {
            try await store.switchAPIProfile(to: id)
        } catch {
            await progress?(.reopenDesktop)
            try? await desktop.reopenDesktop()
            throw OperationError.stage(.activateTargetCredential, error)
        }
        await progress?(.reopenDesktop)
        do {
            try await desktop.reopenDesktop()
        } catch {
            throw OperationError.stage(.reopenDesktop, error)
        }
    }
    #endif

    private func restoringOriginalCredential(
        originalActiveID: UUID?,
        failedStage: SwitchStage,
        originalError: any Error
    ) async -> OperationError {
        do {
            if let originalActiveID {
                try await store.restoreActiveCredential(id: originalActiveID)
            } else {
                try await store.clearActiveCredential()
            }
            return OperationError.stage(failedStage, originalError)
        } catch let restorationError {
            return OperationError(
                stage: failedStage,
                titleKey: "switch_failed",
                messageKey: "restore_failed",
                message: """
                \(originalError.localizedDescription) Restoring the previous credential also failed: \
                \(restorationError.localizedDescription)
                """,
                underlyingDescription: """
                \(String(describing: originalError)); restoration: \
                \(String(describing: restorationError))
                """
            )
        }
    }
}
