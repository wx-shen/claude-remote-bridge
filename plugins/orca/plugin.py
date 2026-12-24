"""One authenticated local Chat per instance. No paths or CLI options from callers."""

import json
import os
import re
import subprocess as sp
import threading
from pathlib import Path

from runtime import policy

AGENTS = ("codex", "opencode", "antigravity")
UUID = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
FIELDS = {
    "agent": {"type": "string", "enum": list(AGENTS)},
    "sessionId": {"type": "string", "pattern": "^" + UUID + "$"},
    "requestId": {"type": "string", "pattern": "^" + UUID + "$"},
    "prompt": {"type": "string", "minLength": 1, "maxLength": 900},
    "mode": {
        "type": "string",
        "enum": ["queue", "steer"],
        "default": "queue",
        "description": "独立任务用 queue，补充、纠正或请求暂停当前轮用 steer（--now）。",
    },
}
OPS = {
    "installed": ("", "当前工作区可派发的 Agent"),
    "list": ("", "同工作区可接收任务的其他 Chat，仅状态和 ID"),
    "show": ("sessionId", "核实目标会话状态"),
    "launch": (
        "agent prompt",
        "在当前工作区新建 Chat 并派发一次任务，须用户授权并在 Mac 确认",
    ),
    "send": (
        "sessionId prompt",
        "已有 Chat 默认排队，纠正当前任务请传 mode=steer。须用户授权并在 Mac 确认",
    ),
    "wait": ("requestId", "等待本连接派发的请求，最多 20 秒，超时可以继续等待"),
    "read": ("sessionId", "读取目标最近一条助手回复，非本次派发目标需 Mac 确认"),
}


def tools():
    return [
        dict(
            name=name,
            description=desc,
            inputSchema=dict(
                type="object",
                properties={
                    **{k: FIELDS[k] for k in keys.split()},
                    **({"mode": FIELDS["mode"]} if name == "send" else {}),
                },
                required=keys.split(),
                additionalProperties=False,
            ),
        )
        for name, (keys, desc) in OPS.items()
    ]


