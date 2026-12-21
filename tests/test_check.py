import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

spec = importlib.util.spec_from_file_location("legate_check", Path(__file__).resolve().parent.parent / "tools/legate-check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class LegateCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sys, self.proc = self.root / "sys", self.root / "proc"
        self.proc.mkdir()

    def file(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content) if isinstance(content, bytes) else path.write_text(content)

    def run_check(self, verbose=False):
        out = io.StringIO()
        with redirect_stdout(out):
            code = check.check(self.sys, self.proc, verbose)
        return code, out.getvalue()

    def legion_go(self):
        self.file("sys/class/dmi/id/sys_vendor", "LENOVO\n")
        self.file("sys/class/dmi/id/product_name", "83E1\n")
        self.file("sys/class/dmi/id/bios_version", "N3CN40WW\n")

    def controller(self):
        self.file("sys/bus/hid/drivers/hid-lenovo-go/0003:17EF:61EB.0001/uevent", "")
        device = self.sys / "devices/usb/0003:17EF:61EB.0002"
        self.file("sys/devices/usb/0003:17EF:61EB.0002/report_descriptor", bytes.fromhex("06a0ff0901a101850509"))
        (self.sys / "class/hidraw/hidraw3").mkdir(parents=True)
        (self.sys / "class/hidraw/hidraw3/device").symlink_to(device)

    def test_everything_present(self):
        self.legion_go()
        self.controller()
        self.file("proc/acpi/call", "")
        self.file("sys/class/power_supply/BATT/charge_types", "[Standard] Long_Life\n")
        self.file("proc/412/comm", "inputplumber\n")
        code, out = self.run_check()
        self.assertEqual(code, 0)
        self.assertIn("configuration interface found (hidraw3)", out)
        self.assertIn("supported by the kernel (BATT)", out)
        self.assertIn("InputPlumber passes them to Steam", out)
        self.assertIn("Everything Legate needs is in place.", out)

    def test_missing_driver_and_acpi_call_explain_the_fix(self):
        self.legion_go()
        code, out = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("hid-lenovo-go is not in this kernel", out)
        self.assertIn("configuration interface not found", out)
        self.assertIn("install acpi_call-dkms", out)
        self.assertIn("Charge limit", out)

    def test_charge_limit_falls_back_to_acpi_call(self):
        self.legion_go()
        self.controller()
        self.file("proc/acpi/call", "")
        self.assertIn("supported through acpi_call", self.run_check()[1])

    def test_handheld_daemon_is_found_by_script_name(self):
        self.legion_go()
        self.controller()
        self.file("proc/acpi/call", "")
        self.file("proc/77/comm", "python3\n")
        self.file("proc/77/cmdline", "/usr/bin/python3\0/usr/bin/hhd\0--user\0")
        self.assertIn("Handheld Daemon is running", self.run_check()[1])

    def test_other_models_skip_acpi_requirements(self):
        self.file("sys/class/dmi/id/sys_vendor", "Valve\n")
        self.file("sys/class/dmi/id/product_name", "Jupiter\n")
        code, out = self.run_check()
        self.assertIn("is not the original Legion Go", out)
        self.assertIn("not used on this model", out)

    def test_controller_firmware_decides_back_button_remapping(self):
        self.legion_go()
        self.controller()
        self.assertNotIn("Back buttons  ", self.run_check()[1])
        base = "sys/bus/hid/drivers/hid-lenovo-go/0003:17EF:61EB.0001/"
        for name, value in zip(check.FIRMWARE_FILES, next(iter(check.REAR_FIRMWARE))):
            self.file(base + name, value + "\n")
        out = self.run_check()[1]
        self.assertIn("Firmware MCU 260422a, left 260310a, right 260310a", out)
        self.assertIn("remapping is verified", out)
        self.file(base + "firmware_version", "270101a\n")
        self.assertIn("not verified on this controller firmware", self.run_check()[1])

    def test_firmware_list_matches_the_plugin(self):
        from main import legion_rear
        self.assertEqual(check.REAR_FIRMWARE, legion_rear.REAR_FIRMWARE)

    def test_details_name_each_source(self):
        self.legion_go()
        self.controller()
        self.file("proc/acpi/call", "")
        self.file("sys/class/hwmon/hwmon5/name", "k10temp\n")
        self.file("sys/class/platform-profile/platform-profile-1/name", "lenovo-wmi-gamezone\n")
        self.file("sys/class/platform-profile/platform-profile-1/profile", "custom\n")
        out = self.run_check(verbose=True)[1]
        self.assertIn("ACPI extended, with sleep light", out)
        self.assertIn("Fan RPM         ACPI fallback", out)
        self.assertIn("lenovo-wmi-gamezone: custom", out)
