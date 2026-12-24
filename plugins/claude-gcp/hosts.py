"""Local management only. The form describes fields, never arbitrary executable commands."""

import json
import re
import shlex
import subprocess
from pathlib import Path
from runtime import servers

FORM = json.loads(Path(__file__).with_name("connection.json").read_text())


def normalize(raw):
    if not isinstance(raw, dict) or not all(isinstance(v, str) for v in raw.values()):
        raise ValueError("服务器配置无效。")
    mode = raw.get("mode", "cage")
    host = {"mode": mode}
    for group in FORM["sections"]:
        for field in group["fields"]:
            if mode not in field.get("modes", [mode]):
                continue
            k = field["key"]
            value = raw.get(k, "").strip()
            if not value and "default" in field:
                try:
                    value = field["default"].format_map(host)
                except KeyError:
                    pass
            if field.get("required") and not value:
                raise ValueError("请填写" + field["title"] + "。")
            if value:
                host[k] = value
    if mode == "ssh":
        host["guestUser"] = host["sshUser"]
        host["cageWorkdir"] = "/home/" + host["guestUser"]
    return servers.validate(host)


def change(options, action, name, raw):
    rows = servers.profiles(options)
    active = options.get("activeServer", servers.LEGACY)
    saved = dict(options.get("servers", {}))
    if action == "saveServer":
        host = normalize(raw)
        key = servers.identifier(host)
        if name and name not in rows:
            raise ValueError("主机已变更，请重新打开页面。")
        if name == servers.LEGACY:
            old = normalize(rows[name])
            if old == host:
                return
            if any(
                old.get(k) != host.get(k)
                for k in host.keys() | old.keys()
                if k != "remoteClaude"
            ):
                raise ValueError(
                    "原有主机保留同步绑定。请添加新连接，原主机仅可调整 Claude 路径。"
                )
            options["remoteClaude"] = host["remoteClaude"]
            return
        if key != name and any(
            servers.identifier(normalize(h)) == key for h in rows.values()
        ):
            raise ValueError("连接已存在，请选择对应的服务器。")
        if name and name != key:
            if any(
                r.get("server") == name for r in options.get("chatRoutes", {}).values()
            ):
                raise ValueError("此主机仍有已绑定的 Claude 会话。")
            if any(servers.directory(name).glob("*.ready")):
                raise ValueError("已有同步记录，请添加新连接以保留原绑定。")
            del saved[name]
        saved[key] = host
        if not rows or name == active:
            options["activeServer"] = key
    elif action == "selectServer":
        servers.resolve(options, name)
        options["activeServer"] = name
    elif action == "removeServer":
        if any(r.get("server") == name for r in options.get("chatRoutes", {}).values()):
            raise ValueError("此主机仍有已绑定的 Claude 会话。")
        if name not in saved or name == active:
            raise ValueError("当前主机或原始绑定不能移除。")
        if any(servers.directory(name).glob("*.ready")):
            raise ValueError("此主机仍有同步登记，已保留连接。")
        del saved[name]
    else:
        raise ValueError("无效的主机操作。")
    options["servers"] = saved


CHECK = """import json,os,sys,subprocess,platform,re
from pathlib import Path
home=Path.home()
if home!=Path('/home')/sys.argv[1] or os.getuid()==0:sys.exit(23)
claude=sys.argv[2]
agent=home/'.mutagen/agents/0.18.1/mutagen-agent'
version=None;login=False
if os.access(claude,os.X_OK):
 r=subprocess.run([claude,'--version'],capture_output=True,timeout=10)
 m=re.search(rb'[0-9]+[.][0-9]+[.][0-9]+',r.stdout)
 if not r.returncode and m:
  version=m.group().decode()
  r=subprocess.run([claude,'auth','status','--json'],capture_output=True,timeout=10)
  try:login=json.loads(r.stdout).get('loggedIn') is True
  except (ValueError,AttributeError):pass
print(json.dumps(dict(linux=platform.system()=='Linux',version=version,login=login,agent=os.access(agent,os.X_OK))))"""


def inspect(host):
    argv = ["python3", "-I", "-c", CHECK, host["guestUser"], host["remoteClaude"]]
    result = subprocess.run(
        servers.ssh(host) + ["-T", host["sshHost"], servers.command(host, argv)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=35,
    )
    if result.returncode == 255:
        raise ValueError("SSH 连接失败，请先在终端核对主机指纹、端口和密钥。")
    if result.returncode == 23:
        raise ValueError("请核对远端普通用户及其 /home 主目录。")
    if result.returncode:
        raise ValueError("请检查运行模式、Cage 路径和远端 Python 3。")
    info = json.loads(result.stdout)
    if not info.get("linux"):
        raise ValueError("目前仅支持 Linux 服务器。")
    version = info.get("version") or ""
    return " · ".join(
        [
            "SSH 已连接",
            "Linux / Python 3",
            "Claude " + version
            if re.fullmatch(r"\d+\.\d+\.\d+", version)
            else "未找到 Claude",
            "已登录" if info.get("login") else "未确认登录",
            "同步代理已安装" if info.get("agent") else "缺少同步代理",
        ]
    )


def terminal(host, login):
    args = servers.ssh(host, True)
    args[args.index("-oStrictHostKeyChecking=yes")] = "-oStrictHostKeyChecking=ask"
    argv = [host["remoteClaude"], "auth", "login"] if login else ["sh", "-l"]
    return shlex.join(
        args + ["-tt", host["sshHost"], servers.command(host, argv, True)]
    )
