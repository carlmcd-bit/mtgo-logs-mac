"""Background mode: watch MTGO's folders and write reviews for new matches.

Every `interval` seconds:
  * archive the snapshots in mtgo.log (MTGO wipes that file on every start),
  * look for new or changed Match_GameLog_*.dat files (new MTGO install
    folders after an update are found too, since paths are re-scanned),
  * once a match is over ("wins the match", or no changes for `idle_minutes`),
    generate its .txt/.json.
"""
from __future__ import annotations

import json
import logging
import re
import sys
import threading
import time
from pathlib import Path

from . import __version__, clientlog, paths
from .gamelog import read_match
from .pipeline import Context, process_match

log = logging.getLogger("mtgo_replay.watch")
_MATCH_OVER = re.compile(r"wins the match \d+-\d+")


def setup_logging(data: Path):
    data.mkdir(parents=True, exist_ok=True)
    handlers = [logging.FileHandler(data / "watch.log", encoding="utf-8")]
    if sys.stderr is not None:          # pythonw has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S",
                        handlers=handlers)


def single_instance(lock_path: Path):
    """Keep an exclusive lock for the life of the process; None if another watcher holds it.

    The OS drops the lock when the process exits (even if it crashes), so a stale lock file
    never blocks a new watcher."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "a+")
    try:
        if sys.platform == "win32":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


class Watcher:
    def __init__(self, out: Path, data: Path, idle_minutes: float, first_batch: int = 0):
        self.out, self.data, self.idle = out, data, idle_minutes * 60
        self.first_batch = first_batch
        self.state_path = data / "watch_state.json"
        self.state: dict[str, float] = {}
        self.me: str | None = None
        # status, for the Mac menu bar app
        self.last_check: float | None = None
        self.mtgo_found = False
        self.last_generated: str | None = None
        self.generated_count = 0

    def load_state(self):
        if self.state_path.exists():
            try:
                self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
                return
            except (json.JSONDecodeError, UnicodeDecodeError):
                log.warning("watch_state.json was unreadable; starting over")
        # first start: don't regenerate the whole history, only what comes next
        # (plus, optionally, the most recent matches so there is something to look at)
        files = paths.game_log_files()                    # newest first
        recent = [f for f in files if f.stat().st_size > 2000][: self.first_batch]
        self.state = {f.name: f.stat().st_mtime for f in files if f not in recent}
        self.save_state()
        log.info("First start: %d existing match logs marked as already seen, %d recent ones will be generated",
                 len(self.state), len(recent))

    def refresh_outdated(self, ctx: Context | None = None, force: bool = False) -> int:
        """Regenerate reviews written by an older version (e.g. after an update), so old matches
        get the same improvements as new ones, and reviews written before we knew which player
        is the user (or that guessed wrong).  With `force`, regenerate every review whose MTGO
        log still exists.  Returns how many were regenerated."""
        by_id = {f.name[len("Match_GameLog_"):-len(".dat")]: f for f in paths.game_log_files()}
        headers = []
        for marker in self.out.glob("*/.match"):
            try:
                header = json.loads((marker.parent / "game1.json").read_text(encoding="utf-8"))["header"]
            except (OSError, ValueError, KeyError):
                continue
            match_id = marker.read_text().strip()
            if match_id in by_id:
                headers.append((header, by_id[match_id]))
        if not headers:
            return 0
        if ctx is None:
            ctx = Context.load(self.out, self.data, files=paths.game_log_files())
        self.me = ctx.me
        stale = [f for h, f in headers
                 if force or h.get("app_version") != __version__ or (ctx.me and h.get("me") != ctx.me)]
        if not stale:
            return 0
        done = 0
        for f in stale:
            try:
                process_match(ctx, read_match(f))
                done += 1
            except Exception:
                log.exception("Could not regenerate %s", f.name)
        if force:
            log.info("Regenerated %d of %d review(s) on request", done, len(stale))
        else:
            log.info("Regenerated %d review(s) (older version, or written before %s was known to be you)",
                     done, ctx.me or "the user")
        return done

    def save_state(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(self.state), encoding="utf-8")

    def tick(self):
        self.last_check = time.time()
        self.mtgo_found = bool(paths.apps_roots())
        for p in clientlog.archive(self.data / "clientlogs"):
            log.info("Saved MTGO snapshots: %s", p.name)
        files = paths.game_log_files()
        pending = [f for f in files if self.state.get(f.name) != f.stat().st_mtime]
        if not pending:
            return
        ctx, me_before = None, self.me
        for f in sorted(pending, key=lambda f: f.stat().st_mtime):
            mtime = f.stat().st_mtime
            idle = time.time() - mtime >= self.idle
            try:
                m = read_match(f)
            except Exception as e:           # half-written file: try again next tick
                log.info("Could not read %s yet (%s)", f.name, e)
                continue
            over = any(_MATCH_OVER.search(r.text) for r in m.records[-5:])
            if not m.games:
                if idle:
                    self.state[f.name] = mtime          # joined but never played
                continue
            if not (over or idle):
                continue                               # match still in progress
            if ctx is None:                            # who "me" is: re-checked with each batch, since
                ctx = Context.load(self.out, self.data, files=files)   # mtgo.log may have named the user since
                self.me = ctx.me
            out_dir = process_match(ctx, m)
            self.state[f.name] = mtime
            self.last_generated, self.generated_count = out_dir.name, self.generated_count + 1
            log.info("Generated %s (%d game%s)", out_dir.name, len(m.games), "s" if len(m.games) > 1 else "")
        self.save_state()
        if ctx is not None and ctx.me and ctx.me != me_before:
            log.info("You are %s; fixing earlier reviews", ctx.me)
            self.refresh_outdated(ctx)


class BackgroundWatcher:
    """The watcher loop in a thread that can be stopped and started again (the Mac menu bar app).

    The caller holds the single-instance lock and starts the viewer server."""

    def __init__(self, out: Path, data: Path, interval: float = 30, idle_minutes: float = 10,
                 first_batch: int = 0):
        self.out, self.data, self.interval = out, data, interval
        self.idle_minutes, self.first_batch = idle_minutes, first_batch
        self.watcher: Watcher | None = None
        self.error: str | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()                   # cuts the wait short (stop, regenerate)
        self._regen_requested = False
        self.regenerating = False
        self.regen_result: str | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            if not self._stop.is_set():
                return                                   # already watching
            self._thread.join()                          # paused but still finishing a check
        self._stop.clear()
        self._wake.clear()
        self._thread = threading.Thread(target=self._loop, name="mtgo-watcher", daemon=True)
        self._thread.start()

    def stop(self, timeout: float | None = 10):
        """Ask the loop to stop; waits for a check in progress to finish (up to `timeout`)."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def regenerate(self):
        """Redo every review whose MTGO log still exists, in the watcher thread, as soon as it is
        free (starting the watcher if it is paused)."""
        self._regen_requested = True
        self.regen_result = None
        if self.running and not self._stop.is_set():
            self._wake.set()
        else:
            self.start()

    def _run_regenerate(self):
        self._regen_requested = False
        self.regenerating = True
        try:
            n = self.watcher.refresh_outdated(force=True)
            self.regen_result = f"Regenerated {n} review{'' if n == 1 else 's'}"
        except Exception as e:
            log.exception("Error while regenerating reviews")
            self.regen_result = "Could not regenerate reviews: see Show Activity Log"
            self.error = str(e)
        finally:
            self.regenerating = False

    def _loop(self):
        if self.watcher is None:
            try:
                w = Watcher(self.out, self.data, self.idle_minutes, self.first_batch)
                w.load_state()
                try:
                    w.refresh_outdated()
                except Exception:
                    log.exception("Error while regenerating older reviews")
                self.watcher = w
            except Exception as e:
                log.exception("Could not start watching")
                self.error = str(e)
                return
        log.info("Watching MTGO folders every %ss (output: %s)", self.interval, self.out)
        while not self._stop.is_set():
            if self._regen_requested:
                self._run_regenerate()
            try:
                self.watcher.tick()
                self.error = None
            except Exception as e:
                log.exception("Error while checking for new matches")
                self.error = str(e)
            self._wake.wait(self.interval)
            self._wake.clear()
        log.info("Watcher paused")


def run(out: Path, data: Path, interval: float = 30, idle_minutes: float = 10,
        with_server: bool = False, first_batch: int = 0):
    """The watcher loop. With `with_server` the web viewer is served from the same process
    (that is what the installed app runs in the background)."""
    setup_logging(data)
    lock = single_instance(data / "watch.lock")
    if lock is None:
        log.info("Another watcher is already running; exiting.")
        return
    if with_server:
        from .server import start_in_background
        port = start_in_background(out, data)
        log.info("Viewer available at http://127.0.0.1:%d/", port)
    w = Watcher(out, data, idle_minutes, first_batch)
    w.load_state()
    try:
        w.refresh_outdated()
    except Exception:
        log.exception("Error while regenerating older reviews")
    log.info("Watching MTGO folders every %ss (output: %s)", interval, out)
    try:
        while True:
            try:
                w.tick()
            except Exception:
                log.exception("Error while checking for new matches")
            time.sleep(interval)
    except BaseException as e:            # Ctrl+C, shutdown... leave a trace of why it stopped
        log.info("Watcher stopped (%s)", type(e).__name__)
        raise

