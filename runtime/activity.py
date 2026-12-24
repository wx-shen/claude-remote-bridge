"""Local diagnostics. Do not export transcript content, command lines or tool inputs."""

import json
import os
import re
import shlex
import signal
import sqlite3
import subprocess
import time
from contextlib import closing
from pathlib import Path

from runtime import settings

CACHE = Path.home() / ".cache/claude-gcp-bridge"
EVENTS = CACHE / "events.jsonl"
ORCA = Path("/Applications/Orca.app/Contents/Resources/bin/orca")
DATABASE = Path.home() / "Library/Application Support/orca/agent-session-domain.db"

UUID = r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}"
SAFE = r"[a-zA-Z0-9_.:/-]{1,90}"


def record(category, action, state, ms=None):
    try:
        if not all(re.fullmatch(SAFE, v) for v in (category, action, state)):
            return
        CACHE.mkdir(exist_ok=True, mode=0o700, parents=True)
        if EVENTS.exists() and EVENTS.stat().st_size > 1024 * 1024:
            EVENTS.replace(EVENTS.with_suffix(".old"))
        event = dict(
            time=int(time.time()),
            pid=os.getpid(),
            category=category,
            action=action,
            state=state,
            ms=ms,
        )
        with os.fdopen(
            os.open(
                EVENTS, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600
            ),
            "a",
        ) as f:
            print(json.dumps(event), file=f)
    except OSError:
        pass


def tail(path):
    if path.is_symlink() or not path.is_file():
        return []
    with path.open("rb") as f:
        f.seek(max(0, os.fstat(f.fileno()).st_size - 196608))
        return f.read().decode(errors="replace").splitlines()


def legacy():
    rows = []
    for line in tail(CACHE / "mcp-status.log"):
        m = re.fullmatch(
            r"(\d+) ([\w-]{1,64}) (initialize|tools/list|tools/call|server/discover) (\d{3}|rpc-error)",
            line,
        )
        if m:
            pid, name, action, state = m.groups()
            rows.append(dict(pid=int(pid), category=name, action=action, state=state))
    return rows


def events():
    rows = []
    for line in tail(EVENTS):
        try:
            row = json.loads(line)
            if not all(
                re.fullmatch(SAFE, row[k]) for k in ("category", "action", "state")
            ):
                continue
            if not all(type(row.get(k)) is int for k in ("pid", "time")):
                continue
            rows.append(
                {k: row[k] for k in ("time", "pid", "category", "action", "state")}
            )
            if type(row.get("ms")) is int:
                rows[-1]["ms"] = row["ms"]
        except (TypeError, KeyError, ValueError):
            pass
    return (legacy()[-40:] + rows[-160:])[::-1]


def usage(sid):
    if not DATABASE.is_file():
        return {}
    try:
        with closing(
            sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True, timeout=0.25)
        ) as db:
            row = db.execute(
                """SELECT item_id,
              json_extract(payload_json,'$.body.contextUsage.used.model'),
              json_extract(payload_json,'$.body.contextUsage.used.usedTokens'),
              json_extract(payload_json,'$.body.contextUsage.used.windowTokens'),
              json_extract(payload_json,'$.body.contextUsage.used.autoCompactAtTokens')
              FROM journal_items WHERE session_id=? AND context_window=1 AND hidden=0 AND root=1
              AND epoch=(SELECT epoch FROM journal_chat_state WHERE session_id=?)
              ORDER BY ordinal DESC LIMIT 1""",
                (sid, sid),
            ).fetchone()
        if row:
            item, model, used, window, threshold = row
            match = re.match("legacy:claude:(" + UUID + "):", item)
            return dict(
                provider=match.group(1) if match else None,
                model=model,
                used=used,
                window=window,
                threshold=threshold,
            )
    except sqlite3.Error:
        pass
    return {}


def running():
    procs = {}
    bridges = settings.known_bridge_files()
    listing = subprocess.check_output(
        ["/bin/ps", "-axo", "pid=,comm="], text=True, timeout=3
    )
    for line in listing.splitlines():
        if not line.strip().endswith(("/Python", "/python3")):
            continue
        pid = int(line.split()[0])
        try:
            cmd = subprocess.check_output(
                ["/bin/ps", "-ww", "-p", str(pid), "-o", "command="],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2,
            )
            args = shlex.split(cmd)
            if args[1:3] == ["-I", "-B"]:
                args.pop(2)
            if (
                len(args) < 4
                or args[1] != "-I"
                or Path(args[2]).resolve() not in bridges
            ):
                continue
            match = re.search(
                r" --(?:resume|session-id)[= ](" + UUID + r")(?:\s|$)", cmd
            )
            if match:
                procs.setdefault(match.group(1), []).append(pid)
        except (subprocess.SubprocessError, ValueError, OSError):
            continue
    return procs


def agents():
    exe = Path(os.getenv("ORCA_CLI_COMMAND") or ORCA)
    if not exe.is_absolute() or not exe.is_file():
        return []
    raw = subprocess.check_output(
        [str(exe), "agent", "list", "--environment", "local", "--json"],
        stderr=subprocess.DEVNULL,
        timeout=6,
    )
    return [
        x
        for x in json.loads(raw)["result"]["agents"]
        if x.get("agent") == "claude"
        and x.get("kind") == "chat"
        and x.get("hostId") == "local"
    ]


def sessions():
    rows = []
    procs = running()
    log = legacy()
    for agent in agents():
        sid = agent["orcaSessionId"]
        info = usage(sid)
        provider = info.pop("provider", None)
        binding = settings.OPTIONS.get("chatRoutes", {}).get(sid, {})
        target = settings.servers.profiles(settings.OPTIONS).get(
            binding.get("server"), {}
        )
        if target:
            info["server"] = target.get("label") or target["sshHost"]
            info["localHistory"] = binding.get(
                "localOnly", False
            ) and provider == binding.get("provider")
        pids = procs.get(provider, [])
        pid = pids[0] if len(pids) == 1 else None
        services = sorted(
            {
                item["category"]
                for item in log
                if item["pid"] == pid
                and item["action"] == "tools/list"
                and item["state"] == "200"
            }
        )
        rows.append(
            dict(
                id=sid,
                state=agent.get("state") or "unknown",
                workspace=agent.get("workspace") or "Claude",
                pid=pid,
                services=services,
                **info,
            )
        )
    return sorted(rows, key=lambda x: not x["pid"])


def reload_idle(sid, pid):
    if not re.fullmatch(UUID, sid) or not isinstance(pid, str) or not pid.isdecimal():
        return False
    provider = usage(sid).get("provider")
    if not provider or running().get(provider) != [int(pid)]:
        return False
    matches = [a for a in agents() if a["orcaSessionId"] == sid]
    if len(matches) != 1 or matches[0]["state"] != "done":
        return False
    if usage(sid).get("provider") != provider or running().get(provider) != [int(pid)]:
        return False
    os.kill(int(pid), signal.SIGTERM)
    record("bridge", "reload", "requested")
    return True
