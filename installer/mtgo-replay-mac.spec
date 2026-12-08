# PyInstaller spec for the macOS app: build/dist/MTGO Replay.app (a menu bar app, no Dock icon).
# Run through build_mac_app.sh.
import os
import re
from pathlib import Path

ROOT = Path(SPECPATH).parent
# Signing: with MAC_SIGN_IDENTITY ("Developer ID Application: Name (TEAMID)", in the keychain) every
# binary is signed with the hardened runtime, ready for notarization; without it, ad-hoc signing.
IDENTITY = os.environ.get("MAC_SIGN_IDENTITY") or None
ENTITLEMENTS = str(ROOT / "installer" / "entitlements.plist") if IDENTITY else None
VERSION = re.search(r'__version__ = "(.+)"', (ROOT / "mtgo_replay" / "__init__.py").read_text()).group(1)

a = Analysis(
    [str(ROOT / "mtgo_replay_app.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "mtgo_replay" / "viewer"), "mtgo_replay/viewer"),
        (str(ROOT / "installer" / "menubar.png"), "."),
        (str(ROOT / "installer" / "menubar@2x.png"), "."),
    ],
    hiddenimports=["mtgo_replay.macapp", "rumps", "certifi"],   # certifi: HTTPS certificates for Scryfall
    excludes=["tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MTGO Replay", console=False,
          argv_emulation=False, target_arch=None, codesign_identity=IDENTITY, entitlements_file=ENTITLEMENTS)
coll = COLLECT(exe, a.binaries, a.datas, name="MTGO Replay")
app = BUNDLE(
    coll,
    name="MTGO Replay.app",
    icon=str(ROOT / "installer" / "icon.icns"),
    bundle_identifier="io.github.mtgo-replay",
    version=VERSION,
    info_plist={
        "CFBundleDisplayName": "MTGO Replay",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSUIElement": True,                 # menu bar only: no Dock icon, no app menu
        "LSMinimumSystemVersion": "11.0",
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": "MIT License",
    },
)
