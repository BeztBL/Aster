[Aster 项目首页](../README.zh-CN.md) · [使用指南](usage.zh-CN.md) · [English](account-checks.md)

# Codex 账号切换验收用例

以下七个场景检查历史筛选、取消切换、写入失败、会话计量、退出登录后的切换、套餐显示和配置变化。用例使用模拟数据或临时目录，不需要登录真实账号。点击链接可直接查看对应版本的测试代码。

## 1. 查看另一个账号的用量，会切换当前账号吗？

**操作**　当前使用订阅账号 A，最近一笔用量来自 API 配置 B。在小窗选择「全平台」，点「Codex 最近计入」查看 B，刷新后再点「全部来源」。

**预期**　筛选后显示 B 的数据，当前账号标记仍在 A 上。切回全部后，近 5 分钟的用量从 99 恢复到 248 Token。

[看板筛选测试](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/dashboard_smoke.cjs#L122-L149)检查界面标记、选中项和用量数字。这个用例使用模拟看板数据，没有读写真实凭据。

## 2. 打开切换确认框后点取消，会改动配置吗？

**操作**　在 Windows 和 Linux 共用的桌面端测试中，预先写入模拟配置和登录文件。选择测试 API，核对地址后点「取消」。再打开同一个配置，确认切换，最后选择「恢复原配置」。

**预期**　取消后，`config.toml` 和 `auth.json` 与操作前逐字节一致。确认后，配置中出现测试 API 地址，登录文件保持原样。恢复后，两个文件都与最初一致。

[文件比对](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/desktop_smoke.cjs#L30-L55) · [取消和确认](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/desktop_smoke.cjs#L110-L121) · [恢复原配置](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/desktop_smoke.cjs#L178-L182)

macOS 原生界面有[单独的测试](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/macos/AccountWindows.swift#L58-L68)，检查确认前的账号状态和重复确认是否只执行一次。它没有比对取消后的文件。

## 3. 切换时写到一半失败，能恢复原配置吗？

**操作**　从自定义 API 切到订阅账号，在写入账号列表时模拟磁盘已满。测试只在这一步模拟写入错误，无需占满本机磁盘。

**预期**　切换返回存储错误。配置、登录凭据、账号列表和激活记录四个文件均与切换前逐字节一致。

[Windows 和 Linux 写入失败测试](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/test_desktop_accounts.py#L199-L215)覆盖上面的故障点。[macOS 恢复测试](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/macos/AccountLifecycle.swift#L82-L99)模拟的是目标账号身份校验失败，检查能否恢复原凭据。

## 4. 在会话中途切换账号，用量怎么算？

**操作**　给同一段模拟会话写入三步记录，每步 10 Token。第一步使用 A，随后切换到 B，最后一步带有 B 的明确账号信息。

**预期**　A 计 10 Token，B 计 20 Token，合计 30 Token。两段用量属于同一个会话，会话数仍为 1。

[会话归属测试](https://github.com/BeztBL/Aster/blob/7ce90ebea9463611af85995d2b0ba4e9169314eb/tests/test_codex_attribution.py#L256-L266)还检查了其中 20 Token 标记为推定归属。实际日志可能缺少账号信息，可在「使用明细」核对归属依据。

## 5. 确认切换时，原订阅退出了登录怎么办？

**操作**　用模拟订阅打开切换到另一配置的确认框。在确认前移除模拟登录文件，再分别用空登录记录、其他账号的登录信息和手填 API 密钥重复测试。

**预期**　前两种情况可在确认后切换，原订阅的已保存副本仍在。若换成其他账号或手填密钥，本次切换会停止，现有登录文件保持不变。

[macOS 账号测试](https://github.com/BeztBL/Aster/blob/v1.9.3/tests/macos/AccountLifecycle.swift) · [Windows 和 Linux 测试](https://github.com/BeztBL/Aster/blob/v1.9.3/tests/test_desktop_accounts.py)

## 6. 套餐和额度能否分开更新？

将一个测试订阅的套餐设为 `prolite`，另一个设为 `plus`，再让其中一次套餐读取超时。应分别显示 Pro100 和 Plus，已成功读取的额度仍会保留。API 配置不应显示订阅额度。[额度与超时测试](../tests/test_desktop_codex.py) · [原生界面测试](../tests/macos/AccountWindows.swift)

## 7. 修改其他设置后能否切换？

在模拟配置的 Aster 标记后插入 `notify`，再改用 Windows 换行符。切换时应保留该项。更改托管服务地址、密钥或模型后再次切换，应报告冲突并保留现场。[配置恢复测试](../tests/test_desktop_accounts.py) · [Windows 重启测试](../tests/test_windows_restart.py)

## 8. 某个订阅登录失效后，能否恢复？

让一个测试账号返回 `401 token_invalidated`，另一个正常返回额度。检查前者隐藏旧百分比并显示「需重新登录」，多次刷新不会反复发送被撤销的登录信息。确认后者的更新时间继续推进。用错误账号重新授权应保留原配置，使用原账号授权后应恢复读取并保留备注、排序与当前选中账号。另行模拟网络超时，确认可自行重试。[Mac 用例](../tests/macos/QuotaRefresh.swift) · [Windows 和 Linux 用例](../tests/test_desktop_codex.py)

## 在本地复核

在仓库根目录运行以下命令。桌面端和看板用例需要 Node.js、Playwright 和 Chromium。可用 `CHROME_PATH` 指定浏览器，macOS 原生测试另见[开发指南](../CONTRIBUTING.md#aster-account-changes)。

```sh
python3 -m unittest discover -s tests -p 'test_desktop*.py'
python3 -m unittest discover -s tests -p 'test_windows*.py'
python3 -m unittest discover -s tests -p 'test_codex_attribution.py'
node tests/desktop_smoke.cjs
node tests/dashboard_smoke.cjs
```
