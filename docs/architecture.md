[Aster](../README.md) · [简体中文](architecture.zh-CN.md) · [User guide](usage.md)

# How Aster counts usage

The Python engine reads local sessions and imported billing records, assigns Codex usage to accounts, then prices events by local day. The desktop views, terminal summary and HTML report share this engine. For interface instructions, see the [usage guide](usage.md).

## Data sources

| Source | Where the engine looks |
| --- | --- |
| Codex | `sessions/` and `archived_sessions/` under each Codex home, usually `~/.codex`. Thread summaries come from a compatible `state_*.sqlite` database opened read-only. |
| Claude Code | `~/.claude/projects/` transcripts. A surviving `.claude.json` project snapshot can supply a missing session summary. |
| Gemini CLI | `~/.gemini/tmp/*/chats/` session files and nested JSONL logs. |
| Antigravity | `~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl`. |
| DeepSeek Harness | JSON sessions under `~/.dsh/storages/session_projcache/sessions/`. |
| xAI | Manually imported unified billing CSV, up to 100 MiB. The importer matches usage rows by billing item ID and supports Grok tokens and Imagine media. |

[Discovery](../discovery.py) checks distinct existing roots, including Windows application data directories and XDG locations. A configured provider alone cannot establish that a request ran. Previously recorded usage can remain in the ledger after a log disappears. Switch history cannot reconstruct requests missing from both the ledger and the logs.

## Codex logs and archives

- **Counting conversations.** Resumed segments of a thread count as one conversation. A child log marked as inheriting parent usage does not add those tokens again.
- **Session trees.** Aster reads explicit Codex subagent links from local logs and database records. The dashboard receives opaque session references, filters events by time, account and model, then totals the matching branches. Each event remains in its original session and contributes once to overlapping selections. The ledger stores no extra usage for branch totals.
- **Growing JSONL files.** Before resuming from a saved line boundary, Aster checks the file identity and samples up to 4 KiB each from the start, middle and end of the previously read bytes. A partial final line is revisited. An edit outside the samples can escape detection if the file grows at the same time.
- **Compressed logs.** Changed `.jsonl.zst` files are read from the start. In order of preference, the decoder is Python 3.14+ `compression.zstd`, the optional `zstandard` package, the `zstd` executable or Node.js with `zlib.createZstdDecompress`.
- **Missing details.** If decoding fails, the engine can keep earlier usage or fall back to a local thread total. When only a database total is available, it estimates 85% cache reads, 13% uncached input and the remainder as output, with no cache writes. The total can be known even when costs and cache metrics are approximate.

## How Codex events are attributed

**Active** shows the selected configuration. **Last logged** identifies the source of the latest explicitly timed token event. Filtering the dashboard leaves the active configuration unchanged. Local history cannot confirm the live route of a request.

[Attribution](../codex_attribution.py) evaluates each event separately, so two parts of the same conversation can belong to different accounts.

1. An explicit event account ID takes precedence. For a timestamped event without an ID, a unique five-hour or weekly quota reset match can identify the subscription. Conflicting matches leave the event unattributed.
2. A dedicated provider ID can identify a custom API profile even without a timestamp. A shared ID needs a matching switch interval. Otherwise the event stays grouped by provider with the profile unconfirmed.
3. Only explicitly timed events under the default `~/.codex` directory can use a known successful switch. A session-level account is a weaker inference when available. Missing or conflicting evidence may leave usage unattributed.

Expand **Usage details** to inspect inferred token counts. Switcher metadata is optional. The matching code uses local metadata without reading Switcher API keys.

## Prices and metrics

The engine normally checks OpenRouter prices every 15 minutes while running and retries failed downloads after five minutes. Each local day uses the latest saved snapshot on or before that date. Earlier usage uses the initial snapshot as an estimate. The prices available when Aster first ran may differ from historical provider rates.

For ordinary text usage, the resolver tries a normalized catalog match, built-in rates, a partial catalog match, local `pricing.json` rules and the fallback rate, in order. xAI uses separate model and media pricing. Unpriced xAI tokens still count toward usage, but only priced items contribute to estimated cost. Check provider invoices for actual charges.

| Metric | Calculation |
| --- | --- |
| Total tokens | Uncached input + cache reads + cache writes + output. |
| Cache hit rate | Cache reads ÷ (uncached input + cache reads + cache writes). |
| Estimated API cost | Multiply each token category by its USD rate per million and divide by one million. Add any priced media. |
| Estimated cache savings | (Cost with all input at the uncached rate − estimated cost) ÷ cost with all input at the uncached rate. The summary caps the displayed percentage at 99% and floors it at 0%. |
| Recent activity | Only explicitly timed events enter five-minute counts and intraday charts. Daily supplements, summaries and estimated times still contribute to daily totals. |
| Subscription comparison | Codex includes usage assigned to subscription accounts, including inferred matches. API profiles and unattributed usage are excluded from this comparison. |

## Local data and privacy

