import re
import subprocess as sp
from runtime import settings

BIN = settings.NODE_BIN


SENSITIVE = re.compile(
    r"password|passwd|secret|token|authorization|cookie|private.?key|api.?key|credential|access.?key|密码|密钥",
    re.I,
)


def confirm(note):
    if len(note) > 1500:
        return False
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
