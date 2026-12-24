# Claude Remote Bridge

在远端运行 Claude Code，在 Mac 上使用本地工作树和开发工具。Rust 负责命令分发、MCP 初始化和 stdio 通信，Python 插件复用会话状态。默认安装 `claude-remote-bridge` 和短命令 `crb`，本地 MCP 服务可以独立使用。

## GitHub Release

[下载最新版本](https://github.com/wx-shen/claude-remote-bridge/releases/latest)。预编译版适用于 Apple Silicon 和 macOS 14 及以上，使用本地临时签名，未经过 Apple 公证，macOS 可能阻止打开。也可以按下面的步骤从源码构建。

将 `.tar.gz` 和同名 `.sha256` 下载到同一目录，用 `shasum -a 256 -c 文件名.sha256` 校验。从 v0.6.0 起，退出旧面板后只需把 `Claude Remote Bridge.app` 放入 `~/Applications/`，打开后可在「远程主机」按需安装命令行入口。应用自带 Rust 程序、Python 插件源码和审批助手，仍需本机 Git 和 `/usr/bin/python3`（3.9+）。SSH、Cage、Mutagen 及远端 Claude Code 需另行准备。v0.5.0 用户请按对应版本说明保留解压目录，直到旧 CLI 入口迁移完成。

## 快速开始

需要 Rust 工具链、Git、make 和 `/usr/bin/python3`（3.9 及以上）。将 `~/.local/bin` 加入 PATH。

```sh
git clone https://github.com/wx-shen/claude-remote-bridge.git
cd claude-remote-bridge
make install
crb --version
crb plugins
crb doctor
```

将 MCP 客户端的命令设为 `~/.local/bin/claude-remote-bridge` 的绝对路径，工作目录使用目标 Git 工作树根。安装的命令是指向源码目录的软链，请保留源码和 `target/release`。清理构建目录后可运行 `make build` 恢复。

## macOS 控制面板

macOS 14 及以上可用 Xcode 的 Swift 工具链构建 SwiftUI 应用。`make app` 只在 `dist/` 中打包。首次使用建议在项目根目录执行以下命令。

```sh
make install-app
open "$HOME/Applications/Claude Remote Bridge.app"
```

本地构建使用临时签名，未经过 Apple 公证。面板优先使用应用内的 `Contents/Helpers/crb`，不依赖全局 CLI。通过 `make install` 创建的命令行软链仍指向源码目录，需要保留源码和构建产物。更新前先退出面板，再运行上述命令。若需在 Xcode 中开发，可打开 `apps/macos/Package.swift`。

面板提供概览、工作区同步、插件管理、远程主机、Skills、系统提示词和环境检查。关闭窗口后可通过菜单栏重新打开。退出面板不影响已有的 Claude 或 Orca 会话。默认每 30 秒检查一次，可在侧边栏调整或按 ⌘R 立即刷新。

首次打开且尚未配置主机时会出现设置向导。也可从「远程主机」重新打开。连接测试通过 SSH 在 Cage 内读取 Claude 版本，需要本机事先信任主机指纹。测试不检查订阅或登录状态。已有同步登记时禁止直接切换同步目标。命令行入口仅创建缺失的软链或修复本项目的失效软链，保留其他程序。面板可自行安装 `crb`，无需先安装 CLI。

「工作区同步」的立即同步会触发一次双向同步并检查结果。暂停前会先同步，恢复前会校验远端目录，存在冲突时停止操作。不要在两端正在改动同一文件时暂停同步。面板不会自动重置历史或选择冲突版本。

「插件」可启停插件并添加、移除受信任的外部目录。移除只取消注册，不删除文件。「Skills」切换通用技能的注入。附加提示词保存在本机用户配置，最多 8000 字，随新桥接进程发往远端。不要输入敏感数据。面板通过本机 `crb manage` 读写配置，该接口不注册为 MCP 工具。

`crb status --json` 只读取本机配置、插件清单和 Mutagen 状态，不主动登录远程主机，不加载外部插件代码。同步在线表示 Mutagen 两端已连接；环境检查只判断文件可执行性。应用显示的插件配置与具体会话可调用的工具可能不同。状态输出包含工作区路径、主机名和插件名，分享前请脱敏。

启用 `claude-usage` 并配置远程主机后，菜单栏弹窗显示 Claude 订阅的 5 小时和 7 天剩余额度。可在通用设置中开启常驻百分比。新启动的桥接会话从 Claude Code 的 `rate_limit_event` 提取用量。两个窗口可能独立缺失，超过一小时或已到重置时间的读数会隐藏。「刷新额度」通过 SSH 在 Cage 内向 Claude Code 发送 `initialize` 和 `get_usage` 控制请求，不发送对话消息。该接口已在 Claude Code 2.1.358 上实测，其他版本可能不支持。两个窗口都有一分钟内的有效读数时直接复用。查询失败时回退到缓存，始终保留 Claude 原始采集时间。「读缓存」仅查看远端缓存。定时检查只读取本机额度缓存。运行日志的 `quota` 分类记录每轮是否收到额度事件、必要字段是否存在和解析结果，不记录原文、账号或凭证。缓存按远程环境区分，切换同一环境的 Claude 账号后，旧读数可能保留至过期。

状态、会话和日志共用 `crb monitor` 子进程。SwiftUI 面板通过私有管道发送只读请求，Rust 管理采集进程及异常恢复。关闭窗口后菜单栏继续工作，退出应用会关闭管道。配置修改和有副作用的操作始终走独立请求。通用设置中的「检查更新」仅在点击时访问 GitHub 公共 Release 接口，不会自动下载或运行新版本。

## 工具和授权

| 插件 | stdio 前缀 | 作用 |
|---|---|---|
| git | `git_` | 当前工作树的 7 个只读 Git 查询 |
| checks | `check_` | 类型检查、测试、构建、获取结果 |
| orca | `agent_` | 同工作区会话查询、派发与跟进 |

独立 stdio 通常列出 11 个工具。Orca 插件还需本机 Orca CLI 和可核实的 Claude Chat 身份，满足条件时再增加 7 个工具。不要在共享配置中硬编码会话 ID。`launch` 通过 `sessionId` 和 `delivery` 确认投递，后续用 `show/read`。`send` 默认排队，修改当前任务可传 `mode=steer`。仅 `send` 的 `requestId` 用于 `wait`。结果未知时不得自动重发。

执行验证需在 Mac 确认，项目脚本以当前用户身份运行，可能读写文件和访问网络。只批准可信项目。包目录用 `package`，测试文件用 `file`。运行后通过 `result` 获取退出码和末尾输出。Node 默认从 PATH 查找，也可以在用户配置中指定 `nodeBin`。

## 会话、审批和诊断

「Claude 会话」按需调用本机 Orca CLI，读取本地 Claude Chat 的状态。模型、用量和自动压缩阈值来自 Orca 最近的上下文记录，使用只读 SQLite 查询。Orca 版本或数据目录变化时可能无法显示。工具服务列表依据最近的桥接日志，不能证明每个工具当前可用。重载只允许匹配唯一桥接进程的空闲会话，释放进程后由 Orca 在下次发消息时恢复。先确认没有后台任务，进程内的验证结果和待收回执不会保留。

「权限中心」对本地验证、会话派发和其他使用确认接口的请求提供每次询问或始终拒绝。安装应用后，审批由独立 AppKit 助手处理，40 秒未确认自动拒绝。未安装助手时沿用系统对话框。旧进程需重载才能采用新逻辑。此策略不会自动限制不使用确认接口的插件。

「运行日志」展示本机缓存中的事件摘要，包含进程号、服务名、操作、结果和耗时。新版事件文件为 `~/.cache/claude-gcp-bridge/events.jsonl`，超过 1 MiB 后轮换一份旧记录。不要直接分享含本机插件名的截图。旧日志没有时间和耗时。

「通用设置」可选登录启动、异常通知和主动重连，默认均关闭。主动重连仅处理连续两次检查都离线的已登记工作区，间隔至少五分钟，恢复前检查两端路径和异常。手动暂停、冲突和扫描错误均不会触发自动恢复。退出面板后停止监控。登录项和通知受系统授权及本地签名影响。

## 可选的远程桥接

`plugins/claude-gcp` 支持通过 SSH 在预先部署好的 Linux Cage 里运行 Claude Code。`mirror` 管理 Mutagen 双向同步，`skills` 打包所选本机技能。公开服务的中继清单按插件管理。远程主机可读取同步的工作区内容、技能和授权工具返回的数据，仅用于可信环境。首次使用前检查 `plugins/mirror/mirror.py` 排除项和远端用户权限。

使用桥接时需自行准备 SSH 别名、Cage、容器内 Claude Code、`~/.local/share/claude-remote-bridge/tools/mutagen` 和匹配的远端 Mutagen 0.18.1 agent。当前传输脚本假定容器用户目录为 `/home/<guestUser>`。本机配置位于 `~/.config/claude-remote-bridge/config.json`，以下仅为字段示例，替换为实际路径后设为 `chmod 600`。

```json
{
  "sshHost": "my-server",
  "cageBin": "/home/operator/.claude-cage/cloud-host/bin/cage",
  "cageWorkdir": "/home/operator/.claude-cage-downloads",
  "guestUser": "developer",
  "remoteClaude": "/home/developer/.local/bin/claude"
}
```

配置完成后运行 `python3 -I install.py --bridge` 安装 `claude-gcp`，再用 `crb sync status` 检查同步。仅在需要替代 Claude 入口时使用 `--claude-alias`，安装脚本会保留已有的其他命令。旧 `--check` 仅测试临时 SSHFS 目录，与日常 Mutagen 同步分开。

## 扩展和测试

在用户配置中按需添加 `"pluginDirs": ["/absolute/path/to/plugins"]`。只加载本人信任的目录，插件在本机 Python 进程内运行，没有权限沙箱。每个插件由独立子目录的 `plugin.json` 声明。`mcp` 插件通过 `plugin.py` 提供 `create(project)` 和 `rpc(request)`。`relay` 插件注册服务名，`bridge` 插件可通过 `skills` 或 `workspace` 钩子注入启动资料。参考 `plugins/git` 和 `gateway.py`。重复的名称、服务名或前缀会阻止加载。

`CRB_BUILTINS_ONLY=1` 忽略用户配置及扩展。`CRB_DISABLE=orca,checks` 按名称禁用插件。更改在新进程中生效。`make test` 使用内置插件验证，`make lint` 需要 Clippy、rustfmt 和 Ruff。
