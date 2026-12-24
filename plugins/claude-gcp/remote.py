#!/usr/bin/env python3
"""Transparent bridge so Orca's native Claude Chat runs Claude Code inside a remote Cage."""

from __future__ import annotations

import hashlib
import json
import shlex
import subprocess as sp
import sys
import time
from pathlib import Path

from runtime.settings import (
    HOST,
    WORKDIR as CAGE_WORKDIR,
    CAGE_BIN,
    CLAUDE as REMOTE_CLAUDE,
)

CACHE_DIR = Path.home() / ".cache" / "claude-gcp-bridge"
SSH_BASE = [
    "/usr/bin/ssh",
    "-oBatchMode=yes",
    "-oConnectTimeout=10",
    "-oServerAliveInterval=15",
    "-oServerAliveCountMax=3",
]
SENSITIVE_HOME_DIRS = {
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    ".orca",
    ".config",
    ".local",
    "Library",
    "Keychains",
    ".claude",
    ".codex",
    ".gemini",
}
FORWARD_ENV_KEYS = {
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
    "CLAUDE_CODE_ENABLE_TASKS",
    "CLAUDE_CODE_EFFORT_LEVEL",
    "MAX_THINKING_TOKENS",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "DISABLE_TELEMETRY",
    "DISABLE_ERROR_REPORTING",
    "DISABLE_AUTOUPDATER",
    "NO_COLOR",
    "FORCE_COLOR",
    "TERM",
}


def cage_remote_cmd(inner_sh: str, tty: bool = False) -> str:
    tty_flag = "--tty " if tty else ""
    return f"{CAGE_BIN} run {tty_flag}--workdir {shlex.quote(CAGE_WORKDIR)} sh -c {shlex.quote(inner_sh)}"


def run_remote_simple(args: list[str], cache_key: str | None = None) -> int:
    if cache_key:
        cfile = CACHE_DIR / f"{cache_key}.json"
        if cfile.is_file() and (time.time() - cfile.stat().st_mtime) < 86400:
            try:
                data = json.loads(cfile.read_text("utf-8"))
                if data.get("stdout"):
                    sys.stdout.write(data["stdout"])
                    sys.stdout.flush()
                if data.get("stderr"):
                    sys.stderr.write(data["stderr"])
                    sys.stderr.flush()
                return int(data.get("rc", 0))
            except Exception:
                pass
    quoted = " ".join(shlex.quote(a) for a in args)
    inner = f"exec {REMOTE_CLAUDE} {quoted}".strip()
    proc = sp.run(
        SSH_BASE + ["-T", HOST, cage_remote_cmd(inner)],
        stdin=sp.DEVNULL,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if cache_key and proc.returncode == 0:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / f"{cache_key}.json").write_text(
            json.dumps(
                {"stdout": proc.stdout, "stderr": proc.stderr, "rc": proc.returncode}
            ),
            "utf-8",
        )
    if proc.stdout:
        sys.stdout.write(proc.stdout)
        sys.stdout.flush()
    if proc.stderr:
        sys.stderr.write(proc.stderr)
        sys.stderr.flush()
    return proc.returncode


def is_safe_mount_dir(path: Path) -> bool:
    path = path.resolve()
    home = Path.home().resolve()
    if path == Path("/") or path == home:
        return False
    try:
        rel = path.relative_to(home)
        if not rel.parts or rel.parts[0] in SENSITIVE_HOME_DIRS:
            return False
    except ValueError:
        if not (
            str(path).startswith("/private/var/folders/")
            or str(path).startswith("/private/tmp/")
            or str(path).startswith("/Volumes/")
        ):
            return False
    return path.is_dir()


def mount_state_dir(mount_root: Path) -> Path:
    digest = hashlib.sha256(str(mount_root).encode("utf-8")).hexdigest()[:16]
    d = CACHE_DIR / "mounts" / digest
    (d / "pids").mkdir(parents=True, exist_ok=True)
    return d


def rewrite_args(args: list[str], mounted_roots: list[Path]) -> list[str]:
    """Rewrite local-only file flags (like --settings / --mcp-config) so remote Claude can use them."""
    out: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        # Handle --flag=value and --flag value for file/json flags
        flag_name = None
        flag_val = None
        consumed_next = False
        for fname in (
            "--settings",
            "--mcp-config",
            "--system-prompt-file",
            "--append-system-prompt-file",
            "--add-dir",
        ):
            if arg == fname and i + 1 < len(args):
                flag_name, flag_val, consumed_next = fname, args[i + 1], True
                break
            if arg.startswith(fname + "="):
                flag_name, flag_val = fname, arg.split("=", 1)[1]
                break

        if flag_name is None:
            out.append(arg)
            i += 1
            continue

        if flag_name == "--settings":
            val = flag_val
            p = Path(val)
            if not val.strip().startswith("{") and p.is_file():
                try:
                    raw = json.loads(p.read_text("utf-8"))
                    # Strip Mac-only hook commands that do not exist inside remote Linux container
                    if isinstance(raw, dict) and isinstance(raw.get("hooks"), dict):
                        raw.pop("hooks", None)
                    if isinstance(raw, dict) and isinstance(
                        raw.get("statusLine"), dict
                    ):
                        cmd = str(raw["statusLine"].get("command", ""))
                        if "/.orca/" in cmd or "/Users/" in cmd:
                            raw.pop("statusLine", None)
                    val = json.dumps(raw, ensure_ascii=False)
                except Exception:
                    val = None
            elif val.strip().startswith("{"):
                try:
                    raw = json.loads(val)
                    if isinstance(raw, dict):
                        if isinstance(raw.get("hooks"), dict):
                            hooks_str = json.dumps(raw["hooks"])
                            if "/.orca/" in hooks_str or "/Users/" in hooks_str:
                                raw.pop("hooks", None)
                        if isinstance(raw.get("statusLine"), dict):
                            cmd = str(raw["statusLine"].get("command", ""))
                            if "/.orca/" in cmd or "/Users/" in cmd:
                                raw.pop("statusLine", None)
                        val = json.dumps(raw, ensure_ascii=False)
                except Exception:
                    pass
            if val is not None:
                out.extend(["--settings", val])
        elif flag_name == "--mcp-config":
            val = flag_val
            p = Path(val)
            if not val.strip().startswith("{") and p.is_file():
                try:
                    val = p.read_text("utf-8")
                except Exception:
                    val = None
            if val is not None:
                out.extend(["--mcp-config", val])
        elif flag_name in ("--system-prompt-file", "--append-system-prompt-file"):
            p = Path(flag_val)
            if p.is_file():
                text = p.read_text("utf-8")
                target_flag = (
                    "--system-prompt"
                    if flag_name == "--system-prompt-file"
                    else "--append-system-prompt"
                )
                out.extend([target_flag, text])
        elif flag_name == "--add-dir":
            p = Path(flag_val).resolve()
            if any(p == r or r in p.parents for r in mounted_roots):
                out.extend(["--add-dir", str(p)])

        i += 2 if consumed_next else 1
    return out


def main() -> int:
    argv = sys.argv[1:]
    # Fast path for lightweight CLI probes
    if argv in (["--version"], ["-v"]):
        return run_remote_simple(argv, cache_key="version")
    if argv in (["--help"], ["-h"]):
        return run_remote_simple(argv, cache_key="help")
    if argv and argv[0] in ("auth", "doctor", "update", "install", "setup-token"):
        return run_remote_simple(argv)
