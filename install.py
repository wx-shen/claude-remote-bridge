"""Install the stdio host by default. Other commands always require opt-in."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime import settings

root = Path(__file__).resolve().parent
base = Path.home() / ".local/bin"
parser = argparse.ArgumentParser()
parser.add_argument("--bridge", action="store_true", help="安装 claude-gcp")
parser.add_argument("--claude-alias", action="store_true", help="同时安装 claude 别名")
args = parser.parse_args()
names = ["claude-remote-bridge", "crb"]
if args.bridge or args.claude_alias:
    settings.require_remote()
    names.append("claude-gcp")
    if args.claude_alias:
        names.append("claude")
    subprocess.run([root / "bin/claude-remote-bridge", "doctor"], check=True)
base.mkdir(parents=True, exist_ok=True)
for name in names:
    path = base / name
    target = root / "bin" / name
    if not target.is_file():
        raise SystemExit("请先 make build")
    if path.is_symlink() and os.readlink(path) == str(target):
        continue
    if path.exists() or path.is_symlink():
        raise SystemExit(f"保留已有入口 {path}")
    path.symlink_to(target)
    print(path, "->", target)
