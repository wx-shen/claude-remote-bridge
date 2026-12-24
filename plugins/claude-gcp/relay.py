import http.client
import json
import os
import re
import subprocess as sp
import sys
import threading
from pathlib import Path
from urllib.parse import urlsplit

import gateway
import time
from runtime import activity

LOG = Path.home() / ".cache/claude-gcp-bridge/mcp-status.log"

HOSTS = {
    spec["server"]: spec.get("macHttpsHost")
    for spec in gateway.ACTIVE.values()
    if spec["kind"] == "relay"
}
ALLOW = tuple(
    spec["server"] for spec in gateway.ACTIVE.values() if spec["kind"] == "relay"
)
GUEST = Path(__file__).with_name("guest.py")


def log(*fields):
    LOG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with LOG.open("a") as f:
        print(os.getpid(), *fields, file=f)


def configure(msg, targets, services):
    if msg.get("type") != "control_request":
        return
    r = msg["request"]
    for field in ("mcpServers", "servers"):
        configs = r.get(field)
        if not isinstance(configs, dict):
            continue
        if configs or r.get("subtype") != "initialize":
            targets.clear()
        r[field] = (
            {name: {"type": "mac-relay"} for name in services}
            if configs or r.get("subtype") != "initialize"
            else {}
        )
        for name in ALLOW:
            c = configs.get(name, {})
            if c.get("type") != "http":
                continue
            u = urlsplit(c["url"])
            if (
                u.scheme == "https"
                and u.hostname == "developers.openai.com"
                and name == "openaiDeveloperDocs"
                and not c.get("headers")
            ):
                r[field][name] = {"type": "http", "url": c["url"]}
                log(name, "direct")
                continue
            # Only Orca's configured endpoint is used. Never forward the Mac relay token to HTTPS.
            if (
                HOSTS.get(name)
                and u.scheme == "https"
                and u.netloc == HOSTS[name]
                and not c.get("headers")
            ):
                targets[name] = (
                    u,
                    {
                        "Content-Type": "application/json",
                        "Accept": "application/json, text/event-stream",
                    },
                )
                r[field][name] = {"type": "mac-relay"}
                log(name, "mac-https")
                continue
            if u.scheme != "http" or u.hostname != "127.0.0.1" or not u.port:
                log(name, "unsupported-endpoint")
                continue
            auth = next(
                (
                    v
                    for k, v in c.get("headers", {}).items()
                    if k.lower() == "authorization"
                ),
                "",
            )
            token = os.getenv("ORCA_MCP_TOKEN", "")
            if not token or auth not in ("Bearer ${ORCA_MCP_TOKEN}", "Bearer " + token):
                log(name, "unexpected-auth")
                continue
            targets[name] = (
                u,
                {
                    "Authorization": "Bearer " + token,
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                },
            )
            r[field][name] = {"type": "mac-relay"}
            log(name, "relay")


def request(targets, name, obj):
    if name not in targets or not isinstance(obj, dict):
        return 403, ""
    method = obj.get("method", "")
    if method not in (
        "initialize",
        "notifications/initialized",
        "notifications/cancelled",
        "ping",
        "tools/list",
        "tools/call",
        "resources/list",
        "resources/templates/list",
        "resources/read",
        "prompts/list",
        "prompts/get",
    ):
        return 403, ""
    u, h = targets[name]
    conn = (
        http.client.HTTPSConnection(u.hostname, timeout=65)
        if u.scheme == "https"
        else http.client.HTTPConnection("127.0.0.1", u.port, timeout=65)
    )
    try:
        conn.request(
            "POST",
            u.path + ("?" + u.query if u.query else ""),
            json.dumps(obj).encode(),
            dict(h),
        )
        r = conn.getresponse()
        log(name, method, r.status)
        if not 200 <= r.status < 300:
            return r.status, ""
        if r.getheader("Mcp-Session-Id"):
            h["Mcp-Session-Id"] = r.getheader("Mcp-Session-Id")
        if r.status in (202, 204):
            return 202, ""
        if "text/event-stream" in r.getheader("Content-Type", ""):
            for line in r:
                if line.startswith(b"data:"):
                    v = json.loads(line[5:])
                    if v.get("id") == obj.get("id") and ("result" in v or "error" in v):
                        break
            else:
                return 502, ""
        else:
            v = json.loads(r.read(16000000))
        if method == "initialize" and "result" in v:
            h["MCP-Protocol-Version"] = v["result"]["protocolVersion"]
        if method == "tools/list":
            log(name, "tools", len(v.get("result", {}).get("tools", [])))
        if "error" in v or v.get("result", {}).get("isError"):
            log(name, method, "rpc-error")
        return 200, json.dumps(v)
    finally:
        conn.close()


