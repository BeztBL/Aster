<p align="center">
  <img src="assets/app.png" width="72" height="72" alt="">
</p>

<h1 align="center">Aster 2.1.0</h1>

<p align="center"><strong>按会话统计 AI 编程用量，估算 API 费用，查看 Codex 剩余额度。</strong></p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/releases/tag/v2.1.0">发布说明</a> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/blob/main/docs/installation.zh-CN.md">安装指南</a> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/blob/main/docs/usage.zh-CN.md">使用指南</a>
</p>

<p align="center">
  <strong>下载</strong> &nbsp;
  <a href="https://github.com/BeztBL/Aster/releases/latest/download/Aster-macOS-Universal.zip">macOS</a> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/releases/latest/download/Aster-Windows.zip">Windows</a> &nbsp; · &nbsp;
  <a href="https://github.com/BeztBL/Aster/releases/latest/download/Aster-Linux.tar.gz">Linux</a> &nbsp; · &nbsp;
  <a href="#install">系统要求</a>
</p>

![Aster 会话统计。勾选三个会话后，顶部汇总 Token 用量、输入输出、缓存读写与等效 API 价值。](docs/images/v2.1/sessions.zh-CN.jpg)

<p align="center"><sub>图中已选 3 个会话，使用模拟数据。等效 API 价值为估算值，实际费用以账单为准。</sub></p>

## 一个任务用了多少 Token？

打开完整看板的「会话统计」，搜索会话名称或粘贴 Codex 会话链接。勾选一行，即可查看输入、缓存读写、输出和等效 API 价值。如果一个任务分散在几次对话中，继续搜索并勾选，顶部会自动合计。

想看会话从开始到现在的全部用量，时间范围选「全部」，再清除模型和账号筛选。点击「查看明细」可逐条核对调用记录。没有会话编号的记录会单独列出。

**查看用量无需登录。** Aster 读取本机已有的 Codex、Claude Code、Gemini CLI、Antigravity 和 DeepSeek Harness 记录，也支持导入 xAI 账单 CSV。

<details>
<summary>查看用量趋势和账号额度的看板示例</summary>

![Aster 用量看板。左侧为模拟用量趋势和等效 API 价值，右侧为 Pro100 账号、额度与平台分布。](docs/images/v2/dashboard.zh-CN.jpg)

</details>

## 工作时随时看用量

macOS 可从菜单栏打开 Aster。Windows 和 Linux 在支持独立窗口的浏览器中优先以小窗打开，拉宽后可并排查看用量趋势和账号详情。

**Windows 桌面悬浮窗**　进入「个性化 → 悬浮窗」，打开「桌面悬浮窗」，即可置顶显示今日全平台 Token 和当前订阅账号的 5 小时剩余额度。拖动可调整位置，单击可打开看板。同时开启「开机自动启动」，下次登录后会恢复悬浮窗和位置。两项默认关闭，悬浮窗需要 Python 的 Tcl/Tk 组件。

**新版提醒**　macOS、Windows 和 Linux 版 Aster 运行时默认约每 6 小时检查一次 GitHub 正式版。进入「个性化 → 系统 → 版本更新」可查看更新日志、手动检查或关闭自动检查。安装包由你自行下载和安装。

## 切换前先看剩余额度

打开账号列表，核对账号名旁的套餐、5 小时和每周剩余额度。Aster 分别刷新各订阅，保留上次成功读取的时间。过了重置时间的数值会隐藏。自定义 API 需要填写服务地址和密钥，不参与订阅额度查询。

在「管理账号」中，点击账号或 API 旁的垃圾桶即可移除本机保存的配置。移除正在使用的 API 前会请你确认恢复原配置。[了解移除的影响](docs/usage.zh-CN.md#移除账号或-api-配置)

如果 Codex 拒绝某个账号的登录凭据，Aster 会隐藏该账号的旧额度并提示「需重新登录」。其他账号仍会刷新。遇到网络超时，Aster 会自动重试。

<p align="center">
  <img src="docs/images/v2/compact.zh-CN.jpg" width="47%" alt="小窗中的用量与额度">
  &nbsp;
  <img src="docs/images/v2/accounts.zh-CN.jpg" width="47%" alt="示例账号、套餐和重置时间">
</p>

<a id="install"></a>

## 下载 Aster 2.1.0

| 系统 | 下载最新正式版 | 完整解压后运行 |
| --- | --- | --- |
| macOS 14+ · Intel 与 Apple Silicon | [Aster 通用版](https://github.com/BeztBL/Aster/releases/latest/download/Aster-macOS-Universal.zip) | `Install_Aster.command` |
| Windows 10 / 11 | [Aster Windows 版](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Windows.zip) | `Install_AIUsageHub_Windows.bat` |
| Linux · x86_64 与 ARM64 | [Aster Linux 版](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Linux.tar.gz) | `sh install.sh` |
| macOS 13+ · 仅用量看板 | [AI Usage Hub 通用版](https://github.com/BeztBL/Aster/releases/latest/download/AIUsageHub-macOS-Universal.zip) | `Install_AIUsageHub.command` |

**从 2.0.1 或更早版本升级？** 请先手动下载安装 2.1.0，之后就能收到新版提醒。安装前请退出旧版，原 AI Usage Hub 用量账本会继续沿用。

两个 Mac 版本均使用本地签名，未经 Apple 公证。仅含用量看板的 AI Usage Hub 版支持会话统计，不含 Codex 账号管理和新版提醒。

用量看板需要 Python 3.9 或更高版本。Windows 和 Linux 推荐 Python 3.11 及以上，使用 3.9–3.10 修改已有 Codex 配置时需安装 `tomli`。通过浏览器登录和刷新订阅额度需要可用的 Codex CLI。

切换前请先保存工作并核对目标地址。Windows 版检测到兼容的 Codex 桌面端和可选的 `pywin32` 后会提供「切换并重启」。若需手动重启，请按确认窗口的提示操作。

[安装与常见问题](docs/installation.zh-CN.md) · [安装包校验值](https://github.com/BeztBL/Aster/releases/latest/download/SHA256SUMS.txt) · [发布说明](https://github.com/BeztBL/Aster/releases/latest)

## 第一次对比订阅月费

1. 从小窗打开完整看板，进入「个性化 → 订阅月费」。
2. 核对订阅月份，按美元填写实际月费。
3. 查看「等效价值 / 月费」和「回本进度」。Codex 只统计归属到订阅账号的用量，包含推定归属，排除自定义 API 和未归属用量。

Aster 默认从 OpenRouter 获取公开价格，并从 GitHub 检查正式版更新。登录和刷新额度时会连接账号服务。凭据和恢复副本保存在本机，请妥善保管数据目录。[了解隐私与存储](SECURITY.md)

[使用指南](docs/usage.zh-CN.md) · [账号切换验收用例](docs/account-checks.zh-CN.md) · [工作原理](docs/architecture.zh-CN.md) · [参与开发](CONTRIBUTING.md) · [MIT 许可证](LICENSE)
