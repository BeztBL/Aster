# Security Policy

## Local-Only Security Model

AI Usage Hub processes usage records locally. You can disable price downloads with `AI_USAGE_HUB_OFFLINE=1`.

- **Network access** — The app fetches public OpenRouter model and media prices. It does not upload usage, transmit account data or send telemetry.
- **Codex attribution** — The optional Switcher integration uses local profile and quota metadata. It does not read Switcher API keys. The local file `codex_attribution.json` stores hashed account or profile IDs, API provider names, switch and observation times, and quota window lengths and reset times. These records can link activity across refreshes. Keep this file and your ledger private, including when filing bug reports.
- **Loopback Isolation (Windows & Linux)**: `desktop_app.py` binds exclusively to `127.0.0.1` on an ephemeral port, enforces `Host` and `Origin` header checks, and requires a per-session 256-bit `Bearer` token (`secrets.token_urlsafe(32)`) stored only in `0600` user state and browser `sessionStorage`.
- **WKWebView Isolation (macOS)**: `Sources/main.m` loads `dashboard.html` from the local app bundle, serializes bridge payloads via `NSJSONSerialization`, and restricts native bridge actions to `message.frameInfo.isMainFrame`.
- **PII Redaction** — The dashboard uses opaque Codex account keys and masks email addresses. Set `"privacyMode": true` in `pricing.json` or `AI_USAGE_HUB_PRIVACY=1` to hide account aliases, account suffixes and conversation titles in dashboard data and HTML exports. The local ledger can still contain the original identifiers, paths and titles. Privacy mode leaves stored data and previous exports unchanged.

## Reporting a Vulnerability

Please report security issues privately via GitHub's **Report a vulnerability** (Private Vulnerability Reporting) tab on the repository rather than opening a public issue. Include reproduction steps and affected OS/version.
