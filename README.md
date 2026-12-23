<p align="center">
  <img src="assets/app.png" width="80" height="80" alt="">
</p>

<h1 align="center">Aster</h1>

<p align="center">
  <strong>AI 编程用量分析与 Codex 账号管理</strong><br>
  Track token usage, compare API costs with subscriptions, and switch Codex accounts.
</p>

<p align="center">
  <a href="https://github.com/BeztBL/Aster/releases/tag/v1.9.0"><strong>下载 Aster v1.9.0 · Download</strong></a>
  &nbsp; · &nbsp; <a href="#install">安装指南 · Installation</a>
  &nbsp; · &nbsp; <a href="SECURITY.md">隐私与安全 · Privacy</a>
</p>

![Aster 用量看板，显示各模型的 Token 用量、等效 API 费用与缓存命中率 · Dashboard with sample data](assets/preview.png)

Aster 在本机汇总 Codex、Claude Code、Gemini CLI、Antigravity 和 DeepSeek Harness 的用量记录，也支持导入 xAI 账单 CSV。按模型、账号或会话查看明细，用历史 API 单价估算同等用量的费用，再与订阅月费对比。

Aster reads local coding logs and xAI billing exports on macOS, Windows and Linux. Explore usage by model, account or conversation. The ledger stays on your device. Cost estimates use historical OpenRouter prices. Check your provider’s invoice for actual charges.

## 查看用量与切换账号 · Codex accounts

**查看历史记录只会筛选看板。** 要切换 Codex 的实际账号，请打开账号菜单，核对目标账号或 API 地址后再确认。使用中的账号和最近一笔用量所属的账号可能不同。

**Filtering usage leaves your active account unchanged.** Open the account menu to switch, then verify the destination before confirming. The last recorded request may belong to a different account.

<p align="center">
  <img src="assets/compact.png" width="39%" alt="Aster 小窗，显示近期用量和订阅额度 · Compact dashboard">
  &nbsp;&nbsp;
  <img src="assets/codex-accounts.png" width="39%" alt="Codex 账号切换菜单 · Codex account picker">
</p>

<p align="center"><sub>截图使用模拟数据和示例账号 · All screenshots use sample data and accounts.</sub></p>

<a id="install"></a>

## 下载与安装 · Installation

