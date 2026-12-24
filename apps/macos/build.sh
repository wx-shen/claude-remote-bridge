#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
version=$(sed -n 's/^version = "\([^"]*\)"/\1/p' ../../Cargo.toml)
if [[ ${CRB_RELEASE_BUILD:-0} == 1 ]]; then
    swift build -c release -Xswiftc -file-prefix-map -Xswiftc "$PWD=/source" -Xswiftc -gnone
else
    swift build -c release
fi
product=$(swift build -c release --show-bin-path)
mkdir -p ../../dist
stage=$(mktemp -d "$PWD/../../dist/stage.XXXXXX")
trap 'rm -rf "$stage"' EXIT
app="$stage/Claude Remote Bridge.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" .build/Bridge.iconset
cp "$product/ClaudeRemoteBridge" "$app/Contents/MacOS/ClaudeRemoteBridge"
if [[ ${CRB_RELEASE_BUILD:-0} == 1 ]]; then
    strip -S "$app/Contents/MacOS/ClaudeRemoteBridge"
fi
mkdir -p "$app/Contents/Helpers"
/usr/bin/python3 -I embed.py "$app"
cp ../../target/release/claude-remote-bridge "$app/Contents/Helpers/crb"
codesign --force --sign - "$app/Contents/Helpers/crb"
swiftc -O -target "$(uname -m)-apple-macosx14.0" Approval.swift -o "$app/Contents/Helpers/BridgeApproval"
codesign --force --sign - "$app/Contents/Helpers/BridgeApproval"
swift Icon.swift .build/Bridge.iconset
iconutil -c icns .build/Bridge.iconset -o "$app/Contents/Resources/Bridge.icns"
cat > "$app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>io.github.wx-shen.ClaudeRemoteBridge</string>
<key>CFBundleExecutable</key><string>ClaudeRemoteBridge</string>
<key>CFBundleName</key><string>Claude Remote Bridge</string>
<key>CFBundleIconFile</key><string>Bridge.icns</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>CFBundleVersion</key><string>$version</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOF
codesign --force --sign - "$app"
codesign --verify --deep --strict "$app"
CRB_BUILTINS_ONLY=1 "$app/Contents/Helpers/crb" status --json | /usr/bin/python3 -c 'import json,sys;assert len(json.load(sys.stdin)["plugins"])==10'
replace_bundle() {
    local dest="$1" tmp
    if [[ -L "$dest" || ( -e "$dest" && $(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$dest/Contents/Info.plist" 2>/dev/null) != 'io.github.wx-shen.ClaudeRemoteBridge' ) ]]; then
        echo '保留已有的其他应用。' >&2
        exit 1
    fi
    tmp=$(mktemp -d "$(dirname "$dest")/.crb.XXXXXX")
    ditto "$app" "$tmp/new.app"
    codesign --verify --deep --strict "$tmp/new.app"
    if [[ -e "$dest" ]]; then mv "$dest" "$tmp/previous.app"; fi
    if ! mv "$tmp/new.app" "$dest"; then
        if [[ -d "$tmp/previous.app" ]]; then mv "$tmp/previous.app" "$dest"; fi
        exit 1
    fi
    rm -rf "$tmp"
}
replace_bundle "$PWD/../../dist/Claude Remote Bridge.app"
if [[ ${1:-} == install ]]; then
    mkdir -p "$HOME/Applications"
    replace_bundle "$HOME/Applications/Claude Remote Bridge.app"
fi
