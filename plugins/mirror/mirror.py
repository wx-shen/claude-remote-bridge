import fcntl
import hashlib
import json
import os
import shlex
import signal
import subprocess as sp
import time
from pathlib import Path

from runtime import servers, settings

BASE = Path(__file__).resolve().parent
DATA = settings.SYNC_DIR
ENV = dict(
    os.environ,
    MUTAGEN_SSH_PATH=str(BASE / "transport"),
    MUTAGEN_DATA_DIRECTORY=str(DATA),
)
SSH = servers.ssh(settings.PROFILE)
IGNORE = ".git .env .env.* *.pem *.key *.p12 *.pfx .npmrc .netrc .pypirc .ssh .aws .kube .gnupg .DS_Store .credentials.json .mcp.json .claude/settings.local.json node_modules .pnpm-store .venv venv __pycache__ .cache .next .nuxt .turbo .gradle coverage dist build target .idea".split()
# Only initialize a new, empty directory. Do not take over a previous mount.
PREP = """import os,sys,stat,pwd
from pathlib import Path
p=Path(sys.argv[1]); uid=pwd.getpwnam(GUEST_NAME).pw_uid
if not str(p).startswith(HOME_PREFIX) or '..' in p.parts: sys.exit('不支持的目录')
for d in reversed(p.parents):
 if d==Path('/'): continue
 if not d.exists(): d.mkdir(mode=0o755); d.chmod(0o755)
 if d.is_symlink() or not d.is_dir() or d.stat().st_uid!=0: sys.exit('上级目录存在其他挂载或权限冲突')
if p.is_symlink() or p.is_mount(): sys.exit('请先关闭旧 SSHFS 会话')
if p.exists():
 if p.stat().st_uid!=uid or not p.is_dir(): sys.exit('工作目录归属异常')
 if sys.argv[2]=='new' and any(p.iterdir()): sys.exit('已有非空远端目录，未覆盖')
else:
 if sys.argv[2]!='new': sys.exit('远端镜像丢失，已阻止反向删除')
 p.mkdir(mode=0o700);os.chown(p,uid,-1)
"""


def sync(*args, timeout=60):
    r = sp.run(
        [
            str(Path.home() / ".local/share/claude-remote-bridge/tools/mutagen"),
            "sync",
            *args,
        ],
        env=ENV,
        stdin=sp.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout)[-500:])
    return r.stdout


def sessions():
    return json.loads(sync("list", "--template", "{{ json . }}")) or []


def verify(name):
    # A live mirror can be reconnecting when an idle Chat resumes.
    deadline = time.monotonic() + 20
    while True:
        try:
            sync("flush", name, timeout=150)
            break
        except RuntimeError as exc:
            if (
                "session is not currently able to synchronize" not in str(exc)
                or time.monotonic() >= deadline
            ):
                raise
            time.sleep(1)
    s = next(x for x in sessions() if x["name"] == name)
    report = DATA / (name + ".issues")
    if (
        s.get("conflicts")
        or s.get("lastError")
        or any(
            s[e].get(k)
            for e in ("alpha", "beta")
            for k in ("scanProblems", "transitionProblems")
        )
    ):
        report.write_text(sync("list", name, "--long"))
        raise RuntimeError(
            "同步冲突或异常，已保留两端文件。请运行 claude --sync-status 查看"
        )
    report.unlink(missing_ok=True)


USER_PREP = """import os,sys
from pathlib import Path
p=Path(sys.argv[1]); home=Path.home()
if p.parent!=home/'.local/share/crb/workspaces' or os.getuid()==0:sys.exit('请核对直连普通用户及主目录')
for d in [home/'.local',home/'.local/share',home/'.local/share/crb',p.parent,p]:
 if d.is_symlink() or d.is_mount():sys.exit('镜像路径含链接或挂载')
 if not d.exists():
  if sys.argv[2]!='new':sys.exit('远端镜像丢失，已阻止反向删除')
  d.mkdir(mode=0o700)
 if not d.is_dir() or d.stat().st_uid!=os.getuid() or d.stat().st_mode & 0o022:sys.exit('镜像目录权限异常')
if sys.argv[2]=='new' and any(p.iterdir()):sys.exit('远端目录非空，已停止')
"""


