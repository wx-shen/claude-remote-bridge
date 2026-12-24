import json
import os
import re
import subprocess as sp
from pathlib import Path

from runtime import activity, settings

BIN = settings.NODE_BIN


SENSITIVE = re.compile(
    r"password|passwd|secret|token|authorization|cookie|private.?key|api.?key|credential|access.?key|密码|密钥",
    re.I,
)


HELPER = settings.APPROVAL


def confirm(note, category="other"):
    if category not in ("checks", "dispatch", "other") or not note or len(note) > 1500:
        return False
    allowed = False
    reason = "denied"
    try:
        cfg = settings.CONFIG
        if cfg.exists():
            if (
                cfg.is_symlink()
                or cfg.stat().st_uid != os.getuid()
                or cfg.stat().st_mode & 0o022
            ):
                return False
            if category in json.loads(cfg.read_text()).get("blockedApprovals", []):
                reason = "blocked"
                return False
        if HELPER.exists():
            if (
                HELPER.is_symlink()
                or HELPER.stat().st_uid != os.getuid()
                or HELPER.stat().st_mode & 0o022
            ):
                return False
            result = sp.run(
                [str(HELPER)],
                input=note.encode(),
                cwd=Path.home(),
                capture_output=True,
                timeout=45,
                env={
                    "HOME": str(Path.home()),
                    "LANG": "en_US.UTF-8",
                    "CRB_CATEGORY": category,
                },
            )
            allowed = result.returncode == 0 and result.stdout.strip() == b"allow"
        else:
            allowed = legacy_confirm(note)
        return allowed
    except (OSError, ValueError, AttributeError, TypeError, sp.SubprocessError):
        reason = "error"
        return False
    finally:
        activity.record("approval", category, "allowed" if allowed else reason)


def legacy_confirm(note):
    script = """use framework "Foundation"
use scripting additions
set rawData to current application's NSFileHandle's fileHandleWithStandardInput()'s readDataToEndOfFile()
set promptText to (current application's NSString's alloc()'s initWithData:rawData encoding:4) as text
set ans to display dialog promptText with title "Orca · Claude Remote Bridge" buttons {"取消", "允许一次"} default button 1 cancel button 1 giving up after 40
if gave up of ans then return "timeout"
return button returned of ans"""
    result = sp.run(
        ["/usr/bin/osascript", "-e", script],
        input=note.encode("utf-8"),
        env={"LANG": "en_US.UTF-8"},
        capture_output=True,
        timeout=45,
    )
    return result.returncode == 0 and result.stdout.decode().strip() == "允许一次"


def redact(value):
    if isinstance(value, dict):
        result = {
            k: ("[已隐藏]" if SENSITIVE.search(k) else redact(v))
            for k, v in value.items()
        }
        if isinstance(value.get("columns"), list) and isinstance(
            value.get("rows"), list
        ):
            hide = [
                i for i, c in enumerate(value["columns"]) if SENSITIVE.search(str(c))
            ]
            for row in result["rows"]:
                for i in hide:
                    if isinstance(row, list) and i < len(row):
                        row[i] = "[已隐藏]"
        return result
    if isinstance(value, list):
        return [redact(x) for x in value]
    if isinstance(value, str):
        return re.sub(
            r"(?i)(bearer\s+|(?:password|secret|token|cookie|api[_-]?key)\s*[:=]\s*)\S+",
            r"\1[已隐藏]",
            value,
        )
    return value
