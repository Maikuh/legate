import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("legate_package", Path(__file__).resolve().parent.parent / "scripts/package.py")
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


class StaleBundle(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name, text in (("package.json", "{}"), ("plugin.json", '{"name": "Legate"}'), ("src/index.tsx", ""),
                           ("dist/index.js", 'var version = "1.2.3";')):
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text(text)
            os.utime(self.root / name, (1000, 1000))
        root = patch.object(package, "PLUGIN", self.root)
        root.start()
        self.addCleanup(root.stop)

    def test_a_current_bundle_passes(self):
        package.check("1.2.3", "v1.2.3")

    def test_other_versions_tags_and_later_edits_are_refused(self):
        for version, tag in (("1.2.4", None), ("1.2.3", "v1.2.4")):
            with self.assertRaises(SystemExit):
                package.check(version, tag)
        os.utime(self.root / "src/index.tsx", (2000, 2000))
        with self.assertRaisesRegex(SystemExit, "index.tsx changed after"):
            package.check("1.2.3", None)
