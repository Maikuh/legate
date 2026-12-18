import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import main


class Offline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        override = patch.object(main, "SYS", self.root)
        override.start()
        self.addCleanup(override.stop)

    def file(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def test_missing(self):
        self.assertEqual(main.snapshot(), [])
        with self.assertRaises(ValueError):
            main.write("../../etc", "bad")

    def test_rumble(self):
        root = "bus/hid/drivers/hid-lenovo-go/0003:17EF:61EB.0001/"
        path = self.file(root+"rumble_intensity", "medium")
        self.file(root+"rumble_intensity_index", "medium high")
        with self.assertRaises(ValueError):
            main.write("rumble_intensity", "low")
        main.write("rumble_intensity", "high")
        self.assertEqual(path.read_text(), "high\n")

    def test_gyro_sleep_and_versions(self):
        root = "bus/hid/drivers/hid-lenovo-go/0003:17EF:61EB.0001/"
        gyro = self.file(root+"left_handle/imu_enabled", "true")
        self.file(root+"left_handle/imu_enabled_index", "true false")
        left = self.file(root+"left_handle/auto_sleep_time", "0")
        right = self.file(root+"right_handle/auto_sleep_time", "0")
        self.file(root+"firmware_version", "260422a")
        self.file(root+"left_handle/firmware_version", "260310a")
        self.file(root+"right_handle/firmware_version", "0")
        rows = {r["id"]: r for r in main.snapshot()}
        self.assertEqual(rows["left_handle/imu_enabled"]["label"], "Left gyro")
        self.file(root+"right_handle/imu_enabled", "true")
        self.file(root+"right_handle/imu_enabled_index", "true false")
        self.assertNotIn("right_handle/imu_enabled", {r["id"] for r in main.snapshot()}, "driver aliases it to bypass")
        self.assertEqual(rows["auto_sleep"]["options"], main.SLEEP_MINUTES+["0"])
        self.assertEqual(rows["versions"]["value"], "MCU 260422a · Left 260310a")
        main.write("left_handle/imu_enabled", "false")
        self.assertEqual(gyro.read_text(), "false\n")
        main.write("auto_sleep", "15")
        self.assertEqual((left.read_text(), right.read_text()), ("15\n", "15\n"))
        with self.assertRaises(ValueError):
            main.write("auto_sleep", "7")

    def test_sleep_needs_both_sides(self):
        self.file("bus/hid/drivers/hid-lenovo-go/0003:17EF:61EB.0001/left_handle/auto_sleep_time", "10")
        self.assertNotIn("auto_sleep", {r["id"] for r in main.snapshot()})

    def test_color(self):
        root = "class/leds/go_s:rgb:joystick_rings/"
        self.file(root+"multi_index","red green blue")
        self.file(root+"max_brightness","100")
        path = self.file(root+"multi_intensity","0 0 0")
        main.write("color","Ice")
        self.assertEqual(path.read_text(),"0 71 100\n")
        self.assertEqual(main.snapshot()[0]["value"],"Ice")

    def test_power_rows_and_routing(self):
        with patch.object(main.power, "charge_limit", return_value=True), \
             patch.object(main.power, "power_light", side_effect=OSError("no acpi")), \
             patch.object(main.power, "set_charge_limit") as set_limit:
            rows = {r["id"]: r for r in main.extra()}
            self.assertEqual(rows["charge_limit"]["value"], "true")
            self.assertEqual(rows["charge_limit"]["section"], "Power")
            self.assertNotIn("power_light", rows)
            main.update("charge_limit", "false")
            set_limit.assert_called_once_with(main.SYS, False)
            with self.assertRaises(ValueError):
                main.update("charge_limit", "maybe")

    def test_kernel_profile_blocks_acpi_switch(self):
        import asyncio
        self.assertIsNone(main.kernel_profile())
        self.file("firmware/acpi/platform_profile", "custom\n")
        self.assertEqual(main.kernel_profile(), "Custom")
        self.file("firmware/acpi/platform_profile", "low-power\n")
        self.assertEqual(main.kernel_profile(), "Quiet")

        with patch.object(main.fan, "available", return_value=True), \
             patch.object(main.fan, "thermal", return_value="Balanced") as thermal:
            with self.assertRaises(ValueError):
                asyncio.run(main.Plugin().thermal("Performance", "Quiet"))
            thermal.assert_not_called()
            self.assertEqual(asyncio.run(main.Plugin().thermal(None, "")), "Balanced")

    def test_kernel_profile_prefers_gamezone_over_legacy_aggregate(self):
        self.file("firmware/acpi/platform_profile", "custom\n")
        self.file("class/platform-profile/platform-profile-0/name", "amd-pmf\n")
        self.file("class/platform-profile/platform-profile-0/profile", "balanced\n")
        self.file("class/platform-profile/platform-profile-1/name", "lenovo-wmi-gamezone\n")
        self.file("class/platform-profile/platform-profile-1/profile", "low-power\n")
        self.assertEqual(main.kernel_profile(), "Quiet")

    def test_telemetry_includes_live_kernel_profile(self):
        import asyncio
        with patch.object(main.power, "telemetry", return_value={"profile": "Custom"}):
            self.assertEqual(asyncio.run(main.Plugin().telemetry()), {"profile": "Custom"})
            self.file("firmware/acpi/platform_profile", "balanced\n")
            self.assertEqual(asyncio.run(main.Plugin().telemetry()), {"profile": "Custom", "kernel": "Balanced"})

    def test_input_manager(self):
        self.file("proc/42/comm", "inputplumber\n")
        self.file("proc/7/comm", "bash\n")
        self.assertEqual(main.input_manager(self.root / "proc"), "InputPlumber")
        self.assertIsNone(main.input_manager(self.root / "nothing"))

    def test_auto_load_preference(self):
        with patch.dict(main.os.environ, {"DECKY_PLUGIN_SETTINGS_DIR": str(self.root / "settings")}):
            rows = {r["id"]: r for r in main.extra()}
            self.assertEqual(rows["pref/auto_load"]["value"], "false", "off unless the user turns it on")
            main.update("pref/auto_load", "true")
            self.assertEqual(main.read_prefs()["auto_load"], True)
            self.assertNotIn("pref/fan_original", {r["id"] for r in main.extra()})
            self.assertEqual({r["id"]: r for r in main.extra()}["pref/auto_load"]["value"], "true")
            (self.root / "settings/prefs.json").write_text("{broken")
            self.assertEqual(main.read_prefs(), {"auto_load": False, "fan_restore": False, "fan_original": [], "fan_saved": []})
            with self.assertRaises(ValueError):
                main.update("pref/other", "true")

    def test_fan_original_saved_once(self):
        firmware=(5,5,5,10,30,55,70,85,100,115)
        with patch.dict(main.os.environ, {"DECKY_PLUGIN_SETTINGS_DIR": str(self.root / "settings")}), \
             patch.object(main.fan, "current", return_value=firmware), patch.object(main.fan, "apply") as apply:
            result = main.fan_table(None, [])
            self.assertEqual(result["original"], list(firmware))
            self.assertEqual(result["rpm"], 75)
            main.fan_table(list(main.fan.DEFAULT), list(firmware))
            apply.assert_called_once_with(list(main.fan.DEFAULT), list(firmware), list(firmware))
            with patch.object(main.fan, "current", return_value=main.fan.DEFAULT):
                self.assertEqual(main.fan_table(None, [])["original"], list(firmware), "first reading kept")

    def test_fan_saved_tracks_verified_writes(self):
        firmware=[5,5,5,10,30,55,70,85,100,115]
        with patch.dict(main.os.environ, {"DECKY_PLUGIN_SETTINGS_DIR": str(self.root / "settings")}), \
             patch.object(main.fan, "current", return_value=tuple(firmware)), patch.object(main.fan, "apply"):
            main.fan_table(None, [])
            main.fan_table(list(main.fan.DEFAULT), firmware)
            self.assertEqual(main.read_prefs()["fan_saved"], list(main.fan.DEFAULT))
            main.fan_table(firmware, list(main.fan.DEFAULT))
            self.assertEqual(main.read_prefs()["fan_saved"], [], "firmware default needs no restore")
            with patch.object(main.fan, "apply", side_effect=OSError("mismatch")):
                with self.assertRaises(OSError):
                    main.fan_table(list(main.fan.DEFAULT), firmware)
            self.assertEqual(main.read_prefs()["fan_saved"], [], "failed write is not saved")

    def test_restore_step(self):
        firmware=[5,5,5,10,30,55,70,85,100,115]
        saved=list(main.fan.DEFAULT)
        with patch.dict(main.os.environ, {"DECKY_PLUGIN_SETTINGS_DIR": str(self.root / "settings")}), \
             patch.dict(main.RESTORE, {"pending": True, "note": ""}):
            main.write_pref("fan_original", firmware)
            main.write_pref("fan_saved", saved)
            with patch.object(main.fan, "thermal") as thermal:
                self.assertTrue(main.restore_step(), "toggle off: nothing to do")
                thermal.assert_not_called()
            main.update("pref/fan_restore", "true")
            self.assertTrue(main.RESTORE["pending"])
            with patch.object(main.fan, "thermal", return_value="Balanced"), \
                 patch.object(main.fan, "apply") as apply:
                self.assertFalse(main.restore_step(), "waits for Custom")
                apply.assert_not_called()
                self.assertIn("when Custom is selected", main.RESTORE["note"])
            with patch.object(main.fan, "thermal", return_value="Custom"), \
                 patch.object(main.power, "full_speed", return_value=True), \
                 patch.object(main.fan, "apply") as apply:
                self.assertFalse(main.restore_step(), "waits for full speed off")
                apply.assert_not_called()
            with patch.object(main.fan, "thermal", return_value="Custom"), \
                 patch.object(main.fan, "current", return_value=tuple(firmware)), \
                 patch.object(main.fan, "apply") as apply, \
                 patch.object(main.power, "full_speed", return_value=False):
                self.assertTrue(main.restore_step())
                apply.assert_called_once_with(saved, firmware, firmware)
                self.assertEqual(main.RESTORE["note"], "Restored your saved fan curve.")
            with patch.object(main.fan, "thermal", return_value="Custom"), \
                 patch.object(main.fan, "current", return_value=tuple(saved)), \
                 patch.object(main.power, "full_speed", return_value=False), \
                 patch.object(main.fan, "apply") as apply:
                self.assertTrue(main.restore_step())
                apply.assert_not_called()
            with patch.object(main.fan, "thermal", return_value="Custom"), \
                 patch.object(main.fan, "current", return_value=tuple(firmware)), \
                 patch.object(main.power, "full_speed", return_value=False), \
                 patch.object(main.fan, "apply", side_effect=OSError("Fan readback did not match")):
                self.assertTrue(main.restore_step(), "one attempt per boot, no write loop")
                self.assertIn("Couldn't restore", main.RESTORE["note"])

    def test_right_gyro_bypasses_driver_alias(self):
        root = "bus/hid/drivers/hid-lenovo-go/0003:17EF:61EB.0001/"
        self.file(root+"left_handle/imu_enabled", "true")
        self.file(root+"left_handle/imu_enabled_index", "true false")
        calls = []
        def configure(sys, actions, name, values, expected):
            calls.append((name, values, expected))
            return {"values": ["true"], "token": "01"}
        with patch.object(main.native, "device", return_value=Path("hidraw3")), \
             patch.object(main.native, "configure", side_effect=configure):
            ids = [r["id"] for r in main.snapshot()]
            self.assertEqual(ids[ids.index("left_handle/imu_enabled")+1], "right_gyro")
            main.update("right_gyro", "false")
            self.assertEqual(calls[-1], ("Right gyro", ["false"], "01"))
            with self.assertRaises(ValueError):
                main.update("right_gyro", "maybe")
        with patch.object(main.native, "device", return_value=Path("hidraw3")), \
             patch.object(main.native, "configure", side_effect=TimeoutError("no reply")):
            self.assertNotIn("right_gyro", [r["id"] for r in main.snapshot()], "no USB fallback on refresh")

    def test_custom_color(self):
        root = "class/leds/go:rgb:joystick_rings/"
        self.file(root+"multi_index","red green blue")
        self.file(root+"max_brightness","100")
        path = self.file(root+"multi_intensity","10 20 30")
        rows = {r["id"]: r for r in main.snapshot()}
        self.assertEqual(rows["color"]["value"], "Custom")
        self.assertEqual(rows["color_rgb"]["value"], "26 51 76")
        main.write("color_rgb", "255 128 0")
        self.assertEqual(path.read_text(), "100 50 0\n")
        self.assertEqual(main.write("color", "Custom"), "")
        self.assertEqual(path.read_text(), "100 50 0\n")
        for bad in ("256 0 0", "1 2", "-1 0 0", "a b c"):
            with self.assertRaises(ValueError):
                main.write("color_rgb", bad)

    def test_packets(self):
        self.assertEqual(main.reports("layout","Swapped"),[bytes.fromhex("05066904010201")])
        self.assertEqual([p.hex() for p in main.reports("preset","Pulse")],
                         ["050c7201030200b4ff20200301","050c7201040200b4ff20200301",
                          "05067302030301","05067302040301","05067002030101","05067002040101"])
        self.assertEqual(len(main.reports("preset","Off")),2)

    def test_legacy(self):
        node = self.root/"class/hidraw/hidraw0"
        node.mkdir(parents=True)
        dev = self.root/"0003:17EF:6182.0001"
        dev.mkdir()
        (node/"device").symlink_to(dev)
        self.assertIsNone(main.legacy())
        (dev/"report_descriptor").write_bytes(bytes.fromhex("06a0ff0901a101"))
        self.assertEqual(main.legacy(),node)
