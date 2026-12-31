[Aster 项目首页](../README.zh-CN.md) · [English](installation.md) · [使用指南](usage.zh-CN.md)

# 安装与升级 Aster

## 选择安装包

按系统下载下表中的安装包，完整解压后再运行安装程序。发布页另附的源码包在 macOS 上需要自行构建。

| 系统 | 下载 | 解压后运行 |
| --- | --- | --- |
| macOS 14+，含 Codex 账号管理 | [Aster 通用版](https://github.com/BeztBL/Aster/releases/latest/download/Aster-macOS-Universal.zip) | `Install_Aster.command` |
| Windows 10 或 11 | [Aster Windows 版](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Windows.zip) | `Install_AIUsageHub_Windows.bat` |
| Linux（x86_64 或 ARM64） | [Aster Linux 版](https://github.com/BeztBL/Aster/releases/latest/download/Aster-Linux.tar.gz) | `sh install.sh` |
| macOS 13+，仅用量看板 | [AI Usage Hub 通用版](https://github.com/BeztBL/Aster/releases/latest/download/AIUsageHub-macOS-Universal.zip) | `Install_AIUsageHub.command` |

两个 Mac 版本都支持 Apple 芯片和 Intel 处理器。使用 macOS 13 时，请选仅含用量看板的版本。

**从 2.0.1 或更早版本升级**　请先手动下载安装一次。自 2.1.0 起，Aster 可在「个性化 → 系统 → 版本更新」中检查新版和查看更新日志。仅看板版 AI Usage Hub 不含更新提醒。

## 安装前准备

- **查看用量**需要 [Python 3.9 或更高版本](https://www.python.org/downloads/)。基础看板无需安装第三方 Python 包，也无需登录 Codex。
- **在 Windows 和 Linux 上切换 Codex 账号**建议使用 Python 3.11 或更高版本。若使用 Python 3.9 或 3.10，修改已有且非空的 `config.toml` 时，还需要在同一 Python 环境中安装 `tomli`。
- **浏览器登录和刷新订阅额度**需要 Aster 能找到 Codex CLI。macOS 版也会查找 Codex 桌面端自带的 CLI。

### 校验下载文件

在下载目录中运行对应命令，文件名按实际下载的安装包替换。将结果与 [SHA256SUMS.txt](https://github.com/BeztBL/Aster/releases/latest/download/SHA256SUMS.txt) 中同名文件的 SHA-256 值比对。若不一致，请停止安装，从[发布页](https://github.com/BeztBL/Aster/releases/latest)重新下载。

| 系统 | 命令 |
| --- | --- |
| macOS | `shasum -a 256 Aster-macOS-Universal.zip` |
| Windows PowerShell | `Get-FileHash .\Aster-Windows.zip -Algorithm SHA256` |
| Linux | `sha256sum Aster-Linux.tar.gz` |

## 安装与启动

**升级前请先退出 Aster 和 AI Usage Hub。** 使用原来的系统用户运行新版安装程序，沿用本地账本。Windows 和 Linux 用户若已设置 `AI_USAGE_HUB_DATA_DIR`，请保留原值。

### macOS

将安装脚本和对应的 `.app` 保留在同一个解压目录中，双击 `.command` 文件。安装程序会把应用安装到 `/Applications` 并启动。打开后可从菜单栏查看用量。

升级 Aster 时，如果系统已加载指向当前 Aster 的默认登录项，安装程序会重新加载它，避免 macOS 继续按旧版签名启动应用。新版启动失败时，安装程序会尝试恢复旧版。原登录项配置文件保持不变。

两个版本都采用本地签名，未经 Apple 公证。如果 macOS 阻止启动，请核对下载来源和校验值，保留系统安全设置。也可以按下方说明从源码构建。

### Windows

如未安装 Python，可运行 `winget install Python.Python.3.12`。双击解压目录中的 `Install_AIUsageHub_Windows.bat`。安装完成后，桌面与开始菜单会出现快捷方式。单击系统托盘图标打开小窗，再选择完整看板或个性化设置。Aster 优先使用 Edge 或 Chrome 的独立应用窗口，找不到时会用默认浏览器打开。

**Windows 桌面悬浮窗为可选功能。** 在「个性化 → 悬浮窗」中单独设置开机自启和桌面悬浮窗。若无法显示悬浮窗，请在运行 Aster 的 Python 环境中执行 `python -m tkinter`。如果没有打开测试窗口，请检查该环境是否安装了 Tcl/Tk 组件。其他看板功能可独立使用。

**Windows 自动重启为可选功能。** 使用默认 Codex 目录时，如果安装了受支持的商店版桌面应用，并且 Aster 使用的 Python 可加载 `pywin32`，确认按钮会显示「切换并重启」。缺少这些条件时仍可手动切换。可在启动前设置 `AI_USAGE_HUB_MANUAL_RESTART=1`，始终手动重启。

如果之前从打包版 Codex 中安装过 Aster，程序可能保存在其 LocalCache 下。升级前可查看快捷方式的「起始位置」，`program` 的上一级就是数据目录。若有多套安装，请把 `AI_USAGE_HUB_DATA_DIR` 指向要保留的那一套，再安装。

### Linux

在解压后的 `Aster-Linux` 目录中打开终端，运行 `sh install.sh`。安装程序会创建桌面启动项，并在浏览器中打开本地看板。仅安装而暂不打开看板时，运行 `sh install.sh --no-launch`。

Aster 会把安装时选择的 Python 和数据目录写入启动器。在 Wayland 和 X11 下，若默认浏览器是支持的 Chrome、Chromium、Edge 或 Brave，Aster 会尝试打开独立窗口。可选的 GDK 3 能帮助它按屏幕可用空间设置尺寸。其他浏览器沿用桌面的默认打开方式。已设置 `BROWSER` 时会优先使用该设置。

## 常见问题

**看板没有数据怎么办？** 先检查时间范围与账号筛选条件。在本机使用一次受支持的工具，再点击「刷新用量」。如果自定义了 Codex 目录，请确认 Aster 与 Codex 使用相同的 `CODEX_HOME`。xAI 用量需导入 Unified Billing CSV。详见[使用指南与数据来源](usage.zh-CN.md)。

**Aster 找不到 Codex 怎么办？** 先在终端运行 `codex --version` 检查。如果可执行文件不在 Aster 的搜索路径中，请在启动 Aster 的环境里，将 `CODEX_CLI_PATH` 设为可信可执行文件的绝对路径，然后重启 Aster。Windows 上请选择原生的 `codex.exe`。

**Mac 安装脚本找不到应用怎么办？** 重新完整解压 ZIP，在移动任何文件之前运行安装脚本。若提示旧版仍在运行，请从菜单栏退出两个版本的应用后重试。

## 数据目录与旧版兼容

Aster 沿用 AI Usage Hub 的数据目录。Windows 和 Linux 将程序文件安装在该目录的 `program` 子目录下。请妥善保管数据目录，分享日志或备份前先阅读[存储与隐私说明](../SECURITY.md)。

| 系统 | 默认数据目录 |
| --- | --- |
| macOS | `~/Library/Application Support/AIUsageHub` |
| Windows | `%LOCALAPPDATA%\AIUsageHub` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/AIUsageHub` |

## 从源码构建或运行

以下命令均在仓库根目录中执行。

**macOS 14+** 需要 Xcode 命令行工具和 Python 3.9 或更高版本。

```sh
zsh build.sh --aster
open dist/Aster.app
```

要同时支持两种处理器架构，请使用 `zsh build.sh --aster --universal`。在 macOS 上，`zsh build.sh` 只构建适用于 macOS 13 及以上系统的用量看板，`sh install.sh` 会构建并安装该看板。

**Windows** 可运行 `python windows_app.py` 直接启动。若系统允许执行脚本，也可在 PowerShell 中运行 `.\scripts\windows\install.ps1` 安装。

**Linux** 可运行 `python3 linux_app.py` 直接启动，或用 `sh install.sh` 安装。
