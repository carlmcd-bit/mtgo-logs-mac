"""The Scryfall lookup brings its own HTTPS certificates when certifi is installed (the Mac app)."""
import ssl
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from mtgo_replay import server


class HttpsContextTest(unittest.TestCase):
    def test_uses_certifi_when_present(self):
        fake = types.ModuleType("certifi")
        fake.where = lambda: "/bundle/cacert.pem"
        with mock.patch.dict(sys.modules, {"certifi": fake}), \
             mock.patch.object(server.ssl, "create_default_context") as ctx:
            server.https_context()
        ctx.assert_called_once_with(cafile="/bundle/cacert.pem")

    def test_falls_back_to_the_system_without_certifi(self):
        with mock.patch.dict(sys.modules, {"certifi": None}):
            self.assertIsInstance(server.https_context(), ssl.SSLContext)

    def test_lookup_failure_is_logged_once_and_not_cached(self):
        import urllib.error
        scry = server.Scryfall(Path(tempfile.mkdtemp()) / "scryfall.json")
        err = urllib.error.URLError(ssl.SSLCertVerificationError("certificate verify failed"))
        with mock.patch.object(server.urllib.request, "urlopen", side_effect=err), \
             self.assertLogs("mtgo_replay.server", "WARNING") as logs:
            self.assertEqual(scry.resolve(["Island"]), {"Island": None})
            scry.resolve(["Swamp"])
        self.assertEqual(len(logs.records), 1)
        self.assertIn("certificate verify failed", logs.output[0])
        self.assertNotIn("Island", scry.cache)              # retried next time


if __name__ == "__main__":
    unittest.main()
