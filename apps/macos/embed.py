"""Copy only the reviewed public runtime. Never enumerate user plugin paths."""

import shutil
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
dest = Path(sys.argv[1]).resolve() / "Contents/Resources/core"
files = ["gateway.py", "Cargo.toml"]
files += [
    "runtime/" + name + ".py"
    for name in (
        "__init__",
        "activity",
        "manage",
        "monitor",
        "policy",
        "settings",
        "servers",
        "status",
    )
]
plugins = {
    "claude-usage": ["plugin.py", "remote_usage.py"],
    "server-setup": ["plugin.py"],
    "checks": ["plugin.py", "prompt.md"],
    "git": ["plugin.py", "prompt.md"],
    "orca": ["plugin.py", "prompt.md", "SKILL.md"],
    "mirror": ["mirror.py", "prompt.md", "transport/ssh"],
    "skills": ["skills.py"],
    "claude-gcp": [
        "bridge",
        "connection.json",
        "hosts.py",
        "guest.py",
        "legacy-sshfs",
        "relay.py",
        "remote.py",
        "system-prompt.md",
    ],
    "context7": [],
    "magicpath": [],
    "openaiDeveloperDocs": [],
}
for name, entries in plugins.items():
    files.extend(f"plugins/{name}/{item}" for item in ["plugin.json", *entries])
for rel in files:
    src = root / rel
    if src.resolve() != src or not src.is_file():
        raise ValueError(rel)
    out = dest / rel
    out.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(src, out)
    out.chmod(0o755 if src.stat().st_mode & 0o111 else 0o644)
for name in ("mirror", "skills"):
    (dest / "plugins/claude-gcp" / f"{name}.py").symlink_to(f"../{name}/{name}.py")
