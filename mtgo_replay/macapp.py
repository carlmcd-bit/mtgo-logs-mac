"""The macOS app: MTGO Replay as a menu bar icon.

Double-clicking "MTGO Replay.app" starts this.  It runs the watcher (saving
mtgo.log before MTGO wipes it, and writing a review when each match ends) and
the web viewer in this one process, and shows a menu bar icon with:

    Watching · last check 14:05          (status, greyed out)
    Last review: 2026-12-06_vs_Someone
    ---
    Open Viewer
    Open Reviews Folder
    Set Output Directory…                (where reviews are saved; remembered)
    Show Activity Log
    ---
    Pause Watching / Resume Watching
    ---
    Quit MTGO Replay

It has no Dock icon (LSUIElement) and does not add itself to the login items.
Needs `rumps` (pip install rumps); everything else is the standard library.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import rumps

from . import __version__
from .launcher import APP_NAME, save_output
from .server import Library
from .watch import BackgroundWatcher, setup_logging, single_instance

log = logging.getLogger("mtgo_replay.macapp")
ROOT = Path(__file__).resolve().parent.parent


def resource(name: str) -> Path | None:
    """A file bundled with the app (PyInstaller) or, from a source checkout, in installer/."""
    for base in (getattr(sys, "_MEIPASS", None), ROOT / "installer"):
        if base and (Path(base) / name).exists():
            return Path(base) / name
    return None


def status_lines(service: BackgroundWatcher) -> tuple[str, str]:
    """The two greyed-out lines at the top of the menu."""
    w = service.watcher
    if not service.running:
        status = "Paused"
    elif service.error:
        status = "Problem: see Show Activity Log"
    elif w is None or w.last_check is None:
        status = "Starting…"
    elif not w.mtgo_found:
        status = "MTGO not found yet (is it installed?)"
    else:
        status = "Watching · last check " + time.strftime("%H:%M", time.localtime(w.last_check))
    last = f"Last review: {w.last_generated}" if w and w.last_generated else "No new reviews yet"
    return status, last


def choose_folder(start: Path) -> Path | None:
    """The standard macOS "choose a folder" dialog (with New Folder); None if cancelled."""
    import AppKit                                     # part of PyObjC, which rumps is built on
    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)   # menu bar apps start behind
    panel = AppKit.NSOpenPanel.openPanel()
    panel.setCanChooseFiles_(False)
    panel.setCanChooseDirectories_(True)
    panel.setCanCreateDirectories_(True)
    panel.setAllowsMultipleSelection_(False)
    panel.setMessage_("Choose the folder where MTGO Replay saves match reviews")
    panel.setPrompt_("Choose")
    if start.is_dir():
        panel.setDirectoryURL_(AppKit.NSURL.fileURLWithPath_(str(start)))
    if panel.runModal() != getattr(AppKit, "NSModalResponseOK", 1):
        return None
    return Path(str(panel.URLs()[0].path()))


def review_folders(out: Path) -> list[Path]:
    """The match review folders in an output folder (each has a .match marker)."""
    return sorted(m.parent for m in out.glob("*/.match")) if out.is_dir() else []


def move_reviews(src: Path, dst: Path) -> tuple[int, list[str]]:
    """Move the review folders from src to dst; a folder whose name is taken in dst stays put.
    Returns (number moved, names left behind)."""
    moved, kept = 0, []
    for d in review_folders(src):
        if (dst / d.name).exists():
            kept.append(d.name)
            continue
        try:
            shutil.move(str(d), str(dst / d.name))
            moved += 1
        except OSError:
            log.exception("Could not move %s", d)
            kept.append(d.name)
    return moved, kept


class MenuBarApp(rumps.App):
    def __init__(self, out: Path, data: Path, interval: float = 30):
        icon = resource("menubar@2x.png")
        super().__init__(APP_NAME, title=None if icon else "MTGO", icon=str(icon) if icon else None,
                         template=True, quit_button=None)
        self.out, self.data = out, data
        self.port: int | None = None
        self.library = Library(out)                      # what the viewer lists; follows the output folder
        self.service = BackgroundWatcher(out, data, interval=interval, first_batch=10)
        self.status_item = rumps.MenuItem("Starting…")
        self.last_item = rumps.MenuItem("No new reviews yet")
        self.toggle_item = rumps.MenuItem("Pause Watching", callback=self.on_toggle)
        self.menu = [
            self.status_item, self.last_item, None,
            rumps.MenuItem("Open Viewer", callback=self.on_viewer),
            rumps.MenuItem("Open Reviews Folder", callback=self.on_reviews),
            rumps.MenuItem("Set Output Directory…", callback=self.on_set_output),
            rumps.MenuItem("Show Activity Log", callback=self.on_log), None,
            self.toggle_item, None,
            rumps.MenuItem(f"Quit {APP_NAME}", callback=self.on_quit, key="q"),
        ]
        self.timer = rumps.Timer(self.refresh, 2)

    def start(self):
        """Start watching and serve the viewer (called once, before the app runs).
        Neither blocks, so the menu bar icon appears at once."""
        self.service.start()
        threading.Thread(target=self._start_viewer, name="viewer-start", daemon=True).start()
        self.timer.start()

    def _start_viewer(self):
        from .server import start_in_background
        try:
            self.port = start_in_background(self.out, self.data, library=self.library)
            log.info("Viewer available at http://127.0.0.1:%d/", self.port)
        except Exception:
            log.exception("Could not start the viewer")

    # ---------------------------------------------------------------- menu
    def refresh(self, _=None):
        status, last = status_lines(self.service)
        self.status_item.title, self.last_item.title = status, last
        self.toggle_item.title = "Pause Watching" if self.service.running else "Resume Watching"

    def on_toggle(self, _):
        if self.service.running:
            self.service.stop(timeout=0)        # the loop ends after the current check
        else:
            self.service.start()
        self.refresh()

    def on_viewer(self, _):
        if self.port is None:
            rumps.alert(APP_NAME, "The viewer isn't running yet (or could not start). "
                                  "Try again in a moment, or see Show Activity Log.")
            return
        webbrowser.open(f"http://127.0.0.1:{self.port}/")

    def on_reviews(self, _):
        self.out.mkdir(parents=True, exist_ok=True)
        subprocess.run(["open", str(self.out)], check=False)

    def on_set_output(self, _):
        new = choose_folder(self.out if self.out.is_dir() else Path.home())
        if new is None:
            return
        new = new.expanduser().resolve()
        old = self.out
        if old.exists() and new == old.resolve():
            return
        try:
            new.mkdir(parents=True, exist_ok=True)
            writable = os.access(new, os.W_OK)
        except OSError:
            writable = False
        if not writable:
            rumps.alert(APP_NAME, f"{APP_NAME} can't save files in {new}. Please choose another folder.")
            return
        existing = review_folders(old)
        move = bool(existing) and rumps.alert(
            APP_NAME,
            f"Reviews will now be saved in:\n{new}\n\n"
            f"Move the {len(existing)} existing review{'s' if len(existing) != 1 else ''} from {old} "
            f"there too? If you leave them, the viewer won't show them.",
            ok="Move Them", cancel="Leave Them") == 1

        was_running = self.service.running
        self.service.stop(timeout=None)                  # let a review being written finish first
        if move:
            moved, kept = move_reviews(old, new)
            log.info("Moved %d review(s) from %s to %s", moved, old, new)
            if kept:
                rumps.alert(APP_NAME, f"{len(kept)} review folder(s) were left in {old} because "
                                      f"{new} already has folders with the same names.")
        self.out = self.service.out = self.library.out = new
        if self.service.watcher is not None:
            self.service.watcher.out = new
        save_output(self.data, new)
        log.info("Reviews are now saved in %s", new)
        if was_running:
            self.service.start()
        self.refresh()

    def on_log(self, _):
        subprocess.run(["open", "-e", str(self.data / "watch.log")], check=False)

    def on_quit(self, _):
        self.service.stop(timeout=5)
        log.info("%s quit", APP_NAME)
        rumps.quit_application()


def main(out: Path, data: Path, interval: float = 30):
    setup_logging(data)
    lock = single_instance(data / "watch.lock")
    if lock is None:
        log.info("Already running; exiting.")
        rumps.alert(APP_NAME, f"{APP_NAME} is already running. Look for its icon in the menu bar.")
        return
    log.info("%s %s started (reviews: %s)", APP_NAME, __version__, out)
    app = MenuBarApp(out, data, interval)
    app.start()
    app.run()
