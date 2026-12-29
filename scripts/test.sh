#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build/modules
swiftc -module-cache-path build/modules -target arm64-apple-macos13.0 -D TESTING mac/Link.swift mac/Trackpad.swift tests/main.swift -o build/test-client
python3 -m compileall -q ubuntu
python3 tests/test_audio.py
TEST_SWIFT=1 python3 tests/test_receiver.py
