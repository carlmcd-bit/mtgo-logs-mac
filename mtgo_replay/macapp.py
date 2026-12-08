"""The macOS app: MTGO Replay as a menu bar icon.

Double-clicking "MTGO Replay.app" starts this.  It runs the watcher (saving
mtgo.log before MTGO wipes it, and writing a review when each match ends) and
the web viewer in this one process, and shows a menu bar icon with:

    Watching · last check 14:05          (status, greyed out)
    Last review: 2026-12-06_vs_Someone
    ---
    Open Viewer
    Open Reviews Folder
    Show Activity Log
    Regenerate All Reviews…
    ---
    Pause Watching / Resume Watching
    ---
    Quit MTGO Replay

It has no Dock icon (LSUIElement) and does not add itself to the login items.
Needs `rumps` (pip install rumps); everything else is the standard library.
"""
from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import rumps

from . import __version__
from .launcher import APP_NAME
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
    if service.regenerating or service._regen_requested:
        status = "Regenerating reviews…"
    last = f"Last review: {w.last_generated}" if w and w.last_generated else "No new reviews yet"
    if service.regen_result and not service.regenerating:
        last = service.regen_result
    return status, last


class MenuBarApp(rumps.App):
    def __init__(self, out: Path, data: Path, interval: float = 30):
        icon = resource("menubar@2x.png")
        super().__init__(APP_NAME, title=None if icon else "MTGO", icon=str(icon) if icon else None,
                         template=True, quit_button=None)
        self.out, self.data = out, data
        self.port: int | None = None
        self.service = BackgroundWatcher(out, data, interval=interval, first_batch=10)
        self.status_item = rumps.MenuItem("Starting…")
        self.last_item = rumps.MenuItem("No new reviews yet")
        self.toggle_item = rumps.MenuItem("Pause Watching", callback=self.on_toggle)
        self.menu = [
            self.status_item, self.last_item, None,
            rumps.MenuItem("Open Viewer", callback=self.on_viewer),
            rumps.MenuItem("Open Reviews Folder", callback=self.on_reviews),
            rumps.MenuItem("Show Activity Log", callback=self.on_log),
            rumps.MenuItem("Regenerate All Reviews…", callback=self.on_regenerate), None,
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
            self.port = start_in_background(self.out, self.data)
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

    def on_log(self, _):
        subprocess.run(["open", "-e", str(self.data / "watch.log")], check=False)

    def on_regenerate(self, _):
        if self.service.regenerating:
            return
        answer = rumps.alert(APP_NAME, "Convert all saved games again with this version of "
                             f"{APP_NAME}? Each review is rewritten in place. Games whose MTGO "
                             "log files are gone are left as they are.",
                             ok="Regenerate", cancel="Cancel")
        if answer == 1:
            self.service.regenerate()
            self.refresh()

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
