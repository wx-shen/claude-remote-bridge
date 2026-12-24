"""Local-only controls. Never registered as MCP tools or forwarded over SSH."""

import fcntl
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/claude-gcp"))
import hosts
import mirror
import remote
import skills

from runtime import activity, settings, servers

ROOT = Path(__file__).resolve().parents[1]

FIELDS = ("sshHost", "cageBin", "cageWorkdir", "guestUser", "remoteClaude")
CONFIG = settings.CONFIG
BIN = Path.home() / ".local/bin"
COMMANDS = ("crb", "claude-remote-bridge", "claude-gcp", "claude")


class Refused(Exception):
    pass


def trusted_directory(path):
    return (
        path.is_dir()
        and not path.is_symlink()
        and path.stat().st_uid == os.getuid()
        and not path.stat().st_mode & 0o022
    )


def save(options):
    directory = CONFIG.parent
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not trusted_directory(directory):
        raise Refused("配置目录权限异常。")
    with os.fdopen(
        os.open(
            directory / ".settings.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
        ),
        "r+b",
    ) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (
            CONFIG.is_symlink()
            or (json.loads(CONFIG.read_text()) if CONFIG.exists() else {})
            != settings.OPTIONS
        ):
            raise Refused("配置已变更，请刷新后重试。")
        with tempfile.NamedTemporaryFile(dir=directory, mode="w", delete=False) as f:
            tmp = Path(f.name)
            try:
                json.dump(options, f, ensure_ascii=False, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
                os.replace(tmp, CONFIG)
            finally:
                tmp.unlink(missing_ok=True)
    return "已保存，新启动的桥接进程会使用此配置。"


def describe(options):
    return dict(
        blocked=options.get("blockedApprovals", []),
        nativeApproval=settings.APPROVAL.is_file(),
        host=settings.PROFILE or {k: "" for k in FIELDS},
        servers=servers.profiles(options),
        activeServer=settings.SERVER_ID,
        connectionForm=hosts.FORM,
        directories=options.get("pluginDirs", []),
        prompt=options.get("extraPrompt", ""),
        skills=[
            dict(
                name=n,
                enabled=n not in options.get("disabledSkills", []),
                installed=(skills.ROOT / n / "SKILL.md").is_file(),
            )
            for n in skills.NAMES
        ],
        commands=[
            dict(
                name=k,
                installed=(BIN / k).is_symlink()
                and (
                    (BIN / k).readlink() == settings.cli_target(k)
                    or (BIN / k).resolve().parts[-3:]
                    == ("target", "release", "claude-remote-bridge")
                )
                and (BIN / k).exists(),
            )
            for k in COMMANDS
        ],
    )


def validate_host(host):
    if set(host) != set(FIELDS) or not all(
        isinstance(v, str) and len(v) <= 512 for v in host.values()
    ):
        raise Refused("主机字段不完整。")
    try:
        settings.validate_remote(
            host["sshHost"],
            host["guestUser"],
            host["cageBin"],
            host["cageWorkdir"],
            host["remoteClaude"],
        )
    except ValueError as exc:
        raise Refused(str(exc)) from exc


def probe(host):
    validate_host(host)
    command = shlex.join(
        [
            host["cageBin"],
            "run",
            "--workdir",
            host["cageWorkdir"],
            host["remoteClaude"],
            "--version",
        ]
    )
    result = subprocess.run(
        mirror.SSH
        + [
            "-oStrictHostKeyChecking=yes",
            "-oClearAllForwardings=yes",
            "-T",
            host["sshHost"],
            command,
        ],
        timeout=18,
        stdin=subprocess.DEVNULL,
        capture_output=True,
    )
    if result.returncode == 255:
        raise Refused("SSH 连接失败，请检查主机别名、已知主机和密钥。")
    version = re.search(rb"\b\d+\.\d+\.\d+\b", result.stdout)
    if result.returncode or not version:
        raise Refused("远端未返回 Claude 版本，请检查 Cage 和 Claude 可执行文件路径。")
    return (
        "SSH 和 Cage 连接成功，Claude Code "
        + version.group().decode()
        + "。未检查登录状态。"
    )


def sync_action(action, sid):
    settings.require_remote()
    if action not in ("pause", "resume", "flush", "reconnect") or not re.fullmatch(
        "sync_[a-zA-Z0-9]+", sid
    ):
        raise Refused("同步请求无效。")

    def find():
        row = next((r for r in mirror.sessions() if r["identifier"] == sid), None)
        if not row:
            raise Refused("找不到此同步会话，请刷新。")
        return row

    row = find()
    root = Path(row["alpha"]["path"])
    name = "cage-" + hashlib.sha256(os.fsencode(root)).hexdigest()[:20]
    if not (
        root.is_absolute()
        and root.resolve() == root
        and root.is_relative_to(Path.home())
        and len(root.relative_to(Path.home()).parts) >= 2
        and remote.is_safe_mount_dir(root)
        and (root / ".git").exists()
        and (mirror.DATA / (name + ".ready")).is_file()
    ):
        raise Refused("未找到匹配的本机工作树或同步登记。")
    with (mirror.DATA / (name + ".gate")).open("a") as gate:
        try:
            fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("桥接正在切换状态，请稍后重试。")
        row = find()
        if (
            row.get("name") != name
            or row["alpha"]["path"] != str(root)
            or row["beta"]["path"] != servers.mirror_path(settings.PROFILE, root)
            or row["beta"].get("host") != settings.ENDPOINT
        ):
            raise Refused("同步两端不匹配。")
        if row.get("conflicts"):
            raise Refused("存在冲突，请先核对两端文件。")
        if (action == "resume") != bool(row.get("paused")):
            raise Refused("同步状态已变化，请刷新。")
        if action == "reconnect":
            if row["alpha"].get("connected") and row["beta"].get("connected"):
                return "连接已恢复。"
            if row.get("lastError") or any(
                side.get(k)
                for side in (row["alpha"], row["beta"])
                for k in ("scanProblems", "transitionProblems")
            ):
                raise Refused("存在同步问题，已停止重连。")
        if action in ("resume", "reconnect"):
            mirror.prepare_remote(root, remote.cage_remote_cmd, True)
            mirror.sync("resume", sid)
        mirror.verify(name)
        if action == "pause":
            mirror.sync("pause", sid)
        if bool(find().get("paused")) != (action == "pause"):
            raise Refused("状态尚未确认，请刷新。")
    return {
        "reconnect": "已重新连接并校验同步。",
        "pause": "已完成同步并暂停。",
        "resume": "已恢复并校验同步。",
        "flush": "已完成同步校验。",
    }[action]


def repair(name):
    if name not in COMMANDS:
        raise Refused("未知命令。")
    target = settings.cli_target(name)
    if not os.access(target, os.X_OK):
        raise Refused("请先运行 make build。")
    if name in ("claude-gcp", "claude"):
        settings.require_remote()
    BIN.mkdir(mode=0o700, exist_ok=True, parents=True)
    if not trusted_directory(BIN):
        raise Refused("请检查 ~/.local/bin 目录权限。")
    dest = BIN / name
    if dest.is_symlink() and dest.readlink() == target and dest.exists():
        return "入口已就绪。"
    if (
        dest.is_symlink()
        and not dest.exists()
        and dest.readlink().parts[-3:] == (ROOT.name, "bin", name)
    ):
        with tempfile.TemporaryDirectory(dir=BIN) as temp:
            link = Path(temp) / name
            link.symlink_to(target)
            os.replace(link, dest)
    elif dest.exists() or dest.is_symlink():
        raise Refused("该位置已有其他入口，未覆盖任何文件。")
    else:
        dest.symlink_to(target)
    return f"已安装 {name}。"


def perform(req):
    action = req["action"]
    name = req.get("name", "")
    options = dict(settings.OPTIONS)
    if action in ("quota", "refreshQuota"):
        import gateway

        plugin = gateway.usage_plugin(gateway.ACTIVE)
        if not plugin:
            raise Refused("用量插件已停用。")
        try:
            result = plugin.fetch(refresh=action == "refreshQuota")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise Refused("无法读取额度，请检查远端连接和 Claude 登录状态。") from exc
        if not result:
            raise Refused("未获取到额度，请检查远端 Claude 登录状态或稍后重试。")
        return result
    if action == "sessions":
        return activity.sessions()
    if action == "events":
        return activity.events()
    if action == "reload":
        if not activity.reload_idle(name, req.get("text", "")):
            raise Refused("会话正在执行、进程已变化或无法确认历史。未重载。")
        return "已请求释放空闲桥接。请在原会话下次发消息时确认新进程已启动。"
    if action == "approval":
        if (
            name not in ("checks", "dispatch", "other")
            or type(req.get("enabled")) is not bool
        ):
            raise Refused("无效权限策略。")
        blocked = set(options.get("blockedApprovals", []))
        if req["enabled"]:
            blocked.discard(name)
        else:
            blocked.add(name)
        options["blockedApprovals"] = sorted(blocked)
        save(options)
        return "已保存。新版审批助手会在下次请求时读取策略。"
    if action == "describe":
        return describe(options)
    if action in (
        "saveServer",
        "selectServer",
        "removeServer",
        "inspectServer",
        "terminalCommand",
        "loginCommand",
        "initServer",
    ):
        try:
            if action in ("saveServer", "selectServer", "removeServer"):
                servers_changed = dict(options)
                hosts.change(servers_changed, action, name, req.get("host"))
                return save(servers_changed)
            host = hosts.normalize(req["host"])
            if action == "inspectServer":
                return hosts.inspect(host)
            if action == "initServer":
                import gateway

                meta = gateway.ACTIVE.get("server-setup")
                if not meta or meta["directory"] != ROOT / "plugins/server-setup":
                    raise Refused("请先启用 server-setup 插件。")
                return gateway.load("server-setup").initialize(host)
            return hosts.terminal(host, action == "loginCommand")
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        except subprocess.TimeoutExpired as exc:
            raise Refused("操作超时，请检查服务器环境后再试。") from exc
    if action == "testHost":
        return probe(req["host"])
    if action == "repair":
        return repair(name)
    if action in ("pause", "resume", "flush", "reconnect"):
        return sync_action(action, name)
    if action == "saveHost":
        if options.get("servers"):
            raise Refused("已启用多主机，请使用服务器管理页面保存连接。")
        host = req["host"]
        validate_host(host)
        if (
            settings.HOST
            and any(options.get(k) != host[k] for k in FIELDS if k != "remoteClaude")
            and (any(mirror.DATA.glob("*.ready")) or options.get("chatRoutes"))
        ):
            raise Refused(
                "已有工作区绑定此主机。为保护同步历史，请先迁移工作区，再更换同步端。可单独测试新主机。"
            )
        options.update(host)
    elif action == "prompt":
        text = req["text"]
        if not isinstance(text, str) or len(text) > 8000 or "\0" in text:
            raise Refused("附加提示词最多 8000 字。")
        options["extraPrompt"] = text
    elif action in ("plugin", "skill"):
        import gateway

        allowed = gateway.PLUGINS if action == "plugin" else skills.NAMES
        if name not in allowed or type(req["enabled"]) is not bool:
            raise Refused("项目或开关值无效。")
        key = "disabledPlugins" if action == "plugin" else "disabledSkills"
        disabled = set(options.get(key, []))
        if req["enabled"]:
            disabled.discard(name)
        else:
            disabled.add(name)
        options[key] = sorted(disabled)
    elif action in ("addDirectory", "removeDirectory"):
        paths = list(options.get("pluginDirs", []))
        if action == "addDirectory":
            import gateway

            directory = Path(name)
            if (
                not directory.is_absolute()
                or directory.resolve() != directory
                or not trusted_directory(directory)
                or not list(directory.glob("*/plugin.json"))
            ):
                raise Refused("请选择本人持有、包含插件子目录的可信目录。")
            paths.append(name)
            try:
                gateway.registry(paths)
            except (OSError, KeyError, TypeError, ValueError):
                raise Refused("插件清单无效或与已有插件冲突。")
        else:
            paths.remove(name)
        options["pluginDirs"] = paths
    else:
        raise Refused("未支持的操作。")
    return save(options)


def main():
    try:
        req = json.loads(sys.stdin.buffer.read(65537))
        result = perform(req)
        if req.get("action") in (
            "reconnect",
            "pause",
            "resume",
            "flush",
            "testHost",
            "approval",
        ):
            activity.record("management", req["action"], "ok")
        print(json.dumps(dict(ok=True, result=result), ensure_ascii=False))
    except Exception as e:
        activity.record("management", "request", "failed")
        message = (
            str(e)
            if isinstance(e, Refused)
            else "操作未完成，请检查配置、连接和同步状态。未确认结果前请勿重复操作。"
        )
        print(json.dumps(dict(ok=False, error=message), ensure_ascii=False))


if __name__ == "__main__":
    main()
