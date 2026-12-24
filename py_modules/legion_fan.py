"""Original 8APU1 only. Change thermal profiles only on explicit request."""
import re
import struct
import time
from pathlib import Path

CALL = Path("/proc/acpi/call")
TEMPS = tuple(range(10,101,10))
# From Legion Space 1.4.4.21 (constants-*.js and LegionSetting.dll LGSettingFanControl::SetFanTable):
# table level = round(rpm / 75); on the original Go each of the first nine points offers
# a few RPMs, labelled with these CPU temperatures, and the tenth repeats the ninth.
RPM_PER_LEVEL = 75
LABELS = (45,50,55,63,69,72,75,80,83)
CHOICES = ((44,48,55),)*3 + ((55,60),(60,71),(71,79,87)) + ((79,87,100),)*3
DEFAULT = (44,48,55,60,71,79,87,87,100,100)  # Legion Space's Fan_Set_Table template
PRESETS = {"Legion Space default":DEFAULT,
           "Quietest":(44,44,44,55,60,71,79,79,79,79),
           "Maximum":(55,55,55,60,71,87,100,100,100,100)}


def supported(sys):
    # The 8APU1 reports its Lenovo machine type, 83E1, as the DMI product name.
    dmi = sys/"class/dmi/id"
    try:
        return ((dmi/"sys_vendor").read_text().strip()=="LENOVO"
                and (dmi/"product_name").read_text().strip()=="83E1")
    except OSError:
        return False


def available(sys):
    return supported(sys) and CALL.exists()


def valid(points):
    points = tuple(points)
    return (len(points)==10 and all(type(v) is int for v in points)
            and all(v in options for v,options in zip(points,CHOICES))
            and sorted(points)==list(points) and points[9]==points[8])


def encode(points, original=()):
    """Legion Space curves only, or exactly the firmware's own table as first read."""
    if not valid(points) and (not original or tuple(points)!=tuple(original)):
        raise ValueError("Choose Legion Space fan speeds or restore the firmware default")
    if len(points)!=10 or any(type(v) is not int or not 0<=v<=255 for v in points):
        raise ValueError("Invalid fan table")
    # Header and separator as in Legion Space's template: FF 01 ... 01.
    return struct.pack("<2BI10HBI10HB",0xFF,1,10,*points,1,10,*TEMPS,0)


def call(cmd):
    CALL.write_text(r"\_SB.GZFD."+cmd+"\n")
    reply = CALL.read_bytes().rstrip(b"\0\n ").decode("ascii")
    if not reply or "Error" in reply:
        raise OSError("Firmware rejected the ACPI request")
    return reply


def current():
    if int(call("WMAA 0 0x2d 0"),0)!=255:
        raise ValueError("Select Custom power mode before editing fans")
    reply = call("WMAB 0 0x05 0x0000")
    if not re.fullmatch(r"\{0x[0-9a-fA-F]{2}(?:, *0x[0-9a-fA-F]{2}){87}\}",reply):
        raise ValueError("Incomplete or unrecognized fan response. Writes disabled.")
    data = bytes(int(s,16) for s in re.findall(r"0x([0-9a-fA-F]{2})(?=[, }])",reply))
    if len(data)!=88:
        raise ValueError("Incomplete fan table. Writes disabled.")
    count,*rest = struct.unpack("<22I",data)
    if count!=10 or rest[10]!=10 or tuple(rest[11:])!=TEMPS:
        raise ValueError("Unsupported temperature table")
    result = tuple(rest[:10])
    # Any table is shown; encode() limits what can be written.
    if any(v > 255 for v in result):
        raise ValueError(f"Unrecognized fan table {list(result)}. Writes disabled.")
    return result


def apply(points,expected,original=()):
    payload = encode(points,original)
    if current()!=tuple(expected):
        raise ValueError("Fan table changed. Read it again.")
    call("WMAB 0 0x06 b"+payload.hex())
    time.sleep(.3)
    if current()!=tuple(points):
        raise OSError("Fan readback did not match. Check cooling settings.")


MODES = {1:"Quiet",2:"Balanced",3:"Performance",255:"Custom"}


def thermal(target=None, expected=None):
    active = int(call("WMAA 0 0x2d 0"),0)
    if active not in MODES:
        raise ValueError("Unknown thermal profile. Changes disabled.")
    if target is not None:
        if expected!=MODES[active] or target not in MODES.values():
            raise ValueError("Profile changed or unsupported. Check profile again.")
        value = next(k for k,v in MODES.items() if v==target)
        if active!=value:
            call(f"WMAA 0 0x2c 0x{value:02x}")
            time.sleep(.4)
            if thermal()!=target:
                raise OSError("Profile switch not verified. Check for competing power management.")
    return target or MODES[active]
