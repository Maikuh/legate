import asyncio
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
        self.assertEqual(rows["auto_sleep"]["options"], main.SLEEP_MINUTES)
        self.assertEqual(rows["versions"]["value"], "MCU 260422a · Left 260310a")
        main.write("left_handle/imu_enabled", "false")
        self.assertEqual(gyro.read_text(), "false\n")
        main.write("auto_sleep", "15")
        self.assertEqual((left.read_text(), right.read_text()), ("15\n", "15\n"))
        main.write("auto_sleep", "0")
        self.assertEqual((left.read_text(), right.read_text()), ("0\n", "0\n"))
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
            self.assertTrue(rows["power_light"]["unavailable"], "a failed read is shown, not hidden")
            main.update("charge_limit", "false")
            set_limit.assert_called_once_with(main.SYS, False)
            with self.assertRaises(ValueError):
                main.update("charge_limit", "maybe")

    def test_a_change_reads_only_the_rows_it_affects(self):
        root = "bus/hid/drivers/hid-lenovo-go/0003:17EF:61EB.0001/"
        led = "class/leds/go:rgb:joystick_rings/"
        for name, value in ((root+"rumble_intensity", "low"), (root+"touchpad/enabled", "true"), (led+"effect", "breathe"),
                            (led+"speed", "20"), (led+"brightness", "50"), (led+"multi_index", "red green blue"),
                            (led+"max_brightness", "100"), (led+"multi_intensity", "0 0 0")):
            self.file(name, value)
        opened = []
        read = Path.read_text
        def spy(path, *args, **kwargs):
            opened.append(path.name)
            return read(path, *args, **kwargs)
        with patch.object(Path, "read_text", spy):
            result = main.change_setting("rumble_intensity", "high")
        self.assertEqual([(r["id"], r["value"]) for r in result["rows"]], [("rumble_intensity", "high")])
        self.assertEqual(set(opened), {"rumble_intensity"}, "no other control is queried")
        self.assertEqual({r["id"] for r in main.change_setting("color", "Red")["rows"]}, {"color", "color_rgb"})
        self.assertEqual({r["id"] for r in main.change_setting("effect", "rainbow")["rows"]},
                         {"effect", "speed", "brightness", "color", "color_rgb"})
        self.assertEqual([r["id"] for r in main.change_setting("speed", "40")["rows"]], ["speed"])
        self.assertIsNone(main.rows_after("controller_os"), "a rebind can change anything")

    def test_firmware_default_can_be_forgotten(self):
        other_tool = [10] * 10
        firmware = [5, 5, 5, 10, 30, 55, 70, 85, 100, 115]
        with patch.dict(main.os.environ, {"DECKY_PLUGIN_SETTINGS_DIR": str(self.root / "settings")}):
            main.write_pref("fan_original", other_tool)
            self.assertEqual(main.change_setting("fan_original", "forget"), {"message": "", "rows": []})
            with patch.object(main.fan, "current", return_value=tuple(firmware)):
                self.assertEqual(main.fan_table(None, [])["original"], firmware)
            with self.assertRaises(ValueError):
                main.update("fan_original", "1 2 3")

    def test_kernel_profile_blocks_acpi_switch(self):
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
            self.assertEqual(main.read_prefs(), {"auto_load": False, "fan_restore": False, "ring_restore": True, "ring_sync": False, "light_controls": False, "fan_original": [], "fan_saved": [], "fan_custom": [], "boost_slow": 0, "boost_fast": 0, "update_check": True, "update_seen": "", "wheel_click": "Off"})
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

    def test_fan_custom_survives_presets_and_reset(self):
        firmware=[5,5,5,10,30,55,70,85,100,115]
        mine=[44,48,48,55,60,71,79,87,87,87]
        with patch.dict(main.os.environ, {"DECKY_PLUGIN_SETTINGS_DIR": str(self.root / "settings")}), \
             patch.object(main.fan, "current", return_value=tuple(firmware)), patch.object(main.fan, "apply"):
            self.assertEqual(main.fan_table(None, [])["custom"], [])
            main.fan_table(list(main.fan.DEFAULT), firmware)
            self.assertEqual(main.read_prefs()["fan_custom"], [], "a preset is not My curve")
            self.assertEqual(main.fan_table(mine, firmware)["custom"], mine)
            main.fan_table(list(main.fan.PRESETS["Maximum"]), mine)
            main.fan_table(firmware, list(main.fan.PRESETS["Maximum"]))
            self.assertEqual(main.fan_table(None, [])["custom"], mine, "kept through presets and reset")
            main.write_pref("fan_custom", [1,2,3])
            self.assertEqual(main.fan_table(None, [])["custom"], [], "an invalid record is hidden")

    def test_restore_step(self):
        firmware=[5,5,5,10,30,55,70,85,100,115]
        saved=list(main.fan.DEFAULT)
        table={"now": list(firmware)}
        writes=[]
        def apply(points, expected, original):
            writes.append((list(points), list(expected), list(original)))
            table["now"]=list(points)
        def step(profile="Custom", full=False):
            with patch.object(main.fan, "thermal", return_value=profile), \
                 patch.object(main.power, "full_speed", return_value=full), \
                 patch.object(main.fan, "current", side_effect=lambda: tuple(table["now"])), \
                 patch.object(main.fan, "apply", side_effect=apply):
                main.restore_step()
            return main.RESTORE["note"]
        with patch.dict(main.os.environ, {"DECKY_PLUGIN_SETTINGS_DIR": str(self.root / "settings")}), \
             patch.dict(main.RESTORE, {"restored": False, "blocked": False, "note": ""}):
            main.write_pref("fan_original", firmware)
            self.assertEqual(step(), "", "toggle off: nothing to do")
            main.update("pref/fan_restore", "true")
            self.assertIn("Nothing to restore yet", step(), "toggle on without a saved curve says so")
            main.write_pref("fan_saved", saved)
            self.assertIn("when Custom is selected", step(profile="Balanced"))
            self.assertIn("when Full fan speed is off", step(full=True))
            self.assertEqual(writes, [])
            self.assertEqual(step(), "Restored your saved fan curve.")
            self.assertEqual(writes[-1], (saved, firmware, firmware))
            step()
            self.assertEqual(len(writes), 1, "no rewrite while the curve is in place")
            table["now"]=list(firmware)
            self.assertIn("Re-applied", step(), "firmware reset after boot or sleep is undone")
            self.assertEqual(len(writes), 2)
            table["now"]=list(main.fan.PRESETS["Maximum"])
            self.assertIn("changed outside Legate", step(), "another tool's curve is left alone")
            self.assertEqual(len(writes), 2)

    def test_restore_failure_stops_until_toggled(self):
        firmware=[5,5,5,10,30,55,70,85,100,115]
        with patch.dict(main.os.environ, {"DECKY_PLUGIN_SETTINGS_DIR": str(self.root / "settings")}), \
             patch.dict(main.RESTORE, {"restored": False, "blocked": False, "note": ""}):
            main.write_pref("fan_original", firmware)
            main.write_pref("fan_saved", list(main.fan.DEFAULT))
            main.update("pref/fan_restore", "true")
            with patch.object(main.fan, "thermal", return_value="Custom"), \
                 patch.object(main.power, "full_speed", return_value=False), \
                 patch.object(main.fan, "current", return_value=tuple(firmware)), \
                 patch.object(main.fan, "apply", side_effect=OSError("Fan readback did not match")):
                main.restore_step()
            self.assertTrue(main.RESTORE["blocked"])
            self.assertIn("Couldn't restore", main.RESTORE["note"])
            main.update("pref/fan_restore", "true")
            self.assertFalse(main.RESTORE["blocked"])

    def test_restore_toasts_wait_for_the_frontend(self):
        emitted = []
        class Decky:
            async def emit(self, event, *args):
                emitted.append((event, *args))
        with patch.dict(main.TOASTS, {"ready": False, "queue": [], "last_id": 0}), patch.object(main, "decky", Decky()):
            for n in range(5):
                asyncio.run(main.notify(f"toast {n}"))
            self.assertEqual(emitted, [], "nothing is emitted before the frontend loads")
            self.assertEqual(asyncio.run(main.Plugin().frontend_ready()), ["toast 2", "toast 3", "toast 4"])
            self.assertEqual(main.TOASTS["queue"], [])
            asyncio.run(main.notify("Restored your saved fan curve."))
            self.assertEqual(emitted, [("toast", 6, "Restored your saved fan curve.")])
            asyncio.run(main.Plugin().toast_shown(6))
            self.assertEqual(main.TOASTS["queue"], [])
            asyncio.run(main.notify("lost while Steam restarted"))
            self.assertEqual(asyncio.run(main.Plugin().frontend_ready()), ["lost while Steam restarted"])

    def test_restore_step_raises_a_toast_only_for_writes(self):
        firmware=[5,5,5,10,30,55,70,85,100,115]
        with patch.dict(main.os.environ, {"DECKY_PLUGIN_SETTINGS_DIR": str(self.root / "settings")}), \
             patch.dict(main.RESTORE, {"restored": False, "blocked": False, "note": "", "toast": ""}):
            main.write_pref("fan_original", firmware)
            main.write_pref("fan_saved", list(main.fan.DEFAULT))
            main.update("pref/fan_restore", "true")
            with patch.object(main.fan, "thermal", return_value="Balanced"):
                main.restore_step()
            self.assertEqual(main.RESTORE["toast"], "", "waiting is shown in the panel only")
            with patch.object(main.fan, "thermal", return_value="Custom"), \
                 patch.object(main.power, "full_speed", return_value=False), \
                 patch.object(main.fan, "current", return_value=tuple(firmware)), \
                 patch.object(main.fan, "apply"):
                main.restore_step()
            self.assertEqual(main.RESTORE["toast"], "Restored your saved fan curve.")

    def test_legion_space_curve_is_never_taken_as_firmware_default(self):
        firmware=(5,5,5,10,30,55,70,85,100,115)
        with patch.dict(main.os.environ, {"DECKY_PLUGIN_SETTINGS_DIR": str(self.root / "settings")}), \
             patch.object(main.fan, "apply"):
            with patch.object(main.fan, "current", return_value=main.fan.DEFAULT):
                self.assertEqual(main.fan_table(None, [])["original"], [], "a written curve is not the firmware's")
                main.fan_table(list(main.fan.DEFAULT), list(main.fan.DEFAULT))
            self.assertEqual(main.read_prefs()["fan_saved"], list(main.fan.DEFAULT), "so it is restorable")
            main.write_pref("fan_original", list(main.fan.DEFAULT))
            with patch.object(main.fan, "current", return_value=firmware):
                self.assertEqual(main.fan_table(None, [])["original"], list(firmware), "a bad record is replaced")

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




