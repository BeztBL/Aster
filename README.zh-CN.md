<p align="center">
  <img src="assets/app.png" width="76" height="76" alt="">
</p>

<h1 align="center">Aster</h1>

<p align="center">
  <strong>统计 AI 编程用量，对比订阅月费和 API 费用，切换 Codex 账号。</strong><br>
  macOS · Windows · Linux
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong>
  &nbsp; | &nbsp; <a href="#install"><strong>下载</strong></a>
  &nbsp; · &nbsp; <a href="docs/installation.zh-CN.md">安装指南</a>
  &nbsp; · &nbsp; <a href="docs/usage.zh-CN.md">使用指南</a>
</p>

这个月哪个模型用得最多？同样的用量如果按 API 计费，要花多少钱？Aster 会在本机汇总已有的用量记录，**无需添加账号即可查看看板**。

![Aster 用量看板，展示用量趋势、等效 API 费用、模型排行与 Token 构成](assets/preview.png)

*图中为模拟数据。当天的 1,354 万 Token 按 API 单价估算约为 29.97 美元，实际扣费请以服务商账单为准。*

## Aster 能做什么

- **汇总六个来源。** 自动读取 Codex、Claude Code、Gemini CLI、Antigravity 和 DeepSeek Harness 的本机记录，也支持导入 xAI 账单 CSV。
- **对比订阅与按量计费。** 填入实际月费，就能与当月用量的等效 API 费用对比。换过套餐时，可以单独修改某个月的金额。
- **管理 Codex 账号。** 查看剩余额度，在订阅账号和自定义 API 之间切换。筛选历史用量不会改变当前账号。
- **查看额度更新时间。** 打开悬浮窗会检查当前订阅，展开账号列表会分别查询各订阅的 5 小时和每周剩余额度。查询失败时会标记旧数据，过了重置时间的数值会隐藏。自定义 API 不参与查询。
- **查找用量高峰的原因。** 选定时段，按模型、会话或 Codex 账号查看明细。用量记录保存在本机。

<p align="center">
  <img src="assets/compact.png" width="39%" alt="Aster 小窗，展示近期用量和订阅月费对比">
  &nbsp;&nbsp;
  <img src="assets/codex-accounts.png" width="39%" alt="Codex 账号菜单，展示各账号剩余额度和自定义 API 配置">
</p>
<p align="center"><sub>用量小窗与账号切换菜单，截图使用示例账号。</sub></p>

<a id="install"></a>

## 下载 Aster

| 系统 | 下载最新正式版 | 完整解压后运行 |
| --- | --- | --- |
| macOS 14+ · Intel 与 Apple Silicon | [Aster 通用版](https://github.com/BeztBL/Aster/releases/latest/download/Aster-macOS-Universal.zip) | `Install_Aster.command` |
| Windows 10 / 11 | [Aster Windows 版](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Windows.zip) | `Install_AIUsageHub_Windows.bat` |
| Linux · x86_64 与 ARM64 | [Aster Linux 版](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Linux.tar.gz) | `sh install.sh` |
| macOS 13+ · 仅用量看板 | [AI Usage Hub 通用版](https://github.com/BeztBL/Aster/releases/latest/download/AIUsageHub-macOS-Universal.zip) | `Install_AIUsageHub.command` |

macOS 14 及以上需要切换账号时，请选 **Aster 通用版**。两个 Mac 版本均使用本地签名，未经 Apple 公证。升级前请退出旧版，原 AI Usage Hub 用量账本会继续沿用。

用量看板需要 Python 3.9 或更高版本。Windows 和 Linux 推荐 Python 3.11 及以上，使用 3.9–3.10 修改已有 Codex 配置时需安装 `tomli`。通过浏览器登录和刷新订阅额度需要可用的 Codex CLI。

[安装与常见问题](docs/installation.zh-CN.md) · [安装包校验值](https://github.com/BeztBL/Aster/releases/latest/download/SHA256SUMS.txt) · [发布说明](https://github.com/BeztBL/Aster/releases/latest)

## 第一次对比订阅月费

1. 从小窗打开完整看板，进入「个性化 → 订阅月费」。
2. 核对订阅月份，按美元填写实际月费。
3. 查看「等效价值 / 月费」和「回本进度」。Codex 只统计归属到订阅账号的用量，包含推定归属，排除自定义 API 和未归属用量。

Aster 默认从 OpenRouter 获取公开价格。登录和刷新额度时会连接账号服务。凭据和恢复副本保存在本机，请妥善保管数据目录。[了解隐私与存储](SECURITY.md)

[使用指南](docs/usage.zh-CN.md) · [账号切换验收用例](docs/account-checks.zh-CN.md) · [工作原理](docs/architecture.zh-CN.md) · [参与开发](CONTRIBUTING.md) · [MIT 许可证](LICENSE)
