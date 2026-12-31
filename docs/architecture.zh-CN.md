[Aster 项目首页](../README.zh-CN.md) · [English](architecture.md) · [使用指南](usage.zh-CN.md)

# Aster 如何统计用量

Python 引擎读取本机会话和导入的账单记录，逐条判断 Codex 用量属于哪个账号，再按本地日期估算费用。桌面看板、命令行摘要和 HTML 报告共用这套引擎。界面操作见[使用指南](usage.zh-CN.md)。

## 数据来源

| 来源 | 引擎读取的位置 |
| --- | --- |
| Codex | 各个 Codex 主目录下的 `sessions/` 和 `archived_sessions/`。默认主目录为 `~/.codex`。引擎以只读方式打开兼容的 `state_*.sqlite` 数据库，读取会话汇总。 |
| Claude Code | `~/.claude/projects/` 下的会话日志。日志缺失时，保留下来的 `.claude.json` 项目快照可能提供会话汇总。 |
| Gemini CLI | `~/.gemini/tmp/*/chats/` 下的会话文件和子目录中的 JSONL 日志。 |
| Antigravity | `~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl`。 |
| DeepSeek Harness | `~/.dsh/storages/session_projcache/sessions/` 下的 JSON 会话文件。 |
| xAI | 手动导入的统一账单 CSV，最大 100 MiB。按账单条目 ID 匹配用量记录，支持 Grok 的 Token 和 Imagine 的媒体用量。 |

[目录发现逻辑](../discovery.py)会检查已有的候选目录并去重，包括 Windows 应用数据目录和 XDG 目录。仅凭服务商配置无法判断请求是否实际发生。删除源日志后，账本仍可能保留已统计的用量。如果日志和账本中都没有对应记录，仅凭切换历史无法还原用量。

## Codex 日志与归档

- **会话计数**。同一对话续接产生的多个分段合并为一个会话。子任务中标记为从父会话继承的用量不会重复统计。
- **会话树**。引擎利用本地 Codex 日志和数据库记录中的子代理启动关系，把直接父子关系转换为匿名会话编号。看板先按时间、账号和模型筛选明细，再沿父子关系汇总。每条明细只归属原会话，选择重叠分支时仅计算一次。全局账本不另写入分支合计。
- **增量读取 JSONL**。从上次保存的行边界继续读取前，引擎会核对文件身份，并从已读部分的开头、中间和末尾各抽查最多 4 KiB。末尾未完成的一行会再次读取。文件同时发生追加和局部改写时，抽样范围外的改动可能被漏掉。
- **压缩归档**。发生变化的 `.jsonl.zst` 文件从头读取。解码器按优先级依次为 Python 3.14+ 的 `compression.zstd`、可选的 `zstandard` 包、`zstd` 命令和支持 `zlib.createZstdDecompress` 的 Node.js。
- **明细缺失**。解码失败时，引擎可保留原有记录，或使用本机数据库中的会话总量。如果只剩数据库总量，引擎按 85% 缓存读取、13% 未缓存输入、其余为输出进行估算，缓存写入记为零。此时即便总量已知，费用和缓存指标仍是估算值。

## Codex 用量归属

**当前账号**显示所选配置。**最近计入**标记最近一条时间明确的 Token 记录所属的来源。筛选看板不会改变当前配置。本地历史无法验证请求实际发往哪个服务。

[归属逻辑](../codex_attribution.py)会逐条判断，因此同一会话前后的用量可以分别归入不同账号。

1. 优先采用事件明示的账号 ID。若缺少 ID 且时间明确，尝试唯一匹配 5 小时或每周额度的重置时刻。匹配结果指向多个账号时，保留为未归属。
2. 自定义 API 配置若有专属的服务商标识，即使事件没有时间戳，也能确认归属。共用标识时，需要匹配可靠的切换时段，否则只按服务商汇总，并将具体配置标记为待确认。
3. 只有默认 `~/.codex` 目录中时间明确的事件，才能参考已知的成功切换时刻。只有会话级账号线索时，可标记为会话推定。证据不足或互相矛盾时，用量可能保留为未归属。

