#!/usr/bin/env python3
"""Check whether this handheld has what Legate needs. Read only: no writes, no ACPI calls.

    python3 legate-check.py            (sudo shows a few root-only values)
    python3 legate-check.py --details  also list the interfaces each feature uses, for bug reports
"""
import argparse
import os
import platform
import sys
from pathlib import Path

DRIVER = "hid-lenovo-go"
CONTROLLER = "0003:17EF:61EB."
LEGACY = "0003:17EF:6182."
# Vendor usage page FFA0 with output report 5: the controller's configuration interface.
VENDOR_PAGE = bytes.fromhex("06a0ff")
CONFLICTS = {"hhd": "Handheld Daemon"}
NOTES = {"inputplumber": "InputPlumber"}
FIRMWARE_FILES = ("firmware_version", "left_handle/firmware_version", "right_handle/firmware_version")
# Same set as REAR_FIRMWARE in py_modules; this script has to run on its own.
REAR_FIRMWARE = {("260422a", "260310a", "260310a")}


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


class Report:
    def __init__(self):
        self.failed = False

    def row(self, mark, label, text, *hints):
        print(f" {mark} {label:<15} {text}")
        for hint in hints:
            print(f"   {'':<15} {hint}")

    def ok(self, label, text, *hints):
        self.row("✓", label, text, *hints)

    def warn(self, label, text, *hints):
        self.row("!", label, text, *hints)

    def skip(self, label, text, *hints):
        self.row("-", label, text, *hints)

    def fail(self, label, text, *hints):
        self.failed = True
        self.row("✗", label, text, *hints)


def bound_controllers(sys_root):
    return sorted(p.name for p in (sys_root / "bus/hid/drivers" / DRIVER).glob(CONTROLLER + "*"))


def controller_firmware(sys_root):
    for name in bound_controllers(sys_root):
        found = tuple(read(sys_root / "bus/hid/drivers" / DRIVER / name / f) for f in FIRMWARE_FILES)
        if all(found):
            return found
    return None


def vendor_interface(sys_root, prefix=CONTROLLER):
    for node in sorted((sys_root / "class/hidraw").glob("hidraw*")):
        device = (node / "device").resolve()
        if not device.name.startswith(prefix):
            continue
        try:
            descriptor = (device / "report_descriptor").read_bytes()
        except OSError:
            continue
        if descriptor.startswith(VENDOR_PAGE) and (prefix == LEGACY or b"\x85\x05" in descriptor):
            return node.name
    return None


def running(proc_root, names):
    found: set[str] = set()
    for proc in proc_root.glob("[0-9]*"):
        # Python daemons such as hhd show up as "python3" in comm, so also check the script name.
        argv = (read(proc / "cmdline") or "").split("\0")[:2]
        programs = {read(proc / "comm") or ""} | {Path(arg).name for arg in argv if arg}
        found.update(name for name in names if name in programs)
    return found


def hwmon(sys_root, name):
    return next((n for n in sorted((sys_root / "class/hwmon").glob("hwmon*")) if read(n / "name") == name), None)


def details(sys_root, proc_root):
    print("\nDetails")
    acpi = (proc_root / "acpi/call").exists()
    bios = read(sys_root / "class/dmi/id/bios_version") or ""
    number = bios[4:6] if bios.startswith("N3CN") and bios[4:6].isdigit() else ""
    light = "extended, with sleep light" if number and int(number) >= 32 else "legacy, no sleep light" if number else "unknown BIOS, hidden"
    print(f"   Power light     ACPI {light}" + ("" if acpi else " (needs acpi_call)"))
    fan = hwmon(sys_root, "lenovo_wmi_other")
    print("   Fan RPM         " + ("kernel hwmon lenovo_wmi_other" if fan and (fan / "fan1_input").exists()
                                   else "ACPI fallback" if acpi else "unavailable"))
    print("   CPU temperature " + ("kernel hwmon k10temp" if hwmon(sys_root, "k10temp") else "unavailable"))
    handlers = sorted((sys_root / "class/platform-profile").glob("platform-profile-*"))
    for handler in handlers:
        print(f"   Profile         {read(handler / 'name')}: {read(handler / 'profile')} (shown read-only in Legate)")
    if not handlers:
        print("   Profile         no kernel owner; Legate switches it over ACPI")
    modules = [m for m in ("hid_lenovo_go", "lenovo_wmi_other", "lenovo_wmi_gamezone", "ideapad_laptop", "acpi_call")
               if (sys_root / "module" / m).exists()]
    print("   Modules         " + (", ".join(modules) or "none listed (built-in drivers may not appear)"))


