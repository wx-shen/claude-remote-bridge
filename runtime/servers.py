"""Profile and transport helpers shared by CLI, monitor and pinned sync endpoints."""

import hashlib
import json
import re
import shlex
from pathlib import Path

FIELDS = ("sshHost", "cageBin", "cageWorkdir", "guestUser", "remoteClaude")
EXTRA = ("label", "mode", "sshUser", "port", "identityFile", "shareExtras")
LEGACY = "legacy"
BASE = Path.home() / ".local/share/claude-gcp-sync"


def profiles(options):
    rows = dict(options.get("servers", {}))
    if options.get("sshHost"):
        rows[LEGACY] = {k: options.get(k, "") for k in FIELDS}
    return rows


def identifier(host):
    endpoint = {
        k: v
        for k, v in host.items()
        if k not in ("label", "remoteClaude", "identityFile", "shareExtras") and v
    }
    return hashlib.sha256(json.dumps(endpoint, sort_keys=True).encode()).hexdigest()[
        :20
    ]


def validate(host):
    if (
        not isinstance(host, dict)
        or set(host) - set(FIELDS + EXTRA)
        or not all(
            isinstance(v, str) and len(v) <= 512 and not any(ord(c) < 32 for c in v)
            for v in host.values()
        )
    ):
        raise ValueError("主机字段无效。")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", host.get("sshHost", "")):
        raise ValueError("请填写 SSH 别名、IPv4 或域名。")
    for user in (host.get("guestUser", ""), host.get("sshUser") or "default"):
        if not re.fullmatch("[a-z_][a-z0-9_-]*", user):
            raise ValueError("请检查 Linux 用户名。")
    mode = host.get("mode", "cage")
    if mode not in ("cage", "ssh"):
        raise ValueError("未知运行模式。")
    if mode == "ssh" and (
        host["guestUser"] == "root"
        or host.get("cageWorkdir") != "/home/" + host["guestUser"]
    ):
        raise ValueError("直连仅支持普通用户及其 /home 用户目录。")
    for k in ["cageWorkdir", "remoteClaude"] + (["cageBin"] if mode == "cage" else []):
        path = host.get(k, "")
        if not re.fullmatch(r"/[\w./-]+", path) or ".." in Path(path).parts:
            raise ValueError("请填写完整的远端程序和目录路径。")
    port = host.get("port") or "22"
    if not re.fullmatch("[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise ValueError("SSH 端口应在 1 到 65535 之间。")
    key = host.get("identityFile")
    if key and (
        not Path(key).is_absolute()
        or "%" in key
        or "$" in key
        or not Path(key).is_file()
    ):
        raise ValueError("请重新选择本机 SSH 私钥文件。")
    return host


def resolve(options, key):
    host = profiles(options).get(key)
    if not host or (key != LEGACY and identifier(host) != key):
        raise ValueError("同步绑定的服务器不存在或已变更。")
    return validate(host)


def directory(key):
    if key == LEGACY:
        return BASE
    if not re.fullmatch("[0-9a-f]{20}", key):
        raise ValueError("服务器编号无效。")
    return BASE.parent / "claude-remote-bridge" / "sync" / key


def endpoint(key):
    return "cage-sync" if key == LEGACY else "crb-" + key


def ssh(host, interactive=False):
    args = [
        "/usr/bin/ssh",
        "-oStrictHostKeyChecking=yes",
        "-oClearAllForwardings=yes",
        "-oForwardAgent=no",
        "-oForwardX11=no",
        "-oConnectTimeout=10",
        "-oServerAliveInterval=15",
        "-oServerAliveCountMax=3",
    ]
    if not interactive:
        args.append("-oBatchMode=yes")
    for key, flag in [("sshUser", "-l"), ("port", "-p"), ("identityFile", "-i")]:
        if host.get(key):
            args.extend([flag, host[key]])
    if host.get("identityFile"):
        args.append("-oIdentitiesOnly=yes")
    return args


def command(host, argv, tty=False):
    mode = host.get("mode", "cage")
    if mode == "ssh":
        return shlex.join(argv)
    if mode != "cage":
        raise ValueError("未知运行模式。")
    return shlex.join(
        [
            host.get("cageBin", ""),
            "run",
            *(["--tty"] if tty else []),
            "--workdir",
            host.get("cageWorkdir", ""),
            *argv,
        ]
    )


def mirror_path(host, root):
    if host.get("mode", "cage") == "cage":
        return str(root)
    key = hashlib.sha256(str(root).encode()).hexdigest()[:20]
    return host["cageWorkdir"] + "/.local/share/crb/workspaces/" + key
