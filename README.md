<p align="center">
  <img src="assets/app.png" width="72" height="72" alt="">
</p>

<h1 align="center">Aster 2.2.0</h1>

<p align="center"><strong>See how many tokens a coding task used, estimate its API cost and check your Codex quota.</strong></p>

<p align="center">
  <strong>English</strong> · <a href="https://github.com/BeztBL/Aster/blob/main/README.zh-CN.md">简体中文</a> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/releases/tag/v2.2.0">Release notes</a> &nbsp; · &nbsp;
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

![Aster session tree with a task total, the main session’s own usage and its Codex subagents.](docs/images/v2.2/sessions.en.jpg)

<p align="center"><sub>Sample data · API values are estimates. Check your invoice for actual charges.</sub></p>

## How much did one task use?

Open **Sessions** in the full dashboard and search by name or paste a Codex thread link. The main session includes its subagents at every depth. Expand a task to see what the main session used on its own, then follow individual branches to find the most expensive steps.

Select multiple sessions to combine them. Overlapping branches count once. For a task’s entire history, choose **All time**, clear account and model filters, then choose **View activity** to inspect each call. Aster also links older sessions when local records identify their parents.

**No sign-in is required to view usage.** Aster reads local records from Codex, Claude Code, Gemini CLI, Antigravity and DeepSeek Harness. You can also import an xAI billing CSV.

<details>
<summary>Preview the dashboard with usage trends and quotas</summary>

![Aster dashboard with sample token usage, estimated API value, Pro100 quotas and a breakdown by tool.](docs/images/v2/dashboard.en.jpg)

</details>

## Keep an eye on usage while you work

On macOS, open Aster from the menu bar. On Windows and Linux, supported browsers open a compact panel that expands into a wider layout for trends and account details.

**Windows widget** · In **Preferences → Popover**, enable **Floating window** to keep today’s tokens and your active subscription’s remaining five-hour quota on top. Drag to move it or click to open the dashboard. Enable **Start at sign-in** as well to restore it at login. Both options default to off. The widget requires Python’s Tcl/Tk component.

**Release notifications** · Aster on macOS, Windows and Linux checks GitHub about every six hours while running. Go to **Preferences → System → Updates** to read release notes, check manually or turn off automatic checks. Aster leaves downloads and installation to you.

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

## Download Aster 2.2.0

| Platform | Latest release | Run after extracting |
| --- | --- | --- |
| macOS 14+ · Intel and Apple Silicon | [Aster Universal](https://github.com/BeztBL/Aster/releases/latest/download/Aster-macOS-Universal.zip) | `Install_Aster.command` |
| Windows 10 / 11 | [Aster for Windows](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Windows.zip) | `Install_AIUsageHub_Windows.bat` |
| Linux · x86_64 and ARM64 | [Aster for Linux](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Linux.tar.gz) | `sh install.sh` |
| macOS 13+ · Dashboard only | [AI Usage Hub Universal](https://github.com/BeztBL/Aster/releases/latest/download/AIUsageHub-macOS-Universal.zip) | `Install_AIUsageHub.command` |

**Upgrading from 2.0.1 or earlier?** Download and install 2.2.0 manually to receive future release notices. Quit the old app first. Aster reuses your existing AI Usage Hub ledger.

Both Mac builds are locally signed and have not been notarized by Apple. The dashboard-only AI Usage Hub build includes **Sessions** but omits Codex account management and release notifications.

The dashboard requires Python 3.9+. For Windows and Linux, use Python 3.11+ or install `tomli` on 3.9–3.10 to edit existing Codex settings. Browser sign-in and quota refresh require an available Codex CLI.

Save your work and verify the destination before switching. Windows offers **Switch and restart** when it detects the supported Codex desktop app and optional `pywin32`. Follow the confirmation dialog if a manual restart is needed.

[Installation and troubleshooting](https://github.com/BeztBL/Aster/blob/main/docs/installation.md) · [SHA-256 checksums](https://github.com/BeztBL/Aster/releases/latest/download/SHA256SUMS.txt) · [Release notes](https://github.com/BeztBL/Aster/releases/latest)

## Your first comparison

1. Open the full dashboard and choose **Preferences → Subscriptions**.
2. Check the billing month and enter your actual monthly fee in USD.
3. Compare **Value / fee** and **Payoff**. For Codex, only usage attributed to subscription accounts counts, including inferred matches. Custom API and unattributed usage are excluded.

Aster fetches public pricing from OpenRouter and checks GitHub for stable releases by default. Login and quota checks contact account services. Saved credentials and recovery files are stored locally, so keep your data directory private. [Read about privacy and storage](SECURITY.md).

[User guide](https://github.com/BeztBL/Aster/blob/main/docs/usage.md) · [Account switching checks](https://github.com/BeztBL/Aster/blob/main/docs/account-checks.md) · [How Aster works](https://github.com/BeztBL/Aster/blob/main/docs/architecture.md) · [Contributing](https://github.com/BeztBL/Aster/blob/main/CONTRIBUTING.md) · [MIT license](LICENSE)
