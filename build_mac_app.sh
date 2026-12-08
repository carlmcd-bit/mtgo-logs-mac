#!/bin/sh
# Builds the macOS app: build/dist/MTGO Replay.app, and build/dist/MTGO-Replay-mac-<version>.zip to share it.
# Needs Python 3.11+ (python.org or Homebrew). Run from anywhere:  sh build_mac_app.sh
set -eu
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' mtgo_replay/__init__.py)
echo "Building MTGO Replay $version for macOS"

# 1. isolated build environment; pinned, so a build tool update doesn't silently change the app
[ -x .venv-build/bin/python ] || "$PY" -m venv .venv-build
.venv-build/bin/python -m pip install --quiet --disable-pip-version-check \
    "pyinstaller==6.22.3" "rumps==0.4.0" "pyobjc-core==13.1" "pyobjc-framework-Cocoa==13.1" \
    "certifi==2026.11.20"

# 2. icons (app icon + menu bar glyph)
.venv-build/bin/python installer/make_icon.py installer/icon.icns

# 3. the app
.venv-build/bin/python -m PyInstaller --noconfirm --clean --log-level WARN \
    --distpath build/dist --workpath build/work installer/mtgo-replay-mac.spec

# 4. a zip that keeps the bundle intact (ditto, not zip)
rm -f "build/dist/MTGO-Replay-mac-$version.zip"
ditto -c -k --keepParent "build/dist/MTGO Replay.app" "build/dist/MTGO-Replay-mac-$version.zip"
echo "Done: build/dist/MTGO Replay.app and build/dist/MTGO-Replay-mac-$version.zip"
