"""Which player is "me": mtgo.log first, then a clear majority of the match logs, never a coin flip."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mtgo_replay import clientlog, pipeline
from mtgo_replay.gamelog import read_match

from helpers import MATCH_END, MATCH_START, write_dat


def match(tmp: Path, name: str, me: str, opp: str) -> Path:
    lines = [l.replace("Alice", "\0").replace("Bob", opp).replace("\0", me) for l in MATCH_START + MATCH_END]
    return write_dat(tmp / f"Match_GameLog_{name}.dat", name, lines)


class DetectMeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("MTGO_PLAYER", None)

    def test_one_match_is_a_tie_and_is_not_guessed(self):
        files = [match(self.tmp, "a", "heavymcd", "SwindlerCZ")]
        self.assertIsNone(pipeline.detect_me(files))

    def test_clear_majority(self):
        files = [match(self.tmp, "a", "heavymcd", "SwindlerCZ"), match(self.tmp, "b", "heavymcd", "Other")]
        self.assertEqual(pipeline.detect_me(files), "heavymcd")

    def test_mtgo_log_names_the_user(self):
        files = [match(self.tmp, "a", "heavymcd", "SwindlerCZ")]
        arch = self.tmp / "clientlogs"
        arch.mkdir()
        (arch / "s.log").write_text(
            "12:00:05 [INF] (Twitch Info|Username: heavymcd Deck Used in Game ID: 9001) "
            '[{"CardName":"Island","Quantity":1}]\n', encoding="utf-8")
        self.assertEqual(pipeline.detect_me(files, clientlog.load(arch)), "heavymcd")

    def test_named_by_the_user_wins(self):
        files = [match(self.tmp, "a", "heavymcd", "SwindlerCZ"), match(self.tmp, "b", "heavymcd", "Other")]
        os.environ["MTGO_PLAYER"] = "someone"
        self.assertEqual(pipeline.detect_me(files), "someone")


class FolderRenameTest(unittest.TestCase):
    def test_folder_written_with_the_wrong_me_is_renamed(self):
        tmp = Path(tempfile.mkdtemp())
        m = read_match(match(tmp, "x1", "heavymcd", "SwindlerCZ"))
        out = tmp / "out"
        wrong = pipeline.match_dir(out, m, "SwindlerCZ")
        self.assertTrue(wrong.name.endswith("_vs_heavymcd"))
        wrong.mkdir(parents=True)
        (wrong / ".match").write_text(m.match_id)
        (wrong / "game1.txt").write_text("old")
        right = pipeline.match_dir(out, m, "heavymcd")
        self.assertTrue(right.name.endswith("_vs_SwindlerCZ"))
        self.assertEqual((right / "game1.txt").read_text(), "old")
        self.assertFalse(wrong.exists())
        self.assertEqual(pipeline.match_dir(out, m, "heavymcd"), right)       # stable once right


if __name__ == "__main__":
    unittest.main()


class WatcherFixesEarlierReviewsTest(unittest.TestCase):
    def test_reviews_written_before_me_was_known_are_redone(self):
        import json
        from mtgo_replay import paths, watch
        from helpers import card_cache, fake_prefix, match_dir_in, mtgo_log_in

        tmp = Path(tempfile.mkdtemp())
        apps = fake_prefix(tmp / "prefix")
        out, data = tmp / "out", tmp / "data"
        card_cache(data)
        for p in (mock.patch.object(paths, "_apps_root_override", apps), mock.patch.dict(os.environ)):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("MTGO_PLAYER", None)
        w = watch.Watcher(out, data, idle_minutes=10)
        w.load_state()
        match(match_dir_in(apps), "first", "heavymcd", "SwindlerCZ")
        w.tick()
        self.assertIsNone(w.me)                               # one match: a tie, no guess
        first = json.loads(next(out.glob("*/game1.json")).read_text(encoding="utf-8"))["header"]
        self.assertIsNone(first["me"])
        mtgo_log_in(apps).write_text(
            "12:00:00 [INF] (Initialization|SessionStarted) ID: 11111111-2222-3333-4444-555555555555\n"
            "12:00:03 [INF] (Twitch Info|Game Play Status Update for Game ID: 9001, x) {\"Players\":[],\"Cards\":[]}\n"
            "12:00:05 [INF] (Twitch Info|Username: heavymcd Deck Used in Game ID: 9001) []\n", encoding="utf-8")
        match(match_dir_in(apps), "second", "heavymcd", "Other")
        w.tick()
        self.assertEqual(w.me, "heavymcd")
        folders = sorted(d.name for d in out.iterdir())
        self.assertTrue(any(n.endswith("_vs_SwindlerCZ") for n in folders), folders)
        self.assertTrue(any(n.endswith("_vs_Other") for n in folders), folders)
        for f in out.glob("*/game1.json"):
            self.assertEqual(json.loads(f.read_text(encoding="utf-8"))["header"]["me"], "heavymcd")