def prepare_remote(root, cage, entry):
    prep = (
        "sudo -n python3 -c "
        + shlex.quote(
            PREP.replace("GUEST_NAME", repr(settings.GUEST)).replace(
                "HOME_PREFIX", repr(str(Path.home()) + "/")
            )
        )
        + " "
        + shlex.quote(str(root))
        + " "
        + ("resume" if entry else "new")
    )
    if settings.PROFILE.get("mode", "cage") != "cage":
        prep = shlex.join(
            [
                "python3",
                "-I",
                "-c",
                USER_PREP,
                servers.mirror_path(settings.PROFILE, root),
                "resume" if entry else "new",
            ]
        )
    sp.run(
        SSH + ["-T", settings.HOST, cage(prep)],
        stdin=sp.DEVNULL,
        stdout=sp.DEVNULL,
        timeout=25,
        check=True,
    )


def run(root, command, tty, cage, spawn=sp.Popen):
    os.umask(0o077)
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = "cage-" + hashlib.sha256(os.fsencode(root)).hexdigest()[:20]
    # Serialize first registration even when two launchers see different defaults.
    owners = servers.BASE.parent / "claude-remote-bridge" / "bindings"
    owners.mkdir(mode=0o700, parents=True, exist_ok=True)
    binding = (owners / name).open("a+")
    fcntl.flock(binding, fcntl.LOCK_EX)
    binding.seek(0)
    owner = binding.read()
    if (owner and owner != settings.SERVER_ID) or any(
        path != DATA and (path / (name + ".ready")).exists()
        for path in [servers.BASE, *(owners.parent / "sync").glob("*")]
    ):
        raise RuntimeError(
            "此工作区已绑定其他主机，请切回原主机或使用另一个 Git 工作树。"
        )
    lock = open(DATA / (name + ".lock"), "a")
    gate = open(DATA / (name + ".gate"), "a")
    fcntl.flock(gate, fcntl.LOCK_EX)
    fcntl.flock(lock, fcntl.LOCK_SH)
    marker = DATA / (name + ".ready")
    entry = next((s for s in sessions() if s.get("name") == name), None)
    if entry and not marker.exists():
        raise RuntimeError("同步会话未登记，请检查 " + name)
    if not entry and marker.exists():
        raise RuntimeError("同步历史丢失，已停止以保护本机文件")
    destination = servers.mirror_path(settings.PROFILE, root)
    if entry and (
        entry["alpha"]["path"] != str(root)
        or entry["beta"]["path"] != destination
        or entry["beta"].get("host") != settings.ENDPOINT
    ):
        raise RuntimeError("目录不匹配")
    if not entry or entry["paused"]:
        prepare_remote(root, cage, bool(entry))
    if not entry:
        ignores = list(IGNORE)
        excluded = (
            sp.check_output(
                [
                    "/usr/bin/git",
                    "-C",
                    str(root),
                    "ls-files",
                    "-z",
                    "--others",
                    "--ignored",
                    "--exclude-standard",
                    "--directory",
                ],
                timeout=20,
            )
            .decode()
            .split("\0")
        )
        for p in excluded:
            if not p or any(part in IGNORE for part in p.split("/")):
                continue
            if any(c in p for c in "*?[]\\"):
                raise RuntimeError("无法安全排除路径：" + p)
            ignores.append("/" + p.rstrip("/"))
        sync(
            "create",
            "--no-global-configuration",
            "--name",
            name,
            "--mode=two-way-safe",
            "--ignore-vcs",
            "--symlink-mode=ignore",
            "--watch-polling-interval=2",
            *["--ignore=" + p for p in ignores],
            str(root),
            settings.ENDPOINT + ":" + destination,
        )
        marker.touch()
    elif entry["paused"]:
        sync("resume", name)
    if not owner:
        binding.write(settings.SERVER_ID)
        binding.flush()
    binding.close()
    try:
        verify(name)
        fcntl.flock(gate, fcntl.LOCK_UN)
        proc = spawn(SSH + ["-tt" if tty else "-T", settings.HOST, command])
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, lambda n, f: proc.send_signal(n))
        rc = proc.wait()
    finally:
        fcntl.flock(gate, fcntl.LOCK_EX)
        fcntl.flock(lock, fcntl.LOCK_UN)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            try:
                verify(name)
            finally:
                sync("pause", name)
        lock.close()
    return rc
