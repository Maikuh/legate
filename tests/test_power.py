import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "py_modules"))
import legion_fan as fan
import legion_power as power
sys.path.pop(0)


class Firmware:
    """Scripted /proc/acpi/call: maps a command prefix to replies and records every call."""
    def __init__(self, replies):
        self.replies, self.calls = replies, []

    def __call__(self, cmd):
        self.calls.append(cmd)
        for prefix, reply in self.replies.items():
            if cmd.startswith(prefix):
                return reply(cmd) if callable(reply) else reply
        raise AssertionError("unexpected call " + cmd)


class Power(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.sys = Path(temp.name)

    def file(self, name, content):
        path = self.sys / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def acpi(self, replies, available=True):
        firmware = Firmware(replies)
        for target, value in ((fan, "call"), (fan, "available")):
            patcher = patch.object(target, value, firmware if value == "call" else lambda _: available)
            patcher.start()
            self.addCleanup(patcher.stop)
        return firmware

    def test_parse(self):
        self.assertEqual(power.parse("0x1"), 1)
        self.assertEqual(power.parse("{0x00, 0x02}"), b"\x00\x02")
        with self.assertRaises(ValueError):
            power.parse("Error: AE_NOT_FOUND")

    def test_kernel_charge_types_preferred(self):
        node = self.file("class/power_supply/BAT0/charge_types", "[Standard] Long_Life\n")
        firmware = self.acpi({})
        self.assertIs(power.charge_limit(self.sys), False)
        original = Path.write_text
        def kernel(path, text):
            # sysfs takes the bare choice and reports the selection in brackets
            self.assertEqual((path, text), (node, "Long_Life\n"))
            original(path, "Standard [Long_Life]\n")
        with patch.object(Path, "write_text", kernel):
            power.set_charge_limit(self.sys, True)
        self.assertIs(power.charge_limit(self.sys), True)
        self.assertEqual(firmware.calls, [], "no ACPI when the kernel interface exists")

    def test_acpi_charge_limit_round_trip(self):
        state = {"value": 0}
        def get(_):
            return hex(state["value"])
        def put(cmd):
            state["value"] = int(cmd[-8:-6], 16)
            return "0x0"
        firmware = self.acpi({"WMAE 0 0x11 b01000103": get, "WMAE 0 0x12 b01000103": put})
        self.assertIs(power.charge_limit(self.sys), False)
        power.set_charge_limit(self.sys, True)
        self.assertIn("WMAE 0 0x12 b0100010301000000", firmware.calls)
        self.assertIs(power.charge_limit(self.sys), True)

    def test_charge_limit_unconfirmed(self):
        self.acpi({"WMAE 0 0x11": "0x0", "WMAE 0 0x12": "0x0"})
        with self.assertRaises(OSError):
            power.set_charge_limit(self.sys, True)

    def test_charge_unavailable_without_acpi(self):
        self.acpi({}, available=False)
        self.assertIsNone(power.charge_limit(self.sys))

    def test_power_light_v2(self):
        self.file("class/dmi/id/bios_version", "N3CN40WW\n")
        state = {"on": True}
        def get(_):
            return "{0x00, 0x02}" if state["on"] else "{0x00, 0x01}"
        def put(cmd):
            state["on"] = cmd.endswith("02")
            return "0x0"
        firmware = self.acpi({"WMAF 0 0x01 0x04": get, "WMAF 0 0x02": put})
        self.assertIs(power.power_light(self.sys), True)
        power.set_power_light(self.sys, False)
        self.assertIn("WMAF 0 0x02 b040001", firmware.calls)
        self.assertIs(power.power_light(self.sys), False)
        power.set_power_light(self.sys, True)
        self.assertIn("WMAF 0 0x02 b040102", firmware.calls, "Legion Space sends state 1 with level 2")

    def test_sleep_light_v2(self):
        self.file("class/dmi/id/bios_version", "N3CN40WW\n")
        state = {"on": False}
        def put(cmd):
            state["on"] = cmd.endswith("03")
            return "0x0"
        firmware = self.acpi({"WMAF 0 0x01 0x24": lambda _: "{0x00, 0x03}" if state["on"] else "{0x00, 0x01}",
                              "WMAF 0 0x02": put})
        self.assertIs(power.power_light(self.sys, sleep=True), False)
        power.set_power_light(self.sys, True, sleep=True)
        self.assertIn("WMAF 0 0x02 b240103", firmware.calls)
        power.set_power_light(self.sys, False, sleep=True)
        self.assertEqual(firmware.calls[-2], "WMAF 0 0x02 b240001")

    def test_sleep_light_hidden_on_old_bios(self):
        self.file("class/dmi/id/bios_version", "N3CN31WW\n")
        firmware = self.acpi({})
        self.assertIsNone(power.power_light(self.sys, sleep=True))
        with self.assertRaises(ValueError):
            power.set_power_light(self.sys, True, sleep=True)
        self.assertEqual(firmware.calls, [])

    def test_power_light_v1(self):
        self.file("class/dmi/id/bios_version", "N3CN31WW\n")
        state = {"on": False}
        def put(cmd):
            state["on"] = cmd.endswith("0100")
            return "0x0"
        firmware = self.acpi({"WMAF 0 0x01 0x03": lambda _: "{0x01, 0x00}" if state["on"] else "{0x00, 0x00}",
                              "WMAF 0 0x02": put})
        power.set_power_light(self.sys, True)
        self.assertIn("WMAF 0 0x02 b030100", firmware.calls)

    def test_power_light_unknown_bios_hidden(self):
        self.file("class/dmi/id/bios_version", "UNKNOWN\n")
        firmware = self.acpi({})
        self.assertIsNone(power.power_light(self.sys))
        self.assertEqual(firmware.calls, [])

    def test_telemetry_kernel_then_acpi(self):
        self.file("class/hwmon/hwmon0/name", "k10temp\n")
        self.file("class/hwmon/hwmon0/temp1_input", "61500\n")
        self.file("class/hwmon/hwmon1/name", "lenovo_wmi_other\n")
        self.file("class/hwmon/hwmon1/fan1_input", "3200\n")
        firmware = self.acpi({"WMAE 0 0x11 b01000304": "0x5dc", "WMAA 0 0x2d": "0x3"})
        self.assertEqual(power.telemetry(self.sys), {"cpu": 62, "fan": 3200, "profile": "Performance"})
        (self.sys / "class/hwmon/hwmon1/fan1_input").unlink()
        self.assertEqual(power.telemetry(self.sys), {"cpu": 62, "fan": 1500, "profile": "Performance"})
        self.assertEqual([c for c in firmware.calls if c.startswith("WMAE")], ["WMAE 0 0x11 b01000304"])


    def test_battery_reads_kernel_fields(self):
        self.assertEqual(power.battery(self.sys), {}, "no battery node")
        self.file("class/power_supply/ACAD/type", "Mains\n")
        for name, value in (("type", "Battery"), ("capacity", "19"), ("status", "Charging"),
                            ("energy_full", "43200000"), ("energy_full_design", "49200000"),
                            ("cycle_count", "289"), ("power_now", "3584000")):
            self.file(f"class/power_supply/BATT/{name}", value + "\n")
        self.assertEqual(power.battery(self.sys), {"capacity": 19, "status": "Charging", "full_wh": 43.2,
                                                   "design_wh": 49.2, "health": 88, "cycles": 289, "power_w": 3.6})
        self.file("class/power_supply/BATT/cycle_count", "0\n")
        self.file("class/power_supply/BATT/power_now", "0\n")
        for name in ("energy_full", "energy_full_design"):
            (self.sys / "class/power_supply/BATT" / name).unlink()
        self.file("class/power_supply/BATT/charge_full", "4500000\n")
        self.file("class/power_supply/BATT/charge_full_design", "5000000\n")
        self.assertEqual(power.battery(self.sys), {"capacity": 19, "status": "Charging", "health": 90},
                         "zero cycles and power are unknown; charge_* gives health without Wh")

    def test_full_speed_round_trip(self):
        state = {"value": 0}
        def put(cmd):
            state["value"] = int(cmd[-8:-6], 16)
            return "0x0"
        firmware = self.acpi({"WMAE 0 0x11 b00000204": lambda _: hex(state["value"]),
                              "WMAE 0 0x12 b00000204": put})
        self.assertIs(power.full_speed(self.sys), False)
        power.set_full_speed(self.sys, True)
        self.assertIn("WMAE 0 0x12 b0000020401000000", firmware.calls)
        self.assertIs(power.full_speed(self.sys), True)

    def test_full_speed_unconfirmed(self):
        self.acpi({"WMAE 0 0x11": "0x0", "WMAE 0 0x12": "0x0"})
        with self.assertRaises(OSError):
            power.set_full_speed(self.sys, True)


if __name__ == "__main__":
    unittest.main()
