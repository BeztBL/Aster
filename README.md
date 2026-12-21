# ⚡ AI Usage Hub

**Track AI coding activity, token usage and estimated API costs on macOS, Windows and Linux. Usage stays on your machine. No Python packages are required for the core app.**

跨平台 AI 编程用量看板，支持 **macOS、Windows 和 Linux**。在本机汇总六类来源的 Token 用量，按 OpenRouter 历史日价估算 API 等效费用。核心功能无需安装第三方 Python 包。

[Download v1.7.0 / 下载三端安装包](https://github.com/BeztBL/ai-usage-hub/releases/tag/v1.7.0)

![AI Usage Hub · Full dashboard and compact window with sample data](assets/preview.png)

---

## Aster 1.8.3 · macOS 14+ / 账号管理版

**Aster** adds Codex account switching to the dashboard. The v1.7.0 downloads above provide the standard usage dashboard on all three platforms. To build Aster for your Mac, use the latest source with Xcode Command Line Tools, Swift and Python 3.9+. Account management uses Codex Desktop and the Codex CLI.

**Aster** 在看板里集成了 Codex 账号切换。上方 v1.7.0 下载链接提供三端标准看板。要使用账号管理版，请在 Mac 上安装 Xcode 命令行工具、Swift 和 Python 3.9+，并准备好 Codex 桌面端和 CLI。

Quit AI Usage Hub first. Both apps share the same local data directory. Run these commands from the repository root.

请先退出 AI Usage Hub，两款应用共用本地数据目录。在仓库根目录运行以下命令。

```sh
zsh build.sh --aster
open dist/Aster.app
```

- **Manage accounts → Add account → Custom API → Set up**. Enter a Responses API compatible Base URL and API key. Use HTTPS, or HTTP for a loopback address. The name and model are optional. Changing the address requires entering the key again.
  - 在「管理账号 → 添加账号 → 自定义 API → 配置」中填写兼容 Responses API 的服务地址和密钥。地址使用 HTTPS，本机回环地址也可用 HTTP。名称和模型选填，修改地址后需重新输入密钥。
- **Switching accounts** restarts Codex Desktop. Finish active tasks and check the destination before confirming. Selecting a usage filter only changes the dashboard.
  - **切换账号**会重启 Codex 桌面端。请先完成进行中的任务，确认目标账号或服务地址后再切换。点选用量筛选项只会改变看板显示。

Aster can import existing Codex Account Switcher profiles. Read the [credential and network details](SECURITY.md#aster-on-macos) and [original MIT license](Sources/Accounts/LICENSE.txt).

Aster 支持迁移已有的 Codex Account Switcher 配置。请参阅[凭据存储与联网说明](SECURITY.md#aster-on-macos)和[原项目 MIT 许可](Sources/Accounts/LICENSE.txt)。

## What's new in v1.7.0 / 版本更新

**Open the full dashboard from the compact window.** Keep your current platform, account and time range while you explore model usage, session activity and attribution evidence. Select **Customize → Popover** to preview glass transparency (0–100%, default 92%), choose visible platforms and sections, and set a start date for Total. **Subscriptions** supports monthly overrides for each platform.

**从小窗打开完整看板**，沿用当前平台、账号和时间范围，按模型、会话或归属依据查看明细。进入「个性化 → 悬浮窗」可预览玻璃通透度（0–100%，默认 92%）、选择显示平台和模块，或设置总计起始日。进入「订阅月费」可按平台设置月费，并单独调整某个月的金额。

macOS uses native background blur. Windows and Linux render glass over an in-app background. The preview above uses synthetic data.

macOS 使用系统背景模糊，Windows 和 Linux 透出应用内背景。上图使用模拟数据。

### Reading the Codex dashboard / 如何看懂 Codex 用量归属

- **Switcher selection / 切换器选中** — The configuration selected in Aster or Codex Account Switcher. **Last logged / 最近计入** marks the source of the latest timestamped token event. Selecting a row filters the dashboard without changing your configuration.
  - “切换器选中”显示当前配置，“最近计入”标记最近一条带时间的 Token 记录所对应的来源。两者可以不同。点击来源只筛选用量，不会切换账号。
- **Subscriptions / 订阅账号** — An explicit account ID on the event takes priority. For timed events without an ID, the app looks for a unique match to a five-hour or weekly quota reset, then a known successful switch. With only session evidence, it marks the attribution as inferred. Conflicting quota matches or insufficient evidence leave the event unattributed.
  - 优先采用事件明示的账号 ID。若缺少 ID 且事件时间明确，先匹配 5 小时或每周额度的重置时刻，再参考已知的成功切换时刻。只有会话线索时标记为“会话推定”。额度匹配指向多个账号或证据不足时，保留为“未归属”。
- **API profiles / API 配置** — A unique Aster provider ID identifies a custom profile even when the event has no timestamp. For shared providers, the profile stays unconfirmed unless a reliable switch interval identifies it. Only explicitly timed events in the default `~/.codex` directory use switch times for inference.
  - Aster 的自定义配置有独立的服务商标识，即便事件缺少时间也可据此归属。共用服务商标识时，若无法根据可靠的切换时段确定具体配置，仍按服务商汇总并标记“配置待确认”。只有默认 `~/.codex` 目录中时间明确的事件参与切换时间推定。

Expand **Usage details** to see how many tokens relied on inference. Switcher metadata is optional. Local records may miss earlier switches and cannot verify live request routing. Dollar values estimate equivalent API costs. Check provider statements for actual charges.

展开**统计说明**可查看推定归属的 Token 数量。切换器为可选数据源。本地记录可能缺少早期切换信息，无法验证实时请求路由。看板金额为 API 等效费用估算，实际扣费以服务商账单为准。

### Activity and cache metrics / 活动与缓存口径

- **Recent activity / 近期活动** — Five-minute usage and intraday charts only include explicitly timed events. Daily imports, database summaries and records with estimated times count toward daily totals.
  - 近 5 分钟用量和分时图只统计时间明确的事件。官网按日补录、数据库汇总和时间估算记录计入每日总量。
- **Cache hit rate / 缓存命中率** — Cache reads divided by all input tokens, including writes. Estimated cost savings appear separately.
  - 缓存命中率 = 缓存读取量 ÷（未缓存输入量 + 缓存读取量 + 缓存写入量）。费用节省率单独显示。

### Reading Codex archives / 读取 Codex 归档

Resumed segments count as one conversation. Child logs that mark copied parent history as inherited do not add that usage a second time.

续接分段合并为一个会话，子任务中标记为继承的历史用量只在父会话统计。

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
  - While running, the app normally checks OpenRouter prices every 15 minutes. It stores daily rates in `price_history.sqlite3` and uses the first available rates to estimate earlier usage.
- **Local usage ledger / 本地用量账本**
  - The ledger retains previously recorded usage when source logs are deleted. Events missing from both the logs and the ledger cannot be reconstructed from switch times.
- **Desktop integration / 桌面集成**
  - **macOS**: Native Cocoa + WKWebView menu bar app (`arm64` + `x86_64` Universal, MacBook notch-aware fallback window).
  - **Windows 10/11**: Zero-dependency Win32 System Tray icon (`ctypes` `Shell_NotifyIconW`) + compact and full Edge/Chrome `--app` windows + windowless Startup autostart.
  - **Linux**: XDG desktop launcher + autostart + authenticated `127.0.0.1` loopback service.
- **Privacy & Bilingual UI / 隐私脱敏与中英双语**
  - Account filters use opaque IDs. Privacy mode replaces account aliases and conversation titles with generic labels. Switch between **中文 / English** at any time.

---

## 🚀 Quick Start / 三平台安装指南

### 🍎 macOS (13.0+ · Apple Silicon & Intel Universal)

**Build and install from source / 源码编译安装**
```bash
git clone https://github.com/BeztBL/ai-usage-hub.git
cd ai-usage-hub
sh install.sh
```
*(Requires Xcode Command Line Tools `xcode-select --install` and system Python 3.9+.)*

Or extract `AIUsageHub-macOS-Universal.zip` from **Releases** and double-click `Install_AIUsageHub.command` next to the app. The Universal build uses an ad hoc signature. macOS may request confirmation.

---

### 🪟 Windows (10 / 11)

Requires [Python 3.9+](https://www.python.org/downloads/) (`winget install Python.Python.3.12`).

**Option A — Double-click Installer:**
Extract the entire [Windows ZIP](https://github.com/BeztBL/ai-usage-hub/releases/download/v1.7.0/AIUsageHub-Windows.zip) and double-click **`Install_AIUsageHub_Windows.bat`** (copies program files to `%LOCALAPPDATA%\AIUsageHub\program`, creates Desktop & Start Menu shortcuts, and launches the Windows System Tray icon + standalone Edge/Chrome app window).

安装 Python 3.9 或更高版本，完整解压 Windows 压缩包，双击 **`Install_AIUsageHub_Windows.bat`** 即可安装或升级。安装程序会保留本机用量账本。左键点击托盘图标打开小窗，选择「打开完整看板」或「个性化」。若未找到 Edge 或 Chrome，将使用默认浏览器。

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

## Local data and privacy / 本地数据与隐私

The app keeps its switch and quota history in `codex_attribution.json`. It links hashed account or profile IDs to known successful switch times, observation times and subscription quota resets, including window lengths. API entries also include the provider name. This matching uses local metadata and does not read Switcher API keys. Hashed identifiers can still link observations over time. Keep the file private alongside `usage_ledger_v2.json`, which may contain original IDs, paths and titles.

应用将切换与额度匹配记录保存在数据目录的 `codex_attribution.json` 中。文件用账号或配置 ID 的哈希值关联已知的成功切换时刻、观察时刻、订阅额度窗口长度和重置时刻。API 记录还含服务商名称。匹配过程使用本地元数据，不读取切换器的 API 密钥。哈希值仍可关联多次记录。请妥善保管该文件和可能含原始标识、路径及标题的 `usage_ledger_v2.json`。

Set `"privacyMode": true` in `pricing.json` or start the app with `AI_USAGE_HUB_PRIVACY=1` before exporting or sharing a screenshot. This hides account aliases, suffixes and conversation titles in the dashboard and newly generated HTML reports. It leaves the ledger and earlier exports unchanged.

分享截图或导出详单前，可在 `pricing.json` 中设置 `"privacyMode": true`，或以 `AI_USAGE_HUB_PRIVACY=1` 启动应用。隐私模式会隐藏看板和新导出详单中的账号别名、尾号和会话标题，已有账本和旧版导出文件保持原样。

| Platform / 平台 | Default data directory / 默认数据目录 |
| --- | --- |
| macOS | `~/Library/Application Support/AIUsageHub` |
| Windows | `%LOCALAPPDATA%\AIUsageHub` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/AIUsageHub` |

## ⚙️ CLI & Environment Variables / 命令行与环境变量

```bash
python3 engine.py --cli           # Print terminal usage summary table
python3 engine.py --html          # Export full HTML ledger report
python3 engine.py --sync-or       # Force refresh OpenRouter model pricing
```

- `AI_USAGE_HUB_DATA_DIR` sets the storage directory for the ledger, attribution cache, configuration and prices.
- `AI_USAGE_HUB_OFFLINE=1` disables price downloads and uses saved prices or fallback rates.
- `AI_USAGE_HUB_PRIVACY=1` hides account aliases, suffixes and session titles in the dashboard and new HTML reports.

---

## 🗂 Repository Layout / 目录结构

- `Sources/main.m` — Native macOS Cocoa + WebKit menu bar & notch-aware popover host
- `desktop_app.py` / `win_tray.py` — Authenticated `127.0.0.1` loopback host & Win32 `ctypes` System Tray
- `engine.py` / `gemini_usage.py` — Incremental multi-agent transcript parser & daily price resolver
- `codex_attribution.py` — Codex event attribution and local matching of switch times and quota resets
- `discovery.py` / `compat.py` — Three-OS path discovery, Python 3.9+ `zstd`/`TOML` fallbacks & file locks
- `dashboard.html` / `explorer.html` — Bilingual compact dashboard, usage explorer and preferences
- `cosmos.css` / `preferences.js` — Shared glass styling, subscription settings and live preview
- `desktop_bridge.js` — Authenticated local dashboard requests and window synchronization on Windows and Linux
- `scripts/{macos,windows,linux}/` — Platform installers & packaging helpers
- `tests/` — Isolated cross-platform regression test suite

## 📄 License

[MIT](LICENSE)