展开**统计说明**可查看推定归属的 Token 数量。切换器元数据是可选来源，匹配过程使用本地元数据，不读取切换器的 API 密钥。

## 价格与指标

运行期间，引擎通常每 15 分钟检查一次 OpenRouter 报价，下载失败后等待 5 分钟再重试。每笔用量取本地当日或此前最近一次保存的价格快照。早于首次记录的用量按初始快照估算，可能与服务商当时的报价有差异。

普通文本用量依次尝试匹配标准化后的目录报价、内置价格、目录中的部分匹配项、`pricing.json` 本地规则和兜底费率。xAI 的模型与媒体用量单独计价。缺少报价的 xAI 记录仍计入 Token 总量，金额只汇总有报价的项目。实际扣费以服务商账单为准。

| 指标 | 计算方式 |
| --- | --- |
| Token 总量 | 未缓存输入量 + 缓存读取量 + 缓存写入量 + 输出量。 |
| 缓存命中率 | 缓存读取量 ÷（未缓存输入量 + 缓存读取量 + 缓存写入量）。 |
| 等效 API 费用 | 各类 Token 数量分别乘以每百万 Token 的美元单价，除以一百万后求和，再加上有报价的媒体费用。 |
| 缓存费用节省率 | （全部输入按未缓存单价计算的费用 − 等效费用）÷ 全部输入按未缓存单价计算的费用。摘要显示范围为 0% 至 99%。 |
| 近期活动 | 近 5 分钟用量和分时图只统计时间明确的事件。按日补录、汇总记录和时间估算记录仍计入每日总量。 |
| 订阅对比 | Codex 仅计入已归属订阅账号的用量，含推定归属。自定义 API 和未归属用量不参与此项比较。 |

## 本机文件与隐私

为保留旧版数据，Aster 沿用原来的 `AIUsageHub` 目录。

