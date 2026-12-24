"""Only load preferences from the Mac account, never from the target repository."""

import json
import os
import re
import shutil
from pathlib import Path

CONFIG = Path.home() / ".config/claude-remote-bridge/config.json"
OPTIONS = {}
if (
    CONFIG.is_file()
    and os.getenv("CRB_BUILTINS_ONLY", os.getenv("LOCAL_MCP_BUILTINS_ONLY")) != "1"
):
    if (
        CONFIG.is_symlink()
        or CONFIG.stat().st_uid != os.getuid()
        or CONFIG.stat().st_mode & 0o022
    ):
        raise PermissionError("配置文件必须由当前用户持有且不能由其他用户写入")
    OPTIONS = json.loads(CONFIG.read_text())

NODE_BIN = Path(
    OPTIONS.get("nodeBin") or Path(shutil.which("node") or "/usr/bin/node").parent
).resolve()
HOST = OPTIONS.get("sshHost", "")
CAGE_BIN = OPTIONS.get("cageBin", "")
WORKDIR = OPTIONS.get("cageWorkdir", "")
GUEST = OPTIONS.get("guestUser", "")
CLAUDE = OPTIONS.get("remoteClaude", "")


def require_remote():
    validate_remote(HOST, GUEST, CAGE_BIN, WORKDIR, CLAUDE)


def validate_remote(HOST, GUEST, CAGE_BIN, WORKDIR, CLAUDE):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", HOST) or not re.fullmatch(
        r"[a-z_][a-z0-9_-]*", GUEST
    ):
        raise ValueError(
            "请在 ~/.config/claude-remote-bridge/config.json 配置 sshHost 和 guestUser"
        )
    for path in (CAGE_BIN, WORKDIR, CLAUDE):
        if not re.fullmatch(r"/[\w./-]+", path) or ".." in Path(path).parts:
            raise ValueError("请配置完整的 cageBin、cageWorkdir 和 remoteClaude 路径")


ROOT = Path(__file__).resolve().parents[1]
HELPERS = (
    ROOT.parents[1] / "Helpers"
    if ROOT.parts[-3:] == ("Contents", "Resources", "core")
    else None
)
APPROVAL = (
    HELPERS / "BridgeApproval"
    if HELPERS
    else Path.home()
    / "Applications/Claude Remote Bridge.app/Contents/Helpers/BridgeApproval"
)


def cli_target(name):
    return HELPERS / "crb" if HELPERS else ROOT / "bin" / name


def known_bridge_files():
    bridges = {ROOT / "plugins/claude-gcp/bridge"}
    for name in ("crb", "claude", "claude-gcp", "claude-remote-bridge"):
        link = Path.home() / ".local/bin" / name
        if not link.is_symlink():
            continue
        target = link.resolve()
        if target.parts[-3:] == ("target", "release", "claude-remote-bridge"):
            bridges.add(target.parents[2] / "plugins/claude-gcp/bridge")
        elif target.parts[-3:] == ("Contents", "Helpers", "crb"):
            bridges.add(target.parents[1] / "Resources/core/plugins/claude-gcp/bridge")
    return bridges
