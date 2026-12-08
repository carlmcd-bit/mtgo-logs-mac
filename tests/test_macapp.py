"""The Mac menu bar app's menu logic.  Uses the real `rumps` on a Mac that has it,
otherwise a minimal stand-in, so the logic is checked on every platform."""
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

try:
    import rumps                                   # noqa: F401
    FAKE = False
except ImportError:                                # not a Mac, or rumps not installed
    FAKE = True
    rumps = types.ModuleType("rumps")

    class _Item:
        def __init__(self, title, callback=None, key=None):
            self.title, self.callback = title, callback

    class _App:
        def __init__(self, name, title=None, icon=None, template=None, quit_button="Quit"):
            self.name, self.title, self.icon = name, title, icon

    class _Timer:
        def __init__(self, cb, interval):
            self.cb = cb

        def start(self):
            pass

    rumps.App, rumps.MenuItem, rumps.Timer = _App, _Item, _Timer
    rumps.alert = mock.Mock()
    rumps.quit_application = mock.Mock()
    sys.modules["rumps"] = rumps

from mtgo_replay import launcher, macapp, watch       # noqa: E402


class StatusTest(unittest.TestCase):
    def service(self, running=True, error=None, **w):
        s = mock.Mock(running=running, error=error)
        s.watcher = mock.Mock(**{"last_check": None, "mtgo_found": False, "last_generated": None, **w}) if w else None
        return s

    def test_status_lines(self):
        self.assertEqual(macapp.status_lines(self.service(running=False))[0], "Paused")
        self.assertEqual(macapp.status_lines(self.service())[0], "Starting…")
        self.assertIn("Problem", macapp.status_lines(self.service(error="x", last_check=1.0))[0])
        self.assertIn("MTGO not found", macapp.status_lines(self.service(last_check=1.0))[0])
        status, last = macapp.status_lines(self.service(last_check=time.time(), mtgo_found=True,
                                                        last_generated="2026-12-06_vs_Bob"))
        self.assertTrue(status.startswith("Watching · last check "))
        self.assertEqual(last, "Last review: 2026-12-06_vs_Bob")

    def test_menu_bar_icon_is_found(self):
        self.assertIsNotNone(macapp.resource("menubar@2x.png"))


