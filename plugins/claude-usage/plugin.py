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

from runtime import activity, settings

WINDOWS = ("five_hour", "seven_day")
CACHE = Path.home() / ".cache/claude-gcp-bridge"
READ_CACHE = Path(__file__).with_name("remote_usage.py").read_text()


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


class Observer:
    def __init__(self):
        self.seen = False

    def observe(self, line):
        if b'"rate_limit_event"' not in line and b'"result"' not in line[:128]:
            return
        if len(line) > 2_000_000:
            activity.record("quota", "stream", "oversize")
            return
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                return
            if event.get("type") == "result":
                activity.record("quota", "turn", "event" if self.seen else "no-event")
                self.seen = False
                return
            if event.get("type") != "rate_limit_event":
                return
            self.seen = True
            info = event.get("rate_limit_info", event.get("rateLimitInfo"))
            if not isinstance(info, dict):
                activity.record("quota", "event", "missing-info")
                return
            key = info.get("rateLimitType", info.get("rate_limit_type"))
            used = info.get("utilization")
            reset = info.get("resetsAt", info.get("resets_at"))
            fields = (
                ("type" if key is not None else "no-type")
                + (".used" if used is not None else ".no-used")
                + (".reset" if reset is not None else ".no-reset")
            )
            if key not in WINDOWS:
                state = "other-window" if key is not None else "missing-window"
            elif not number(used) or not 0 <= used <= 1:
                state = "invalid-usage" if used is not None else "missing-usage"
            else:
                reading = row(used * 100, reset, time.time())
                state = "invalid-reset"
                if reading:
                    store({key: reading})
                    state = "parsed"
            activity.record(
                "quota", (key if key in WINDOWS else "event") + "." + fields, state
            )
        except (ValueError, TypeError, OverflowError, RecursionError):
            activity.record("quota", "stream", "parse-error")
        except OSError:
            activity.record("quota", "stream", "write-error")


def fetch(refresh=False):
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
            *([settings.CLAUDE] if refresh else []),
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
            timeout=21 if refresh else 12,
        )
    )
    messages = {
        "cache": "已读取远端缓存。",
        "recent": "已使用 1 分钟内的远端缓存。",
        "updated": "已从 Claude Code 更新额度。",
        "fallback": "未取得新数据，已读取上次缓存。",
    }
    state = data.get("state", "cache")
    if state not in messages or not number(data.get("at")):
        activity.record("quota", "fetch", "unavailable")
        return None
    rows = {
        k: row(v["used"], v.get("reset"), data["at"] / 1000)
        for k, v in data["windows"].items()
        if k in WINDOWS
    }
    if not any(rows.values()):
        activity.record("quota", "fetch", "empty")
        return None
    store(rows)
    now = time.time()
    if not any(
        r and now - r["at"] < 3600 and (r["reset"] is None or r["reset"] > now)
        for r in rows.values()
    ):
        activity.record("quota", "fetch", "stale")
        return "远端缓存已过期，未取得新额度。"
    activity.record("quota", "fetch", state)
    return messages[state]