| 平台 | 默认目录 |
| --- | --- |
| macOS | `~/Library/Application Support/AIUsageHub` |
| Windows | `%LOCALAPPDATA%\AIUsageHub` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/AIUsageHub` |

| 文件或目录 | 内容 |
| --- | --- |
| `.release-updates.json`、`.floating-window.json` | 正式版信息缓存与提醒设置，以及 Windows 悬浮窗开关和位置。 |
| `usage_ledger_v2.json` | 会话账本，可能含原始标识、文件路径和标题。 |
| `codex_attribution.json` | 账号或配置标识的哈希值、服务商名称、切换与观察时刻、额度窗口和重置时间。哈希值仍能关联多次记录。 |
| `codex_profile_history.json` | 可选的 Codex 官网按日汇总。仅对已结束的日期补足高于本机记录的差额，Token 分类按权重估算。 |
| `xai_usage.sqlite3` | 导入的 xAI 账单记录。 |
| `pricing.json`、`openrouter_prices.json`、`price_history.sqlite3` | 本地设置、模型价格缓存和每日价格快照。 |
| `Accounts/` | 本机凭据、配置元数据和恢复数据。Aster 不对账号文件加密。 |
| `usage_report.html` | 通过 `--html` 生成的报告。 |

启动前，在 `pricing.json` 文件中设置 `"privacyMode": true` 或设置环境变量 `AI_USAGE_HUB_PRIVACY=1`，可以隐藏看板和新报告中的账号别名、尾号及会话标题。已有账本和旧报告保持原样。分享截图前请关闭账号编辑和切换确认窗口，它们仍可能显示目标地址。请勿将数据目录附在公开的 Issue 中。详见[安全说明](../SECURITY.md)。

## 命令行

在**仓库根目录**使用 Python 3.9+，按需单独运行命令。Windows 上可按实际安装情况将 `python3` 替换为 `python`。这些命令会使用本机数据目录，可能更新账本或价格记录。

```sh
python3 engine.py --cli                       # 输出终端摘要
python3 engine.py --html                      # 生成报告并输出文件路径
python3 engine.py --sync-or --cli             # 刷新报价后输出摘要
python3 engine.py --import-xai-csv "usage.csv" # 导入 xAI 统一账单
```

### 环境变量

| 变量 | 用途 |
| --- | --- |
| `CODEX_CLI_PATH` | 可信 Codex 可执行文件的绝对路径。Windows 上使用原生 `codex.exe`。 |
| `CODEX_HOME` | 当前 Codex 主目录，默认为 `~/.codex`。扫描范围仍可能包含其他主目录。 |
| `AI_USAGE_HUB_CODEX_HOMES`、`AI_USAGE_HUB_CLAUDE_HOMES` | 扩展搜索目录，多个目录用系统路径分隔符隔开。 |
| `CLAUDE_CONFIG_DIR` | 指定 Claude 会话日志根目录，替代常规的日志目录搜索。 |
| `GEMINI_HOME`、`GEMINI_CLI_HOME` | 前者指向与 Antigravity 共用的 Gemini 目录。查找 Gemini CLI 日志时，还会检查后者下的 `.gemini` 目录。 |
| `AI_USAGE_HUB_DSH_SESSIONS` | 指定 DeepSeek 会话目录。 |
| `AI_USAGE_HUB_DATA_DIR` | 修改命令行及 Windows、Linux 桌面端的数据目录。macOS 原生应用会将自己的 Application Support 路径传给引擎。 |
| `AI_USAGE_HUB_OFFLINE=1` | 关闭版本检查及价格下载，使用 `--sync-or` 时也生效。登录、刷新额度和 Codex 请求仍可联网。 |
| `AI_USAGE_HUB_MANUAL_RESTART=1` | Windows 上关闭可选的自动重启。 |
| `AI_USAGE_HUB_PRIVACY=1` | 启用上文所述的界面及报告脱敏。 |

## 桌面架构与源码索引

| 文件 | 职责 |
| --- | --- |
| [engine.py](../engine.py)、[gemini_usage.py](../gemini_usage.py)、[compat.py](../compat.py) | 更新账本、解析用量、估价、生成报告，提供文件锁及 Zstandard 和 TOML 兼容处理。 |
| [Sources/main.m](../Sources/main.m)、[Sources/Accounts/](../Sources/Accounts/) | macOS 原生 Cocoa 菜单栏、适配刘海屏的小窗、WKWebView 通信桥，以及完整版的 Swift 账号管理。 |
| [desktop_app.py](../desktop_app.py)、[win_tray.py](../win_tray.py)、[desktop_bridge.js](../desktop_bridge.js) | Windows 和 Linux 在 `127.0.0.1` 上提供本机服务，API 调用需认证。Windows 另有原生托盘图标。 |
| [linux_app.py](../linux_app.py), [win_codex_restart.py](../win_codex_restart.py) | Linux 默认浏览器与可用屏幕尺寸探测，Windows 商店版桌面端的可选重启。 |
| [desktop_accounts.py](../desktop_accounts.py)、[desktop_codex.py](../desktop_codex.py) | Windows 和 Linux 的账号存储、切换确认，以及用于登录和刷新额度的隔离式 CLI 会话。 |
| [dashboard.html](../dashboard.html)、[explorer.html](../explorer.html)、[preferences.js](../preferences.js)、[cosmos.css](../cosmos.css) | 中英双语小窗和完整看板、订阅设置、外观及实时预览。 |
| [scripts/](../scripts/)、[tests/](../tests/) | 各平台安装脚本、打包工具与回归测试。参见[安装说明](installation.zh-CN.md)与[贡献指南](../CONTRIBUTING.md)。 |
