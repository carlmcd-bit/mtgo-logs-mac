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

from mtgo_replay import macapp, watch       # noqa: E402


class StatusTest(unittest.TestCase):
    def service(self, running=True, error=None, regenerating=False, regen_result=None, **w):
        s = mock.Mock(running=running, error=error, regenerating=regenerating,
                      _regen_requested=False, regen_result=regen_result)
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

    def test_regenerate_status(self):
        self.assertEqual(macapp.status_lines(self.service(regenerating=True, last_check=1.0))[0],
                         "Regenerating reviews…")
        self.assertEqual(macapp.status_lines(self.service(regen_result="Regenerated 3 reviews",
                                                          last_check=1.0))[1], "Regenerated 3 reviews")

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
            with mock.patch.object(macapp.rumps, "alert", return_value=0), \
                 mock.patch.object(app.service, "regenerate") as regen:
                app.on_regenerate(None)                      # Cancel
                regen.assert_not_called()
            with mock.patch.object(macapp.rumps, "alert", return_value=1), \
                 mock.patch.object(app.service, "regenerate") as regen:
                app.on_regenerate(None)                      # Regenerate
                regen.assert_called_once()
            with mock.patch.object(macapp.rumps, "quit_application") as quit_app:
                app.on_quit(None)
                quit_app.assert_called_once()


if __name__ == "__main__":
    unittest.main()