Aster keeps the original `AIUsageHub` directory to preserve existing data.

| Platform | Default directory |
| --- | --- |
| macOS | `~/Library/Application Support/AIUsageHub` |
| Windows | `%LOCALAPPDATA%\AIUsageHub` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/AIUsageHub` |

| File or directory | Contents |
| --- | --- |
| `.release-updates.json`, `.floating-window.json` | Local release cache and preferences, and the Windows widget state and position. |
| `usage_ledger_v2.json` | Conversation records that may include original IDs, paths and titles. |
| `codex_attribution.json` | Hashed account or profile identifiers, provider names, switch and observation times, quota windows and resets. Hashes still link observations over time. |
| `codex_profile_history.json` | Optional daily Codex totals. Only the gap above local usage for a completed day is added, using estimated token splits. |
| `xai_usage.sqlite3` | Imported xAI billing events. |
| `pricing.json`, `openrouter_prices.json`, `price_history.sqlite3` | Local settings, cached model prices and daily snapshots. |
| `Accounts/` | Local credentials, profile metadata and recovery data. Account files are not encrypted by Aster. |
| `usage_report.html` | The report generated by `--html`. |

Enable `"privacyMode": true` in `pricing.json` or set `AI_USAGE_HUB_PRIVACY=1` before launch to mask aliases, suffixes and conversation titles in dashboard data and new reports. The ledger and previous exports remain unchanged. Close account editors and confirmation dialogs before sharing screenshots because they can show the destination. Never attach your data directory to a public issue. See the [security policy](../SECURITY.md).

## Command line

Run one command at a time from the **repository root** with Python 3.9+. On Windows, replace `python3` with `python` if needed. These commands use your local data directory and can update the ledger or prices.

```sh
python3 engine.py --cli                       # Print a terminal summary
python3 engine.py --html                      # Write a report and print its path
python3 engine.py --sync-or --cli             # Refresh prices and print a summary
python3 engine.py --import-xai-csv "usage.csv" # Import a unified xAI export
```

### Environment variables

| Variable | Effect |
| --- | --- |
| `CODEX_CLI_PATH` | Absolute path to a trusted Codex executable. Use native `codex.exe` on Windows. |
| `CODEX_HOME` | Active Codex directory, normally `~/.codex`. Discovery can still include other homes. |
| `AI_USAGE_HUB_CODEX_HOMES`, `AI_USAGE_HUB_CLAUDE_HOMES` | Additional roots separated by the system path separator. |
| `CLAUDE_CONFIG_DIR` | Selects a specific Claude transcript root instead of the usual root search. |
| `GEMINI_HOME`, `GEMINI_CLI_HOME` | The former points to the Gemini directory shared with Antigravity. Gemini CLI discovery also looks in `.gemini` under the latter. |
| `AI_USAGE_HUB_DSH_SESSIONS` | Overrides the DeepSeek session directory. |
| `AI_USAGE_HUB_DATA_DIR` | Overrides storage for the CLI and Windows/Linux hosts. The native macOS app passes its own Application Support path to the engine. |
| `AI_USAGE_HUB_OFFLINE=1` | Skips release checks and price downloads, even with `--sync-or`. Sign-in, quota refresh and Codex traffic can still use the network. |
| `AI_USAGE_HUB_MANUAL_RESTART=1` | Disable optional Windows desktop restarts. |
| `AI_USAGE_HUB_PRIVACY=1` | Applies the display and report masking described above. |

## Desktop hosts and source map

| Files | Responsibility |
| --- | --- |
| [engine.py](../engine.py), [gemini_usage.py](../gemini_usage.py), [compat.py](../compat.py) | Ledger updates, parsing, pricing, reporting, file locks and Zstandard/TOML compatibility. |
| [Sources/main.m](../Sources/main.m), [Sources/Accounts/](../Sources/Accounts/) | Native macOS Cocoa menu bar, notch-aware popover, WKWebView bridge and Swift account management in the full build. |
| [desktop_app.py](../desktop_app.py), [win_tray.py](../win_tray.py), [desktop_bridge.js](../desktop_bridge.js) | Windows and Linux use a local `127.0.0.1` host with authenticated API calls. Windows also provides a native tray icon. |
| [linux_app.py](../linux_app.py), [win_codex_restart.py](../win_codex_restart.py) | Default browser and work area detection on Linux, optional restart for the packaged Windows desktop app. |
| [desktop_accounts.py](../desktop_accounts.py), [desktop_codex.py](../desktop_codex.py) | Windows and Linux profile storage, switch confirmation and isolated CLI sessions for sign-in and refresh. |
| [dashboard.html](../dashboard.html), [explorer.html](../explorer.html), [preferences.js](../preferences.js), [cosmos.css](../cosmos.css) | Bilingual compact and full views, subscription settings, appearance and live preview. |
| [scripts/](../scripts/), [tests/](../tests/) | Platform installers, packaging tools and regression tests. See [installation](installation.md) and [contributing](../CONTRIBUTING.md). |
