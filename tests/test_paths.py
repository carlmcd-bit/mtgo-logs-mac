"""Finding MTGO's folders: Windows, Wine prefixes on macOS/Linux, and the overrides."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from mtgo_replay import paths

from helpers import MATCH_END, MATCH_START, fake_prefix, match_dir_in, mtgo_log_in, write_dat


class PrefixDiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.wrapper = self.tmp / "MTGO-Mac"           # holds prefix-* folders, like the MTGO-Mac wrapper
        patches = [mock.patch.object(paths.sys, "platform", "darwin"),
                   mock.patch.dict(os.environ, {"MTGO_WINE_PREFIX": str(self.wrapper)}),
                   mock.patch.object(paths, "_apps_root_override", None),
                   mock.patch.object(paths, "_wine_prefix_override", None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop("MTGO_APPS_ROOT", None)

    def test_finds_any_prefix_and_user(self):
        apps = fake_prefix(self.wrapper / "prefix-x86_64", user="dana")
        dat = write_dat(match_dir_in(apps) / "Match_GameLog_m1.dat", "m1", MATCH_START + MATCH_END)
        mtgo_log_in(apps).write_text("x\n")
        self.assertEqual(paths.apps_roots(), [apps])
        self.assertEqual(paths.game_log_files(), [dat])
        self.assertEqual(paths.client_log_files(), [mtgo_log_in(apps)])

    def test_a_single_prefix_can_be_given_directly(self):
        apps = fake_prefix(self.tmp / "my prefix", user="carl")
        with mock.patch.dict(os.environ, {"MTGO_WINE_PREFIX": str(self.tmp / "my prefix")}):
            self.assertEqual(paths.apps_roots(), [apps])

    def test_most_recently_played_prefix_first_and_both_scanned(self):
        old = fake_prefix(self.wrapper / "prefix-arm64", user="a")
        new = fake_prefix(self.wrapper / "prefix-x86", user="b")
        d_old = write_dat(match_dir_in(old) / "Match_GameLog_old.dat", "old", MATCH_START)
        d_new = write_dat(match_dir_in(new) / "Match_GameLog_new.dat", "new", MATCH_START)
        os.utime(d_old, (time.time() - 3600,) * 2)
        self.assertEqual(paths.apps_roots(), [new, old])
        self.assertEqual(paths.game_log_files(), [d_new, d_old])

    def test_nothing_found_explains_how_to_configure(self):
        self.assertEqual(paths.apps_roots(), [])
        self.assertEqual(paths.game_log_files(), [])
        self.assertIsNone(paths.card_data_dir())
        self.assertIn("MTGO_WINE_PREFIX", paths.describe_roots())

    def test_apps_root_env_wins(self):
        fake_prefix(self.wrapper / "prefix-arm64")
        with mock.patch.dict(os.environ, {"MTGO_APPS_ROOT": str(self.tmp / "elsewhere")}):
            self.assertEqual(paths.apps_roots(), [self.tmp / "elsewhere"])

    def test_command_line_beats_environment(self):
        apps = fake_prefix(self.tmp / "cli-prefix")
        fake_prefix(self.wrapper / "prefix-arm64")
        paths.configure(wine_prefix=[self.tmp / "cli-prefix"])
        self.assertEqual(paths.apps_roots(), [apps])
        paths.configure(apps_root=self.tmp / "root")
        self.assertEqual(paths.apps_roots(), [self.tmp / "root"])

    def test_prefix_created_later_is_found(self):        # the watcher re-scans every tick
        self.assertEqual(paths.apps_roots(), [])
        apps = fake_prefix(self.wrapper / "prefix-arm64")
        self.assertEqual(paths.apps_roots(), [apps])

    def test_default_search_covers_mtgo_mac_without_a_user_or_arch(self):
        joined = " ".join(paths.DEFAULT_WINE_PREFIXES)
        self.assertIn("MTGO-Mac/prefix-*", joined)
        self.assertNotIn("arm64", joined)
        self.assertNotIn("carl", joined.lower())


class WindowsTest(unittest.TestCase):
    def test_localappdata(self):
        with mock.patch.object(paths.sys, "platform", "win32"), \
             mock.patch.object(paths, "_apps_root_override", None), \
             mock.patch.dict(os.environ, {"LOCALAPPDATA": r"C:\Users\x\AppData\Local"}):
            os.environ.pop("MTGO_APPS_ROOT", None)
            self.assertEqual(paths.apps_roots(), [Path(r"C:\Users\x\AppData\Local") / "Apps" / "2.0"])


if __name__ == "__main__":
    unittest.main()
