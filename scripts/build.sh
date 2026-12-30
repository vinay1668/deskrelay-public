#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
app="build/DeskRelay.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" build/modules
cp mac/Info.plist "$app/Contents/"
swiftc -module-cache-path build/modules scripts/icon.swift -o build/icon
build/icon
python3 scripts/icns.py
swiftc -O -whole-module-optimization -module-cache-path build/modules -target arm64-apple-macos13.0 mac/*.swift -o "$app/Contents/MacOS/DeskRelay"
codesign --force --sign - "$app"
codesign --verify --strict --verbose=2 "$app"
ditto -c -k --keepParent --norsrc "$app" build/DeskRelay-Mac-0.3.0-arm64.zip
python3 scripts/package.py
(cd build && shasum -a 256 DeskRelay-Mac-0.3.0-arm64.zip deskrelay-ubuntu_0.3.0_all.deb > SHA256SUMS)