def spawn(cmd, configs, project=None):
    import base64
    import gzip

    archive = base64.b64encode(gzip.compress(b"{}")).decode()
    extra = None
    services = gateway.adapters(project)
    if "skills" in gateway.ACTIVE:
        import skills

        archive = skills.bundle(services)
    for name, spec in gateway.ACTIVE.items():
        if spec.get("hook") == "workspace":
            candidate = gateway.load(name).extra()
            if candidate:
                if extra:
                    raise ValueError("多个工作区插件同时激活")
                extra = candidate
        elif spec.get("hook") == "skills" and "skills" in gateway.ACTIVE:

            def unpack(value):
                return json.loads(gzip.decompress(base64.b64decode(value)))

            docs = unpack(archive)
            additional = unpack(gateway.load(name).bundle(services))
            if docs.keys() & additional.keys():
                raise ValueError("技能名称冲突")
            docs.update(additional)
            archive = base64.b64encode(
                gzip.compress(json.dumps(docs).encode())
            ).decode()
    targets = {}
    lock = threading.Lock()
    initial = {"type": "control_request", "request": {"mcpServers": configs}}
    configure(initial, targets, services)
    log("start", len(configs))
    activity.record("bridge", "ssh", "starting")
    proc = sp.Popen(
        cmd,
        stdin=sp.PIPE,
        stdout=sp.PIPE,
        stderr=sp.PIPE,
        env={k: v for k, v in os.environ.items() if not k.startswith("ORCA_")},
    )

    def send(data):
        with lock:
            if not proc.stdin.closed:
                proc.stdin.write(data)
                proc.stdin.flush()

    prompt_file = Path(__file__).with_name("system-prompt.md")
    prompt = (
        prompt_file.read_text(encoding="utf8").strip() if prompt_file.is_file() else ""
    )
    for name, spec in gateway.ACTIVE.items():
        if spec.get("server") not in services and not (name == "mirror" and project):
            continue
        fragment = spec["directory"] / "prompt.md"
        if fragment.is_file():
            prompt += "\n\n" + fragment.read_text().strip()
    extra_prompt = gateway.OPTIONS.get("extraPrompt", "").strip()
    if extra_prompt:
        prompt += "\n\n" + extra_prompt
    send(
        json.dumps(
            [initial["request"]["mcpServers"], archive, extra, prompt],
            ensure_ascii=False,
        ).encode()
        + b"\n"
    )

    def source():
        try:
            for line in open(0, "rb", closefd=False):
                msg = json.loads(line)
                configure(msg, targets, services)
                send(json.dumps(msg, ensure_ascii=False).encode() + b"\n")
        except BrokenPipeError:
            pass
        finally:
            with lock:
                proc.stdin.close()

    def relay(line):
        key, name, obj = json.loads(line[1:])
        started = time.monotonic()
        try:
            if name in services:
                status, data = services[name].rpc(obj)
                log(name, obj.get("method"), status)
            else:
                status, data = request(targets, name, obj)
        except Exception as e:
            log("http", type(e).__name__)
            status, data = 502, ""
        if (
            isinstance(obj, dict)
            and obj.get("method") in ("tools/call", "tools/list", "initialize")
            and name in {*services, *targets}
        ):
            action = obj["method"]
            if name in services and action == "tools/call":
                tool = (
                    (obj.get("params") or {}).get("name")
                    if isinstance(obj.get("params"), dict)
                    else None
                )
                if tool in (
                    "launch",
                    "send",
                    "read",
                    "wait",
                    "list",
                    "installed",
                    "show",
                    "test",
                    "typecheck",
                    "build",
                    "result",
                    "diff",
                    "status",
                    "log",
                    "blame",
                    "branch",
                    "tree",
                ):
                    action = tool
            state = str(status)
            try:
                reply = json.loads(data)
                if reply.get("error") or reply.get("result", {}).get("isError"):
                    state = "rpc-error"
            except (TypeError, ValueError, AttributeError):
                pass
            activity.record(
                name, action, state, int((time.monotonic() - started) * 1000)
            )
        send(b"@" + json.dumps([key, status, data]).encode() + b"\n")

    usage = gateway.usage_plugin(gateway.ACTIVE)
    if usage is not None:
        usage = usage.Observer()
        activity.record("quota", "stream", "ready")

    def output():
        for line in proc.stdout:
            if line.startswith(b"@"):
                threading.Thread(target=relay, args=(line,), daemon=True).start()
            else:
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
                if usage is not None:
                    try:
                        usage.observe(line)
                    except Exception:
                        # Optional telemetry must never interrupt Claude's output stream.
                        pass

    def errors():
        for line in proc.stderr:
            log(
                "stderr",
                re.findall(
                    r"(?:exit status \d+|[a-zA-Z]+Error|invalid|unknown option|permission denied|not found|unsupported|failed|too long|auto mode)",
                    line.decode(errors="ignore"),
                    re.I,
                )[:6],
            )
            sys.stderr.buffer.write(line)
            sys.stderr.buffer.flush()

    threads = [
        threading.Thread(target=f, daemon=True) for f in (output, errors, source)
    ]
    for t in threads:
        t.start()
    original = proc.wait

    def wait():
        rc = original()
        threads[0].join()
        threads[1].join()
        log("exit", rc)
        activity.record("bridge", "exit", str(rc))
        return rc

    proc.wait = wait
    return proc
