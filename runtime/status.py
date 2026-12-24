"""Read-only, allowlisted management snapshot. Never import external plugin code."""

import json
import os
import subprocess
from pathlib import Path

from runtime import settings

MUTAGEN = Path.home() / ".local/share/claude-remote-bridge/tools/mutagen"


def dependencies(root, active):
    paths = [Path("/usr/bin/git")]
    for spec in active.values():
        paths.extend(settings.NODE_BIN / tool for tool in spec.get("nodeTools", []))
    if settings.HOST:
        paths.extend(
            [
                MUTAGEN,
                root / "plugins/mirror/transport/ssh",
                Path("/usr/bin/ssh"),
                settings.NODE_BIN / "node",
                settings.NODE_BIN / "pnpm",
            ]
        )
    return [
        dict(path=str(p), available=p.is_file() and os.access(p, os.X_OK))
        for p in paths
    ]


def workspace(session):
    local, remote = session["alpha"], session["beta"]
    errors = any(
        side.get(key)
        for side in (local, remote)
        for key in ("scanProblems", "transitionProblems")
    )
    if session.get("conflicts"):
        state = "conflict"
    elif session.get("paused"):
        state = "paused"
    elif errors or session.get("lastError"):
        state = "error"
    elif not (local.get("connected") and remote.get("connected")):
        state = "offline"
    elif session.get("status") == "watching":
        state = "watching"
    else:
        state = "busy"
    return dict(
        id=session["identifier"],
        path=local["path"],
        state=state,
        local=bool(local.get("connected")),
        remote=bool(remote.get("connected")),
        files=local.get("files"),
        remoteFiles=remote.get("files"),
    )


def snapshot(root, plugins, active):
    host = settings.HOST
    warning = None
    rows = []
    if host:
        try:
            settings.require_remote()
        except ValueError:
            warning = "远程主机配置不完整，请检查配置文件。"
        if "mirror" not in active:
            warning = "同步插件已停用。"
        elif not warning:
            try:
                result = subprocess.run(
                    [str(MUTAGEN), "sync", "list", "--template", "{{ json . }}"],
                    env=dict(
                        os.environ,
                        MUTAGEN_DATA_DIRECTORY=str(
                            Path.home() / ".local/share/claude-gcp-sync"
                        ),
                        MUTAGEN_SSH_PATH=str(root / "plugins/mirror/transport"),
                    ),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    check=True,
                    timeout=6,
                )
                rows = [workspace(s) for s in json.loads(result.stdout) or []]
            except subprocess.TimeoutExpired:
                warning = "同步服务响应超时，请稍后刷新。"
            except (
                ValueError,
                KeyError,
                TypeError,
                subprocess.CalledProcessError,
                OSError,
            ):
                warning = "无法读取同步状态，请检查 Mutagen 和本机配置。"
    import gateway

    usage = gateway.usage_plugin(active) if host else None
    return dict(
        quota=usage.read() if usage else None,
        host=host,
        warning=warning,
        workspaces=rows,
        checks=dependencies(root, active),
        plugins=[
            dict(
                name=name,
                kind=spec["kind"],
                enabled=name in active,
                external=spec["directory"].parent != root / "plugins",
                server=spec.get("server"),
            )
            for name, spec in plugins.items()
        ],
    )
