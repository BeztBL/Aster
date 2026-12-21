# Security Policy

## Local-Only Security Model

AI Usage Hub processes usage records locally. You can disable price downloads with `AI_USAGE_HUB_OFFLINE=1`.

- **Network access** — The app fetches public OpenRouter model and media prices. It does not upload usage, transmit account data or send telemetry.
- **Codex attribution** — The optional Switcher integration uses local profile and quota metadata. It does not read Switcher API keys. The local file `codex_attribution.json` stores hashed account or profile IDs, API provider names, switch and observation times, and quota window lengths and reset times. These records can link activity across refreshes. Keep this file and your ledger private, including when filing bug reports.
- **Loopback isolation (Windows & Linux)** — `desktop_app.py` binds to `127.0.0.1` on an ephemeral port. A fixed set of UI files is public on that port. API calls require a per-session bearer token and the expected host. Requests with a foreign origin are rejected. The launcher passes the key in the URL fragment. The page removes it from the address bar and keeps it in `sessionStorage`. Only the compact preview page allows same-origin framing.
- **WKWebView isolation (macOS)** — `Sources/main.m` loads the compact dashboard and explorer from the app bundle, serializes bridge payloads with `NSJSONSerialization` and accepts native actions only from the main frame of either view.
- **PII Redaction** — The dashboard uses opaque Codex account keys and masks email addresses. Set `"privacyMode": true` in `pricing.json` or `AI_USAGE_HUB_PRIVACY=1` to hide account aliases, account suffixes and conversation titles in dashboard data and HTML exports. The local ledger can still contain the original identifiers, paths and titles. Privacy mode leaves stored data and previous exports unchanged.

## Reporting a Vulnerability

Please report security issues privately via GitHub's **Report a vulnerability** (Private Vulnerability Reporting) tab on the repository rather than opening a public issue. Include reproduction steps and affected OS/version.
