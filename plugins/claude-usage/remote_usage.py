"""Runs only in Cage. Keep the complete control response and account details here."""

import json
import math
import subprocess
import sys
import time
from pathlib import Path


def snapshot():
    cfg = json.loads((Path.home() / ".claude.json").read_text())
    account = (cfg.get("oauthAccount") or {}).get("accountUuid")
    cached = cfg.get("cachedUsageUtilization") or {}
    at = cached.get("fetchedAtMs")
    if (
        not account
        or account != cached.get("accountUuid")
        or type(at) not in (int, float)
        or not 0 < at <= time.time() * 1000 + 60000
    ):
        return {"at": None, "windows": {}}
    windows = {}
    for key in ("five_hour", "seven_day"):
        entry = (cached.get("utilization") or {}).get(key) or {}
        if not isinstance(entry, dict):
            continue
        used, reset = entry.get("utilization"), entry.get("resets_at")
        if type(used) not in (int, float) or not 0 <= used <= 100:
            continue
        if isinstance(reset, str):
            from datetime import datetime

            try:
                stamp = datetime.fromisoformat(reset.replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    continue
                reset = stamp.timestamp()
            except (ValueError, OverflowError, OSError):
                continue
        if reset is None or (type(reset) in (int, float) and math.isfinite(reset)):
            windows[key] = {"used": used, "reset": reset}
    return {"at": at, "windows": windows}


def request(executable):
    # No user input, session resume, project hooks or third-party MCP servers.
    payload = "".join(
        json.dumps(
            {
                "type": "control_request",
                "request_id": kind,
                "request": {"subtype": kind},
            }
        )
        + "\n"
        for kind in ("initialize", "get_usage")
    )
    try:
        proc = subprocess.run(
            [
                executable,
                "--safe-mode",
                "--verbose",
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
                "--no-session-persistence",
                "-p",
            ],
            input=payload.encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=12,
            check=True,
        )
        for line in proc.stdout.splitlines():
            event = json.loads(line)
            reply = event.get("response") or {}
            if (
                event.get("type") == "control_response"
                and reply.get("request_id") == "get_usage"
            ):
                data = reply.get("response") or {}
                return (
                    reply.get("subtype") == "success"
                    and data.get("rate_limits_available") is True
                )
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        pass
    return False


def main():
    data = snapshot()
    state = "cache"
    if len(sys.argv) == 2:
        if (
            len(data["windows"]) == 2
            and time.time() * 1000 - data["at"] < 60000
            and all(
                (v["reset"] is None or v["reset"] > time.time())
                for v in data["windows"].values()
            )
        ):
            state = "recent"
        else:
            ok = request(sys.argv[1])
            previous = data["at"] or 0
            data = snapshot()
            state = "updated" if ok and (data["at"] or 0) > previous else "fallback"
    print(json.dumps(dict(data, state=state), allow_nan=False))


if __name__ == "__main__":
    main()
