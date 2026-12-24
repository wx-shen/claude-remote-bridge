import base64
import gzip
import tempfile
from pathlib import Path

# Runs inside Cage. The SSH channel carries JSON lines, never an open TCP tunnel.
import http.server
import json
import queue
import subprocess
import sys
import threading
import uuid

routes = {}
pending = {}
lock = threading.Lock()


def emit(msg):
    with lock:
        sys.stdout.buffer.write(msg)
        sys.stdout.buffer.flush()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_error(405)

    def do_POST(self):
        name = routes.get(self.path)
        if not name:
            return self.send_error(404)
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 2000000:
            return self.send_error(413)
        key = uuid.uuid4().hex
        q = pending[key] = queue.Queue()
        try:
            obj = json.loads(self.rfile.read(size))
            emit(b"@" + json.dumps([key, name, obj]).encode() + b"\n")
            status, data = q.get(timeout=140)
            data = data.encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except queue.Empty:
            self.send_error(504)
        finally:
            pending.pop(key, None)


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()


def patch(servers):
    for name, config in servers.items():
        if config == {"type": "mac-relay"}:
            path = "/" + uuid.uuid4().hex
            routes[path] = name
            servers[name] = {
                "type": "http",
                "url": f"http://127.0.0.1:{server.server_port}{path}",
            }


source = open(0, "rb", closefd=False)

config, archive, *extras = json.loads(source.readline())
skill_root = tempfile.TemporaryDirectory(prefix="orca-skills-")
root = Path(skill_root.name) / ".claude/skills"
for rel, text in json.loads(gzip.decompress(base64.b64decode(archive))).items():
    if Path(rel).is_absolute() or ".." in Path(rel).parts or not rel.endswith(".md"):
        raise ValueError("invalid skill path")
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf8")
args = sys.argv[1:] + ["--add-dir=" + skill_root.name]
if extras and extras[0]:
    base = Path(skill_root.name)
    data = json.loads(gzip.decompress(base64.b64decode(extras[0])))
    for rel, text in data["files"].items():
        if (
            not rel
            or Path(rel).is_absolute()
            or ".." in Path(rel).parts
            or Path(rel).parts[0].startswith(".")
        ):
            raise ValueError("invalid workspace path")
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf8")
    for plugin in data["plugins"]:
        if not plugin or plugin.startswith(".") or "/" in plugin:
            raise ValueError("invalid plugin name")
        args.append("--plugin-dir=" + str(base / plugin))
    for name, text in data["skills"].items():
        if not name or name.startswith(".") or "/" in name:
            raise ValueError("invalid skill name")
        index = root / name
        index.mkdir()
        (index / "SKILL.md").write_text(
            text.replace("{bundle}", str(base)), encoding="utf8"
        )
if len(extras) > 1 and extras[1]:
    args.append("--append-system-prompt=" + extras[1])
if config:
    patch(config)
    args.append("--mcp-config=" + json.dumps({"mcpServers": config}))
child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def input_loop():
    try:
        for line in source:
            if line.startswith(b"@"):
                key, status, data = json.loads(line[1:])
                q = pending.get(key)
                if q:
                    q.put((status, data))
                continue
            obj = json.loads(line)
            if obj.get("type") == "control_request":
                r = obj["request"]
                for field in ("mcpServers", "servers"):
                    servers = r.get(field)
                    if not isinstance(servers, dict):
                        continue
                    patch(servers)
            child.stdin.write(json.dumps(obj, ensure_ascii=False).encode() + b"\n")
            child.stdin.flush()
    finally:
        child.stdin.close()


threading.Thread(target=input_loop, daemon=True).start()
for line in child.stdout:
    if not line.startswith(b"@"):
        emit(line)
sys.exit(child.wait())
