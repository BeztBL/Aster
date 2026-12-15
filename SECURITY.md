# Security Policy

## Local-Only Security Model

AI Usage Hub is designed to inspect local AI coding transcripts **strictly offline on your own machine**:

- **No Telemetry**: Zero analytics, crash reporting, or usage uploads. Only the public OpenRouter pricing catalog endpoint is queried (disable anytime with `AI_USAGE_HUB_OFFLINE=1`).
- **Loopback Isolation (Windows & Linux)**: `desktop_app.py` binds exclusively to `127.0.0.1` on an ephemeral port, enforces `Host` and `Origin` header checks, and requires a per-session 256-bit `Bearer` token (`secrets.token_urlsafe(32)`) stored only in `0600` user state and browser `sessionStorage`.
- **WKWebView Isolation (macOS)**: `Sources/main.m` loads `dashboard.html` from the local app bundle, serializes bridge payloads via `NSJSONSerialization`, and restricts native bridge actions to `message.frameInfo.isMainFrame`.
- **PII Redaction** — The dashboard uses opaque Codex account keys and masks email addresses. Set `"privacyMode": true` in `pricing.json` or `AI_USAGE_HUB_PRIVACY=1` to hide account aliases, account suffixes and conversation titles in dashboard data and HTML exports. The local ledger can still contain the original identifiers, paths and titles.

## Reporting a Vulnerability

Please report security issues privately via GitHub's **Report a vulnerability** (Private Vulnerability Reporting) tab on the repository rather than opening a public issue. Include reproduction steps and affected OS/version.
