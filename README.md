# ⚡ AI Usage Hub

**Track AI coding activity, token usage and estimated API costs on macOS, Windows and Linux. Usage stays on your machine. No Python packages are required for the core app.**

跨平台 AI 编程用量看板，支持 **macOS、Windows 和 Linux**。在本机汇总六类来源的 Token 用量，按 OpenRouter 历史日价估算 API 等效费用。核心功能无需安装第三方 Python 包。

[Download v1.6.0 / 下载三端安装包](https://github.com/BeztBL/ai-usage-hub/releases/tag/v1.6.0)

![AI Usage Hub Dark & Light Preview](assets/preview.png)

---

## What's new in v1.6.0 / 版本更新

- **Recent activity / 近期活动** — See tokens used in the last five minutes and the latest usage time across all tools, by tool or by Codex account. Daily additions, database summaries and estimated timestamps count toward daily totals but stay out of recent activity and intraday charts.
  - 可按全部工具、单个工具或 Codex 账号查看近 5 分钟用量和最近记录时间。官网按日补录、数据库汇总和时间估算记录计入每日总量，分时图和近期活动只采用有明确时间的事件。
- **Cache hit rate / 缓存命中率** — Reads and writes are shown separately. The hit rate is cache reads divided by all input tokens, including writes.
  - 缓存命中率 = 缓存读取量 ÷（未缓存输入量 + 缓存读取量 + 缓存写入量）。费用节省率单独显示。
- **Codex logs / Codex 日志** — Resumed segments count as one conversation. Copied parent history is excluded when a child log marks it as inherited. The first refresh may take longer while the ledger is upgraded.
  - 续接分段合并为一个会话，子任务中标记为继承的历史用量只在父会话统计。首次升级会重新读取可用日志，纠正重复计数后，历史总量可能下降。
- **macOS** — Fixed xAI billing CSV imports in the packaged app. 修复了 macOS 应用内导入 xAI 账单 CSV 失败的问题。

### Reading Codex archives / 读取 Codex 归档

For growing `.jsonl` logs, the parser checks file identity and samples the beginning, middle and end of the previously read data before resuming. An edit outside those samples can go undetected if the same file also grows.

普通日志追加时，读取器会检查文件标识，并抽查原有内容的开头、中间和末尾，再从上次位置继续读取。如果文件同时发生追加和局部改写，抽样范围外的改动可能被漏掉。

For `.jsonl.zst` details, the app tries Python 3.14+ `compression.zstd`, the optional `zstandard` package, the `zstd` command, then Node.js with `zlib.createZstdDecompress`. If decoding fails, it keeps previously recorded usage or uses the local Codex database summary when available.

压缩日志需有可用的解码器。应用依次查找 Python 3.14+ 标准库、可选的 `zstandard` 包、`zstd` 命令和支持 Zstandard 的 Node.js。无法解码时，优先保留已记录的用量，也可使用本机 Codex 数据库中可用的汇总值。

## ✨ Highlights / 核心特性

- **6-in-1 Multi-Agent Aggregation / 六大渠道统一聚合**
  - **Google Antigravity** (`~/.gemini/antigravity`)
  - **Claude Code** (`~/.claude` / `%APPDATA%\Claude` / `$XDG_CONFIG_HOME/claude`)
  - **OpenAI Codex** (`~/.codex` / `%APPDATA%\Codex`, `.jsonl.zst` rollouts + multi-account & API attribution)
  - **Gemini CLI** (`~/.gemini/tmp/*/chats`)
  - **DeepSeek Harness (`dsh`)** (`~/.dsh`)
  - **xAI Unified Billing CSV** (one-click CSV import with Grok & Imagine metering)
- **Daily Locked OpenRouter Pricing / 按日锁价系统**
  - Automatically syncs live OpenRouter model pricing every 15 minutes while running; locks historical daily rates in `price_history.sqlite3` so past spend never drifts when vendor prices change.
- **Persistent Anti-Deletion Ledger / 防删会话持久化账本**
  - Incrementally archives token steps into a local user-only directory (`0700` permissions), preserving lifetime totals even after old chat transcripts are cleaned up.
- **Native Experience on Every OS / 三端原生体验**
  - **macOS**: Native Cocoa + WKWebView menu bar app (`arm64` + `x86_64` Universal, MacBook notch-aware fallback window).
  - **Windows 10/11**: Zero-dependency Win32 System Tray icon (`ctypes` `Shell_NotifyIconW`) + compact chromeless Edge/Chrome `--app` window + windowless Startup autostart.
  - **Linux**: XDG desktop launcher + autostart + authenticated `127.0.0.1` loopback service.
- **Privacy & Bilingual UI / 隐私脱敏与中英双语**
  - Account filters use opaque IDs. Privacy mode replaces account aliases and conversation titles with generic labels. Switch between **中文 / English** at any time.

---

## 🚀 Quick Start / 三平台安装指南

### 🍎 macOS (13.0+ · Apple Silicon & Intel Universal)

**Build & Install from Source (Recommended — 2s local compile, zero Gatekeeper warning / 推荐源码编译安装)：**
```bash
git clone https://github.com/BeztBL/ai-usage-hub.git
cd ai-usage-hub
sh install.sh
```
*(Requires Xcode Command Line Tools `xcode-select --install` and system Python 3.9+.)*

Or download `AIUsageHub-macOS-Universal.zip` from **Releases** and double-click `Install_AIUsageHub.command`.

---

### 🪟 Windows (10 / 11)

Requires [Python 3.9+](https://www.python.org/downloads/) (`winget install Python.Python.3.12`).

**Option A — Double-click Installer:**
Double-click **`Install_AIUsageHub_Windows.bat`** (copies program files to `%LOCALAPPDATA%\AIUsageHub\program`, creates Desktop & Start Menu shortcuts, and launches the Windows System Tray icon + standalone Edge/Chrome app window).

**Option B — PowerShell / Run Directly:**
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install.ps1
# Or run directly without installing:
python windows_app.py
```

---

### 🐧 Linux (x86_64 & ARM64)

Requires `python3` (3.9+):
```bash
sh install.sh
# Or run directly:
python3 linux_app.py
```
Installs to `${XDG_DATA_HOME:-~/.local/share}/AIUsageHub/program` and registers an application desktop launcher.

---

## ⚙️ CLI & Environment Variables / 命令行与环境变量

```bash
python3 engine.py --cli           # Print terminal usage summary table
python3 engine.py --html          # Export full HTML ledger report
python3 engine.py --sync-or       # Force refresh OpenRouter model pricing
```

- `AI_USAGE_HUB_DATA_DIR`: Custom storage directory for ledger and price SQLite DB.
- `AI_USAGE_HUB_OFFLINE=1`: Strictly disable OpenRouter price fetches (offline fallback pricing only).
- `AI_USAGE_HUB_PRIVACY=1` hides account aliases and session titles in the dashboard data and HTML reports.

---

## 🗂 Repository Layout / 目录结构

- `Sources/main.m` — Native macOS Cocoa + WebKit menu bar & notch-aware popover host
- `desktop_app.py` / `win_tray.py` — Authenticated `127.0.0.1` loopback host & Win32 `ctypes` System Tray
- `engine.py` / `gemini_usage.py` — Incremental multi-agent transcript parser & daily price resolver
- `discovery.py` / `compat.py` — Three-OS path discovery, Python 3.9+ `zstd`/`TOML` fallbacks & file locks
- `dashboard.html` — Bilingual (`中文 / EN`) interactive heatmap, model breakdown & dark/light UI
- `scripts/{macos,windows,linux}/` — Platform installers & packaging helpers
- `tests/` — Isolated cross-platform regression test suite

## 📄 License

[MIT](LICENSE)
