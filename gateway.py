"""Registry shared by the stdio host and the Mac end of the Claude transport."""

import importlib.util
import json
import os
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


from runtime.settings import OPTIONS  # noqa: E402


def discover(directory=ROOT / "plugins", existing=None):
    index = dict(existing or {})
    servers = {x["server"] for x in index.values() if "server" in x}
    prefixes = {x["prefix"] for x in index.values() if "prefix" in x}
    for path in sorted(directory.glob("*/plugin.json")):
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("插件目录和清单不得为外部链接")
        name = path.parent.name
        if name in index:
            raise ValueError(f"插件名称冲突 {name}")
        spec = json.loads(path.read_text())
        spec["directory"] = path.parent
        kind = spec["kind"]
        if not re.fullmatch("[A-Za-z0-9-]+", name) or kind not in (
            "mcp",
            "relay",
            "bridge",
        ):
            raise ValueError(f"无效插件 {name}")
        if kind != "bridge":
            server = spec["server"]
            if server in servers or not re.fullmatch("[A-Za-z0-9-]+", server):
                raise ValueError(f"无效或重复服务 {name}")
            servers.add(server)
        if kind == "mcp":
            prefix = spec["prefix"]
            if prefix in prefixes or not re.fullmatch("[a-z]+", prefix):
                raise ValueError(f"无效或重复工具前缀 {name}")
            prefixes.add(prefix)
        if kind != "relay":
            entry = path.parent / ("plugin.py" if kind == "mcp" else spec["entry"])
            if entry.resolve().parent != path.parent or not entry.is_file():
                raise ValueError(f"无效入口 {name}")
        index[name] = spec
    return index


def registry(locations):
    plugins = discover()
    for location in locations:
        directory = Path(location).expanduser()
        if (
            not directory.is_absolute()
            or not directory.is_dir()
            or directory.resolve() != directory
            or directory.stat().st_uid != os.getuid()
            or directory.stat().st_mode & 0o022
        ):
            raise ValueError("请检查受信任的插件目录")
        plugins = discover(directory, plugins)
    return plugins


def enabled_plugins(plugins, options):
    disabled = set(
        filter(
            None,
            os.getenv("CRB_DISABLE", os.getenv("LOCAL_MCP_DISABLE", "")).split(","),
        )
    )
    if disabled - set(plugins):
        raise ValueError("未知的禁用插件")
    disabled.update(options.get("disabledPlugins", []))
    return {k: v for k, v in plugins.items() if k not in disabled}


PLUGINS = registry(OPTIONS.get("pluginDirs", []))
ACTIVE = enabled_plugins(PLUGINS, OPTIONS)
DISABLED = set(PLUGINS) - set(ACTIVE)
PREFIXES = {v["server"]: v["prefix"] for v in ACTIVE.values() if v["kind"] == "mcp"}


@lru_cache(None)
def load(name):
    if ACTIVE[name]["kind"] == "relay":
        raise ValueError("非 MCP 插件")
    return load_entry(
        name, ACTIVE[name]["directory"] / ACTIVE[name].get("entry", "plugin.py")
    )


@lru_cache(None)
def load_entry(name, path):
    spec = importlib.util.spec_from_file_location("local_plugin_" + name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def usage_plugin(active):
    meta = active.get("claude-usage")
    if meta and meta["directory"] == ROOT / "plugins/claude-usage":
        return load_entry("claude-usage", meta["directory"] / "plugin.py")
    return None


def adapters(project):
    result = {}
    valid = (
        project is not None
        and project == Path.cwd().resolve()
        and project not in (Path.home(), Path("/"))
        and (project / ".git").exists()
    )
    if valid:
        check = subprocess.run(
            ["/usr/bin/git", "--no-optional-locks", "rev-parse", "--show-toplevel"],
            cwd=project,
            env={
                "PATH": "/usr/bin:/bin",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null",
            },
            capture_output=True,
            text=True,
            timeout=8,
        )
        valid = check.returncode == 0 and check.stdout.rstrip("\n") == str(project)
    for name, spec in ACTIVE.items():
        if spec["kind"] != "mcp" or (spec["requiresWorktree"] and not valid):
            continue
        try:
            service = load(name).create(project)
            result[spec["server"]] = service
        except (
            ValueError,
            RuntimeError,
            OSError,
            subprocess.TimeoutExpired,
            KeyError,
            TypeError,
            ImportError,
        ) as exc:
            if name != "orca" or os.getenv("ORCA_AGENT_SESSION_ID"):
                print(f"{name} 未启用 ({type(exc).__name__})", file=sys.stderr)
    return result


def handle(services, request):
    if request["method"] == "tools/list":
        rows = []
        for key, service in services.items():
            response = json.loads(service.rpc(request)[1])["result"]
            for tool in response["tools"]:
                rows.append({**tool, "name": PREFIXES[key] + "_" + tool["name"]})
        return {"tools": rows}
    if request["method"] != "tools/call":
        raise ValueError("无效方法")
    params = request["params"]
    prefix, _, name = params["name"].partition("_")
    key = next(k for k in services if PREFIXES[k] == prefix)
    req = {**request, "params": {**params, "name": name}}
    return json.loads(services[key].rpc(req)[1])["result"]


if __name__ == "__main__":
    if sys.argv[1:] == ["plugins"]:
        for name, spec in PLUGINS.items():
            print(
                name,
                spec["kind"],
                spec.get("server", ""),
                "disabled" if name in DISABLED else "enabled",
            )
        sys.exit(0)
    if sys.argv[1:] == ["status", "--json"]:
        from runtime.status import snapshot

        print(json.dumps(snapshot(ROOT, PLUGINS, ACTIVE), ensure_ascii=False))
        sys.exit(0)
    if sys.argv[1:] == ["doctor"]:
        from runtime.status import dependencies

        checks = dependencies(ROOT, ACTIVE)
        for item in checks:
            print("OK" if item["available"] else "MISSING", item["path"])
        for key, meta in ACTIVE.items():
            if meta["kind"] == "mcp":
                load(key)
        sys.exit(int(not all(item["available"] for item in checks)))
    cwd = Path.cwd().resolve()
    if cwd in (Path.home(), Path("/")) or not (cwd / ".git").exists():
        sys.exit("请将工作目录设为独立 Git 工作树根目录")
    services = adapters(cwd)
    for line in sys.stdin:
        try:
            result = handle(services, json.loads(line))
        except Exception:
            result = {
                "isError": True,
                "content": [{"type": "text", "text": "工具不可用或参数错误"}],
            }
        print(json.dumps(result), flush=True)
