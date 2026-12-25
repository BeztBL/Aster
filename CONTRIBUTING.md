# Contributing to Aster

Thank you for your interest in contributing to **Aster**!

## Development Principles

1. **Zero mandatory pip dependencies** — Core parsing (`engine.py`, `discovery.py`, `gemini_usage.py`, `codex_attribution.py`, `compat.py`) and desktop hosts (`desktop_app.py`, `win_tray.py`) must run on standard Python **3.9+** using only the Python standard library.
2. **Local usage processing** — The dashboard and usage engine must never upload user prompts, file paths, account IDs or credentials. Limit their outbound requests to public OpenRouter model and media pricing catalogs. Skip all price downloads when `AI_USAGE_HUB_OFFLINE=1`. Keep Switcher API keys out of attribution logic and use synthetic identifiers and timestamps in fixtures.
3. **Cross-Platform Parity**: File locking, atomic writes, and path discovery should work across **macOS**, **Windows**, and **Linux** via `compat.py` and `discovery.py`.

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

For an optional dashboard check, run `node tests/dashboard_smoke.cjs` with Playwright and Chromium installed. Set `CHROME_PATH` to use an existing Chrome executable. The test uses synthetic data.

On macOS, also verify the Universal Cocoa menu bar build:

```bash
zsh build.sh
```

## Aster account changes

Keep stored credentials in the platform account layer. The local Windows and Linux form may send a newly entered key to the authenticated host only. Use synthetic accounts for testing and keep keys out of WebKit payloads, logs, fixtures and exports. See [SECURITY.md](SECURITY.md) for the account manager's network behavior.

On macOS 14+, build the optional app before running its UI checks. The custom API test uses the installed Codex CLI with a temporary home and networking disabled.

```sh
zsh build.sh --aster
zsh tests/macos/run-account-smoke.sh
zsh tests/macos/run-quota-smoke.sh
python3 tests/macos/installer_smoke.py
zsh tests/macos/run-custom-api-smoke.sh
zsh tests/macos/run-account-ui.sh
```

Run `node tests/desktop_smoke.cjs` with Playwright and Chrome or Edge to exercise both dashboard views with a temporary Codex home. Use `bash scripts/package-desktop.sh` on a Unix host with zip and tar to create both Windows and Linux packages. Push and pull request checks include Swift parsing, isolated Mac installer scenarios and browser tests on Linux, plus installation tests on Linux and Windows. Run the workflow manually for native Mac tests, or set the repository variable `MACOS_CI=true` to run them on every change.

## Publishing

A `vX.Y.Z` tag must match `Info.plist` and have a `docs/releases/vX.Y.Z.md` file. Normally the tag workflow runs the native Mac suite and builds both Universal apps on a hosted Mac.

If hosted Macs are unavailable, a maintainer can use a trusted Mac. Start from a clean checkout of the exact commit to release. Run the Python suite on 3.9, 3.11 and 3.13, then run `zsh scripts/package-macos.sh`. This builds and verifies both architectures and signatures and tests migration, quota refresh and installer rollback. Create an unpublished GitHub release draft for the intended tag with the full commit SHA as `target_commitish`. Upload only the two generated Mac ZIPs. Before pushing the tag, include the numeric draft ID and local file digests as trailers in the annotated tag message, separated from the title by a blank line.

```text
Mac-Draft: <release ID>
Aster-SHA256: <SHA-256 of Aster-macOS-Universal.zip>
AIUsageHub-SHA256: <SHA-256 of AIUsageHub-macOS-Universal.zip>
```

The workflow checks the draft target, pinned hashes, Mach-O slices, metadata, permissions and bundled resources. It adds the tested Windows and Linux packages and checks all five remote file digests before publishing. The maintainer is responsible for the native build and signature tests in this mode.

## Adding a New AI Tool Parser

1. Add configuration/log root discovery in `discovery.py` (supporting macOS, Windows `%APPDATA%`/`%LOCALAPPDATA%`, and Linux XDG roots).
2. Parse incremental token steps (`in` uncached input, `cr` cache read, `cw` cache write, `out` output/reasoning, `t` epoch timestamp, `m` model slug) and merge into `ledger_convs` inside `sync_ledger()` (`engine.py`) or a dedicated `<provider>_usage.py` module.
3. Register the short key and display label in `APP_LABELS` (`engine.py`) and `SCOPES` / `I18N` (`dashboard.html`).
4. Add regression tests under `tests/` using temporary directories (`tempfile.TemporaryDirectory`) without reading live host data.
