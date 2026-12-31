# Security Policy

## Usage dashboard

Aster processes usage records locally. You can disable release checks and price downloads with `AI_USAGE_HUB_OFFLINE=1`.

- **Network access** — The usage engine fetches public OpenRouter model and media prices. It does not upload usage, transmit account data or send telemetry.
- **Release checks** — Aster queries the public GitHub Releases API for `BeztBL/Aster` about every six hours by default. Requests include no credentials, account identifiers or usage data. Aster stores the public version and notes locally and renders notes as plain text. Only a validated stable tag can open a download page, and only at your request. Turn off automatic checks in Preferences → System.
- **Codex attribution** — The optional Switcher integration uses local profile and quota metadata. It does not read Switcher API keys. The local file `codex_attribution.json` stores hashed account or profile IDs, API provider names, switch and observation times, and quota window lengths and reset times. These records can link activity across refreshes. Keep this file and your ledger private, including when filing bug reports.
- **Loopback isolation (Windows & Linux)** — `desktop_app.py` binds to `127.0.0.1` on an ephemeral port. A fixed set of UI files is public on that port. API calls require a per-session bearer token and the expected host. Requests with a foreign origin are rejected. The launcher passes the key in the URL fragment. The page removes it from the address bar and keeps it in `sessionStorage`. Only the compact preview page allows same-origin framing.
- **WKWebView isolation (macOS)** — `Sources/main.m` loads the compact dashboard and explorer from the app bundle, serializes bridge payloads with `NSJSONSerialization` and accepts native actions only from the main frame of either view.
- **Session trees** — Aster uses local Codex spawn records to link sessions. The dashboard receives opaque references for these links. Privacy mode hides both session titles and subagent labels. The tree structure and usage remain visible.
- **PII Redaction** — The dashboard uses opaque Codex account keys and masks email addresses. Set `"privacyMode": true` in `pricing.json` or `AI_USAGE_HUB_PRIVACY=1` to hide account aliases, account suffixes and conversation titles in dashboard data and HTML exports. The local ledger can still contain the original identifiers, paths and titles. Privacy mode leaves stored data and previous exports unchanged.

## Aster on macOS

The macOS 14+ Aster app includes native Codex account management. The macOS 13+ standard build only includes the dashboard.

- **Local credentials** — Aster can import existing Codex Account Switcher profiles and sync the active Codex login. It stores credentials, API keys and profile metadata under `~/Library/Application Support/AIUsageHub/Accounts/`. File permissions restrict access. The files are not encrypted by Keychain. Keep this directory, backups and your Codex home (`CODEX_HOME`, normally `~/.codex`) private.
- **Account services** — Sign-in, quota and subscription refreshes can contact Codex and ChatGPT services with saved credentials. Optional automatic resets may send a request that consumes quota. `AI_USAGE_HUB_OFFLINE=1` controls price downloads and release checks.
- **Switching** — Confirming a switch can replace active credentials and change `config.toml` in the Codex home. When you use a custom profile, Codex can send the API key and request contents to the selected provider. Verify the destination in the native dialog before confirming. Dashboard privacy mode does not hide this dialog or remove files from disk.

## Aster on Windows and Linux

- **Local access** — Account changes use the authenticated dashboard host. The server accepts JSON at `POST /api/accounts` with the session token and an exact loopback origin. A newly entered key travels from the form to this local process. The server never returns stored API keys or login tokens. The profile editor and switch confirmation show the destination even in privacy mode. Keep private launch URLs and browser sessions private.
- **Storage** — The `Accounts` subdirectory under `%LOCALAPPDATA%\AIUsageHub` or `${XDG_DATA_HOME:-~/.local/share}/AIUsageHub` holds profiles, saved login files and a recovery copy (`desktop-activation.json`). `AI_USAGE_HUB_DATA_DIR` can override this location. These files are not encrypted. Use a personal, access-restricted directory. Windows files inherit directory access controls. On Linux, new profile directories and files are created with owner-only permissions.
- **Sign-in and refresh** — Browser login and quota refresh run the installed Codex CLI with a temporary `CODEX_HOME` and file credential storage. The CLI contacts its authentication and quota services. Aster honors an explicit `respect_system_proxy` preference during these reads. It does not import provider tables or hooks into the temporary configuration. A refreshed credential may replace a matching local credential. Saving an existing login requires a readable `auth.json`. Aster does not extract keyring entries.
- **Switch and restore** — Finish work and close Codex clients before confirming. The profile manager updates `config.toml` and, for file logins, `auth.json` in `CODEX_HOME` (normally `~/.codex`). The selected API key can be present in the active configuration. Codex can send requests and credentials to that destination. Review it carefully. Unrelated changes are preserved where possible. Conflicting edits stop the switch. Restore the original configuration before deleting Aster data or moving the active Codex directory.
- **Windows restart** — The optional `pywin32` integration applies only to the supported packaged desktop app in the current user session and the default Codex home. Aster asks before restarting. It checks the app identity and process creation time, does not force an exit, and stops the switch if it cannot safely close the app. Finish running work first. Set `AI_USAGE_HUB_MANUAL_RESTART=1` before launch to handle restarts yourself.
- **Offline mode** — `AI_USAGE_HUB_OFFLINE=1` disables price downloads and release checks. It does not disable login, automatic quota reads or Codex network traffic.

## Quota updates

The dashboard checks the current subscription when opened and periodically while visible. The account picker and manager check all saved Codex subscriptions independently. The macOS menu bar also checks the active subscription in the background. These requests use the Codex CLI and can refresh login credentials. They do not send prompts or consume reset credits. Automatic resets, when enabled separately, retain their own schedule. Custom API profiles are excluded. A timestamp indicates the last successful local reading. It does not guarantee that the provider has processed the latest requests.

## Reporting a Vulnerability

Please report security issues privately via GitHub's **Report a vulnerability** (Private Vulnerability Reporting) tab on the repository rather than opening a public issue. Include reproduction steps and affected OS/version.
