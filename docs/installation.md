[Aster](../README.md) · [简体中文](installation.zh-CN.md) · [Using Aster](usage.md)

# Install or update Aster

## Choose an installer

Download the archive for your system and extract it completely. The source archives on the release page require a separate build on macOS.

| System | Download | Run after extracting |
| --- | --- | --- |
| macOS 14+ with Codex account management | [Aster Universal](https://github.com/BeztBL/Aster/releases/latest/download/Aster-macOS-Universal.zip) | `Install_Aster.command` |
| Windows 10 or 11 | [Aster for Windows](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Windows.zip) | `Install_AIUsageHub_Windows.bat` |
| Linux (x86_64 or ARM64) | [Aster for Linux](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Linux.tar.gz) | `sh install.sh` |
| macOS 13+ with the dashboard only | [AI Usage Hub Universal](https://github.com/BeztBL/Aster/releases/latest/download/AIUsageHub-macOS-Universal.zip) | `Install_AIUsageHub.command` |

Both Mac packages support Apple silicon and Intel. On macOS 13, choose the dashboard-only package.

**Upgrading from 2.0.1 or earlier?** Download and install this upgrade manually. From 2.1.0 onward, Aster can check for new releases and show release notes under **Preferences → System → Updates**. The dashboard-only AI Usage Hub for Mac omits release alerts.

## What you need

- **Usage dashboard** — Install [Python 3.9 or later](https://www.python.org/downloads/). The basic dashboard needs no third-party Python packages or Codex sign-in.
- **Codex account switching on Windows and Linux** — Use Python 3.11 or later if possible. With Python 3.9 or 3.10, install `tomli` in the same Python environment to edit an existing nonempty `config.toml`.
- **Browser sign-in and subscription quota refresh** — Aster needs access to the Codex CLI. On macOS it can also find the CLI bundled with Codex Desktop.

### Verify your download

Compare the archive's SHA-256 hash with its entry in [SHA256SUMS.txt](https://github.com/BeztBL/Aster/releases/latest/download/SHA256SUMS.txt). Run the matching command in your download folder, substituting the archive name if needed. If the hashes differ, stop and download a fresh copy from the [release page](https://github.com/BeztBL/Aster/releases/latest).

| System | Command |
| --- | --- |
| macOS | `shasum -a 256 Aster-macOS-Universal.zip` |
| Windows PowerShell | `Get-FileHash .\Aster-Windows.zip -Algorithm SHA256` |
| Linux | `sha256sum Aster-Linux.tar.gz` |

## Install and open

**Updating?** Quit both Aster and AI Usage Hub first. Run the new installer under the same user account to keep your local ledger. On Windows and Linux, keep any existing `AI_USAGE_HUB_DATA_DIR` setting.

### macOS

Keep the installer and its matching `.app` together in the extracted folder. Double-click the `.command` file. It installs the app in `/Applications` and opens it in the menu bar.

When upgrading Aster, the installer reloads its existing login item if it is active and points to the installed Aster executable. This prevents macOS from trying to launch the replacement with the old signature. If startup fails, the installer tries to restore the previous app. It leaves the login settings file in place.

Both builds are ad hoc signed and have not been notarized by Apple. If macOS blocks launch, check the source and checksum. Leave your security settings in place. You can also build from source below.

### Windows

The optional desktop widget and start at sign-in each have a switch under **Preferences → Popover**. If the widget does not appear, run `python -m tkinter` in the Python environment Aster uses. If no test window opens, check that Tcl/Tk is installed there. The dashboard works independently of the widget.

If needed, install Python with `winget install Python.Python.3.12`. Double-click `Install_AIUsageHub_Windows.bat` in the extracted folder. The installer creates desktop and Start menu shortcuts. Click the system tray icon for the compact view, then choose the full dashboard or customization settings. Aster uses an Edge or Chrome app window when available and falls back to your default browser.

**Automatic restart is optional on Windows.** With the default Codex home, a supported Store installation and `pywin32` available to Aster’s Python, the confirmation button offers **Switch and restart**. Manual switching works without those components. Set `AI_USAGE_HUB_MANUAL_RESTART=1` before launch to always restart manually.

A previous installation from a packaged Codex session may be in its LocalCache. Check the shortcut’s **Start in** directory. The parent of `program` is your data directory. If you have multiple installations, set `AI_USAGE_HUB_DATA_DIR` to the one you want to keep before upgrading.

### Linux

Open a terminal in the extracted `Aster-Linux` folder and run `sh install.sh`. This creates a desktop launcher and opens the local dashboard in a browser. To install without opening the dashboard, run `sh install.sh --no-launch`.

The launcher remembers the Python executable and data directory chosen during installation. On Wayland and X11, Aster tries a standalone window when a supported Chrome, Chromium, Edge or Brave installation is the default. Optional GDK 3 bindings let it size the window to the available work area. Other browsers use the standard desktop launcher. An explicit `BROWSER` setting takes precedence.

## Troubleshooting

**The dashboard is empty.** Check the time range and account filter. Use a supported tool once on this computer, then select **Refresh usage**. For a custom Codex directory, make sure Aster uses the same `CODEX_HOME` as Codex. For xAI, import a Unified Billing CSV. See [usage and data sources](usage.md).

**Aster cannot find Codex.** Check whether `codex --version` works in a terminal. If the executable is outside Aster's search path, set `CODEX_CLI_PATH` to the absolute path of a trusted executable in the environment that starts Aster, then restart it. On Windows select the native `codex.exe`.

**The Mac installer cannot find the app.** Extract the whole ZIP again and run the installer before moving either file. If prompted to quit the old version, exit both menu bar apps and retry.

## Data and upgrades

Aster retains the AI Usage Hub data directory. Windows and Linux install the application files in its `program` subfolder. Keep this directory private and read the [storage and privacy notes](../SECURITY.md) before sharing logs or backups.

| System | Default data directory |
| --- | --- |
| macOS | `~/Library/Application Support/AIUsageHub` |
| Windows | `%LOCALAPPDATA%\AIUsageHub` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/AIUsageHub` |

## Build or run from source

Run these commands from the repository root.

**macOS 14+** requires Xcode Command Line Tools and Python 3.9 or later.

```sh
zsh build.sh --aster
open dist/Aster.app
```

Use `zsh build.sh --aster --universal` to build for both architectures. On macOS, `zsh build.sh` builds the macOS 13+ dashboard only. `sh install.sh` builds and installs that dashboard.

**Windows** — Run `python windows_app.py` directly or install with `.\scripts\windows\install.ps1` in PowerShell if your system permits scripts.

**Linux** — Run `python3 linux_app.py` directly or install with `sh install.sh`.