class Rings(unittest.TestCase):
    """The LED file stands in for the driver cache; `hardware` is what the controller holds."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        override = patch.object(main, "SYS", self.root)
        override.start()
        self.addCleanup(override.stop)
        self.led = self.root / main.RING_LED / "brightness"
        self.driver = self.root / main.RING_LED / "device/driver"
        self.hardware = 0
        self.queries = 0
        self.lands = True
        self.keeper = main.RingKeeper(query=self.query, fade=self.fade)

    def query(self):
        self.queries += 1
        self.set(self.hardware)

    def fade(self, path, target):
        path.write_text(f"{target}\n")
        if self.lands:
            self.hardware = target

    def set(self, value, bound=True):
        if value is None:
            self.led.unlink(missing_ok=True)
            if self.driver.exists():
                self.driver.rmdir()
            return
        self.led.parent.mkdir(parents=True, exist_ok=True)
        self.led.write_text(f"{value}\n")
        if bound:
            self.driver.mkdir(parents=True, exist_ok=True)
        elif self.driver.exists():
            self.driver.rmdir()

    def step(self, now, asleep=30.0, enabled=True):
        return self.keeper.step(now, asleep, enabled)

    def lit_then_sleep(self, value=50, fade=True):
        self.set(value)
        self.hardware = value
        self.step(-1.0, 0.0)
        self.step(0.0, 0.0)
        if fade:
            self.set(5)
            self.step(1.0, 0.0)
            self.set(0)
            self.hardware = 0
            self.step(1.5, 0.0)

    def reconnect(self, now, probe=0.0, asleep=30.0):
        """Wake: the controller drops off USB and comes back at 0; the driver link follows once probe returns."""
        self.set(None)
        self.assertIsNone(self.step(now, asleep))
        self.hardware = 0
        if probe:
            self.set(0, bound=False)
            self.assertIsNone(self.step(now + .2, asleep))
            self.assertIsNone(self.step(now + .2 + probe, asleep), "no calls before probe returns")
        self.set(0)
        self.assertIsNone(self.step(now + .2 + probe + .2, asleep))
        return now + .2 + probe + .2

    def test_restores_soon_after_the_driver_is_ready(self):
        self.lit_then_sleep(70)
        ready = self.reconnect(2.0, probe=.4)
        self.assertIsNone(self.step(ready + .2), "leaves the driver time for its own setup")
        self.assertEqual(self.step(ready + main.RING_READY), 70)
        self.assertEqual(self.led.read_text(), "70\n")
        self.assertIsNone(self.step(ready + main.RING_READY + .2))
        self.assertIsNone(self.step(ready + main.RING_READY + main.RING_CHECK))
        self.assertEqual(self.queries, 2, "asked the controller before writing and after")
        self.assertFalse(self.keeper.restoring(ready + 5))

    def test_waits_out_a_lingering_led_after_wake(self):
        self.lit_then_sleep(50)
        self.assertIsNone(self.step(2.0))
        self.assertIsNone(self.step(2.2), "the old LED may vanish any moment")
        self.assertEqual(self.queries, 0)
        self.assertEqual(self.step(2.0 + main.RING_RESUME_GRACE + main.RING_READY), 50, "no reconnect came")

    def test_fade_in_rises_to_the_target(self):
        writes = []
        path = type("P", (), {"write_text": lambda self, text: writes.append(int(text))})()
        with patch.object(main.time, "sleep"):
            main.ring_fade(path, 50)
        self.assertEqual(writes[-1], 50)
        self.assertEqual(writes, sorted(writes))
        self.assertGreater(writes[0], 0)
        self.assertEqual(len(writes), main.RING_FADE_STEPS)

    def test_a_brightness_set_seconds_before_sleep_is_used(self):
        self.set(50)
        self.step(-3.0, 0.0)
        self.step(-2.0, 0.0)
        self.set(70)
        self.keeper.remember(70)
        self.step(-1.5, 0.0)
        self.set(5)
        self.step(-1.0, 0.0)
        self.set(0)
        self.step(-0.5, 0.0)
        ready = self.reconnect(2.0)
        self.assertEqual(self.step(ready + main.RING_READY), 70)

    def test_fade_steps_are_not_remembered(self):
        self.lit_then_sleep(50)
        self.assertEqual(self.keeper.lit, 50)

    def test_restores_when_the_clock_ran_during_sleep(self):
        self.lit_then_sleep(80)
        ready = self.reconnect(35.0)
        self.assertEqual(self.step(ready + main.RING_READY), 80)

    def test_a_missed_end_of_fade_still_counts(self):
        self.lit_then_sleep(60, fade=False)
        ready = self.reconnect(2.0)
        self.assertEqual(self.step(ready + main.RING_READY), 60)

    def test_retries_while_writes_do_not_land(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0) + main.RING_READY
        self.lands = False
        self.assertEqual(self.step(ready), 50)
        self.assertEqual(self.led.read_text(), "50\n", "the cache shows the write even though it was lost")
        self.assertIsNone(self.step(ready + .2))
        self.assertEqual(self.step(ready + main.RING_CHECK), 50)
        self.assertEqual(self.step(ready + 2 * main.RING_CHECK), 50)
        with self.assertLogs(main.LOG, "WARNING"):
            self.assertIsNone(self.step(ready + 3 * main.RING_CHECK), "gives up after three attempts")
        queries = self.queries
        self.assertIsNone(self.step(ready + 4 * main.RING_CHECK))
        self.assertEqual(self.queries, queries, "leaves the controller alone afterwards")

    def test_a_failed_query_is_retried(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0) + main.RING_READY
        with patch.object(self.keeper, "query", side_effect=OSError(110, "timed out")):
            self.assertIsNone(self.step(ready))
        self.assertEqual(self.step(ready + .2), 50)

    def test_a_cache_that_says_lit_is_checked_against_the_controller(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0)
        self.set(50)
        self.assertEqual(self.step(ready + main.RING_READY), 50, "Steam's lost restore only changed the cache")

    def test_a_second_drop_after_the_restore_is_restored_too(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0) + main.RING_READY
        self.assertEqual(self.step(ready), 50)
        self.assertIsNone(self.step(ready + main.RING_CHECK), "confirmed lit")
        again = self.reconnect(ready + main.RING_CHECK + .5)
        self.assertEqual(self.step(again + main.RING_READY), 50)

    def test_a_drop_during_the_fade_does_not_leave_rings_dim(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0) + main.RING_READY
        with patch.object(self.keeper, "fade", side_effect=OSError(19, "No such device")), self.assertRaises(OSError):
            self.step(ready)
        again = self.reconnect(ready + .2)
        self.hardware = main.ring_levels(50)[0]
        self.assertEqual(self.step(again + main.RING_READY), 50)

    def test_sleeping_again_before_the_restore_still_restores(self):
        self.lit_then_sleep(50)
        self.set(None)
        self.assertIsNone(self.step(2.0))
        self.assertIsNone(self.step(2.0 + main.RING_WAIT + 1, asleep=60.0))
        ready = self.reconnect(2.0 + main.RING_WAIT + 2, asleep=60.0)
        self.assertEqual(self.step(ready + main.RING_READY, asleep=60.0), 50)

    def test_a_failed_restore_is_tried_again_after_the_next_sleep(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0) + main.RING_READY
        self.lands = False
        for attempt in range(main.RING_ATTEMPTS + 1):
            self.step(ready + attempt * main.RING_CHECK)
        self.lands = True
        for now in range(100, 130):
            self.assertIsNone(self.step(float(now)))
        again = self.reconnect(131.0, asleep=60.0)
        self.assertEqual(self.step(again + main.RING_READY, asleep=60.0), 50)

    def test_zero_chosen_after_wake_is_left_alone(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0) + main.RING_READY
        self.step(ready)
        self.step(ready + main.RING_CHECK)
        self.set(0)
        self.hardware = 0
        for tick in range(2, 6):
            self.assertIsNone(self.step(ready + tick * main.RING_CHECK))
        again = self.reconnect(ready + 7 * main.RING_CHECK)
        self.assertIsNone(self.step(again + main.RING_READY))
        self.assertEqual(self.hardware, 0)

    def test_a_brightness_changed_after_wake_survives_a_second_drop(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0) + main.RING_READY
        self.step(ready)
        self.step(ready + main.RING_CHECK)
        self.set(30)
        self.hardware = 30
        self.step(ready + 2 * main.RING_CHECK)
        self.step(ready + 3 * main.RING_CHECK)
        again = self.reconnect(ready + 4 * main.RING_CHECK)
        self.assertEqual(self.step(again + main.RING_READY), 30)

    def test_leaves_a_steam_restore_alone(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0)
        self.set(40)
        self.hardware = 40
        self.assertIsNone(self.step(ready + main.RING_READY))
        self.assertEqual(self.led.read_text(), "40\n")

    def test_a_long_chosen_zero_is_left_alone(self):
        self.lit_then_sleep(50)
        for now in range(2, 40):
            self.step(float(now), 0.0)
        ready = self.reconnect(41.0)
        self.assertIsNone(self.step(ready + 5))
        self.assertEqual(self.queries, 0)

    def test_disabled_does_nothing(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0)
        self.assertIsNone(self.step(ready + main.RING_READY, enabled=False))
        self.assertEqual(self.led.read_text(), "0\n")

    def test_window_expires(self):
        self.lit_then_sleep(50)
        self.set(None)
        self.step(2.0)
        self.set(0)
        self.assertIsNone(self.step(2.0 + main.RING_WAIT + 1))
        self.assertIsNone(self.step(2.0 + main.RING_WAIT + 5))

    def test_a_level_from_the_fade_can_still_be_chosen_later(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0) + main.RING_READY
        self.step(ready)
        self.step(ready + main.RING_CHECK)
        level = main.ring_levels(50)[-3]
        self.set(level)
        self.step(ready + 2 * main.RING_CHECK)
        self.step(ready + 3 * main.RING_CHECK)
        self.assertEqual(self.keeper.lit, level)

    def test_zero_chosen_in_legate_cancels_a_pending_restore(self):
        self.lit_then_sleep(50)
        ready = self.reconnect(2.0)
        self.keeper.choose(0)
        self.assertIsNone(self.step(ready + main.RING_READY))

    def test_legate_brightness_writes_are_remembered(self):
        root = "class/leds/go:rgb:joystick_rings/"
        for name, value in (("brightness", "50"), ("max_brightness", "100"), ("multi_index", "red green blue"),
                            ("multi_intensity", "0 100 0"), ("multi_max_intensity", "100 100 100")):
            (self.root / root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / root / name).write_text(value)
        with patch.object(main, "RINGS", self.keeper):
            main.write("brightness", "80")
        self.assertEqual(self.keeper.lit, 80)


class Sync(unittest.TestCase):
    """The LED files stand in for the driver cache; `hardware` is the (brightness, colour) the controller holds."""

    BLUE, WHITE, RED = "0 24 100", "100 100 100", "100 0 0"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.keeper = main.RingKeeper()
        for item in (patch.object(main, "SYS", self.root), patch.object(main, "RINGS", self.keeper),
                     patch.dict("os.environ", DECKY_PLUGIN_SETTINGS_DIR=str(self.root / "settings"))):
            item.start()
            self.addCleanup(item.stop)
        self.led = self.root / main.RING_LED
        (self.led / "device/driver").mkdir(parents=True)
        self.file("multi_max_intensity", "100 100 100")
        self.file("multi_index", "red green blue")
        self.light(50, "0 100 0")
        self.sync = main.RingSync(query=self.query)

    def file(self, name, value):
        (self.led / name).write_text(value + "\n")

    def light(self, brightness, color):
        self.hardware = (brightness, color)
        self.file("brightness", str(brightness))
        self.file("multi_intensity", color)

    def query(self):
        """A colour write lands with the cached brightness, and a read refreshes the cache."""
        color = (self.led / "multi_intensity").read_text().strip()
        if color != self.hardware[1]:
            self.hardware = (int((self.led / "brightness").read_text()), color)
        self.light(*self.hardware)

    def color(self):
        return (self.led / "multi_intensity").read_text().strip()

    def test_follows_the_profile(self):
        self.assertIsNone(self.sync.step(0.0, "Quiet"), "waits for a settled reading")
        self.assertEqual(self.sync.step(1.0, "Quiet"), "Quiet")
        self.assertEqual(self.color(), self.BLUE)
        self.assertIsNone(self.sync.step(2.0, "Quiet"), "one write per change")
        self.assertEqual(self.sync.step(3.0, "Balanced"), "Balanced")
        self.assertEqual(self.color(), self.WHITE)
        self.assertEqual(self.sync.step(4.0, "Performance"), "Performance")
        self.assertEqual(self.hardware, (50, self.RED), "brightness is kept")

    def test_every_profile_has_its_own_color(self):
        self.assertEqual(set(main.PROFILE_COLORS), set(main.fan.MODES.values()))
        self.assertEqual(len(set(main.PROFILE_COLORS.values())), 4)

    def test_waits_out_a_fade_and_leaves_dark_rings_alone(self):
        for now, brightness in enumerate((50, 19, 5, 0, 0, 0)):
            self.light(brightness, "0 100 0")
            self.assertIsNone(self.sync.step(float(now), "Quiet"))
        self.light(50, "0 100 0")
        self.assertIsNone(self.sync.step(6.0, "Quiet"))
        self.assertEqual(self.sync.step(7.0, "Quiet"), "Quiet")

    def test_does_not_write_a_stale_brightness(self):
        self.file("brightness", "50")
        self.hardware = (0, "0 100 0")
        self.sync.step(0.0, "Quiet")
        self.assertIsNone(self.sync.step(1.0, "Quiet"))
        self.assertEqual(self.hardware, (0, "0 100 0"))

    def test_waits_for_the_restore_after_wake(self):
        self.sync.step(0.0, "Quiet")
        self.keeper.pending, self.keeper.resumed_until = True, 10.0
        self.assertIsNone(self.sync.step(1.0, "Quiet"))
        self.keeper.pending = False
        self.assertIsNone(self.sync.step(2.0, "Quiet"))
        self.assertEqual(self.sync.step(3.0, "Quiet"), "Quiet")

    def test_no_calls_without_a_bound_driver_or_known_profile(self):
        for now in range(3):
            self.assertIsNone(self.sync.step(float(now), "max-power"))
            self.assertIsNone(self.sync.step(float(now), None))
        (self.led / "device/driver").rmdir()
        for now in range(3, 6):
            self.assertIsNone(self.sync.step(float(now), "Quiet"))
        self.assertEqual(self.color(), "0 100 0")

    def test_replaces_the_color_steam_applies_at_start(self):
        self.sync.step(0.0, "Quiet")
        self.sync.step(1.0, "Quiet")
        self.light(19, self.RED)
        self.assertIsNone(self.sync.step(2.0, "Quiet"))
        self.assertEqual(self.sync.step(3.0, "Quiet"), "Quiet")
        self.assertEqual(self.hardware, (19, self.BLUE))

    def test_gives_way_to_a_program_that_keeps_changing_the_color(self):
        self.sync.step(0.0, "Quiet")
        written = 0
        with self.assertLogs(main.LOG, "WARNING") as logs:
            for now in range(1, 40):
                if self.sync.step(float(now), "Quiet"):
                    written += 1
                    self.light(50, "0 100 0")
        self.assertEqual(written, main.SYNC_WRITES)
        self.assertEqual(len(logs.output), 1)
        self.assertEqual(self.sync.step(41.0, "Balanced"), "Balanced", "a new profile starts over")

    def test_profile_comes_from_the_firmware(self):
        handler = self.root / "class/platform-profile/platform-profile-0"
        handler.mkdir(parents=True)
        (handler / "name").write_text("lenovo-wmi-gamezone\n")
        (handler / "profile").write_text("low-power\n")
        (self.root / "firmware/acpi").mkdir(parents=True)
        (self.root / "firmware/acpi/platform_profile").write_text("custom\n")
        self.assertEqual(main.light_profile(), "Quiet", "the legacy file reads custom when handlers disagree")
        (handler / "name").write_text("amd-pmf\n")
        with patch.object(main.fan, "available", return_value=True), \
             patch.object(main.fan, "thermal", return_value="Performance"):
            self.assertEqual(main.light_profile(), "Performance")

    def test_turning_it_on_picks_an_effect_that_shows_the_color(self):
        self.file("effect", "rainbow")
        self.file("effect_index", "monocolor breathe chroma rainbow")
        result = main.change_setting("pref/ring_sync", "true")
        self.assertEqual((self.led / "effect").read_text().strip(), "monocolor")
        rows = {row["id"]: row["value"] for row in result["rows"]}
        self.assertEqual((rows["pref/ring_sync"], rows["effect"]), ("true", "monocolor"))
        self.file("effect", "breathe")
        main.change_setting("pref/ring_sync", "true")
        self.assertEqual((self.led / "effect").read_text().strip(), "breathe")


class SyncLoop(unittest.IsolatedAsyncioTestCase):
    async def test_does_nothing_while_off(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", DECKY_PLUGIN_SETTINGS_DIR=folder), \
             patch.object(main, "LOCK", asyncio.Lock()), patch.object(main, "sync_step") as step:
            await main.sync_check()
            step.assert_not_called()
            main.write_pref("ring_sync", True)
            await main.sync_check()
            step.assert_called_once_with()
