"""Fixed commands only. Project scripts execute with Mac user permissions."""

import json
import os
import re
import signal
import subprocess as sp
import threading

from runtime import policy

COMMANDS = {
    "typecheck": ["node_modules/.bin/tsc", "--noEmit"],
    "test": ["node_modules/.bin/vitest", "run"],
    "build": [str(policy.BIN / "pnpm"), "run", "build"],
}


def tools():
    return [
        dict(
            name=name,
            description="需本机确认，执行 " + " ".join(cmd) + "，用 result 查询进度"
            if cmd
            else "查看本会话最近一次验证的状态、退出码和输出末尾",
            inputSchema=dict(
                type="object",
                additionalProperties=False,
                properties={
                    "package": dict(
                        type="string",
                        description="工作树内含 package.json 的目录，默认根目录",
                    ),
                    **(
                        {
                            "file": dict(
                                type="string", description="包内测试文件相对路径"
                            )
                        }
                        if name == "test"
                        else {}
                    ),
                }
                if cmd
                else {},
            ),
        )
        for name, cmd in {**COMMANDS, "result": []}.items()
    ]


def inside(root, rel):
    if (
        not isinstance(rel, str)
        or len(rel) > 240
        or not re.fullmatch(r"[\w][\w.-]*(?:/[\w][\w.-]*)*", rel)
    ):
        raise ValueError("相对路径无效")
    path = root / rel
    if path.resolve() != path or "node_modules" in rel.split("/"):
        raise ValueError("路径不可用")
    return path


class Checks:
    def __init__(self, root):
        self.root = root
        self.state = {"status": "idle"}
        self.lock = threading.Lock()

    def prepare(self, name, args):
        if (
            name not in COMMANDS
            or not isinstance(args, dict)
            or set(args) - ({"package", "file"} if name == "test" else {"package"})
        ):
            raise ValueError("不支持的验证参数")
        cwd = inside(self.root, args["package"]) if "package" in args else self.root
        if not (cwd / "package.json").is_file() or (cwd / "package.json").is_symlink():
            raise ValueError("未找到包")
        cmd = COMMANDS[name].copy()
        if "file" in args:
            if not inside(cwd, args["file"]).is_file():
                raise ValueError("测试文件不存在")
            cmd.append(args["file"])
        if not os.access(cwd / cmd[0], os.X_OK):
            raise ValueError("本地命令不可用")
        return cwd, cmd

    def run(self, cwd, cmd):
        try:
            env = {
                k: v
                for k, v in os.environ.items()
                if k in ("HOME", "USER", "TMPDIR", "LANG", "TZ")
            }
            env.update(
                PATH=str(policy.BIN) + ":/usr/bin:/bin:/usr/sbin:/sbin",
                CI="1",
                COREPACK_ENABLE_NETWORK="0",
            )
            proc = sp.Popen(
                cmd,
                cwd=cwd,
                env=env,
                stdin=sp.DEVNULL,
                stdout=sp.PIPE,
                stderr=sp.STDOUT,
                start_new_session=True,
            )

            def expire():
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

            timer = threading.Timer(300, expire)
            timer.start()
            tail = b""
            try:
                for chunk in iter(lambda: proc.stdout.read(8192), b""):
                    tail = (tail + chunk)[-24000:]
                code = proc.wait()
            finally:
                timer.cancel()
                proc.stdout.close()
            self.state = dict(
                status="finished",
                exitCode=code,
                output=policy.redact(tail.decode("utf8", "replace")),
            )
        except Exception:
            self.state = {"status": "error"}
        finally:
            self.lock.release()

    def invoke(self, name, args):
        if name == "result" and args == {}:
            return self.state
        if not self.lock.acquire(False):
            raise ValueError("验证进行中，请查询 result")
        try:
            cwd, cmd = self.prepare(name, args)
            if not policy.confirm(
                f"{cwd}\n执行 {' '.join(cmd)}？项目脚本可用你的 Mac 权限读写文件、访问网络，输出将返回给调用方。最长 5 分钟。",
                category="checks",
            ):
                raise ValueError("本机未批准")
            if (cwd, cmd) != self.prepare(name, args):
                raise ValueError("路径已变化")
            self.state = {"status": "running", "command": cmd}
            threading.Thread(target=self.run, args=(cwd, cmd), daemon=False).start()
        except Exception:
            self.lock.release()
            raise
        return self.state

    def rpc(self, obj):
        if "id" not in obj:
            return 202, ""
        m = obj.get("method")
        msg = dict(jsonrpc="2.0", id=obj["id"])
        if m == "initialize":
            msg["result"] = dict(
                protocolVersion=obj["params"]["protocolVersion"],
                serverInfo=dict(name="mac-check", version="0.1.0"),
                capabilities={"tools": {}},
            )
        elif m == "ping":
            msg["result"] = {}
        elif m == "tools/list":
            msg["result"] = {"tools": tools()}
        elif m == "tools/call":
            try:
                p = obj["params"]
                state = self.invoke(p["name"], p.get("arguments", {}))
                text = json.dumps(state, ensure_ascii=False)
                err = state.get("status") == "error" or bool(state.get("exitCode"))
            except ValueError as e:
                text, err = str(e), True
            except Exception:
                text, err = "状态未知，请查询 result", True
            msg["result"] = dict(isError=err, content=[dict(type="text", text=text)])
        else:
            msg["error"] = dict(code=-32601, message="Method not found")
        return 200, json.dumps(msg)


def create(project):
    return Checks(project)
