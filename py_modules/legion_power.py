"""Battery care, power-button LED and cooling telemetry for the original Legion Go (83E1).

Kernel interfaces win when present; the ACPI fallbacks use the same Lenovo WMI calls as
Handheld Daemon's adjustor and Legion Space (see docs/protocol.md).
"""
import re
from pathlib import Path

import legion_fan as fan

CHARGE_FEATURE = 0x03010001   # Other Mode PSU charge type: 0 standard, 1 long life
FAN_RPM_FEATURE = 0x04030001  # Other Mode fan 1 RPM, read only here
FULL_SPEED_FEATURE = 0x04020000  # Legion Space WinSdk::FullSpeedFanEnable(Set): nonzero = on
POWER_LIGHT_V2_BIOS = 32      # Legion Space BiosDriverIsG32Version: N3CN32WW+ use the extended call
LONG_LIFE = "Long_Life"


def parse(reply):
    """/proc/acpi/call returns either an integer or a buffer such as {0x00, 0x02}."""
    if re.fullmatch(r"0x[0-9a-fA-F]+", reply):
        return int(reply, 16)
    if re.fullmatch(r"\{0x[0-9a-fA-F]{2}(?:, *0x[0-9a-fA-F]{2})*\}", reply):
        return bytes(int(s, 16) for s in re.findall(r"0x([0-9a-fA-F]{2})", reply))
    raise ValueError("Unrecognized firmware reply")


def as_int(value):
    return int.from_bytes(value[:4], "little") if isinstance(value, bytes) else value


def get_feature(feature):
    return as_int(parse(fan.call(f"WMAE 0 0x11 b{feature.to_bytes(4, 'little').hex()}")))


def set_feature(feature, value):
    fan.call(f"WMAE 0 0x12 b{feature.to_bytes(4, 'little').hex()}{value.to_bytes(4, 'little').hex()}")


def hwmon(sys, name):
    for node in sorted((sys / "class/hwmon").glob("hwmon*")):
        try:
            if (node / "name").read_text().strip() == name:
                return node
        except OSError:
            continue
    return None


def charge_node(sys):
    for node in sorted((sys / "class/power_supply").glob("BAT*/charge_types")):
        try:
            if LONG_LIFE in node.read_text().replace("[", " ").replace("]", " ").split():
                return node
        except OSError:
            continue
    return None


def charge_limit(sys):
    """True/False when available, None otherwise."""
    node = charge_node(sys)
    if node:
        return "[" + LONG_LIFE + "]" in node.read_text()
    if fan.available(sys):
        return {0: False, 1: True}.get(get_feature(CHARGE_FEATURE))
    return None


def set_charge_limit(sys, enable):
    node = charge_node(sys)
    if node:
        node.write_text((LONG_LIFE if enable else "Standard") + "\n")
    elif fan.available(sys):
        set_feature(CHARGE_FEATURE, int(enable))
    else:
        raise ValueError("Charge limit unavailable")
    if charge_limit(sys) != enable:
        raise OSError("Charge limit not confirmed by firmware")


def full_speed(sys):
    if not fan.available(sys):
        return None
    return get_feature(FULL_SPEED_FEATURE) != 0


def set_full_speed(sys, enable):
    if not fan.available(sys):
        raise ValueError("Full fan speed needs acpi_call")
    set_feature(FULL_SPEED_FEATURE, int(enable))
    if full_speed(sys) != enable:
        raise OSError("Full fan speed not confirmed by firmware")


def bios_generation(sys):
    raw = (sys / "class/dmi/id/bios_version").read_text().strip()
    match = re.fullmatch(r"N3CN(\d+)WW", raw)
    if not match:
        raise ValueError("Unknown BIOS " + raw)
    return int(match.group(1))


# Extended lighting ids and their "on" level, as Legion Space's SetPowerLampEffectState sends them.
AWAKE, SLEEP = (0x04, 0x02), (0x24, 0x03)


def power_light(sys, sleep=False):
    if not fan.available(sys):
        return None
    try:
        v2 = bios_generation(sys) >= POWER_LIGHT_V2_BIOS
    except (OSError, ValueError):
        return None
    if sleep and not v2:
        return None
    light, on = SLEEP if sleep else AWAKE
    reply = parse(fan.call(f"WMAF 0 0x01 0x{light if v2 else 0x03:02x}"))
    if not isinstance(reply, bytes) or len(reply) != 2:
        return None
    return reply[1] == on if v2 else bool(reply[0])


def set_power_light(sys, enable, sleep=False):
    v2 = bios_generation(sys) >= POWER_LIGHT_V2_BIOS
    if sleep and not v2:
        raise ValueError("Sleep light needs BIOS N3CN32WW or later")
    light, on = SLEEP if sleep else AWAKE
    # Arguments: Lighting_ID, Current_State_Type, Current_Brightness_Level.
    fan.call("WMAF 0 0x02 " + (f"b{light:02x}{int(enable):02x}{on if enable else 0x01:02x}" if v2 else f"b03{int(enable):02x}00"))
    if power_light(sys, sleep) != enable:
        raise OSError("Power light not confirmed by firmware")


def telemetry(sys):
    result = {}
    cpu = hwmon(sys, "k10temp")
    try:
        if cpu:
            result["cpu"] = round(int((cpu / "temp1_input").read_text()) / 1000)
    except (OSError, ValueError):
        pass
    if fan.available(sys):
        # The firmware's mode decides fan behaviour; the kernel's platform_profile can lag or differ.
        try:
            result["profile"] = fan.thermal()
        except (OSError, ValueError):
            pass
    node = hwmon(sys, "lenovo_wmi_other")
    try:
        if node and (node / "fan1_input").exists():
            result["fan"] = int((node / "fan1_input").read_text())
        elif fan.available(sys):
            result["fan"] = get_feature(FAN_RPM_FEATURE)
    except (OSError, ValueError):
        pass
    return result


def battery_node(sys):
    # The 83E1 names it BATT; match on type rather than name.
    for node in sorted((sys / "class/power_supply").glob("*")):
        try:
            if (node / "type").read_text().strip() == "Battery":
                return node
        except OSError:
            continue
    return None


def battery(sys):
    """Read-only battery state from the kernel; fields the firmware leaves out or reports as 0 are omitted."""
    node = battery_node(sys)
    if node is None:
        return {}

    def read(name):
        try:
            return (node / name).read_text().strip()
        except OSError:
            return None

    def number(name):
        try:
            return int(read(name))
        except (TypeError, ValueError):
            return 0

    result = {}
    if (read("capacity") or "").isdigit():
        result["capacity"] = number("capacity")
    if read("status"):
        result["status"] = read("status")
    full, design = number("energy_full"), number("energy_full_design")
    if full and design:
        result.update(full_wh=round(full / 1e6, 1), design_wh=round(design / 1e6, 1))
    else:
        full, design = number("charge_full"), number("charge_full_design")
    if full and design:
        result["health"] = round(100 * full / design)
    if number("cycle_count"):
        result["cycles"] = number("cycle_count")
    if number("power_now"):
        result["power_w"] = round(number("power_now") / 1e6, 1)
    return result
