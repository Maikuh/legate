import asyncio
import hashlib
import json
import os
import stat
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import AsyncMock, patch
import main
from main import updater

ZIP = b"release archive"
SHA = hashlib.sha256(ZIP).hexdigest()
FOUND = {"version": "1.10.0", "sha256": SHA, "url": "https://github.com/Maikuh/legate/releases/download/v1.10.0/Legate-1.10.0.zip"}


def release(tag="v1.10.0", digest="sha256:" + SHA):
    return json.dumps({"tag_name": tag, "assets": [
        {"name": "legate-check.py", "digest": "sha256:" + "0" * 64},
        {"name": f"Legate-{tag[1:]}.zip", "digest": digest}]}).encode()


class Release(unittest.TestCase):
    def newer(self, installed, data):
        with patch.object(updater, "fetch", return_value=data):
            return updater.newer(installed)

    def test_versions_compare_as_numbers(self):
        self.assertEqual(self.newer("1.9.0", release()), FOUND)
        for installed in ("1.10.0", "1.11.0", "2.0.0"):
            self.assertIsNone(self.newer(installed, release()))

    def test_a_release_without_a_checksum_or_with_an_odd_tag_is_refused(self):
        for data in (release(digest=None), release(digest="md5:1"), release(tag="v1.10.0/../../x"), release(tag="nightly")):
            with self.assertRaises(ValueError):
                self.newer("1.9.0", data)

    def test_only_a_matching_download_is_kept(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(tempfile, "tempdir", temp):
            with patch.object(updater, "fetch", return_value=ZIP + b"!"), \
                 self.assertRaisesRegex(ValueError, "Nothing was installed"):
                updater.download(FOUND)
            self.assertEqual(os.listdir(temp), [])
            with patch.object(updater, "fetch", return_value=ZIP):
                file = updater.download(FOUND)
            self.assertEqual(file.read_bytes(), ZIP)
            self.assertEqual(stat.S_IMODE(file.parent.stat().st_mode), 0o700)
            updater.discard(file)
            self.assertEqual(os.listdir(temp), [])

    def test_network_errors_say_what_failed(self):
        with patch.object(updater.urllib.request, "urlopen", side_effect=urllib.error.URLError("no route")), \
             self.assertRaisesRegex(OSError, "^Couldn't reach GitHub: no route$"):
            updater.fetch(updater.LATEST)


class Plugin(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.notify = AsyncMock()
        for item in (patch.dict("os.environ", DECKY_PLUGIN_SETTINGS_DIR=str(self.root / "settings")),
                     patch.dict(main.UPDATE, release=None, file=None, retry=False),
                     patch.object(main, "LOCK", asyncio.Lock()), patch.object(main, "SYS", self.root),
                     patch.object(main, "notify", self.notify), patch.object(tempfile, "tempdir", temp.name)):
            item.start()
            self.addCleanup(item.stop)
        self.addCleanup(main.legion_usb.STOPPING.clear)

    async def test_each_version_is_announced_once(self):
        with patch.object(updater, "newer", return_value=FOUND):
            await main.update_check()
            await main.update_check()
        self.notify.assert_awaited_once()
        self.assertEqual(await main.Plugin().update_status(False), "1.10.0")

    async def test_turned_off_never_contacts_github_on_its_own(self):
        main.write_pref("update_check", False)
        with patch.object(updater, "newer") as newer:
            await main.update_check()
            self.assertEqual(await main.Plugin().update_status(False), "")
            newer.assert_not_called()
            newer.return_value = FOUND
            self.assertEqual(await main.Plugin().update_status(True), "1.10.0")

    async def test_a_failed_check_is_retried_sooner(self):
        with patch.object(updater, "newer", side_effect=OSError("offline")), self.assertRaises(OSError):
            await main.update_check()
        self.assertTrue(main.UPDATE["retry"])
        with patch.object(updater, "newer", return_value=None):
            await main.update_check()
        self.assertFalse(main.UPDATE["retry"])

    async def test_the_download_lasts_until_unload(self):
        plugin = main.Plugin()
        with self.assertLogs(main.LOG, "ERROR"), self.assertRaisesRegex(ValueError, "No newer version"):
            await plugin.download_update()
        main.UPDATE["release"] = FOUND
        with patch.object(updater, "fetch", return_value=ZIP):
            first = await plugin.download_update()
            second = await plugin.download_update()
        self.assertEqual((second["version"], second["sha256"]), ("1.10.0", SHA))
        file = Path(second["artifact"].removeprefix("file://"))
        self.assertFalse(Path(first["artifact"].removeprefix("file://")).exists())
        self.assertEqual(file.read_bytes(), ZIP)
        await plugin._unload()
        self.assertFalse(file.parent.exists())
