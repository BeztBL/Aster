<p align="center">
  <img src="assets/app.png" width="76" height="76" alt="">
</p>

<h1 align="center">Aster</h1>

<p align="center">
  <strong>Track AI coding usage, compare subscription fees with API costs, and switch Codex accounts.</strong><br>
  macOS · Windows · Linux
</p>

<p align="center">
  <strong>English</strong> · <a href="https://github.com/BeztBL/Aster/blob/main/README.zh-CN.md">简体中文</a>
  &nbsp; | &nbsp; <a href="#install"><strong>Download</strong></a>
  &nbsp; · &nbsp; <a href="https://github.com/BeztBL/Aster/blob/main/docs/installation.md">Installation</a>
  &nbsp; · &nbsp; <a href="https://github.com/BeztBL/Aster/blob/main/docs/usage.md">User guide</a>
</p>

Aster reads the usage records already on your computer. **You can open the dashboard without adding an account.** See which models and sessions use the most tokens and what the same usage would cost at API rates.

![Aster dashboard showing token usage over time, estimated API costs, and a breakdown by model](assets/preview.png)

*Sample data. The $29.97 shown for 13.54 million tokens is an estimate. Check your provider’s invoice for actual charges.*

## What you can do

- **See six sources in one place.** Aster reads local logs from Codex, Claude Code, Gemini CLI, Antigravity and DeepSeek Harness. Import an xAI billing CSV for the sixth source.
- **Compare plans.** Enter your monthly fee to compare it with the estimated API cost of that month’s usage. Adjust a single month if your plan changed.
- **Manage Codex accounts.** Check remaining quotas and switch between subscriptions and custom API endpoints. Filtering past usage leaves your active account unchanged.
- **Check quota freshness.** Opening the dashboard checks the active subscription. The account list checks each subscription’s five-hour and weekly limits independently. Failed reads are marked and expired percentages are hidden. Custom API profiles are excluded.
- **Investigate a spike.** Pick a time range, then narrow the view by model, conversation or Codex account. Usage records stay on your device.

<p align="center">
  <img src="assets/compact.png" width="39%" alt="Compact window showing recent activity and subscription comparisons">
  &nbsp;&nbsp;
  <img src="assets/codex-accounts.png" width="39%" alt="Codex account picker with remaining quotas and example API profiles">
</p>
<p align="center"><sub>Compact dashboard and account picker with sample accounts.</sub></p>

<a id="install"></a>

## Download Aster

| Platform | Latest release | Run after extracting |
| --- | --- | --- |
| macOS 14+ · Intel and Apple Silicon | [Aster Universal](https://github.com/BeztBL/Aster/releases/latest/download/Aster-macOS-Universal.zip) | `Install_Aster.command` |
| Windows 10 / 11 | [Aster for Windows](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Windows.zip) | `Install_AIUsageHub_Windows.bat` |
| Linux · x86_64 and ARM64 | [Aster for Linux](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Linux.tar.gz) | `sh install.sh` |
| macOS 13+ · Dashboard only | [AI Usage Hub Universal](https://github.com/BeztBL/Aster/releases/latest/download/AIUsageHub-macOS-Universal.zip) | `Install_AIUsageHub.command` |

On macOS 14 or later, choose **Aster** for account switching. Both Mac builds are locally signed and have not been notarized by Apple. Quit any previous version before upgrading. Your existing AI Usage Hub ledger is reused.

The dashboard requires Python 3.9+. For Windows and Linux, use Python 3.11+ or install `tomli` on 3.9–3.10 to edit existing Codex settings. Browser sign-in and quota refresh require an available Codex CLI.

[Installation and troubleshooting](https://github.com/BeztBL/Aster/blob/main/docs/installation.md) · [SHA-256 checksums](https://github.com/BeztBL/Aster/releases/latest/download/SHA256SUMS.txt) · [Release notes](https://github.com/BeztBL/Aster/releases/latest)

## Your first comparison

1. Open the full dashboard and choose **Preferences → Subscriptions**.
2. Check the billing month and enter your actual monthly fee in USD.
3. Compare **Value / fee** and **Payoff**. For Codex, only usage attributed to subscription accounts counts, including inferred matches. Custom API and unattributed usage are excluded.

Aster fetches public pricing from OpenRouter by default. Login and quota checks contact account services. Saved credentials and recovery files are stored locally, so keep your data directory private. [Read about privacy and storage](SECURITY.md).

[User guide](https://github.com/BeztBL/Aster/blob/main/docs/usage.md) · [Account switching checks](https://github.com/BeztBL/Aster/blob/main/docs/account-checks.md) · [How Aster works](https://github.com/BeztBL/Aster/blob/main/docs/architecture.md) · [Contributing](https://github.com/BeztBL/Aster/blob/main/CONTRIBUTING.md) · [MIT license](LICENSE)