| 系统 · Platform | 下载 · Download | 解压后运行 · Run after extracting |
| --- | --- | --- |
| macOS 14+ · Intel & Apple Silicon | [Aster Universal](https://github.com/BeztBL/Aster/releases/download/v1.9.0/Aster-macOS-Universal.zip) | `Install_Aster.command` |
| Windows 10 / 11 | [Aster Windows](https://github.com/BeztBL/Aster/releases/download/v1.9.0/Aster-Windows.zip) | `Install_AIUsageHub_Windows.bat` |
| Linux | [Aster Linux](https://github.com/BeztBL/Aster/releases/download/v1.9.0/Aster-Linux.tar.gz) | `sh install.sh` |
| macOS 13+ · 仅看板 / Dashboard only | [AI Usage Hub Universal](https://github.com/BeztBL/Aster/releases/download/v1.9.0/AIUsageHub-macOS-Universal.zip) | `Install_AIUsageHub.command` |

升级前请退出旧版。原 AI Usage Hub 的账本和数据目录继续沿用。需安装 Python 3.9+，Windows 和 Linux 推荐 3.11+。登录与刷新订阅额度需安装 Codex CLI。macOS 安装包使用本地签名，未经 Apple 公证。

Quit the previous version before upgrading. Aster reuses the AI Usage Hub ledger and data directory. Install Python 3.9+ (3.11+ recommended for Windows and Linux). Browser sign-in and quota refresh require the Codex CLI. The macOS builds are ad hoc signed and have not been notarized by Apple.

[安装包校验值 · Checksums](https://github.com/BeztBL/Aster/releases/download/v1.9.0/SHA256SUMS.txt) · [发布说明 · Release notes](https://github.com/BeztBL/Aster/releases/tag/v1.9.0)

<details>
<summary>按系统安装与从源码构建 · Platform instructions and source builds</summary>

### macOS · Apple Silicon & Intel

To build from source with Xcode Command Line Tools and Python 3.9+, run these commands from the repo root on macOS 14+.

```sh
zsh build.sh --aster
open dist/Aster.app
```

Use `zsh build.sh --aster --universal` for both CPU architectures. The standard `zsh build.sh` and `sh install.sh` on Mac build the macOS 13+ dashboard without account management.

---

### Windows (10 / 11)

Requires [Python 3.9+](https://www.python.org/downloads/) (`winget install Python.Python.3.12`).

**Double-click installer**

Extract the entire [Windows ZIP](https://github.com/BeztBL/Aster/releases/download/v1.9.0/Aster-Windows.zip) and double-click **`Install_AIUsageHub_Windows.bat`** (copies program files to `%LOCALAPPDATA%\AIUsageHub\program`, creates Desktop & Start Menu shortcuts, and launches the Windows System Tray icon + standalone Edge/Chrome app window).

安装 Python 3.9 或更高版本，完整解压 Windows 压缩包，双击 **`Install_AIUsageHub_Windows.bat`** 即可安装或升级。安装程序会保留本机用量账本。左键点击托盘图标打开小窗，选择「打开完整看板」或「个性化」。若未找到 Edge 或 Chrome，将使用默认浏览器。

**PowerShell or direct launch**

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install.ps1
# Or run directly without installing:
python windows_app.py
```

---

### Linux (x86_64 & ARM64)

Requires `python3` (3.9+).

```bash
sh install.sh
# Or run directly:
python3 linux_app.py
```
Use `sh install.sh --no-launch` for a headless install. Installs to `${XDG_DATA_HOME:-~/.local/share}/AIUsageHub/program` and registers an application desktop launcher.

---

</details>

## 账号设置 · Account setup

1. **Manage accounts → Add account** opens browser sign-in or custom API setup. Windows and Linux can also save an active Codex file login. Aster on macOS supports migration from Codex Account Switcher under its [MIT license](Sources/Accounts/LICENSE.txt).
   - 在「管理账号 → 添加账号」中选择浏览器登录或自定义 API。Windows 和 Linux 也可以保存当前 Codex 文件登录。macOS 版支持迁移原 Codex Account Switcher 的配置。
2. **Custom API** takes a Base URL and key for a Responses API compatible provider. Name and model are optional. Use HTTPS, or HTTP for loopback. A change of destination requires a new key.
   - 「自定义 API」手动填写兼容 Responses API 的服务地址和密钥，名称与模型选填。地址使用 HTTPS，本机回环地址也可使用 HTTP。修改地址时需重新输入密钥。
3. **Finish tasks before switching** and verify the account or URL shown in the confirmation. The Mac app coordinates a Codex Desktop restart. On Windows and Linux, close clients using that Codex home first. Confirm the switch and reopen them manually. Use **Restore original settings** in the manager to return to the configuration saved before switching.
   - **切换前请先完成任务**并核对目标账号或地址。macOS 版会协调重启 Codex 桌面端。Windows 和 Linux 需要先退出使用该配置的客户端，确认切换后手动重开，也可以在管理页选择「恢复原配置」。

On Windows and Linux, Python 3.9–3.10 needs `tomli` to edit existing TOML files. The dashboard itself needs no pip dependencies. Credentials and recovery copies are stored locally. Review [how Aster handles credentials](SECURITY.md) before sharing screenshots, backups or logs.

Windows 和 Linux 下，Python 3.9–3.10 修改已有 TOML 文件需安装 `tomli`。基础看板无需第三方 Python 包。凭据和恢复副本保存在本机，分享截图、备份或日志前请查看[隐私说明](SECURITY.md)。

## 用量看板 · Dashboard

**Open the full dashboard from the compact window.** Keep your current platform, account and time range while you explore model usage, session activity and attribution evidence. Select **Customize → Popover** to preview glass transparency (0–100%, default 92%), choose visible platforms and sections, and set a start date for Total. **Subscriptions** supports monthly overrides for each platform.

**从小窗打开完整看板**，沿用当前平台、账号和时间范围，按模型、会话或归属依据查看明细。进入「个性化 → 悬浮窗」可预览玻璃通透度（0–100%，默认 92%）、选择显示平台和模块，或设置总计起始日。进入「订阅月费」可按平台设置月费，并单独调整某个月的金额。

macOS uses native background blur. Windows and Linux render glass over an in-app background.

macOS 使用系统背景模糊，Windows 和 Linux 透出应用内背景。

### 用量归属 · Codex attribution

- **Active / 当前账号** — The configuration selected in Aster or Codex Account Switcher. **Last logged / 最近计入** marks the source of the latest timestamped token event. Selecting a row filters the dashboard without changing your configuration.
  - “当前账号”显示所选配置，“最近计入”标记最近一条带时间的 Token 记录所对应的来源。两者可以不同。点击来源只筛选用量，不会切换账号。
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

<details>
<summary>数据来源、价格记录与桌面集成 · Sources, pricing and desktop integration</summary>

- **六个用量来源 · Supported sources**
  - **Google Antigravity** (`~/.gemini/antigravity`)
  - **Claude Code** (`~/.claude` / `%APPDATA%\Claude` / `$XDG_CONFIG_HOME/claude`)
  - **OpenAI Codex** (`~/.codex` / `%APPDATA%\Codex`, `.jsonl.zst` rollouts + multi-account & API attribution)
  - **Gemini CLI** (`~/.gemini/tmp/*/chats`)
  - **DeepSeek Harness** (`dsh`) (`~/.dsh`)
  - **xAI Unified Billing CSV** (one-click CSV import with Grok & Imagine metering)
- **每日价格记录 · Daily OpenRouter prices**
  - While running, the app normally checks OpenRouter prices every 15 minutes. It stores daily rates in `price_history.sqlite3` and uses the first available rates to estimate earlier usage.
- **Local usage ledger / 本地用量账本**
  - The ledger retains previously recorded usage when source logs are deleted. Events missing from both the logs and the ledger cannot be reconstructed from switch times.
- **Desktop integration / 桌面集成**
  - **macOS**: Native Cocoa + WKWebView menu bar app (`arm64` + `x86_64` Universal, MacBook notch-aware fallback window).
  - **Windows 10/11**: Zero-dependency Win32 System Tray icon (`ctypes` `Shell_NotifyIconW`) + compact and full Edge/Chrome `--app` windows + windowless Startup autostart.
  - **Linux**: XDG desktop launcher + autostart + authenticated `127.0.0.1` loopback service.
- **Privacy & Bilingual UI / 隐私脱敏与中英双语**
  - Account filters use opaque IDs. Privacy mode replaces account aliases and conversation titles with generic labels. Switch between **中文 / English** at any time.

</details>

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

## 命令行与环境变量 · CLI and environment variables

```bash
python3 engine.py --cli           # Print terminal usage summary table
python3 engine.py --html          # Export full HTML ledger report
python3 engine.py --sync-or       # Force refresh OpenRouter model pricing
```

- `CODEX_CLI_PATH` can specify the absolute path to a trusted Codex executable. On Windows, use the native `codex.exe`.
- `CODEX_HOME` selects the active Codex directory (default `~/.codex`).
- `AI_USAGE_HUB_DATA_DIR` sets the storage directory for the ledger, attribution cache, configuration and prices.
- `AI_USAGE_HUB_OFFLINE=1` disables price downloads and uses saved prices or fallback rates.
- `AI_USAGE_HUB_PRIVACY=1` hides account aliases, suffixes and session titles in the dashboard and new HTML reports.

---

## 目录结构 · Repository layout

- `Sources/main.m` — Native macOS Cocoa + WebKit menu bar & notch-aware popover host
- `desktop_app.py` / `win_tray.py` — Authenticated `127.0.0.1` loopback host & Win32 `ctypes` System Tray
- `engine.py` / `gemini_usage.py` — Incremental multi-agent transcript parser & daily price resolver
- `codex_attribution.py` — Codex event attribution and local matching of switch times and quota resets
- `discovery.py` / `compat.py` — Three-OS path discovery, Python 3.9+ `zstd`/`TOML` fallbacks & file locks
- `dashboard.html` / `explorer.html` — Bilingual compact dashboard, usage explorer and preferences
- `cosmos.css` / `preferences.js` — Shared glass styling, subscription settings and live preview
- `Sources/Accounts/` — Native account management and switching on macOS
- `desktop_accounts.py` / `desktop_codex.py` — Local Windows and Linux profile store, switch confirmation and scoped CLI sessions
- `desktop_bridge.js` — Authenticated local dashboard requests and window synchronization on Windows and Linux
- `scripts/{macos,windows,linux}/` — Platform installers & packaging helpers
- `tests/` — Isolated cross-platform regression test suite

## License

[MIT](LICENSE)
