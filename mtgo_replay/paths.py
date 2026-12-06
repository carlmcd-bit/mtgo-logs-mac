"""Locate MTGO's data folders on disk.

MTGO is a ClickOnce app: every client update installs into a new folder with
a hashed name under %LOCALAPPDATA%\\Apps\\2.0, so nothing here hard-codes a path.

Where that Apps\\2.0 folder is depends on the platform:

* Windows: %LOCALAPPDATA%\\Apps\\2.0.
* macOS / Linux: MTGO runs inside a Wine prefix (for example the MTGO-Mac
  wrapper, ~/Library/Application Support/MTGO-Mac/prefix-*), so the folder is
  <prefix>/drive_c/users/<user>/AppData/Local/Apps/2.0.  Prefixes and users
  are found with a glob, never hard-coded.

Overrides, most specific first:

* MTGO_APPS_ROOT: the Apps/2.0 folder itself.
* MTGO_WINE_PREFIX: a Wine prefix (the folder that holds drive_c), or a folder
  that holds several prefixes (e.g. .../MTGO-Mac).  Several can be given,
  separated by os.pathsep (":" on macOS).

`configure()` sets the same things from the command line.  Roots are looked up
again on every call, so a prefix or MTGO install created after the watcher
started is still found.
"""
from __future__ import annotations

import glob
import os
import sys
from pathlib import Path

# Where Wine wrappers keep their prefixes, searched when nothing is configured.
# Each entry is a glob; "~" is expanded.  Order doesn't matter: roots are ranked by activity.
DEFAULT_WINE_PREFIXES = (
    "~/Library/Application Support/MTGO-Mac/prefix-*",    # MTGO-Mac wrapper
    "~/Library/Application Support/CrossOver/Bottles/*",  # CrossOver
    "~/.wine*",                                           # plain Wine (~/.wine) and named prefixes (~/.wine-mtgo…)
)

# Inside a prefix: where Windows' %LOCALAPPDATA%\Apps\2.0 lives for each user.
_IN_PREFIX = (
    "drive_c/users/*/AppData/Local/Apps/2.0",
    "drive_c/users/*/Local Settings/Application Data/Apps/2.0",   # XP-style prefixes
)

_apps_root_override: Path | None = None
_wine_prefix_override: list[Path] | None = None


def configure(apps_root: Path | str | None = None, wine_prefix: Path | str | list | None = None):
    """Set the locations from the command line (they take precedence over the environment)."""
    global _apps_root_override, _wine_prefix_override
    _apps_root_override = Path(apps_root).expanduser() if apps_root else None
    if wine_prefix is None:
        _wine_prefix_override = None
    else:
        items = wine_prefix if isinstance(wine_prefix, (list, tuple)) else [wine_prefix]
        _wine_prefix_override = [Path(p).expanduser() for p in items]


def _windows_root() -> Path | None:
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "Apps" / "2.0" if local else None


def _prefix_globs() -> list[str]:
    if _wine_prefix_override is not None:
        return [str(p) for p in _wine_prefix_override]
    env = os.environ.get("MTGO_WINE_PREFIX")
    if env:
        return [str(Path(p).expanduser()) for p in env.split(os.pathsep) if p]
    return [os.path.expanduser(p) for p in DEFAULT_WINE_PREFIXES]


def _roots_in(location: str) -> list[Path]:
    """Apps/2.0 folders in a prefix, or in every prefix directly under a folder of prefixes."""
    found = []
    for base in glob.glob(glob.escape(location) if "*" not in location else location):
        for sub in _IN_PREFIX:
            found += glob.glob(os.path.join(glob.escape(base), sub))
            found += glob.glob(os.path.join(glob.escape(base), "*", sub))   # a folder of prefixes
    return [Path(p) for p in found if os.path.isdir(p)]


def _activity(root: Path) -> float:
    """How recently MTGO used this root: newest game log, else the folder itself."""
    logs = glob.glob(os.path.join(glob.escape(str(root)), "Data", "**", "Match_GameLog_*.dat"), recursive=True)
    try:
        return max((os.stat(p).st_mtime for p in logs), default=root.stat().st_mtime)
    except OSError:
        return 0.0


def apps_roots() -> list[Path]:
    """Every MTGO Apps/2.0 folder in use, most recently active first."""
    if _apps_root_override is not None:
        return [_apps_root_override]
    env = os.environ.get("MTGO_APPS_ROOT")
    if env:
        return [Path(env).expanduser()]
    if sys.platform == "win32":
        root = _windows_root()
        return [root] if root else []
    roots: dict[str, Path] = {}
    for location in _prefix_globs():
        for r in _roots_in(location):
            roots.setdefault(os.path.realpath(r), r)
    return sorted(roots.values(), key=_activity, reverse=True)


def describe_roots() -> str:
    """Where we looked, for error messages."""
    roots = apps_roots()
    if roots:
        return ", ".join(map(str, roots))
    if sys.platform == "win32":
        return r"%LOCALAPPDATA%\Apps\2.0"
    return ("no MTGO install in the Wine prefixes searched (" + ", ".join(_prefix_globs()) +
            "); set MTGO_WINE_PREFIX or MTGO_APPS_ROOT, or use --wine-prefix / --apps-root")


def _glob_all(*parts: str, recursive: bool = False) -> list[Path]:
    out = []
    for root in apps_roots():
        out += map(Path, glob.glob(os.path.join(glob.escape(str(root)), *parts), recursive=recursive))
    return out


def _newest_first(paths):
    return sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)


def _newest_by_name(files) -> list[Path]:
    found: dict[str, Path] = {}
    for f in files:
        prev = found.get(f.name)
        if prev is None or f.stat().st_mtime > prev.stat().st_mtime:
            found[f.name] = f
    return list(found.values())


def game_log_files() -> list[Path]:
    """All Match_GameLog_*.dat files, deduplicated by name (updates copy them over)."""
    return _newest_first(_newest_by_name(_glob_all("Data", "**", "Match_GameLog_*.dat", recursive=True)))


def client_log_files() -> list[Path]:
    """The per-installation Logs/mtgo.log files (each is overwritten every session)."""
    return _newest_first(_glob_all("**", "Logs", "mtgo.log", recursive=True))


def card_data_dir() -> Path | None:
    """The CardDataSource folder of the most recently updated installation."""
    dirs = [d for d in _glob_all("Data", "*", "*", "*", "Data", "CardDataSource")
            if (d / "CARDNAME_STRING.xml").exists()]
    return _newest_first(dirs)[0] if dirs else None


def deck_files() -> list[Path]:
    """Saved decks ("grouping <guid>.xml"), deduplicated by name, newest copy wins."""
    return _newest_by_name(_glob_all("Data", "**", "grouping *.xml", recursive=True))
