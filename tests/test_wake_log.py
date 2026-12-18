import importlib.util
import os
import struct
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("legate_wake_log", Path(__file__).resolve().parent.parent / "tools/legate-wake-log.py")
wake = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wake)


class WakeLog(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sys, self.proc = self.root / "sys", self.root / "proc"
        self.proc.mkdir()
        self.lines = []

    def file(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content) if isinstance(content, bytes) else path.write_text(content)

    def controller(self):
        self.file("sys/bus/usb/devices/1-3/idVendor", "17ef\n")
        self.file("sys/bus/usb/devices/1-3/idProduct", "61eb\n")
        self.file("sys/bus/usb/devices/1-4/idVendor", "046d\n")
        self.file("sys/bus/hid/drivers/hid-lenovo-go/0003:17EF:61EB.0002/uevent", "")
        self.file("sys/devices/usb/0003:17EF:61EB.0002/report_descriptor", bytes.fromhex("06a0ff0901a101850509"))
        (self.sys / "class/hidraw/hidraw3").mkdir(parents=True)
        (self.sys / "class/hidraw/hidraw3/device").symlink_to(self.sys / "devices/usb/0003:17EF:61EB.0002")
        self.file("sys/class/input/event7/device/name", "Generic X-Box pad\n")
        self.file("sys/class/input/event7/device/capabilities/key", "7fff000000000000 0 0 0 0\n")
        self.file("sys/class/input/event2/device/name", "Keyboard\n")
        self.file("sys/class/input/event2/device/capabilities/key", "ffff fffffffffffffffe\n")
        self.file("proc/812/comm", "inputplumber\n")
        self.file("sys/class/leds/go:rgb:joystick_rings/brightness", "80\n")
        self.file("sys/class/leds/go:rgb:joystick_rings/multi_intensity", "36 0 255\n")

    def watcher(self):
        return wake.Watcher(self.lines.append, self.sys, self.proc, self.root / "dev")

    def test_snapshot_finds_controller_and_gamepads_only(self):
        self.controller()
        state = wake.snapshot(self.sys, self.proc)
        self.assertEqual(state["usb"], {"1-3 17ef:61eb"})
        self.assertEqual(state["driver"], {"0003:17EF:61EB.0002"})
        self.assertEqual(state["hidraw"], "hidraw3")
        self.assertEqual(state["gamepads"], {"event7": "Generic X-Box pad"})
        self.assertTrue(state["inputplumber"])
        self.assertEqual(state["led"], "brightness=80 multi_intensity=36 0 255")

    def test_led_change_is_logged(self):
        self.controller()
        watcher = self.watcher()
        self.file("sys/class/leds/go:rgb:joystick_rings/brightness", "0\n")
        watcher.tick(0.0)
        self.assertIn("led brightness=80 multi_intensity=36 0 255 -> brightness=0 multi_intensity=36 0 255", self.lines)

    def test_lighting_reads_only_when_enabled_and_due(self):
        self.controller()
        led = "sys/class/leds/go:rgb:joystick_rings/"
        for name, value in (("enabled", "true"), ("effect", "solid"), ("mode", "custom"), ("profile", "1")):
            self.file(led + name, value + "\n")
        quiet = self.watcher()
        quiet.focus("resume")
        self.assertIsNone(quiet.lighting_at)
        watcher = wake.Watcher(self.lines.append, self.sys, self.proc, self.root / "dev", lighting=True)
        watcher.focus("device change")
        self.assertIsNone(watcher.lighting_at)
        watcher.focus("resume")
        due = watcher.lighting_at
        watcher.tick(due - 1)
        self.assertFalse(any(line.startswith("lighting") for line in self.lines))
        watcher.tick(due)
        self.assertIn("lighting enabled=true effect=solid mode=custom profile=1 speed=error(No such file or directory)", self.lines)
        self.assertIsNone(watcher.lighting_at)

    def test_has_key_reads_most_significant_word_first(self):
        self.assertTrue(wake.has_key("7fff000000000000 0 0 0 0", wake.BTN_SOUTH))
        self.assertFalse(wake.has_key("0 ffffffffffffffff", wake.BTN_SOUTH))
        self.assertFalse(wake.has_key("1", wake.BTN_SOUTH))

    def test_changes_describe_removed_and_added(self):
        old = {"usb": {"1-3 17ef:61eb"}, "hidraw": "hidraw3", "gamepads": {"event7": "pad"}}
        new = {"usb": set(), "hidraw": None, "gamepads": {}}
        self.assertEqual(wake.changes(old, new), ["usb -1-3 17ef:61eb", "hidraw hidraw3 -> None", "gamepads -event7 (pad)"])
        self.assertEqual(wake.changes(new, new), [])

    def test_kmsg_keeps_relevant_lines_only(self):
        self.assertEqual(wake.kmsg_line("6,1234,5123456,-;PM: suspend exit\n SUBSYSTEM=x"), "kernel [5.123] PM: suspend exit")
        self.assertEqual(wake.kmsg_line("6,1,2,-;usb 1-3: USB disconnect, device number 4"), "kernel [0.000] usb 1-3: USB disconnect, device number 4")
        self.assertIsNone(wake.kmsg_line("6,1,2,-;amdgpu: ring test passed"))
        self.assertIsNone(wake.kmsg_line("6,1,4000,-;ACPI: SSDT 0x000000005AFF4000 008416 (v02 LENOVO CB-01)"))
        self.assertIsNone(wake.kmsg_line("6,1,4000,-;PM: hibernation: Registered nosave memory"))
        self.assertIsNone(wake.kmsg_line("6,1,2,-;hid-sensor-hub 0020:1022:0001.000C: hidraw5: SENSOR HUB"))
        self.assertIsNotNone(wake.kmsg_line("3,1,2,-;leds go:rgb:joystick_rings: Failed to write RGB profile: -110"))

    def report(self, watcher, link):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        data = bytearray(64)
        data[:2] = wake.GAMEPAD
        for index, value in zip(wake.STATE_BYTES, link):
            data[index] = value
        os.write(write, bytes(data))
        os.close(write)
        watcher.hid_fd, watcher.hid_name = read, "hidraw3"
        watcher.on_hid()

    def test_reports_start_stop_and_link_changes(self):
        watcher = self.watcher()
        self.report(watcher, (1, 2, 2))
        watcher.log_link()
        self.report(watcher, (1, 4, 4))
        watcher.log_link()
        watcher.last_report -= wake.REPORT_SILENCE + 1
        watcher.tick(watcher.last_report + wake.REPORT_SILENCE + 1)
        self.assertEqual(self.lines[:3], ["04 3c reports started", "04 3c bytes 4/7/8 01 02 02", "04 3c bytes 4/7/8 01 04 04 (was 01 02 02)"])
        self.assertIn("04 3c reports stopped (3 s silent)", self.lines)

    def reply(self, watcher, cmd, index, payload):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        os.write(write, (bytes([4, 0, cmd, index, 3]) + bytes(payload)).ljust(64, b"\0"))
        os.close(write)
        watcher.hid_fd, watcher.hid_name = read, "hidraw3"
        watcher.on_hid()

    def test_lighting_replies_are_logged_and_budgeted(self):
        watcher = self.watcher()
        self.reply(watcher, 0x10, 0x04, [1, 36, 0, 255, 0, 50])
        self.reply(watcher, 0x04, 0x07, [1])
        self.reply(watcher, 0x02, 0x01, [9])
        self.assertEqual(self.lines, ["reply SET_RGB profile 1 dev 03 data 01 24 00 ff 00 32",
                                      "reply SET_FEATURE feature 07 dev 03 data 01 00 00 00 00 00"])
        for _ in range(wake.REPLY_BUDGET + 3):
            self.reply(watcher, 0x0f, 0x03, [1])
        self.assertEqual(len(self.lines), wake.REPLY_BUDGET + 1)
        self.assertIn("muted", self.lines[-1])

    def test_lighting_read_refresh_is_not_reported_as_a_write(self):
        self.controller()
        watcher = wake.Watcher(self.lines.append, self.sys, self.proc, self.root / "dev", lighting=True)
        watcher.focus("resume")
        self.file("sys/class/leds/go:rgb:joystick_rings/brightness", "0\n")
        watcher.tick(watcher.lighting_at)
        self.assertIn("led refreshed by lighting read: brightness=80 multi_intensity=36 0 255 -> brightness=0 multi_intensity=36 0 255", self.lines)
        self.assertFalse(any(line.startswith("led brightness") for line in self.lines))

    def test_noisy_link_bytes_are_muted(self):
        watcher = self.watcher()
        for value in range(wake.LINK_BUDGET + 5):
            watcher.link_now = (0, value, 0)
            watcher.log_link()
        self.assertEqual(len(self.lines), wake.LINK_BUDGET + 1)
        self.assertIn("muted", self.lines[-1])

    def test_gamepad_events_count_presses_without_codes(self):
        self.controller()
        watcher = self.watcher()
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        os.write(write, wake.INPUT_EVENT.pack(0, 0, 1, 304, 1) + wake.INPUT_EVENT.pack(0, 0, 0, 0, 0))
        os.close(write)
        watcher.event_fds["event7"] = read
        watcher.on_event("event7", read)
        self.assertEqual(watcher.counts, {"event7 events": 2, "event7 presses": 1})
        self.assertEqual(self.lines, ["event7 (Generic X-Box pad) active"])

    def test_topology_change_logs_and_starts_detail(self):
        self.controller()
        watcher = self.watcher()
        (self.sys / "bus/usb/devices/1-3/idVendor").unlink()
        watcher.tick(0.0)
        self.assertIn("usb -1-3 17ef:61eb", self.lines)
        self.assertTrue(any(line.startswith("detail 90 s (device change)") for line in self.lines))


if __name__ == "__main__":
    unittest.main()
