<p align="center">
  <img src="assets/app.png" width="72" height="72" alt="">
</p>

<h1 align="center">Aster 2.0.1</h1>

<p align="center"><strong>Track AI coding usage, estimate API costs and manage Codex accounts and quotas on your desktop.</strong></p>

<p align="center">
  <strong>English</strong> · <a href="https://github.com/BeztBL/Aster/blob/main/README.zh-CN.md">简体中文</a> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/releases/latest">Release notes</a> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/blob/main/docs/installation.md">Installation</a> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/blob/main/docs/usage.md">User guide</a>
</p>

<p align="center">
  <strong>Download</strong> &nbsp;
  <a href="https://github.com/BeztBL/Aster/releases/latest/download/Aster-macOS-Universal.zip">macOS</a> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/releases/latest/download/Aster-Windows.zip">Windows</a> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/releases/latest/download/Aster-Linux.tar.gz">Linux</a> &nbsp; · &nbsp;
  <a href="#install">Requirements</a>
</p>

![Aster with a token usage chart and estimated API cost on the left, Pro100 quotas and usage by tool on the right.](docs/images/v2/dashboard.en.jpg)

<p align="center"><sub>Sample data. The $39.42 API value for 2.42 million tokens is an estimate. Check your invoice for actual charges.</sub></p>

## Find the session behind a spike

**No sign-in is needed to view usage.** Aster reads local Codex, Claude Code, Gemini CLI, Antigravity and DeepSeek Harness records. You can also import an xAI billing CSV. Pick a time range and filter by model, conversation or account. Filtering history leaves your active login unchanged.

On Windows and Linux, Aster requests a compact window for quick quota checks in supported browsers. Expand it to see trends, your current account and usage by tool side by side. The dashboard scales to fill more of a large screen. On macOS, use the native menu bar panel.

## Check quota before switching

Open the account picker to compare plans and remaining five-hour and weekly quotas. Each subscription refreshes independently. Aster shows the last successful read and hides expired values. Custom API profiles use a URL and key and are excluded from subscription checks.

Use the trash button in **Manage accounts** to remove a saved login or API profile from this device. Aster asks before restoring settings for an active API. [What removal changes](docs/usage.md#remove-an-account-or-api-profile)

If Codex rejects a sign-in, Aster hides that account’s old quotas and shows **Sign in again**. Other accounts keep refreshing. A network timeout triggers an automatic retry.

<p align="center">
  <img src="docs/images/v2/compact.en.jpg" width="47%" alt="Compact dashboard with account quotas">
  &nbsp;
  <img src="docs/images/v2/accounts.en.jpg" width="47%" alt="Sample Codex accounts with plans and reset times">
</p>

<a id="install"></a>

## Download Aster 2.0.1

| Platform | Latest release | Run after extracting |
| --- | --- | --- |
| macOS 14+ · Intel and Apple Silicon | [Aster Universal](https://github.com/BeztBL/Aster/releases/latest/download/Aster-macOS-Universal.zip) | `Install_Aster.command` |
| Windows 10 / 11 | [Aster for Windows](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Windows.zip) | `Install_AIUsageHub_Windows.bat` |
| Linux · x86_64 and ARM64 | [Aster for Linux](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Linux.tar.gz) | `sh install.sh` |
| macOS 13+ · Dashboard only | [AI Usage Hub Universal](https://github.com/BeztBL/Aster/releases/latest/download/AIUsageHub-macOS-Universal.zip) | `Install_AIUsageHub.command` |

Both Mac builds are locally signed and have not been notarized by Apple. Quit any previous version before upgrading. Your existing AI Usage Hub ledger is reused.

The dashboard requires Python 3.9+. For Windows and Linux, use Python 3.11+ or install `tomli` on 3.9–3.10 to edit existing Codex settings. Browser sign-in and quota refresh require an available Codex CLI.

Save your work and verify the destination before switching. Windows offers **Switch and restart** when it detects the supported Codex desktop app and optional `pywin32`. Follow the confirmation dialog if a manual restart is needed.

[Installation and troubleshooting](https://github.com/BeztBL/Aster/blob/main/docs/installation.md) · [SHA-256 checksums](https://github.com/BeztBL/Aster/releases/latest/download/SHA256SUMS.txt) · [Release notes](https://github.com/BeztBL/Aster/releases/latest)

## Your first comparison

1. Open the full dashboard and choose **Preferences → Subscriptions**.
2. Check the billing month and enter your actual monthly fee in USD.
3. Compare **Value / fee** and **Payoff**. For Codex, only usage attributed to subscription accounts counts, including inferred matches. Custom API and unattributed usage are excluded.

Aster fetches public pricing from OpenRouter by default. Login and quota checks contact account services. Saved credentials and recovery files are stored locally, so keep your data directory private. [Read about privacy and storage](SECURITY.md).

[User guide](https://github.com/BeztBL/Aster/blob/main/docs/usage.md) · [Account switching checks](https://github.com/BeztBL/Aster/blob/main/docs/account-checks.md) · [How Aster works](https://github.com/BeztBL/Aster/blob/main/docs/architecture.md) · [Contributing](https://github.com/BeztBL/Aster/blob/main/CONTRIBUTING.md) · [MIT license](LICENSE)
