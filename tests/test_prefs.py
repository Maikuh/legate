import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import main


class Preferences(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "settings"
        self.folder.mkdir()
        env = patch.dict(os.environ, DECKY_PLUGIN_SETTINGS_DIR=str(self.folder))
        env.start()
        self.addCleanup(env.stop)

    def test_valid_json_that_is_not_an_object_counts_as_empty(self):
        for text in ("[]", "null", "3"):
            (self.folder / "prefs.json").write_text(text)
            self.assertEqual(main.read_prefs(), main.PREFS)

    def test_planted_links_are_not_followed(self):
        victim = self.root / "victim"
        victim.write_text("untouched")
        for name in ("prefs.tmp", "prefs.json"):
            (self.folder / name).symlink_to(victim)
        main.write_pref("auto_load", True)
        self.assertEqual(victim.read_text(), "untouched")
        self.assertFalse((self.folder / "prefs.json").is_symlink())
        self.assertTrue(main.read_prefs()["auto_load"])

    def test_a_linked_folder_is_refused(self):
        elsewhere = self.root / "elsewhere"
        self.folder.rename(elsewhere)
        self.folder.symlink_to(elsewhere)
        with self.assertRaises(OSError):
            main.write_pref("auto_load", True)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_a_failed_write_keeps_the_old_file_and_leaves_no_temp(self):
        main.write_pref("auto_load", True)
        with patch.object(main.os, "replace", side_effect=OSError("full")), self.assertRaises(OSError):
            main.write_pref("auto_load", False)
        self.assertTrue(main.read_prefs()["auto_load"])
        self.assertEqual([p.name for p in self.folder.iterdir()], ["prefs.json"])
