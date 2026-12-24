#!/bin/bash
# Build a portable, source-independent directory from a clean checkout.
set -euo pipefail
cd "$(dirname "$0")/.."
export CRB_BUILTINS_ONLY=1 COPYFILE_DISABLE=1
version=$(sed -n 's/^version = "\([^"]*\)"/\1/p' Cargo.toml)
arch=$(uname -m)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$arch" == arm64 ]]
name="claude-remote-bridge-v${version}-macos-${arch}"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
stage="$work/$name"
mkdir -p "$stage/target/release" "$work/home"
export MACOSX_DEPLOYMENT_TARGET=14.0
export RUSTFLAGS="--remap-path-prefix=$HOME=/builder --remap-path-prefix=$PWD=/source"
export CRB_RELEASE_BUILD=1
make test
make app
# Only runtime sources tracked in the public repository are eligible.
git archive --format=tar HEAD -- Cargo.toml README.md bin gateway.py install.py runtime plugins | tar -xf - -C "$stage"
cp target/release/claude-remote-bridge "$stage/target/release/"
app='Claude Remote Bridge.app'
mkdir -p "$stage/$app/Contents"/{MacOS,Resources,Helpers,_CodeSignature}
for file in Info.plist MacOS/ClaudeRemoteBridge Helpers/BridgeApproval Resources/Bridge.icns _CodeSignature/CodeResources; do
  cp "dist/$app/Contents/$file" "$stage/$app/Contents/$file"
done
codesign --verify --deep --strict "$stage/$app"
[[ $("$stage/bin/crb" --version) == "claude-remote-bridge $version" ]]
/usr/bin/python3 - "$stage" <<'PY'
import os,sys
from pathlib import Path
stage=Path(sys.argv[1]).resolve()
for path in stage.rglob('*'):
    if path.is_symlink():
        assert not path.readlink().is_absolute() and path.resolve(strict=True).is_relative_to(stage), path
    if path.is_file():
        assert not any(part.startswith('.') or part=='__pycache__' for part in path.relative_to(stage).parts), path
        assert os.fsencode(Path.home()) not in path.read_bytes(), path
PY
# Verify the exact layout that will be delivered, outside the source directory.
file="$name.tar.gz"
/usr/bin/python3 - "$stage" "dist/$file" <<'PY'
import sys, tarfile
from pathlib import Path
stage=Path(sys.argv[1])
def clean(entry):
    entry.uid=entry.gid=entry.mtime=0
    entry.uname=entry.gname=''
    entry.pax_headers.clear()
    return entry
with tarfile.open(sys.argv[2], 'w:gz') as archive:
    archive.add(stage, arcname=stage.name, filter=clean)
PY
mkdir "$work/verify"
tar -xzf "dist/$file" -C "$work/verify"
export HOME="$work/home"
root="$work/verify/$name"
/usr/bin/python3 -I "$root/install.py"
"$HOME/.local/bin/crb" status --json | /usr/bin/python3 -c 'import json,sys;s=json.load(sys.stdin);assert len(s["plugins"])==9 and not any(p["external"] for p in s["plugins"])'
codesign --verify --strict --deep "$root/$app"
(cd dist && shasum -a 256 "$file" > "$file.sha256" && shasum -a 256 -c "$file.sha256")
