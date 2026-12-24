"""Subscription windows only. Never store the source event or account identifiers."""

import fcntl
import hashlib
import json
import math
import os
import shlex
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path

from runtime import settings

WINDOWS = ("five_hour", "seven_day")
CACHE = Path.home() / ".cache/claude-gcp-bridge"

# Filter the local Claude Code cache inside Cage. No credentials or account IDs cross SSH.
READ_CACHE = """import json, pathlib
cfg=json.loads((pathlib.Path.home()/'.claude.json').read_text())
u=cfg.get('cachedUsageUtilization') or {}
account=(cfg.get('oauthAccount') or {}).get('accountUuid')
if not account or account!=u.get('accountUuid'):u={}
windows={}
for key in ('five_hour','seven_day'):
    row=(u.get('utilization') or {}).get(key) or {}
    if type(row.get('utilization')) in (int,float):
        windows[key]={'used':row['utilization'],'reset':row.get('resets_at')}
print(json.dumps({'at':u.get('fetchedAtMs'),'windows':windows}))"""


def cache_path():
    identity = json.dumps(
        [settings.HOST, settings.GUEST, settings.CAGE_BIN, settings.CLAUDE]
    )
    return CACHE / (
        "quota-" + hashlib.sha256(identity.encode()).hexdigest()[:20] + ".json"
    )


def number(x):
    return type(x) in (float, int) and math.isfinite(x)


def row(used, reset, at):
    if (
        not number(used)
        or not 0 <= used <= 100
        or not number(at)
        or not 0 < at <= time.time() + 60
    ):
        return None
    if isinstance(reset, str):
        try:
            reset = datetime.fromisoformat(reset.replace("Z", "+00:00")).timestamp()
        except (ValueError, OverflowError):
            return None
    if reset is not None and (not number(reset) or not at < reset < at + 8 * 86400):
        return None
    return dict(used=used, reset=int(reset) if reset else None, at=int(at))


def read():
    try:
        data = json.loads(cache_path().read_text())
        return {
            k: r
            for k in WINDOWS
            if k in data
            and (r := row(data[k]["used"], data[k]["reset"], data[k]["at"]))
        }
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return {}


def store(rows):
    if not rows:
        return
    CACHE.mkdir(mode=0o700, exist_ok=True, parents=True)
    path = cache_path()
    with os.fdopen(
        os.open(
            path.with_suffix(".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
        ),
        "r+b",
    ) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        latest = read()
        for k, r in rows.items():
            if not r or k not in WINDOWS:
                continue
            prev = latest.get(k)
            if prev and (
                r["at"] < prev["at"]
                or (
                    prev["reset"]
                    and prev["reset"] > r["at"]
                    and (
                        (r["reset"] and r["reset"] < prev["reset"])
                        or (
                            r["reset"] in (None, prev["reset"])
                            and r["used"] < prev["used"]
                        )
                    )
                )
            ):
                continue
            if prev and r["reset"] is None and (prev["reset"] or 0) > r["at"]:
                r = dict(r, reset=prev["reset"])
            latest[k] = r
        with tempfile.NamedTemporaryFile("w", dir=CACHE, delete=False) as f:
            json.dump(latest, f)
            f.flush()
            os.replace(f.name, path)


def observe(line):
    if len(line) > 65536 or b'"rate_limit_event"' not in line:
        return
    try:
        event = json.loads(line)
        if event.get("type") != "rate_limit_event":
            return
        info = event["rate_limit_info"]
        k = info.get("rateLimitType", info.get("rate_limit_type"))
        used = info.get("utilization")
        if k in WINDOWS and number(used) and 0 <= used <= 1:
            store(
                {
                    k: row(
                        used * 100,
                        info.get("resetsAt", info.get("resets_at")),
                        time.time(),
                    )
                }
            )
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError):
        pass


def fetch():
    settings.require_remote()
    cmd = shlex.join(
        [
            settings.CAGE_BIN,
            "run",
            "--workdir",
            settings.WORKDIR,
            "python3",
            "-I",
            "-c",
            READ_CACHE,
        ]
    )
    data = json.loads(
        subprocess.check_output(
            [
                "/usr/bin/ssh",
                "-T",
                "-oBatchMode=yes",
                "-oStrictHostKeyChecking=yes",
                "-oConnectTimeout=6",
                "-oClearAllForwardings=yes",
                settings.HOST,
                cmd,
            ],
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=12,
        )
    )
    if not number(data.get("at")):
        return False
    rows = {
        k: row(v["used"], v.get("reset"), data["at"] / 1000)
        for k, v in data["windows"].items()
        if k in WINDOWS
    }
    store(rows)
    return any(rows.values())
