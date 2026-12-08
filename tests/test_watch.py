"""Watch mode on synthetic MTGO files: single-instance lock, match-over trigger, idle
fallback, re-scanning for new installs, mtgo.log archiving, and the real polling loop."""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from mtgo_replay import paths, watch

from helpers import (MATCH_END, MATCH_START, card_cache, fake_prefix, match_dir_in, mtgo_log_in,
                     mtgo_log_text, write_dat)

ROOT = Path(__file__).resolve().parent.parent


class LockTest(unittest.TestCase):
    def setUp(self):
        self.lock = Path(tempfile.mkdtemp()) / "sub" / "watch.lock"

    def test_second_instance_is_refused_until_the_first_exits(self):
        first = watch.single_instance(self.lock)
        self.assertIsNotNone(first)
        self.assertIsNone(watch.single_instance(self.lock))
        first.close()
        again = watch.single_instance(self.lock)
        self.assertIsNotNone(again)
        again.close()

    def test_lock_is_seen_by_another_process(self):
        held = watch.single_instance(self.lock)
        code = ("import sys; from pathlib import Path; from mtgo_replay import watch; "
                "print(watch.single_instance(Path(sys.argv[1])) is None)")
        r = subprocess.run([sys.executable, "-c", code, str(self.lock)], cwd=ROOT,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "True", r.stderr)
        held.close()
        r = subprocess.run([sys.executable, "-c", code, str(self.lock)], cwd=ROOT,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "False", r.stderr)


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.apps = fake_prefix(self.tmp / "MTGO-Mac" / "prefix-arm64")
        self.out, self.data = self.tmp / "out", self.tmp / "data"
        card_cache(self.data)
        for p in (mock.patch.object(paths, "_apps_root_override", None),
                  mock.patch.object(paths, "_wine_prefix_override", None),
                  mock.patch.object(paths.sys, "platform", "darwin"),
                  mock.patch.dict(os.environ, {"MTGO_WINE_PREFIX": str(self.tmp / "MTGO-Mac")})):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("MTGO_APPS_ROOT", None)
        self.w = watch.Watcher(self.out, self.data, idle_minutes=10)
        self.w.load_state()                                # empty history

    def dat(self, lines, name="m1", apps=None, install="a1b2"):
        match_dir_in(apps or self.apps, install).mkdir(parents=True, exist_ok=True)
        return write_dat(match_dir_in(apps or self.apps, install) / f"Match_GameLog_{name}.dat", name, lines)

    def reviews(self):
        return sorted(p.name for p in self.out.glob("*/game*.txt"))

    def test_match_in_progress_waits_for_wins_the_match(self):
        self.dat(MATCH_START)
        self.w.tick()
        self.assertEqual(self.reviews(), [])
        self.dat(MATCH_START + MATCH_END)                  # MTGO appends the result
        self.w.tick()
        self.assertEqual(self.reviews(), ["game1.txt", "game2.txt"])
        self.assertIn("Match_GameLog_m1.dat", self.w.state)

    def test_idle_match_is_processed_anyway(self):
        f = self.dat(MATCH_START)                          # disconnect: no "wins the match"
        self.w.tick()
        self.assertEqual(self.reviews(), [])
        old = time.time() - 11 * 60
        os.utime(f, (old, old))
        self.w.tick()
        self.assertEqual(self.reviews(), ["game1.txt", "game2.txt"])

    def test_done_matches_are_not_regenerated(self):
        self.dat(MATCH_START + MATCH_END)
        self.w.tick()
        game1 = next(self.out.glob("*/game1.txt"))
        game1.write_text("untouched")
        self.w.tick()
        self.assertEqual(game1.read_text(), "untouched")

    def test_new_install_folder_after_an_update_is_scanned(self):
        self.w.tick()
        self.dat(MATCH_START + MATCH_END, name="m2", install="ffff")
        self.w.tick()
        self.assertEqual(self.reviews(), ["game1.txt", "game2.txt"])

    def test_mtgo_log_is_archived_and_survives_mtgo_wiping_it(self):
        log = mtgo_log_in(self.apps)
        log.write_text(mtgo_log_text(), encoding="utf-8")
        self.w.tick()
        archived = self.data / "clientlogs" / "11111111-2222-3333-4444-555555555555.log"
        self.assertTrue(archived.exists())
        kept = archived.read_text(encoding="utf-8")
        self.assertIn("Game Play Status Update", kept)
        self.assertNotIn("noise", kept)
        log.write_text("12:30:00 [INF] MTGO restarted\n", encoding="utf-8")    # MTGO wipes it on launch
        self.w.tick()
        self.assertEqual(archived.read_text(encoding="utf-8"), kept)

    def test_first_start_skips_history(self):
        self.dat(MATCH_START + MATCH_END, name="old")
        w = watch.Watcher(self.tmp / "out2", self.tmp / "data2", idle_minutes=10)
        card_cache(self.tmp / "data2")
        w.load_state()
        w.tick()
        self.assertEqual(list((self.tmp / "out2").glob("*/game*.txt")), [])


