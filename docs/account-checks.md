[Aster](../README.md) · [User guide](usage.md) · [简体中文](account-checks.zh-CN.md)

# Codex account switching checks

These seven scenarios cover filters, cancellation, failed writes, attribution, switching after sign-out, plan labels and configuration changes. They use sample data or temporary directories and require no live sign-in. Historical checks link to the version they describe.

## 1. Does filtering history change the active account?

**Try it.** Subscription A is active, but the latest usage came from API profile B. In the compact window, choose **All apps**, then **Latest Codex**. Refresh and select **All sources**.

**Expected.** The dashboard shows B's usage while the active marker stays on A. Returning to all accounts brings the five-minute count from 99 back to 248 tokens.

The [dashboard test](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/dashboard_smoke.cjs#L122-L149) checks labels, selection and counts using sample data. It does not inspect credential files.

## 2. Does canceling a switch change any files?

**Try it.** The shared Windows and Linux desktop test starts with a sample configuration and login file. Choose the test API, review the address and cancel. Select it again, confirm the switch, then choose **Restore original settings**.

**Expected.** After cancellation, both `config.toml` and `auth.json` match their original bytes. After confirmation, the configuration contains the test API address and the login file stays intact. Restoring the settings returns both files to their original state.

[File comparison](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/desktop_smoke.cjs#L30-L55) · [Cancel and confirm](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/desktop_smoke.cjs#L110-L121) · [Restore settings](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/desktop_smoke.cjs#L178-L182)

A [separate macOS UI test](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/macos/AccountWindows.swift#L58-L68) checks the active account before confirmation and verifies that confirming twice triggers a single switch. It does not compare files after cancellation.

## 3. What if a write fails halfway through a switch?

**Try it.** Switch from a custom API to a subscription. Simulate a full disk when writing the account registry. The test injects the error at this step without filling the disk.

**Expected.** The switch returns a storage error. The configuration, credentials, registry and activation record all match their original bytes.

The [Windows and Linux test](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/test_desktop_accounts.py#L199-L215) checks this specific write failure. The [macOS test](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/macos/AccountLifecycle.swift#L82-L99) checks recovery of the previous credentials when the target identity fails verification.

## 4. What happens to usage when the account changes mid-conversation?

**Try it.** Create three 10-token events in one sample conversation. Start on subscription A and switch to B after the first event. The last event identifies B explicitly.

**Expected.** A receives 10 tokens and B receives 20. The total stays at 30 tokens and the conversation count stays at one.

The [attribution test](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/test_codex_attribution.py#L256-L266) also checks that 20 tokens are marked as inferred. Real logs may lack account information. Check the evidence in **Activity** to see how Aster assigned a record.

## 5. Can I switch after Codex signs out?

**Try it.** Start with a saved test subscription and review a switch to a second profile. Remove the simulated login file before confirming. Repeat with an empty sign-out record, then with a different login or a manually entered API key.

**Expected.** The first two cases allow the confirmed switch and preserve the saved source profile. A different login or a manual key interrupts the switch and stays intact.

[macOS lifecycle](https://github.com/BeztBL/Aster/blob/v1.9.3/tests/macos/AccountLifecycle.swift) · [Windows and Linux](https://github.com/BeztBL/Aster/blob/v1.9.3/tests/test_desktop_accounts.py)

## 6. Can plans and quotas refresh independently?

Use sample subscriptions with `prolite` and `plus`, then time out one plan lookup. Expect distinct Pro100 and Plus labels and retain successfully read limits. API profiles should have no subscription meters. [Quota and timeout tests](../tests/test_desktop_codex.py) · [Native UI tests](../tests/macos/AccountWindows.swift)

## 7. Can I switch after editing unrelated settings?

Insert `notify` after Aster’s marker and convert the sample file to Windows line endings. The switch should preserve the setting. Changing the managed endpoint, key or model instead should stop the switch and preserve the files. [Configuration tests](../tests/test_desktop_accounts.py) · [Windows restart tests](../tests/test_windows_restart.py)

## 8. Can a single subscription recover from a revoked sign-in?

Return `401 token_invalidated` for one test account and valid quota data for another. Check that the rejected row hides old percentages and shows **Sign in again**. Repeated checks should skip the revoked login while the other timestamp advances. Signing in as a different account must leave the original profile intact. Signing in as the same account should restore updates while preserving its note, position and the active selection. Simulate a network timeout separately to check automatic retries. [Mac checks](../tests/macos/QuotaRefresh.swift) · [Windows and Linux checks](../tests/test_desktop_codex.py)

## Run the checks locally

Run these commands from the repository root. The desktop and dashboard tests need Node.js, Playwright and Chromium. Set `CHROME_PATH` to use an existing browser. See [Contributing](../CONTRIBUTING.md#aster-account-changes) for the native macOS checks.

```sh
python3 -m unittest discover -s tests -p 'test_desktop*.py'
python3 -m unittest discover -s tests -p 'test_windows*.py'
python3 -m unittest discover -s tests -p 'test_codex_attribution.py'
node tests/desktop_smoke.cjs
node tests/dashboard_smoke.cjs
```