@unittest.skipUnless(FAKE or sys.platform == "darwin", "needs a Mac for the real rumps")
class AppTest(unittest.TestCase):
    def test_pause_resume_and_quit(self):
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(watch.paths, "_apps_root_override", tmp / "none"):
            app = macapp.MenuBarApp(tmp / "out", tmp / "data", interval=0.1)
            app.service.start()
            app.refresh()
            self.assertEqual(app.toggle_item.title, "Pause Watching")
            app.on_toggle(None)
            app.service.stop()
            app.refresh()
            self.assertEqual(app.status_item.title, "Paused")
            self.assertEqual(app.toggle_item.title, "Resume Watching")
            with mock.patch.object(macapp.rumps, "quit_application") as quit_app:
                app.on_quit(None)
                quit_app.assert_called_once()

    def make_reviews(self, out, *names):
        for n in names:
            (out / n).mkdir(parents=True)
            (out / n / ".match").write_text(n)
            (out / n / "game1.json").write_text("{}")

    def test_set_output_directory_moves_reviews_and_is_remembered(self):
        tmp = Path(tempfile.mkdtemp())
        old, new = tmp / "out", tmp / "Dropbox" / "Reviews"
        self.make_reviews(old, "2026-12-01_vs_Bob", "2026-12-02_vs_Eve")
        self.make_reviews(new, "2026-12-02_vs_Eve")              # same name already there: stays put
        with mock.patch.object(watch.paths, "_apps_root_override", tmp / "none"), \
                mock.patch.object(macapp, "choose_folder", return_value=new), \
                mock.patch.object(macapp.rumps, "alert", return_value=1) as alert:
            app = macapp.MenuBarApp(old, tmp / "data", interval=0.1)
            app.service.start()
            app.on_set_output(None)
            self.assertTrue(app.service.running)
            app.service.stop()
        self.assertEqual(alert.call_count, 2)                  # "move them?" and "some were left"
        self.assertEqual(app.out, new.resolve())
        self.assertEqual(app.service.out, new.resolve())
        self.assertEqual(app.library.out, new.resolve())
        self.assertTrue((new / "2026-12-01_vs_Bob" / "game1.json").exists())
        self.assertFalse((old / "2026-12-01_vs_Bob").exists())
        self.assertTrue((old / "2026-12-02_vs_Eve").exists())
        self.assertEqual(launcher.saved_output(tmp / "data"), new.resolve())

    def test_set_output_directory_leave_reviews_or_cancel(self):
        tmp = Path(tempfile.mkdtemp())
        old, new = tmp / "out", tmp / "elsewhere"
        self.make_reviews(old, "2026-12-01_vs_Bob")
        with mock.patch.object(watch.paths, "_apps_root_override", tmp / "none"), \
                mock.patch.object(macapp.rumps, "alert", return_value=0):
            app = macapp.MenuBarApp(old, tmp / "data", interval=0.1)
            with mock.patch.object(macapp, "choose_folder", return_value=None):
                app.on_set_output(None)                         # cancelled: nothing changes
            self.assertEqual(app.out, old)
            self.assertIsNone(launcher.saved_output(tmp / "data"))
            with mock.patch.object(macapp, "choose_folder", return_value=new):
                app.on_set_output(None)                         # paused app stays paused
            self.assertFalse(app.service.running)
        self.assertEqual(app.out, new.resolve())
        self.assertTrue((old / "2026-12-01_vs_Bob").exists())  # "Leave Them"
        self.assertTrue(new.is_dir())


@unittest.skipIf(FAKE, "needs a Mac with rumps (PyObjC)")
class FolderDialogTest(unittest.TestCase):
    def test_folder_dialog_api_is_available(self):
        import AppKit
        panel = AppKit.NSOpenPanel.openPanel()
        for name in ("setCanChooseFiles_", "setCanChooseDirectories_", "setCanCreateDirectories_",
                     "setDirectoryURL_", "runModal", "URLs"):
            self.assertTrue(hasattr(panel, name), name)


class SettingsTest(unittest.TestCase):
    def test_saved_output_round_trip_and_bad_files(self):
        data = Path(tempfile.mkdtemp())
        self.assertIsNone(launcher.saved_output(data))
        (data / "settings.json").write_text("not json")
        self.assertIsNone(launcher.saved_output(data))
        launcher.save_output(data, Path("/Users/x/Reviews"))
        self.assertEqual(launcher.saved_output(data), Path("/Users/x/Reviews"))

    def test_command_line_uses_the_saved_folder_unless_told_otherwise(self):
        from mtgo_replay import __main__ as cli
        data, tmp = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        launcher.save_output(data, tmp / "chosen")
        seen = {}
        with mock.patch("mtgo_replay.macapp.main", lambda out, data, interval: seen.update(out=out)), \
                mock.patch.dict("os.environ", {}, clear=False):
            import os
            os.environ.pop("MTGO_REPLAY_OUT", None)
            cli.main(["--menubar", "--data", str(data)])
            self.assertEqual(seen["out"], tmp / "chosen")
            cli.main(["--menubar", "--data", str(data), "--out", str(tmp / "flag")])
            self.assertEqual(seen["out"], tmp / "flag")
            os.environ["MTGO_REPLAY_OUT"] = str(tmp / "env")
            cli.main(["--menubar", "--data", str(data)])
            self.assertNotEqual(seen["out"], tmp / "chosen")      # MTGO_REPLAY_OUT wins over the saved folder


if __name__ == "__main__":
    unittest.main()
