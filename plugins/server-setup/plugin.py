"""Explicit, user-scoped installation. No root, daemon or Cage provisioning."""

import hashlib
import io
import os
import platform
import subprocess
import tarfile
import tempfile
from pathlib import Path
from runtime import servers

DIGESTS = {
    "arm64": "6f810416d9e5fc4fd5e18431146f8b3c5a2056ba5a24f76c1e66da86eb3257e2",
    "amd64": "7d06f7d8fcfe90bc7e55cc834a2f2f20c2e0af9ea9bc35911fc4341ad56a9bbf",
}
TOOLS = Path.home() / ".local/share/claude-remote-bridge/tools"
PREFLIGHT = """import sys,os,platform
from pathlib import Path
if platform.system()!='Linux' or os.getuid()==0 or Path.home()!=Path('/home')/sys.argv[1]:sys.exit(21)
print(platform.machine())"""
INSTALL = """import hashlib,os,sys,tempfile,subprocess
from pathlib import Path
os.umask(0o077)
home=Path.home()
if os.getuid()==0 or home!=Path('/home')/sys.argv[1]:sys.exit(21)
agent=home/'.mutagen/agents/0.18.1/mutagen-agent'
claude=Path(sys.argv[2])
if not os.access(claude,os.X_OK) and claude!=home/'.local/bin/claude':sys.exit(22)
for d in [home/'.mutagen',home/'.mutagen/agents',agent.parent]:
 if d.is_symlink():sys.exit(23)
 d.mkdir(mode=0o700,exist_ok=True)
if not os.access(agent,os.X_OK):
 data=sys.stdin.buffer.read()
 if hashlib.sha256(data).hexdigest()!=sys.argv[3]:sys.exit(24)
 with tempfile.NamedTemporaryFile(dir=agent.parent) as f:
  f.write(data);f.flush();os.fchmod(f.fileno(),0o700);os.link(f.name,agent)
if not os.access(claude,os.X_OK):
 if claude.exists() or claude.is_symlink():sys.exit(22)
 with tempfile.TemporaryDirectory() as tmp:
  script=tmp+'/install.sh'
  subprocess.run(['curl','-fsSL','--proto','=https','--proto-redir','=https','--max-time','60','https://claude.ai/install.sh','-o',script],check=True)
  subprocess.run(['bash',script,'stable'],cwd=tmp,check=True,timeout=240)
if not os.access(claude,os.X_OK):sys.exit(25)
"""


def binaries(blob, arch, target):
    if hashlib.sha256(blob).hexdigest() != DIGESTS[arch]:
        raise ValueError("Mutagen 下载校验失败。")
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as package:
        client = package.extractfile("mutagen").read()
        packed = package.extractfile("mutagen-agents.tar.gz").read()
    with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as agents:
        return client, agents.extractfile("linux_" + target).read()


def initialize(host):
    def run(source, *args, data=b"", timeout=22):
        cmd = servers.command(
            host, ["python3", "-I", "-c", source, host["guestUser"], *args]
        )
        r = subprocess.run(
            servers.ssh(host) + ["-T", host["sshHost"], cmd],
            input=data,
            capture_output=True,
            timeout=timeout,
        )
        if r.returncode:
            raise ValueError(
                {
                    21: "请使用 Linux 普通用户及其 /home 主目录。",
                    22: "请检查 Claude 路径，自动安装仅支持默认路径。",
                    24: "远端代理传输校验失败。",
                    255: "连接失败，请先在终端核对主机指纹。",
                }.get(
                    r.returncode,
                    "初始化未完成，请检查远端 Python 3、curl、bash、目录权限和网络。已安装的组件将保留。",
                )
            )
        return r.stdout.strip()

    target = {b"x86_64": "amd64", b"aarch64": "arm64"}.get(run(PREFLIGHT))
    if not target:
        raise ValueError("仅支持 x86_64 或 arm64 Linux。")
    arch = "arm64" if platform.machine() == "arm64" else "amd64"
    url = f"https://github.com/mutagen-io/mutagen/releases/download/v0.18.1/mutagen_darwin_{arch}_v0.18.1.tar.gz"
    r = subprocess.run(
        [
            "/usr/bin/curl",
            "-fsSL",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--max-time",
            "150",
            url,
        ],
        capture_output=True,
        timeout=155,
    )
    if r.returncode:
        raise ValueError("下载 Mutagen 失败，请检查 Mac 到 GitHub 的连接。")
    client, agent = binaries(r.stdout, arch, target)
    TOOLS.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = TOOLS / "mutagen"
    if not dest.exists() and not dest.is_symlink():
        with tempfile.NamedTemporaryFile(dir=TOOLS) as f:
            f.write(client)
            f.flush()
            os.fchmod(f.fileno(), 0o700)
            os.link(f.name, dest)
    if dest.is_symlink() or not os.access(dest, os.X_OK) or dest.read_bytes() != client:
        raise ValueError("本机 Mutagen 与指定发行版不匹配，已保留原文件。")
    run(
        INSTALL,
        host["remoteClaude"],
        hashlib.sha256(agent).hexdigest(),
        data=agent,
        timeout=340,
    )
    return "已检查并补齐 Mutagen 和 Claude Code。请核对环境，按需复制登录命令。"
