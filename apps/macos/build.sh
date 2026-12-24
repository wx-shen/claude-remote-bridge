#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
version=$(sed -n 's/^version = "\([^"]*\)"/\1/p' ../../Cargo.toml)
if [[ ${CRB_RELEASE_BUILD:-0} == 1 ]]; then
    swift build -c release -Xswiftc -file-prefix-map -Xswiftc "$PWD=/source" -Xswiftc -debug-prefix-map -Xswiftc "$PWD=/source"
else
    swift build -c release
fi
product=$(swift build -c release --show-bin-path)
app="$PWD/../../dist/Claude Remote Bridge.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" .build/Bridge.iconset
cp "$product/ClaudeRemoteBridge" "$app/Contents/MacOS/ClaudeRemoteBridge"
if [[ ${CRB_RELEASE_BUILD:-0} == 1 ]]; then
    strip -S "$app/Contents/MacOS/ClaudeRemoteBridge"
fi
mkdir -p "$app/Contents/Helpers"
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
codesign --verify --strict "$app"
if [[ ${1:-} == install ]]; then
    mkdir -p "$HOME/Applications"
    dest="$HOME/Applications/Claude Remote Bridge.app"
    if [[ -e "$dest" ]] && [[ $(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$dest/Contents/Info.plist") != 'io.github.wx-shen.ClaudeRemoteBridge' ]]; then
        echo '目标目录已有其他应用，保留原文件。' >&2
        exit 1
    fi
    ditto "$app" "$dest"
    codesign --verify --strict "$dest"
fi
