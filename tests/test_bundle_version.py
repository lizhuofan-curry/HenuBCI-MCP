import plistlib
import tempfile
import unittest
from pathlib import Path

from tools import make_desktop
import service


class BundleVersionTest(unittest.TestCase):
    def test_both_generated_apps_match_server(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for demo in (True, False):
                make_desktop.create(root, demo)
            files = list(root.glob("*.app/Contents/Info.plist"))
            self.assertEqual(len(files), 2)
            for path in files:
                info = plistlib.loads(path.read_bytes())
                version = ".".join(service.VERSION.split("-", 1)[0].split(".")[:3])
                self.assertEqual(info["CFBundleShortVersionString"], version)
                self.assertGreater(int(info["CFBundleVersion"].split(".")[0]), 90)