class Dispatch:
    def __init__(self, root):
        self.root = root.resolve()
        self.source = os.getenv("ORCA_AGENT_SESSION_ID", "")
        self.cli = os.getenv("ORCA_CLI_COMMAND", "")
        if (
            not re.fullmatch(UUID, self.source)
            or not Path(self.cli).is_absolute()
            or not os.access(self.cli, os.X_OK)
        ):
            raise ValueError("缺少本地 Orca 身份")
        self.requests = {}
        self.owned = set()
        self.lock = threading.Lock()

    def run(self, *args):
        proc = sp.run(
            [self.cli, "agent", *args, "--environment", "local", "--json"],
            cwd=self.root,
            stdin=sp.DEVNULL,
            capture_output=True,
            timeout=28,
        )
        data = json.loads(proc.stdout)
        if not data.get("ok"):
            raise RuntimeError("Orca 请求失败")
        return data["result"]

    def sessions(self):
        rows = self.run("list")["agents"]
        local = [
            r
            for r in rows
            if r.get("kind") == "chat"
            and r.get("hostId", "local") == "local"
            and r.get("worktreeId", "").partition("::")[2] == str(self.root)
        ]
        source = [r for r in local if r.get("orcaSessionId") == self.source]
        if len(source) != 1 or source[0]["agent"] != "claude":
            raise ValueError("来源身份或工作区不匹配，禁止转派")
        return {
            r["orcaSessionId"]: dict(
                sessionId=r["orcaSessionId"], agent=r["agent"], state=r.get("state")
            )
            for r in local
            if r.get("agent") in AGENTS
            and r["worktreeId"] == source[0]["worktreeId"]
            and r["orcaSessionId"] != self.source
        }

    def invoke(self, name, a):
        if (
            name not in OPS
            or not isinstance(a, dict)
            or set(a) - ({"mode"} if name == "send" else set())
            != set(OPS[name][0].split())
        ):
            raise ValueError("参数无效")
        mode = a.get("mode", "queue")
        if mode not in FIELDS["mode"]["enum"]:
            raise ValueError("mode 仅支持 queue 或 steer")
        for k, v in a.items():
            if not isinstance(v, str) or (
                k.endswith("Id") and not re.fullmatch(UUID, v)
            ):
                raise ValueError("标识无效")
        sessions = self.sessions()
        target = a.get("sessionId")
        if target and target not in sessions:
            raise ValueError("目标不在可派发列表")
        if name == "list":
            return list(sessions.values())
        if name == "show":
            return sessions[target]
        if name == "installed" or name == "launch":
            installed = [
                x["id"]
                for x in self.run("installed", "--worktree", "path:" + str(self.root))[
                    "agents"
                ]
                if x["id"] in AGENTS
            ]
            if name == "installed":
                return installed
            if a["agent"] not in installed:
                raise ValueError("Agent 不可用")
        if name == "wait":
            rid = a["requestId"]
            if rid not in self.requests:
                raise ValueError("未知请求")
            r = self.run("wait", rid, "--timeout", "20")
            if r.get("orcaSessionId") != self.requests[rid]:
                raise ValueError("回执不匹配")
            return {
                k: r.get(k)
                for k in ("status", "stage", "outcome", "turn", "orcaSessionId")
            }
        if name == "read":
            if (
                target not in self.owned
                and target not in self.requests.values()
                and not policy.confirm(
                    f"{self.root}\n读取 {target} 最近一条助手回复，返回给远端 Claude？"
                )
            ):
                raise ValueError("本机未批准")
            r = self.run("read", target, "--limit", "40")
            text = next(
                (
                    x["text"]
                    for x in reversed(r["entries"])
                    if x.get("role") == "assistant"
                ),
                None,
            )
            return dict(
                state=r.get("state"),
                latestAssistant=policy.redact(text[:12000]) if text else None,
            )
        prompt = a["prompt"].strip()
        if (
            not prompt
            or len(a["prompt"]) > 900
            or any(not c.isprintable() and c != "\n" for c in prompt)
        ):
            raise ValueError("任务文本无效，最多 900 字")
        dest = target or a["agent"]
        steer = mode == "steer"
        action = "立即补充当前轮（steer）" if steer else "排队发送（queue）"
        if not target:
            action = "新建会话"
        prefix = (
            "当前任务补充，请勿转派。"
            if steer
            else "这是单次委派，请直接完成，不再转派。"
        )
        task = prefix + "\n" + prompt
        if not policy.confirm(
            f"{self.root}\n来源 {self.source}\n允许{action} → {dest} 并回传回复？目标可执行本机操作。\n\n{task}",
            category="dispatch",
        ):
            raise ValueError("本机未批准")
        current = self.sessions()
        if target and target not in current:
            raise ValueError("目标已变化")
        args = (
            ["send", target, task] + (["--now"] if steer else [])
            if target
            else [
                "launch",
                "--worktree",
                "path:" + str(self.root),
                "--agent",
                dest,
                "--surface",
                "chat",
                "--prompt",
                task,
            ]
        )
        res = self.run(*args)
        if target:
            receipt = res["receipt"]
            sid, rid = receipt["orcaSessionId"], receipt["requestId"]
            if (
                receipt.get("kind") != "chat"
                or target != sid
                or not all(re.fullmatch(UUID, x) for x in (sid, rid))
            ):
                raise RuntimeError("投递状态未知")
            self.requests[rid] = sid
            self.owned.add(sid)
            return dict(
                sessionId=sid,
                requestId=rid,
                delivery=receipt.get("delivery"),
                requestedMode=mode,
            )
        outcome = res.get("outcome") or {}
        sid = outcome.get("sessionId", "")
        if outcome.get("kind") != "structured" or not re.fullmatch(UUID, sid):
            raise RuntimeError("投递状态未知")
        self.owned.add(sid)
        prompt_res = res.get("prompt") or {}
        result = dict(
            sessionId=sid,
            delivery=prompt_res.get("outcome") or "unknown",
        )
        if isinstance(prompt_res.get("messageId"), str):
            result["messageId"] = prompt_res["messageId"]
        return result

    def rpc(self, obj):
        if "id" not in obj:
            return 202, ""
        msg = dict(jsonrpc="2.0", id=obj["id"])
        method = obj.get("method")
        if method == "initialize":
            msg["result"] = dict(
                protocolVersion=obj["params"]["protocolVersion"],
                serverInfo=dict(name="mac-orca", version="0.1.0"),
                capabilities={"tools": {}},
                instructions="仅在用户明确授权时派发。先 installed 和 list，复用指定会话。launch 返回 sessionId，delivery=journaled 后用 show/read 跟进，messageId 不能用于 wait。仅 send 返回 requestId，需结果时用 wait(requestId) 再 read。禁止转派或自动重试写操作。",
            )
        elif method == "tools/list":
            msg["result"] = {"tools": tools()}
        elif method == "ping":
            msg["result"] = {}
        elif method == "tools/call":
            err = True
            try:
                p = obj["params"]
                if not self.lock.acquire(False):
                    raise ValueError("已有请求进行中，请串行操作")
                try:
                    text = json.dumps(
                        self.invoke(p["name"], p.get("arguments", {})),
                        ensure_ascii=False,
                    )
                finally:
                    self.lock.release()
                err = False
            except json.JSONDecodeError:
                text = "回执未知，请核查列表，禁止重复派发"
            except ValueError as e:
                text = str(e)
            except Exception:
                text = "Orca 执行异常或结果未知，请核查列表，禁止重复派发"
            msg["result"] = dict(isError=err, content=[dict(type="text", text=text)])
        else:
            msg["error"] = dict(code=-32601, message="Method not found")
        return 200, json.dumps(msg)


def create(project):
    dispatch = Dispatch(project)
    dispatch.sessions()
    return dispatch