def check(sys_root=Path("/sys"), proc_root=Path("/proc"), verbose=False):
    report = Report()
    print("Legate requirements check (read only)\n")

    vendor = read(sys_root / "class/dmi/id/sys_vendor")
    model = read(sys_root / "class/dmi/id/product_name")
    bios = read(sys_root / "class/dmi/id/bios_version") or "unknown"
    # The 8APU1 reports its Lenovo machine type, 83E1, as the DMI product name.
    legion_go = vendor == "LENOVO" and model == "83E1"
    if legion_go:
        report.ok("Device", f"Lenovo Legion Go (8APU1), BIOS {bios}")
    else:
        report.warn("Device", f"{vendor or '?'} {model or '?'} is not the original Legion Go (8APU1)",
                    "Cooling and Power stay hidden; controller settings may still work.")
    print(f"   {'':<15} Kernel {platform.release()}")

    controllers = bound_controllers(sys_root)
    if controllers:
        report.ok("Kernel driver", f"{DRIVER} is handling the controller")
    elif (sys_root / "bus/hid/drivers" / DRIVER).exists():
        report.fail("Kernel driver", f"{DRIVER} is loaded but no controller is attached to it",
                    "Attach both controllers and check that USB mode is XInput.")
    else:
        report.fail("Kernel driver", f"{DRIVER} is not in this kernel",
                    "Lighting, rumble, touchpad, gyro and the sleep timer need it.",
                    "Use a kernel that includes it (CachyOS kernels do).")

    interface = vendor_interface(sys_root)
    if interface:
        report.ok("Controller", f"configuration interface found ({interface})")
    elif vendor_interface(sys_root, LEGACY):
        report.warn("Controller", "older controller firmware (17ef:6182)",
                    "Legate can send presets to it but cannot read settings back.")
    else:
        report.fail("Controller", "configuration interface not found",
                    "Back buttons, triggers, sticks, button layout and right gyro need it.",
                    "Attach the controllers in XInput mode, then run this again.")

    firmware = controller_firmware(sys_root)
    if firmware:
        print(f"   {'':<15} Firmware MCU {firmware[0]}, left {firmware[1]}, right {firmware[2]}")

    acpi = Path(proc_root / "acpi/call").exists()
    if acpi:
        report.ok("acpi_call", "/proc/acpi/call is available")
    elif legion_go:
        report.fail("acpi_call", "/proc/acpi/call is missing",
                    "Cooling, the power button light and full fan speed need it.",
                    "Arch-based systems: install acpi_call-dkms and the headers for your kernel,",
                    "then: sudo modprobe acpi_call   (CachyOS kernels already include it)")
    else:
        report.skip("acpi_call", "not used on this model")

    charge = next((p for p in sorted((sys_root / "class/power_supply").glob("BAT*/charge_types"))
                   if "Long_Life" in (read(p) or "")), None)
    if charge:
        report.ok("Charge limit", f"supported by the kernel ({charge.parent.name})")
    elif legion_go and acpi:
        report.ok("Charge limit", "supported through acpi_call")
    else:
        report.skip("Charge limit", "unavailable (needs kernel charge_types, or acpi_call on the 8APU1)")

    active = running(proc_root, {**CONFLICTS, **NOTES})
    for name, title in CONFLICTS.items():
        if name in active:
            report.warn("Conflict", f"{title} is running",
                        "It writes the same power, fan and lighting settings. Use one tool for those.")
    if "inputplumber" in active:
        report.ok("Back buttons", "InputPlumber passes them to Steam as paddles; remap them in Steam")
    elif firmware in REAR_FIRMWARE:
        report.ok("Back buttons", "remapping is verified on this controller firmware")
    elif firmware:
        report.warn("Back buttons", "shown read-only: remapping is not verified on this controller firmware",
                    "Please open a hardware report with the versions above.")

    if verbose:
        details(sys_root, proc_root)

    print()
    if report.failed:
        print("Some requirements are missing. Legate still shows every section whose interface exists.")
    else:
        print("Everything Legate needs is in place.")
    if os.geteuid() != 0:
        print("Tip: run with sudo if a value above looks wrong; a few files are root-only.")
    return 1 if report.failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--details", action="store_true", help="list the interface behind each feature")
    sys.exit(check(verbose=parser.parse_args().details))


if __name__ == "__main__":
    main()
