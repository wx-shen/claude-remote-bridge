"""Long-lived snapshot reader. Never call tool or management handlers here."""

import importlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime import activity, settings, status


def query(op):
    if op == "events":
        return activity.events()
    if op == "sessions":
        return activity.sessions()
    if op != "status":
        raise ValueError("unknown query")
    importlib.reload(settings)
    import gateway

    plugins = gateway.registry(settings.OPTIONS.get("pluginDirs", []))
    active = gateway.enabled_plugins(plugins, settings.OPTIONS)
    return status.snapshot(gateway.ROOT, plugins, active)


if __name__ == "__main__":
    for line in sys.stdin:
        try:
            reply = dict(ok=True, result=query(line.strip()))
        except Exception:
            reply = dict(ok=False, error="无法读取本机状态，请检查配置或连接。")
        print(json.dumps(reply), flush=True)
