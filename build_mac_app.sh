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

app="build/dist/MTGO Replay.app"
zip="build/dist/MTGO-Replay-mac-$version.zip"

# 4. signed builds: check the signature, then have Apple notarize the app and staple the ticket,
#    so it opens without Gatekeeper warnings. Needs MAC_SIGN_IDENTITY (see the spec) and, for
#    notarization, APPLE_ID, APPLE_APP_PASSWORD (an app-specific password) and APPLE_TEAM_ID.
if [ -n "${MAC_SIGN_IDENTITY:-}" ]; then
    codesign --verify --deep --strict --verbose=2 "$app"
    if [ -n "${APPLE_ID:-}" ] && [ -n "${APPLE_APP_PASSWORD:-}" ] && [ -n "${APPLE_TEAM_ID:-}" ]; then
        rm -f "$zip"
        ditto -c -k --keepParent "$app" "$zip"
        echo "Notarizing (usually a few minutes)..."
        xcrun notarytool submit "$zip" --apple-id "$APPLE_ID" --password "$APPLE_APP_PASSWORD" \
            --team-id "$APPLE_TEAM_ID" --wait --timeout 30m --output-format json > build/notary.json \
            || { cat build/notary.json; exit 1; }
        cat build/notary.json
        if ! grep -q '"status" *: *"Accepted"' build/notary.json; then
            id=$(sed -n 's/.*"id" *: *"\([^"]*\)".*/\1/p' build/notary.json)
            xcrun notarytool log "$id" --apple-id "$APPLE_ID" --password "$APPLE_APP_PASSWORD" --team-id "$APPLE_TEAM_ID"
            exit 1
        fi
        xcrun stapler staple "$app"
        spctl --assess --type execute --verbose=2 "$app"
    else
        echo "Signed but not notarized (APPLE_ID / APPLE_APP_PASSWORD / APPLE_TEAM_ID not set)"
    fi
fi

# 5. a zip that keeps the bundle intact (ditto, not zip)
rm -f "$zip"
ditto -c -k --keepParent "$app" "$zip"
echo "Done: $app and $zip"