class BackgroundWatcherTest(unittest.TestCase):
    """The stoppable loop the Mac menu bar app uses (Pause / Resume)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.apps = fake_prefix(self.tmp / "MTGO-Mac" / "prefix-arm64")
        card_cache(self.tmp / "data")
        for p in (mock.patch.object(paths, "_apps_root_override", self.apps),):
            p.start()
            self.addCleanup(p.stop)

    def wait_for(self, cond, seconds=10):
        deadline = time.time() + seconds
        while not cond() and time.time() < deadline:
            time.sleep(0.05)
        return cond()

    def test_pause_and_resume(self):
        bw = watch.BackgroundWatcher(self.tmp / "out", self.tmp / "data", interval=0.1)
        self.addCleanup(bw.stop)
        bw.start()
        self.assertTrue(self.wait_for(lambda: bw.watcher is not None and bw.watcher.last_check))
        self.assertTrue(bw.watcher.mtgo_found)
        bw.stop()
        self.assertFalse(bw.running)
        write_dat(match_dir_in(self.apps) / "Match_GameLog_p.dat", "p", MATCH_START + MATCH_END)
        time.sleep(0.4)
        self.assertEqual(list((self.tmp / "out").glob("*/game*.txt")), [])     # paused: nothing happens
        bw.start()
        self.assertTrue(self.wait_for(lambda: bw.watcher.generated_count == 1))
        self.assertRegex(bw.watcher.last_generated, r"_vs_(Alice|Bob)$")    # "me" is a tie with one match
        self.assertEqual(len(list((self.tmp / "out").glob("*/game*.txt"))), 2)

    def test_resume_while_a_check_is_finishing(self):
        bw = watch.BackgroundWatcher(self.tmp / "out", self.tmp / "data", interval=0.1)
        self.addCleanup(bw.stop)
        bw.start()
        self.assertTrue(self.wait_for(lambda: bw.watcher is not None))
        bw.stop(timeout=0)                     # what the menu does: don't block
        bw.start()
        self.assertTrue(bw.running)

    def test_errors_are_reported_and_the_loop_keeps_going(self):
        bw = watch.BackgroundWatcher(self.tmp / "out", self.tmp / "data", interval=0.05)
        self.addCleanup(bw.stop)
        with mock.patch.object(watch.Watcher, "tick", side_effect=OSError("disk gone")), \
             self.assertLogs("mtgo_replay.watch", "ERROR"):
            bw.start()
            self.assertTrue(self.wait_for(lambda: bw.error == "disk gone"))
            self.assertTrue(bw.running)
        self.assertTrue(self.wait_for(lambda: bw.error is None))


    def test_regenerate_all_reviews(self):
        bw = watch.BackgroundWatcher(self.tmp / "out", self.tmp / "data", interval=60)
        self.addCleanup(bw.stop)
        bw.start()
        self.assertTrue(self.wait_for(lambda: bw.watcher is not None and bw.watcher.last_check))
        write_dat(match_dir_in(self.apps) / "Match_GameLog_p.dat", "p", MATCH_START + MATCH_END)
        bw._wake.set()                         # a check now rather than in 60 s
        self.assertTrue(self.wait_for(lambda: bw.watcher.generated_count == 1))
        review = next((self.tmp / "out").glob("*/game1.txt"))
        review.write_text("old", encoding="utf-8")
        bw.regenerate()                        # wakes the loop well before the 60 s interval
        self.assertTrue(self.wait_for(lambda: bw.regen_result == "Regenerated 1 review"))
        self.assertNotEqual(review.read_text(encoding="utf-8"), "old")
        bw.stop()
        self.assertFalse(bw.running)
        review.write_text("old", encoding="utf-8")
        bw.regenerate()                        # while paused: starts watching again and does it
        self.assertTrue(self.wait_for(lambda: bw.regen_result is not None))
        self.assertTrue(bw.running)
        self.assertNotEqual(review.read_text(encoding="utf-8"), "old")


class LoopTest(unittest.TestCase):
    """The real `--watch` process: it polls on its interval and only one copy runs."""

    def test_watch_process(self):
        tmp = Path(tempfile.mkdtemp())
        apps = fake_prefix(tmp / "MTGO-Mac" / "prefix-arm64")
        out, data = tmp / "out", tmp / "data"
        card_cache(data)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        env.pop("MTGO_APPS_ROOT", None)
        args = [sys.executable, "-m", "mtgo_replay", "--watch", "--interval", "0.3", "--out", str(out),
                "--data", str(data), "--wine-prefix", str(tmp / "MTGO-Mac")]
        if sys.platform == "win32":
            args[-2:] = ["--apps-root", str(apps)]
        proc = subprocess.Popen(args, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            deadline = time.time() + 20
            while not (data / "watch_state.json").exists() and time.time() < deadline:
                time.sleep(0.1)
            write_dat(match_dir_in(apps) / "Match_GameLog_live.dat", "live", MATCH_START)
            time.sleep(1.5)
            self.assertEqual(list(out.glob("*/game*.txt")), [])          # still being played
            write_dat(match_dir_in(apps) / "Match_GameLog_live.dat", "live", MATCH_START + MATCH_END)
            while not list(out.glob("*/game2.txt")) and time.time() < deadline:
                time.sleep(0.2)
            self.assertEqual(len(list(out.glob("*/game*.txt"))), 2)
            second = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(second.returncode, 0)
            self.assertIn("Another watcher is already running", (data / "watch.log").read_text(encoding="utf-8"))
        finally:
            proc.terminate()
            proc.wait(timeout=10)

    def test_default_interval_is_30_seconds(self):
        import inspect
        self.assertEqual(inspect.signature(watch.run).parameters["interval"].default, 30)


if __name__ == "__main__":
    unittest.main()
