import json
import os
import subprocess as sp
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ["CRB_BUILTINS_ONLY"] = "1"
import gateway  # noqa: E402
from runtime import policy  # noqa: E402

checks = gateway.load("checks")
git = gateway.load("git")
orca = gateway.load("orca")


def uid(i):
    return "00000000-0000-4000-8000-%012d" % i


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        sp.run(["/usr/bin/git", "init", "-q"], cwd=self.root, check=True)
        with patch.dict(
            os.environ, ORCA_AGENT_SESSION_ID=uid(1), ORCA_CLI_COMMAND="/usr/bin/true"
        ):
            self.agent = orca.Dispatch(self.root)
        self.calls = []
        self.agent.run = self.cli

    def test_quota_events(self):
        usage = gateway.usage_plugin(gateway.ACTIVE)
        self.assertIsNone(gateway.usage_plugin({}))
        with (
            patch.object(usage, "CACHE", self.root),
            patch.object(usage.activity, "record"),
            patch.object(usage.time, "time", return_value=1800000000),
        ):

            def emit(value, reset=1800001000):
                info = dict(
                    rateLimitType="five_hour", utilization=value, resetsAt=reset
                )
                usage.Observer().observe(
                    json.dumps(
                        dict(
                            type="rate_limit_event",
                            rate_limit_info=info,
                            secret="never-store",
                        )
                    ).encode()
                )

            for value in (None, True, -1, 2, "0.5"):
                emit(value)
            self.assertEqual(usage.read(), {})
            emit(0.32)
            emit(0.12)
            emit(0.9, 1800000100)
            usage.store({"five_hour": usage.row(96, 1800001000, 1799999999)})
            self.assertEqual(
                usage.read(),
                {"five_hour": dict(used=32, reset=1800001000, at=1800000000)},
            )
            emit(1, None)
            self.assertEqual(usage.read()["five_hour"]["used"], 100)
            self.assertEqual(usage.read()["five_hour"]["reset"], 1800001000)
            self.assertNotIn("never-store", usage.cache_path().read_text())
            self.assertEqual(usage.cache_path().stat().st_mode & 0o777, 0o600)

    def test_quota_diagnostics(self):
        usage = gateway.usage_plugin(gateway.ACTIVE)
        observer = usage.Observer()
        with (
            patch.object(usage.activity, "record") as log,
            patch.object(usage, "CACHE", self.root),
        ):
            observer.observe(b'{"type":"result","result":"private"}')
            log.assert_called_with("quota", "turn", "no-event")
            observer.observe(
                b'{"type":"rate_limit_event","rate_limit_info":{"rateLimitType":"private"}}'
            )
            observer.observe(
                b'{"type":"rate_limit_event","rate_limit_info":{"rateLimitType":"seven_day"}}'
            )
            log.assert_called_with(
                "quota", "seven_day.type.no-used.no-reset", "missing-usage"
            )
            observer.observe(
                b'{"type":"rate_limit_event","rateLimitInfo":{"rate_limit_type":"seven_day","utilization":0.2}}'
            )
            log.assert_called_with("quota", "seven_day.type.used.no-reset", "parsed")
            observer.observe(b'{"type":"result"}')
            log.assert_called_with("quota", "turn", "event")
            observer.observe(b'{"type":"result"}')
            log.assert_called_with("quota", "turn", "no-event")
            self.assertNotIn("private", str(log.call_args_list))

    def test_quota_refresh(self):
        import runpy
        import io
        from contextlib import redirect_stdout

        usage = gateway.usage_plugin(gateway.ACTIVE)
        remote = runpy.run_path(str(Path(usage.__file__).with_name("remote_usage.py")))
        stale = {"at": 1000, "windows": {}}
        fresh = {
            "at": 1800000000000,
            "windows": {k: {"used": 15, "reset": None} for k in usage.WINDOWS},
        }
        response = {
            "type": "control_response",
            "response": {
                "request_id": "get_usage",
                "subtype": "success",
                "response": {"rate_limits_available": True, "account": "private"},
            },
        }
        for expected, reads, output in [
            ("updated", [stale, fresh], json.dumps(response).encode()),
            ("recent", [fresh], b""),
            ("fallback", [stale, stale], b"{}"),
        ]:
            buf = io.StringIO()
            with (
                patch.object(sys, "argv", ["-c", "/fake/claude"]),
                patch.object(usage.time, "time", return_value=1800000000),
                patch.dict(
                    remote["main"].__globals__,
                    snapshot=unittest.mock.Mock(side_effect=reads),
                ),
                patch.object(
                    sp, "run", return_value=sp.CompletedProcess([], 0, output)
                ) as run,
                redirect_stdout(buf),
            ):
                remote["main"]()
            result = json.loads(buf.getvalue())
            self.assertEqual(result, dict(reads[-1], state=expected))
            if expected == "recent":
                run.assert_not_called()
            else:
                requests = [
                    json.loads(line)
                    for line in run.call_args.kwargs["input"].splitlines()
                ]
                self.assertEqual(
                    [(r["type"], r["request"]["subtype"]) for r in requests],
                    [
                        ("control_request", "initialize"),
                        ("control_request", "get_usage"),
                    ],
                )

    def test_quota_cache(self):
        usage = gateway.usage_plugin(gateway.ACTIVE)
        cache = dict(
            accountUuid="demo",
            fetchedAtMs=1798101033739,
            utilization={
                "seven_day": dict(utilization=42, resets_at="2026-12-26T01:00:00+00:00")
            },
        )

        def remote(*args, **kwargs):
            return sp.run(
                [sys.executable, "-I", "-c", usage.READ_CACHE],
                env={"HOME": str(self.root)},
                capture_output=True,
                check=True,
            ).stdout

        with (
            patch.object(usage, "CACHE", self.root),
            patch.object(usage.settings, "require_remote"),
            patch.object(usage.activity, "record"),
            patch.object(sp, "check_output", remote),
            patch.object(usage.time, "time", return_value=1798110000),
        ):
            for account in (None, "other", "demo"):
                cfg = dict(
                    oauthAccount=dict(accountUuid=account), cachedUsageUtilization=cache
                )
                (self.root / ".claude.json").write_text(json.dumps(cfg))
                self.assertEqual(bool(usage.fetch()), account == "demo")
            self.assertEqual(
                usage.read(),
                {"seven_day": dict(used=42, reset=1798246800, at=1798101033)},
            )

    def cli(self, op, *args):
        self.calls.append((op, args))
        if op == "list":
            return {
                "agents": [
                    dict(
                        orcaSessionId=uid(i),
                        kind="chat",
                        agent=agent,
                        worktreeId="repo::"
                        + str(self.root)
                        + ("/other" if i == 3 else ""),
                    )
                    for i, agent in enumerate(
                        ["claude", "codex", "opencode", "claude"], 1
                    )
                ]
            }
        if op == "installed":
            return {"agents": [{"id": "codex"}]}
        if op == "send":
            return {
                "receipt": dict(
                    orcaSessionId=uid(2),
                    requestId=uid(5),
                    kind="chat",
                    delivery="admitted_submitted",
                )
            }
        if op == "launch":
            return {
                "outcome": dict(
                    kind="structured",
                    sessionId=uid(2),
                    handle="structured-agent-session-" + uid(2),
                ),
                "receipt": dict(
                    mode="structured",
                    preferred="structured",
                    reason="explicit",
                    detail="opened chat",
                ),
                "prompt": dict(
                    delivery="submit",
                    outcome="journaled",
                    messageId=uid(6),
                ),
            }
        if op == "wait":
            return dict(orcaSessionId=uid(2), status="done", outcome="success")
        if op == "read":
            return {"entries": [dict(role="assistant", text="token=hidden")]}
        self.fail(op)

    def test_boundaries(self):
        call = self.agent.invoke
        self.assertEqual([x["sessionId"] for x in call("list", {})], [uid(2)])
        for i in (1, 3, 4):
            with self.assertRaises(ValueError):
                call("send", dict(sessionId=uid(i), prompt="test"))
        for name, args in [
            ("launch", dict(agent="codex", prompt="x", cwd="/")),
            ("wait", dict(requestId=uid(5))),
            ("list", dict(env="remote")),
        ]:
            with self.assertRaises(ValueError):
                call(name, args)
        with patch.object(policy, "confirm", return_value=False):
            with self.assertRaises(ValueError):
                call("launch", dict(agent="codex", prompt="x"))
            with self.assertRaises(ValueError):
                call("read", dict(sessionId=uid(2)))
        self.assertFalse(any(c[0] in ("send", "launch", "read") for c in self.calls))
        self.agent.source = uid(2)
        with self.assertRaises(ValueError):
            call("list", {})

    def test_send_modes(self):
        schemas = {t["name"]: t["inputSchema"] for t in orca.tools()}
        self.assertEqual(schemas["send"]["properties"]["mode"]["default"], "queue")
        self.assertNotIn("mode", schemas["send"]["required"])
        self.assertNotIn("mode", schemas["launch"]["properties"])
        with patch.object(policy, "confirm", return_value=True) as confirm:
            for mode in (None, "queue", "steer"):
                args = dict(sessionId=uid(2), prompt="--now")
                if mode:
                    args["mode"] = mode
                result = self.agent.invoke("send", args)
                self.assertEqual(result["requestedMode"], mode or "queue")
                self.assertEqual(result["delivery"], "admitted_submitted")
                op, (target, text, *flags) = self.calls[-1]
                self.assertEqual((op, target), ("send", uid(2)))
                self.assertEqual(flags, ["--now"] if mode == "steer" else [])
                self.assertEqual("单次委派" in text, mode != "steer")
                self.assertIn(text, confirm.call_args.args[0])
                self.assertIn(mode or "queue", confirm.call_args.args[0])

    def test_rejected_modes(self):
        send = dict(sessionId=uid(2), prompt="补充")
        with patch.object(policy, "confirm", return_value=False) as confirm:
            for mode in ("--now", "immediate", None, True, []):
                with self.assertRaises(ValueError):
                    self.agent.invoke("send", dict(send, mode=mode))
            with self.assertRaises(ValueError):
                self.agent.invoke(
                    "launch", dict(agent="codex", prompt="任务", mode="steer")
                )
            confirm.assert_not_called()
            with self.assertRaises(ValueError):
                self.agent.invoke("send", dict(send, mode="steer"))
            confirm.assert_called_once()
        self.assertFalse(any(op == "send" for op, _ in self.calls))

    def test_receipts(self):
        with patch.object(policy, "confirm", return_value=True):
            send_res = self.agent.invoke(
                "send", dict(sessionId=uid(2), prompt="--environment x")
            )
            self.assertEqual(
                self.agent.invoke("wait", dict(requestId=send_res["requestId"]))[
                    "outcome"
                ],
                "success",
            )
            self.assertNotIn(
                "hidden",
                self.agent.invoke("read", dict(sessionId=uid(2)))["latestAssistant"],
            )
        with patch.object(policy, "confirm", return_value=True):
            launch_res = self.agent.invoke(
                "launch", dict(agent="codex", prompt="--environment x")
            )
        self.assertEqual(
            launch_res,
            dict(sessionId=uid(2), delivery="journaled", messageId=uid(6)),
        )
        with patch.object(policy, "confirm", return_value=False):
            self.assertNotIn(
                "hidden",
                self.agent.invoke("read", dict(sessionId=uid(2)))["latestAssistant"],
            )
        self.assertEqual(sum(c[0] in ("send", "launch") for c in self.calls), 2)

    def test_limits(self):
        repo = git.Repo(self.root)
        for path in (".env", "../file", ".git/config"):
            with self.assertRaises(ValueError):
                repo.query("diff", dict(path=path))
        check = checks.Checks(self.root)
        (self.root / "package.json").write_text("{}")
        (self.root / "out").symlink_to("/tmp")
        for args in [
            dict(package=".."),
            dict(package="out"),
            dict(command="rm"),
            dict(file="--help"),
        ]:
            with self.assertRaises(ValueError):
                check.prepare("test", args)
        bin = self.root / "node_modules/.bin/vitest"
        bin.parent.mkdir(parents=True)
        bin.write_text('#!/bin/sh\necho "$1"\nexit 7\n')
        bin.chmod(0o700)
        with patch.object(policy, "confirm", return_value=False):
            with self.assertRaises(ValueError):
                check.invoke("test", {})
        with patch.object(policy, "confirm", return_value=True):
            check.invoke("test", {})
        self.assertTrue(check.lock.acquire(timeout=5))
        self.assertEqual(
            check.state, dict(status="finished", exitCode=7, output="run\n")
        )

    def test_plugin_isolation(self):
        with patch.dict(
            gateway.ACTIVE, {"checks": gateway.ACTIVE["checks"]}, clear=True
        ):
            with patch.object(Path, "cwd", return_value=self.root):
                services = gateway.adapters(self.root)
                self.assertEqual(set(services), {"mac-check"})
                self.assertFalse(gateway.adapters(self.root.parent))
                tools = gateway.handle(services, dict(id=1, method="tools/list"))[
                    "tools"
                ]
                self.assertEqual(
                    {t["name"] for t in tools},
                    {"check_test", "check_typecheck", "check_build", "check_result"},
                )

    def test_duplicate_plugin(self):
        for name in ("one", "two"):
            d = self.root / name
            d.mkdir()
            (d / "plugin.json").write_text(
                json.dumps(dict(kind="relay", server="duplicate"))
            )
        with self.assertRaises(ValueError):
            gateway.discover(self.root)

    def test_bridge(self):
        import runpy

        bridge = runpy.run_path(str(gateway.ROOT / "plugins/claude-gcp/bridge"))
        sid = uid(9)
        route = dict(localOnly=True, provider=sid)
        resume = bridge["resume_args"]
        args = [
            "--resume",
            sid,
            "--resume-session-at=" + uid(10),
            "--output-format",
            "stream-json",
        ]
        with patch.object(sp, "run") as check:
            self.assertEqual(resume(args, None), args)
            self.assertEqual(resume(args, dict(route, provider=uid(8))), args)
            check.assert_not_called()
            check.return_value = sp.CompletedProcess([], 0, b"present")
            self.assertEqual(resume(args, route), args)
            check.return_value = sp.CompletedProcess([], 0, b"missing")
            self.assertEqual(
                resume(args, route),
                ["--session-id", sid, "--output-format", "stream-json"],
            )
            check.return_value = sp.CompletedProcess([], 255, b"")
            with self.assertRaises(RuntimeError):
                resume(args, route)
        self.assertIn("--model=claude-opus-5-6", bridge["chat_defaults"]([]))
        self.assertFalse(
            any(
                x.startswith("--model")
                for x in bridge["chat_defaults"](["--resume=abc"])
            )
        )
        import relay

        request = {
            "type": "control_request",
            "request": {
                "mcpServers": {
                    "magicpath": {
                        "type": "http",
                        "url": "https://example.invalid/",
                    },
                    "context7": {
                        "type": "http",
                        "url": "http://127.0.0.1:4321/",
                        "headers": {"Authorization": "Bearer ${ORCA_MCP_TOKEN}"},
                    },
                }
            },
        }
        targets = {}
        with patch.dict(os.environ, ORCA_MCP_TOKEN="private-test-token"):
            relay.configure(request, targets, {})
        self.assertEqual(
            request["request"]["mcpServers"],
            {"context7": {"type": "mac-relay"}},
        )
        self.assertNotIn("private-test-token", json.dumps(request))

    def test_local_controls(self):
        env = dict(os.environ, HOME=str(self.root), CRB_BUILTINS_ONLY="0")
        cli = gateway.ROOT / "bin/crb"

        def action(operation, ok=True, **kwargs):
            data = json.dumps(dict(action=operation, **kwargs)).encode()
            out = json.loads(sp.check_output([cli, "manage"], input=data, env=env))
            self.assertEqual(out["ok"], ok, out)
            return out.get("result")

        def status():
            return json.loads(sp.check_output([cli, "status", "--json"], env=env))

        cfg = self.root / ".config/claude-remote-bridge/config.json"
        cfg.parent.mkdir(parents=True)
        cfg.write_text('{"preserve":true}')
        host = dict(
            sshHost="demo",
            guestUser="tester",
            cageBin="/bin/cage",
            cageWorkdir="/home/test",
            remoteClaude="/bin/claude",
        )
        action("saveHost", False, host=dict(host, sshHost="-oProxyCommand=xyz"))
        action("plugin", name="git", enabled=False)
        self.assertFalse(
            next(p for p in status()["plugins"] if p["name"] == "git")["enabled"]
        )
        action("plugin", name="git", enabled=True)
        action("skill", name="magicpath", enabled=False)
        action("prompt", text="example text")
        action("prompt", False, text="x" * 8001)
        self.assertNotIn("example text", json.dumps(status()))
        directory = self.root / "extensions"
        folder = directory / "sample"
        folder.mkdir(parents=True)
        (folder / "plugin.json").write_text(
            json.dumps(dict(kind="relay", server="sample"))
        )
        action("addDirectory", name=str(directory))
        action("addDirectory", False, name=str(directory))
        self.assertTrue(
            any(x["name"] == "sample" and x["external"] for x in status()["plugins"])
        )
        action("removeDirectory", name=str(directory))
        self.assertTrue(folder.exists())
        action("repair", name="crb")
        link = self.root / ".local/bin/crb"
        self.assertTrue(link.is_symlink())
        link.unlink()
        link.write_text("keep")
        action("repair", False, name="crb")
        self.assertEqual(link.read_text(), "keep")
        action("saveHost", host=host)
        info = action("describe")
        self.assertEqual(info["host"], host)
        self.assertEqual(info["prompt"], "example text")
        self.assertFalse(
            next(x for x in info["skills"] if x["name"] == "magicpath")["enabled"]
        )
        self.assertTrue(json.loads(cfg.read_text())["preserve"])
        self.assertEqual(cfg.stat().st_mode & 0o777, 0o600)
        marker = self.root / ".local/share/claude-gcp-sync/example.ready"
        marker.parent.mkdir(parents=True)
        marker.touch()
        action("saveHost", False, host=dict(host, sshHost="other"))

    def test_server_profiles(self):
        from runtime import manage, servers

        env = dict(os.environ, HOME=str(self.root), CRB_BUILTINS_ONLY="0")

        def action(op, ok=True, **kw):
            result = json.loads(
                sp.check_output(
                    [gateway.ROOT / "bin/crb", "manage"],
                    env=env,
                    input=json.dumps(dict(action=op, **kw)).encode(),
                )
            )
            self.assertEqual(result["ok"], ok, result)
            return result.get("result")

        legacy = dict(
            sshHost="example",
            cageBin="/bin/cage",
            cageWorkdir="/home/test",
            guestUser="tester",
            remoteClaude="/bin/claude",
        )
        action("saveHost", host=legacy)
        marker = self.root / ".local/share/claude-gcp-sync/demo.ready"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
        key = self.root / "key with spaces"
        key.write_text("secret-test-only")
        raw = dict(
            mode="ssh",
            sshHost="192.0.2.1",
            sshUser="developer",
            port="2222",
            identityFile=str(key),
            label="Test",
        )
        action("saveServer", host=raw)
        info = action("describe")
        self.assertEqual(info["activeServer"], "legacy")
        sid = next(k for k in info["servers"] if k != "legacy")
        action("selectServer", name=sid)
        current = action("describe")["host"]
        self.assertEqual(current["remoteClaude"], "/home/developer/.local/bin/claude")
        self.assertEqual(
            servers.command(current, ["echo", "hello world"]), "echo 'hello world'"
        )
        self.assertNotIn("secret-test-only", json.dumps(current))
        self.assertIn(str(key), servers.ssh(current))
        self.assertIn("2222", servers.ssh(current))
        self.assertIn("auth login", action("loginCommand", host=current))
        config = json.loads(
            (self.root / ".config/claude-remote-bridge/config.json").read_text()
        )
        self.assertEqual(servers.resolve(config, "legacy"), legacy)
        self.assertEqual(servers.resolve(config, sid), current)
        self.assertEqual(servers.identifier(dict(current, shareExtras="yes")), sid)
        self.assertNotIn("shareExtras", current)
        self.assertEqual(
            servers.command(legacy, ["claude", "--version"]),
            "/bin/cage run --workdir /home/test claude --version",
        )
        self.assertNotEqual(servers.endpoint(sid), servers.endpoint("legacy"))
        self.assertNotEqual(servers.mirror_path(current, self.root), str(self.root))
        action("saveServer", False, host=raw)
        action("removeServer", False, name=sid)
        action("selectServer", name="legacy")
        action("removeServer", name=sid)
        self.assertEqual(action("describe")["host"], legacy)
        self.assertTrue(marker.exists())
        for invalid in [
            dict(port="-1"),
            dict(port="65536"),
            dict(sshHost="-oX"),
            dict(sshUser="root"),
            dict(mode="custom"),
            dict(remoteClaude="/bin/../bad"),
            dict(identityFile="relative"),
        ]:
            with self.assertRaises(ValueError):
                manage.hosts.normalize({**raw, **invalid})

    def test_setup_plugin(self):
        from runtime import manage

        plugin = gateway.load("server-setup")
        host = manage.hosts.normalize(
            dict(mode="ssh", sshHost="example", sshUser="developer")
        )
        with self.assertRaises(ValueError):
            plugin.binaries(b"invalid", "arm64", "arm64")
        with (
            patch.object(plugin, "TOOLS", self.root / "tools"),
            patch.object(plugin, "binaries", return_value=(b"client", b"agent")),
            patch.object(
                sp,
                "run",
                side_effect=[
                    sp.CompletedProcess([], 0, b"x86_64"),
                    sp.CompletedProcess([], 0, b"archive"),
                    sp.CompletedProcess([], 0, b""),
                ],
            ) as run,
        ):
            plugin.initialize(host)
            self.assertEqual((plugin.TOOLS / "mutagen").read_bytes(), b"client")
            self.assertEqual(run.call_args.kwargs["input"], b"agent")
            self.assertNotIn("sudo", run.call_args.args[0][-1])
        for code in (
            plugin.PREFLIGHT,
            plugin.INSTALL,
            manage.hosts.CHECK,
            manage.mirror.USER_PREP,
        ):
            compile(code, "remote", "exec")

    def test_sync_controls(self):
        import hashlib
        from runtime import manage

        root = self.root / "repos/work"
        (root / ".git").mkdir(parents=True)
        name = "cage-" + hashlib.sha256(os.fsencode(root)).hexdigest()[:20]
        (self.root / (name + ".ready")).touch()
        row = dict(
            identifier="sync_test",
            name=name,
            alpha={"path": str(root)},
            beta={"path": str(root), "host": "cage-sync"},
            paused=False,
        )

        def sync(op, sid):
            self.assertEqual(sid, "sync_test")
            row["paused"] = op == "pause"

        with (
            patch.object(Path, "home", return_value=self.root),
            patch.object(manage.settings, "require_remote"),
            patch.object(manage.mirror, "DATA", self.root),
            patch.object(manage.mirror, "sessions", return_value=[row]),
            patch.object(manage.mirror, "verify") as verify,
            patch.object(manage.mirror, "prepare_remote") as prepare,
            patch.object(manage.mirror, "sync", side_effect=sync) as operation,
        ):
            manage.sync_action("flush", "sync_test")
            operation.assert_not_called()
            manage.sync_action("pause", "sync_test")
            self.assertTrue(row["paused"])
            with self.assertRaises(manage.Refused):
                manage.sync_action("reconnect", "sync_test")
            manage.sync_action("resume", "sync_test")
            self.assertFalse(row["paused"])
            prepare.assert_called_once()
            self.assertEqual(verify.call_count, 3)
            row["conflicts"] = ["example"]
            with self.assertRaises(manage.Refused):
                manage.sync_action("pause", "sync_test")
            with self.assertRaises(manage.Refused):
                manage.sync_action("reset", "sync_test")
            self.assertEqual(operation.call_count, 2)

    def test_reconnect_guards(self):
        from runtime import manage

        with (
            patch.object(manage.settings, "require_remote"),
            patch.object(manage.mirror, "sessions", return_value=[]),
            patch.object(manage.mirror, "sync") as change,
        ):
            with self.assertRaises(manage.Refused):
                manage.sync_action("reconnect", "sync_unknown")
            change.assert_not_called()

    def test_permission_decisions(self):
        from runtime import activity

        config = self.root / "config.json"
        helper = self.root / "assistant"
        helper.touch(mode=0o700)
        with (
            patch.object(policy, "HELPER", helper),
            patch.object(policy.settings, "CONFIG", config),
            patch.object(activity, "EVENTS", self.root / "events"),
            patch.object(policy.sp, "run") as run,
        ):
            config.write_text('{"blockedApprovals":["dispatch"]}')
            self.assertFalse(policy.confirm("sensitive", "dispatch"))
            run.assert_not_called()
            run.return_value = sp.CompletedProcess([], 0, stdout=b"allow\n")
            self.assertTrue(policy.confirm("sensitive", "checks"))
            run.return_value = sp.CompletedProcess([], 0, stdout=b"deny\n")
            self.assertFalse(policy.confirm("sensitive", "checks"))
            run.side_effect = sp.TimeoutExpired("approval", 45)
            self.assertFalse(policy.confirm("sensitive", "checks"))
            records = activity.EVENTS.read_text()
            self.assertNotIn("sensitive", records)
            self.assertIn("blocked", records)
            self.assertIn("error", records)

    def test_reload_idle_only(self):
        from runtime import activity

        agent = dict(orcaSessionId=uid(1), state="working")
        with (
            patch.object(activity, "agents", return_value=[agent]),
            patch.object(activity, "usage", return_value={"provider": uid(2)}),
            patch.object(activity, "running", return_value={uid(2): [2345]}),
            patch.object(activity, "record"),
            patch.object(activity.os, "kill") as kill,
        ):
            self.assertFalse(activity.reload_idle(uid(1), "2345"))
            agent["state"] = "done"
            self.assertFalse(activity.reload_idle(uid(1), "8888"))
            self.assertFalse(activity.reload_idle(uid(3), "2345"))
            kill.assert_not_called()
            self.assertTrue(activity.reload_idle(uid(1), "2345"))
            kill.assert_called_once_with(2345, activity.signal.SIGTERM)

    def test_workspace_states(self):
        from runtime.status import workspace

        base = dict(
            identifier="test",
            alpha=dict(connected=True, path="/repo", files=3),
            beta=dict(connected=True, files=3),
            status="watching",
        )
        for expected, override in [
            ("watching", {}),
            ("busy", dict(status="scanning")),
            ("offline", dict(beta=dict(connected=False))),
            ("paused", dict(paused=True, beta={})),
            ("conflict", dict(conflicts=["private detail"])),
            ("error", dict(lastError="private detail")),
            ("error", dict(beta=dict(transitionProblems=["private detail"]))),
        ]:
            row = workspace({**base, **override})
            self.assertEqual(row["state"], expected)
            self.assertNotIn("private detail", json.dumps(row))

    def test_management_snapshot(self):
        from runtime import status

        command = [str(gateway.ROOT / "bin/crb"), "status", "--json"]
        raw = sp.check_output(command, cwd=self.root, text=True)
        data = json.loads(raw)
        self.assertEqual(data["workspaces"], [])
        self.assertFalse(data["host"])
        self.assertEqual(len(data["plugins"]), len(gateway.PLUGINS))
        self.assertNotIn("pluginDirs", raw)
        self.assertNotIn("directory", raw)
        self.assertTrue(all(not x["external"] for x in data["plugins"]))
        with (
            patch.object(status.settings, "HOST", "example"),
            patch.object(status.settings, "require_remote"),
            patch.object(
                status.subprocess, "run", side_effect=sp.TimeoutExpired("sync", 6)
            ),
        ):
            data = status.snapshot(gateway.ROOT, gateway.PLUGINS, gateway.ACTIVE)
            self.assertIn("超时", data["warning"])
            self.assertEqual(data["workspaces"], [])

    def test_monitor_reload_and_eof(self):
        env = dict(os.environ, HOME=str(self.root), CRB_BUILTINS_ONLY="0")
        env.pop("CRB_DISABLE", None)
        cfg = self.root / ".config/claude-remote-bridge/config.json"
        cfg.parent.mkdir(parents=True)
        with sp.Popen(
            [gateway.ROOT / "bin/crb", "monitor"],
            env=env,
            stdin=sp.PIPE,
            stdout=sp.PIPE,
            text=True,
        ) as proc:

            def ask(op):
                print(op, file=proc.stdin, flush=True)
                return json.loads(proc.stdout.readline())

            def enabled():
                return next(
                    row["enabled"]
                    for row in ask("status")["result"]["plugins"]
                    if row["name"] == "git"
                )

            self.assertTrue(enabled())
            self.assertFalse(ask("manage")["ok"])
            cfg.write_text('{"disabledPlugins":["git"]}')
            self.assertFalse(enabled())
            cfg.write_text("{")
            self.assertFalse(ask("status")["ok"])
            cfg.write_text("{}")
            self.assertTrue(enabled())
            proc.stdin.close()
            self.assertEqual(proc.wait(timeout=4), 0)

    def test_stdio(self):
        proc = sp.Popen(
            [str(Path(__file__).resolve().parent / "claude-remote-bridge")],
            cwd=self.root,
            text=True,
            stdin=sp.PIPE,
            stdout=sp.PIPE,
            env={k: v for k, v in os.environ.items() if not k.startswith("ORCA_")},
        )

        def rpc(method, params):
            print(
                json.dumps(dict(jsonrpc="2.0", id=1, method=method, params=params)),
                file=proc.stdin,
                flush=True,
            )
            return json.loads(proc.stdout.readline())["result"]

        try:
            rpc(
                "initialize",
                dict(
                    protocolVersion="2025-06-18",
                    capabilities={},
                    clientInfo=dict(name="test", version="1"),
                ),
            )
            print(
                '{"jsonrpc":"2.0","method":"notifications/initialized"}',
                file=proc.stdin,
                flush=True,
            )
            names = [t["name"] for t in rpc("tools/list", {})["tools"]]
            self.assertEqual(len(names), 11)
            self.assertNotIn("agent_launch", names)
            for tool in ("git_status", "check_result"):
                self.assertFalse(
                    rpc("tools/call", dict(name=tool, arguments={}))["isError"]
                )
            self.assertTrue(
                rpc("tools/call", dict(name="agent_launch", arguments={}))["isError"]
            )
        finally:
            proc.stdin.close()
            proc.wait(timeout=5)
            proc.stdout.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
