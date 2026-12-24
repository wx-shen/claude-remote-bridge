# Claude Remote Bridge

在远端运行 Claude Code，在 Mac 上使用本地工作树和开发工具。Rust 负责命令分发、MCP 初始化和 stdio 通信，Python 插件复用会话状态。默认安装 `claude-remote-bridge` 和短命令 `crb`，本地 MCP 服务可以独立使用。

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

## 工具和授权

| 插件 | stdio 前缀 | 作用 |
|---|---|---|
| git | `git_` | 当前工作树的 7 个只读 Git 查询 |
| checks | `check_` | 类型检查、测试、构建、获取结果 |
| orca | `agent_` | 同工作区会话查询、派发与跟进 |

独立 stdio 通常列出 11 个工具。Orca 插件还需本机 Orca CLI 和可核实的 Claude Chat 身份，满足条件时再增加 7 个工具。不要在共享配置中硬编码会话 ID。`launch` 通过 `sessionId` 和 `delivery` 确认投递，后续用 `show/read`。`send` 默认排队，修改当前任务可传 `mode=steer`。仅 `send` 的 `requestId` 用于 `wait`。结果未知时不得自动重发。

执行验证需在 Mac 确认，项目脚本以当前用户身份运行，可能读写文件和访问网络。只批准可信项目。包目录用 `package`，测试文件用 `file`。运行后通过 `result` 获取退出码和末尾输出。Node 默认从 PATH 查找，也可以在用户配置中指定 `nodeBin`。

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
