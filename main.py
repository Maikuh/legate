import asyncio
from contextlib import contextmanager, suppress
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent / "py_modules"))
import legate_update as updater
import legion_boost as boost
import legion_input as pad
import legion_fan as fan
import legion_native as native
import legion_power as power
import legion_rear
import legion_usb
import legion_wheel as wheel
from legion_buttons import ACTIONS, LEFT, NAMES
sys.path.pop(0)
import functools
import json
import logging
import secrets
import stat
import time
from typing import Any

try:
    import decky
    LOG = decky.logger
except ImportError:
    decky = None
    LOG = logging.getLogger("Legate")


def logged(method):
    """Decky keeps no record of plugin exceptions, so write each failure with its traceback."""
    @functools.wraps(method)
    async def wrapper(self, *args):
        try:
            return await method(self, *args)
        except Exception:
            LOG.exception("%s%r failed", method.__name__, args)
            raise
    return wrapper

SYS = Path("/sys")
LEVELS = "off low medium high"
BOOL = "false true"
FIELDS = {
    "rumble_intensity": ("Rumble", LEVELS),
    "touchpad/enabled": ("Touchpad", BOOL),
    "touchpad/vibration_enabled": ("Touch feedback", BOOL),
    "touchpad/vibration_intensity": ("Touch strength", LEVELS),
    "gamepad/poll_rate": ("Polling rate (Hz)", "125 250 500 1000"),
    "gamepad/dpad_mode": ("D-pad", "4-way 8-way"),
}
for side in ("left", "right"):
    FIELDS[side + "_handle/rumble_mode"] = (
        side.title() + " rumble", "standard racing fps spg rpg")
    FIELDS[side + "_handle/rumble_notification"] = (
        side.title() + " alerts", BOOL)
# hid-lenovo-go (7.3 and master) maps right_handle/imu_enabled to IMU bypass (0x03), not enable (0x05).
FIELDS["left_handle/imu_enabled"] = ("Left gyro", BOOL)
# Legion Space's minutes; its auto-sleep switch turns off by writing 0 to both controllers.
SLEEP_MINUTES = ["5", "10", "15", "30", "45", "60", "0"]

LIGHT = {
    "enabled": ("Rings", BOOL),
    "mode": ("Lighting mode", "custom"),
    "profile": ("Profile", "1 2 3"),
    "effect": ("Effect", "monocolor breathe chroma rainbow"),
    "speed": ("Speed", "0 20 40 60 80 100"),
    "brightness": ("Brightness", "0 10 20 30 40 50 60 70 80 90 100"),
}
COLORS = {"Ice": "0 180 255", "Blue": "0 60 255", "Cyan": "0 255 255", "Teal": "0 200 140",
          "Mint": "0 255 132", "Green": "0 255 0", "Lime": "150 255 0", "Yellow": "255 220 0",
          "Amber": "255 95 0", "Red": "255 0 0", "Pink": "255 60 150", "Magenta": "255 0 255",
          "Violet": "155 50 255", "Purple": "90 0 255", "White": "255 255 255"}
CUSTOM = "Custom"
COLOR_KEYS = {"color", "color_rgb"}
LOCK = asyncio.Lock()


def maxima(base):
    limits = base / "multi_max_intensity"
    result = list(map(int, limits.read_text().split())) if limits.exists() else [
        int((base / "max_brightness").read_text())] * 3
    if len(result) != 3:
        raise ValueError("Unexpected LED channel count")
    return result


def scale(rgb, base):
    """Maps 0-255 RGB onto the LED's own channel range."""
    return " ".join(str(round(int(c)*m/255)) for c,m in zip(rgb.split(),maxima(base)))


def unscale(value, base):
    return " ".join(str(round(int(c)*255/m)) if m else "0" for c,m in zip(value.split(),maxima(base)))


def palette(base):
    return {name: scale(rgb, base) for name,rgb in COLORS.items()}


def parse_rgb(value):
    parts = value.split()
    if len(parts) != 3 or not all(p.isdigit() and int(p) <= 255 for p in parts):
        raise ValueError("Expected three values from 0 to 255")
    return " ".join(str(int(p)) for p in parts)


def discover():
    for driver in ("hid-lenovo-go", "hid-lenovo-go-s"):
        for base in sorted((SYS / "bus/hid/drivers" / driver).glob("0003:17EF:*")):
            yield base, FIELDS
    for name in ("go", "go_s"):
        led = SYS / "class/leds" / (name + ":rgb:joystick_rings")
        if led.exists():
            yield led, LIGHT


def legacy():
    # Only original XInput with the vendor application collection.
    matches = []
    for node in (SYS / "class/hidraw").glob("hidraw*"):
        dev = (node / "device").resolve()
        if not dev.name.startswith("0003:17EF:6182."):
            continue
        try:
            if (dev / "report_descriptor").read_bytes().startswith(
                    bytes.fromhex("06 a0 ff 09 01 a1 01")):
                matches.append(node)
        except OSError:
            continue
    return matches[0] if len(matches) == 1 else None


def controls(only=None):
    """Driver settings by key. Reading one can make the driver query the controller, so `only` limits it."""
    def wanted(*keys):
        return only is None or any(key in only for key in keys)

    rows = {}
    for base, fields in discover():
        for key, (label, choices) in fields.items():
            if not wanted(key):
                continue
            path = base / key
            try:
                current = path.read_text().strip()
                options = choices.split()
                index = path.with_name(path.name + "_index")
                if index.exists():
                    allowed = index.read_text().split()
                    options = [v for v in options if v in allowed]
                if key == "mode" and current == "custom":
                    continue
                if options and key not in rows:
                    rows[key] = (path, label, current, options)
            except OSError:
                continue
        if fields is FIELDS and "auto_sleep" not in rows and wanted("auto_sleep"):
            try:
                path = base / "left_handle/auto_sleep_time"
                current = path.read_text().strip()
                (base / "right_handle/auto_sleep_time").stat()
                options = SLEEP_MINUTES + ([current] if current not in SLEEP_MINUTES else [])
                rows["auto_sleep"] = (path, "Sleep after (minutes)", current, options)
            except OSError:
                pass
        if fields is LIGHT and wanted(*COLOR_KEYS):
            try:
                if (base / "multi_index").read_text().split() == ["red","green","blue"]:
                    path = base / "multi_intensity"
                    value = " ".join(path.read_text().split())
                    rows["color"] = (path, "Color", next(
                        (k for k,v in palette(base).items() if v == value), CUSTOM), [*COLORS, CUSTOM])
                    rows["color_rgb"] = (path, "Custom color", unscale(value, base), [])
            except OSError:
                pass
    return rows


REAR = {name: (3 if code in LEFT else 4, code) for name, code in native.REAR.items()}
POINTS = {"Linear":(24,24,8,8),"Precision":(24,20,8,4),"Quick":(24,28,8,12)}
NATIVE = {k:list(ACTIONS) for k in REAR}
for side in ("Left","Right"):
    NATIVE[side+" stick curve"] = list(POINTS)
    NATIVE[side+" stick dead zone"] = ["1","3","5","7","10","12","15","20"]


def reports(key, value):
    if key in NATIVE:
        if value not in NATIVE[key]:
            raise ValueError("Unsupported native setting")
        if key in REAR:
            return [bytes([5,7,108,2,*REAR[key],ACTIONS[value],1]).ljust(64,b"\xcd")]
        side = 3 if key.startswith("Left") else 4
        if key.endswith("curve"):
            return [bytes([5,9,63,2,side,*POINTS[value],1])]
        return [bytes([5,6,63,6,side,int(value)-1,1])]
    if key == "layout":
        return [bytes.fromhex("05 06 69 04 01") +
                bytes([{"Standard":1, "Swapped":2}[value], 1])]
    if key != "preset":
        raise ValueError("Unsupported setting")
    sides = (3, 4)
    if value == "Off":
        return [bytes([5,6,112,2,s,0,1]) for s in sides]
    mode = ["Ice","Pulse","Chroma","Rainbow"].index(value) + 1
    return ([bytes([5,12,114,1,s,mode,0,180,255,32,32,3,1]) for s in sides]
            + [bytes([5,6,115,2,s,3,1]) for s in sides]
            + [bytes([5,6,112,2,s,1,1]) for s in sides])


def write(key, value):
    if not isinstance(key,str) or not isinstance(value,str):
        raise ValueError("Expected setting and value")
    # Legacy presets are refused when the driver offers lighting itself.
    rows = controls({key, "effect"} if key=="preset" else {key})
    if key in rows:
        path, _, _, options = rows[key]
        if key == "color_rgb":
            data = scale(parse_rgb(value), path.parent)
        elif value not in options:
            raise ValueError("Unavailable value")
        elif key == "color" and value == CUSTOM:
            return ""
        else:
            data = palette(path.parent)[value] if key == "color" else value
        # One setting in Legion Space; the driver stores it per controller.
        targets = [path, path.parent.parent / "right_handle" / path.name] if key == "auto_sleep" else [path]
        for target in targets:
            with target.open("w") as handle:
                handle.write(data + "\n")
        if key == "brightness":
            RINGS.choose(int(value))
        time.sleep(.15)
        return ""
    packets = reports(key, value)
    node = legacy()
    if not node or (key == "preset" and "effect" in rows):
        raise ValueError("Legacy interface unavailable")
    fd = os.open("/dev/" + node.name, os.O_WRONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "wb", buffering=0) as device:
        info = os.fstat(device.fileno())
        if not stat.S_ISCHR(info.st_mode) or node != legacy() or (
            node / "dev").read_text().strip() != f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}":
            raise ValueError("Device changed")
        for packet in packets:
            if device.write(packet) != len(packet):
                raise OSError("Incomplete report")
            time.sleep(.03)
    return "Sent " + value + ". This controller cannot report it back."


def versions():
    for base, fields in discover():
        if fields is not FIELDS:
            continue
        parts = []
        for name, key in (("MCU", "firmware_version"), ("Left", "left_handle/firmware_version"),
                          ("Right", "right_handle/firmware_version")):
            try:
                value = (base / key).read_text().strip()
            except OSError:
                continue
            if value.strip("0"):
                parts.append(name + " " + value)
        if parts:
            return " · ".join(parts)
    return ""


def right_gyro():
    """Read over hidraw only: a Direct USB fallback would rebind the controller on every refresh."""
    if not native.device(SYS):
        return None
    try:
        return native.configure(SYS,ACTIONS,"Right gyro",None,"")["values"][0]
    except (OSError,ValueError):
        return None


def driver_rows(only=None):
    return [dict(id=k,label=l,value=v,options=o,light=k in LIGHT or k in COLOR_KEYS)
            for k,(_,l,v,o) in controls(only).items()]


def gyro_rows():
    right = right_gyro()
    return [dict(id="right_gyro",label="Right gyro",value=right,options=["false","true"],light=False)] if right else []


def snapshot():
    result = []
    rows = driver_rows()
    for row in rows:
        result.append(row)
        if row["id"]=="left_handle/imu_enabled":
            result.extend(gyro_rows())
    info = versions()
    if info:
        result.append(dict(id="versions",label="Firmware",value=info,options=[],section="Info"))
    if legacy():
        result.extend(dict(id=k,label=k,value="",options=v,section="Hardware")
                      for k,v in NATIVE.items())
        result.append(dict(id="layout",label="Legion ↔ Menu/View",value="",
                           options=["Standard","Swapped"],light=False))
        if "effect" not in {row["id"] for row in rows}:
            result.append(dict(id="preset",label="Overwrite lighting profile 3",
                               value="", options=["Off","Ice","Pulse","Chroma","Rainbow"],light=True))
    return result


RELAY = pad.Relay()


def controller_mode():
    if not fan.supported(SYS):
        raise ValueError("Requires Lenovo 8APU1")
    path=legion_rear.mode_node(SYS)
    mode=path.read_text().strip()
    if mode not in ("linux","windows"):
        raise ValueError("Unknown controller OS mode")
    if mode=="linux" and (
        (path.parent/"mode").read_text().strip()!="xinput" or
        (path.parent/"fps_switch_status").read_text().strip()!="gamepad" or
        not {"windows","linux"}<=set((path.parent/"os_mode_index").read_text().split())
    ):
        raise ValueError("Requires XInput, gamepad and both OS modes")
    return path,mode


# fan_original: the firmware's own Custom fan table, saved at the first read so it can be restored.
# fan_saved: the last curve written and verified; empty when that was the firmware's own table.
# fan_custom: the last saved curve that is neither a preset nor fan_original, kept when a preset is saved.
# A Legion Space curve is never taken as fan_original: it can only be a curve some tool wrote earlier.
# update_seen: the last version announced, so each one raises a single notification.
PREFS: dict[str, Any] = {"auto_load": False, "fan_restore": False, "ring_restore": True, "ring_sync": False, "light_controls": False, "fan_original": [], "fan_saved": [],
         "fan_custom": [], "boost_slow": 0, "boost_fast": 0, "update_check": True, "update_seen": "", "wheel_click": wheel.OFF}


def prefs_file():
    return Path(os.environ.get("DECKY_PLUGIN_SETTINGS_DIR", Path.home() / ".config/legate")) / "prefs.json"


def read_prefs():
    try:
        saved = json.loads(prefs_file().read_text())
    except (OSError, ValueError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    return {k: saved[k] if type(saved.get(k)) is type(v) else v for k, v in PREFS.items()}


def write_pref(key, value):
    path = prefs_file()
    data = json.dumps({**read_prefs(), key: value}).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    # The desktop user may own this folder, so root must not follow a link planted in it.
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temp = f".{path.name}.{secrets.token_hex(8)}"
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=folder)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, path.name, src_dir_fd=folder, dst_dir_fd=folder)
        except BaseException:
            with suppress(OSError):
                os.unlink(temp, dir_fd=folder)
            raise
        os.fsync(folder)
    finally:
        os.close(folder)


KERNEL_PROFILES = {"low-power": "Quiet", "quiet": "Quiet", "balanced": "Balanced",
                   "balanced-performance": "Performance", "performance": "Performance", "custom": "Custom"}
GAMEZONE = "lenovo-wmi-gamezone"


def firmware_table():
    """The saved firmware default, dropping one recorded from a curve another tool had written."""
    original = read_prefs()["fan_original"]
    if original and fan.valid(original):
        write_pref("fan_original", [])
        return []
    return original


def custom_curve():
    custom = read_prefs()["fan_custom"]
    return custom if fan.valid(custom) else []


def fan_table(points, expected):
    original = firmware_table()
    if points is not None:
        fan.apply(points,expected,original)
        points = list(points)
        write_pref("fan_saved", [] if original and points==original else points)
        if points!=original and tuple(points) not in fan.PRESETS.values():
            write_pref("fan_custom", points)
    current = list(fan.current())
    if not original and not fan.valid(current):
        original = current
        write_pref("fan_original", current)
    return dict(points=current, original=original, custom=custom_curve(), presets={k:list(v) for k,v in fan.PRESETS.items()},
                choices=[list(c) for c in fan.CHOICES], labels=list(fan.LABELS), rpm=fan.RPM_PER_LEVEL)


def gamezone_profile():
    """The firmware's own mode, asked through lenovo-wmi-gamezone."""
    for handler in sorted((SYS / "class/platform-profile").glob("platform-profile-*")):
        try:
            if (handler / "name").read_text().strip() == GAMEZONE:
                value = (handler / "profile").read_text().strip()
                return KERNEL_PROFILES.get(value, value)
        except OSError:
            continue
    return None


def kernel_profile():
    """Thermal profile owned by lenovo-wmi-gamezone, if that driver is in charge."""
    # The legacy file reads "custom" whenever handlers (e.g. amd-pmf) disagree, so ask gamezone itself.
    profile = gamezone_profile()
    if profile is not None:
        return profile
    try:
        value = (SYS / "firmware/acpi/platform_profile").read_text().strip()
    except OSError:
        return None
    return KERNEL_PROFILES.get(value, value)


def input_manager(proc=Path("/proc")):
    for entry in proc.glob("[0-9]*"):
        try:
            if (entry / "comm").read_text().strip() == "inputplumber":
                return "InputPlumber"
        except OSError:
            continue
    return None


# The firmware reloads its default curve at boot. Legion Space replays its saved curve from a settings getter, not at boot.
RESTORE: dict[str, Any] = {"restored": False, "blocked": False, "note": "", "toast": ""}
# Toasts stay queued until the frontend confirms showing them: Steam restarts it without restarting this process.
TOASTS: dict[str, Any] = {"ready": False, "queue": [], "last_id": 0}
RESTORE_POLL = 10


def reverted(current, original):
    """True when the firmware is back on its own table rather than another tool's curve."""
    return current==original if original else not fan.valid(current)


def restore_step():
    """Keep the saved curve in place: write it once after boot and again if the firmware resets it."""
    prefs = read_prefs()
    saved = prefs["fan_saved"]
    if not prefs["fan_restore"]:
        RESTORE["note"] = ""
        return
    if not saved:
        RESTORE["note"] = "Nothing to restore yet. Save a Legion Space curve and it is re-applied after every reboot."
        return
    if fan.thermal()!="Custom":
        if not RESTORE["restored"]:
            RESTORE["note"] = "Your saved curve will be restored when Custom is selected."
        return
    # Legion Space's replay also skips the table while full speed is on.
    if power.full_speed(SYS):
        if not RESTORE["restored"]:
            RESTORE["note"] = "Your saved curve will be restored when Full fan speed is off."
        return
    current = list(fan.current())
    if current==saved:
        if not RESTORE["restored"]:
            RESTORE.update(restored=True, note="Your saved curve is active.")
        return
    original = firmware_table()
    if RESTORE["restored"] and not reverted(current, original):
        RESTORE["note"] = "The fan curve was changed outside Legate, so it was left alone."
        return
    try:
        fan.apply(saved,current,original)
    except (OSError, ValueError) as exc:
        RESTORE.update(blocked=True, note=f"Couldn't restore your saved curve: {exc}", toast=f"Couldn't restore your fan curve: {exc}")
        LOG.warning("Fan curve restore failed: %s", exc)
        return
    again = RESTORE["restored"]
    note = "Re-applied your saved curve after the firmware reset it." if again else "Restored your saved fan curve."
    RESTORE.update(restored=True, note=note, toast=note)
    LOG.info("Fan curve %s: %s -> %s", "re-applied" if again else "restored", current, saved)


async def notify(body):
    TOASTS["last_id"] += 1
    TOASTS["queue"] = (TOASTS["queue"] + [[TOASTS["last_id"], body]])[-3:]
    if TOASTS["ready"] and decky:
        await decky.emit("toast", TOASTS["last_id"], body)


async def forever(name, check, wait):
    """Repeats a background check; no failure may end it, and a repeating one is logged once."""
    logged_error = None
    while True:
        try:
            await check()
            logged_error = None
        except Exception as exc:
            if repr(exc) != logged_error:
                expected = isinstance(exc, (OSError, ValueError))
                LOG.warning("%s check failed: %s", name, exc, exc_info=not expected)
            logged_error = repr(exc)
        await wait()


async def restore_check():
    if RESTORE["blocked"] or not fan.available(SYS):
        return
    async with LOCK:
        await asyncio.to_thread(restore_step)
    if RESTORE["toast"]:
        body, RESTORE["toast"] = RESTORE["toast"], ""
        await notify(body)


async def restore_loop():
    await forever("Fan restore", restore_check, lambda: asyncio.sleep(RESTORE_POLL))


BOOST = boost.Boost()
BOOST_POLL = 2


def boost_offsets():
    prefs = read_prefs()
    return [prefs[key] if prefs[key] in boost.CHOICES else 0 for key in ("boost_slow", "boost_fast")]


# Set when a boost setting changes, so the loop can sleep while boost is off.
BOOST_WAKE = asyncio.Event()


async def boost_check():
    async with LOCK:
        if boost.supported(SYS):
            await asyncio.to_thread(BOOST.step, SYS, *boost_offsets())


async def boost_wait():
    if any(boost_offsets()) or BOOST.own:
        await asyncio.sleep(BOOST_POLL)
    else:
        BOOST_WAKE.clear()
        await BOOST_WAKE.wait()


async def boost_loop():
    await forever("Boost", boost_check, boost_wait)


WHEEL = wheel.WheelClick()
WHEEL_POLL = 5
# Set when the wheel click setting changes, so the loop can sleep while it is off.
WHEEL_WAKE = asyncio.Event()


def wheel_action():
    action = read_prefs()["wheel_click"]
    return action if action in wheel.OPTIONS else wheel.OFF


async def wheel_check():
    async with LOCK:
        if wheel.available():
            await asyncio.to_thread(WHEEL.step, SYS, wheel_action())


async def wheel_wait():
    if wheel_action() != wheel.OFF or WHEEL.own:
        await asyncio.sleep(WHEEL_POLL)
    else:
        WHEEL_WAKE.clear()
        await WHEEL_WAKE.wait()


async def wheel_loop():
    await forever("Wheel click", wheel_check, wheel_wait)


INSTALLED = json.loads((Path(__file__).resolve().parent / "package.json").read_text())["version"]
UPDATE_POLL = 6 * 3600
# Wi-Fi is often not up yet when Decky starts.
UPDATE_RETRY = 300
# file: the verified download offered to Decky, kept until the next one or unload.
UPDATE: dict[str, Any] = {"release": None, "file": None, "retry": False}


async def find_update():
    UPDATE["release"] = await asyncio.to_thread(updater.newer, INSTALLED)


async def update_check():
    UPDATE["retry"] = False
    if not read_prefs()["update_check"]:
        return
    UPDATE["retry"] = True
    await find_update()
    UPDATE["retry"] = False
    release = UPDATE["release"]
    if release and release["version"] != read_prefs()["update_seen"]:
        async with LOCK:
            await asyncio.to_thread(write_pref, "update_seen", release["version"])
        await notify(f"Legate {release['version']} is available. Update at the bottom of the Legate panel.")


async def update_loop():
    await forever("Update", update_check, lambda: asyncio.sleep(UPDATE_RETRY if UPDATE["retry"] else UPDATE_POLL))


def discard_download():
    file, UPDATE["file"] = UPDATE["file"], None
    if file:
        updater.discard(file)


RING_LED = "class/leds/go:rgb:joystick_rings"
# Steam's fade ends about a second before suspend; a drop to 0 this close to sleep counts as the fade.
RING_FADE = 15.0
# The LED appears during probe, and hid-lenovo-go warns that calls before probe returns lock the MCU.
# The driver link appears once probe has returned; the delay leaves room for the driver's own setup queries.
RING_READY = 0.5
# Right after wake the old LED can linger before the controller drops off USB.
RING_RESUME_GRACE = 1.0
RING_CHECK = 1.0
RING_DEPART = 1.0
RING_HOLD = 0.9
RING_WAIT = 60.0
RING_ATTEMPTS = 3
RING_POLL = 1
RING_FAST_POLL = 0.2
# Mirrors Steam's fade out: about 20 writes a second.
RING_FADE_STEPS = 8
RING_FADE_GAP = 0.05


def asleep_seconds():
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)


def ring_query():
    """Reading the effect makes the driver fetch the profile, which refreshes its cached brightness."""
    (SYS / RING_LED / "effect").read_text()


def ring_levels(target):
    return [max(1, round(target * (step / RING_FADE_STEPS) ** 2)) for step in range(1, RING_FADE_STEPS + 1)]


def ring_fade(path, target):
    for step, level in enumerate(ring_levels(target)):
        if step:
            time.sleep(RING_FADE_GAP)
        path.write_text(f"{level}\n")


class RingKeeper:
    """Puts back the ring brightness Steam faded to 0 for sleep and could not restore while the controller reconnected.

    The LED's sysfs brightness is set before the driver sends it and is not reverted when the send fails,
    so after a wake the controller is asked for its real brightness before deciding and after each write.
    """

    def __init__(self, query=ring_query, fade=ring_fade):
        self.query, self.fade = query, fade
        self.value = self.lit = self.since = self.zero_at = self.polled_at = self.asleep = self.ready_at = None
        self.target = None
        self.resumed_until = self.check_at = 0.0
        self.attempts = 0
        # Kept across sleeps, so rings that never came back are tried again after the next one.
        self.pending = False
        self.wrote = False

    def waking(self, now):
        return now < self.resumed_until

    def restoring(self, now):
        return self.pending and self.waking(now)

    def remember(self, value):
        if value:
            self.lit, self.pending, self.wrote = value, False, False

    def choose(self, value):
        """A brightness set in Legate, where 0 is a choice too."""
        self.pending = False
        self.remember(value)

    def interrupted(self, value):
        """True for a level of Legate's own fade that the controller dropped off in the middle of."""
        return self.wrote and value != self.target and value in ring_levels(self.target)

    def step(self, now, asleep, enabled=True):
        """Returns the brightness written, or None."""
        if self.asleep is not None and asleep - self.asleep > 1:
            self.resume(now)
        self.asleep, self.polled_at = asleep, now
        path = SYS / RING_LED / "brightness"
        try:
            value = int(path.read_text())
        except (OSError, ValueError):
            if self.waking(now):
                self.dropped(now)
            self.value = self.ready_at = None
            return None
        previous, self.value = self.value, value
        if value != previous:
            self.since = now
        if previous and not value:
            self.zero_at = now
        if self.ready_at is None and (SYS / RING_LED / "device/driver").exists():
            self.ready_at = now
        if not self.restoring(now):
            # Steam's fade changes the value several times a second; one that holds is a setting.
            if now - self.since >= RING_HOLD and not self.interrupted(value):
                self.remember(value)
            return None
        if self.attempts > RING_ATTEMPTS:
            return None
        if not enabled or self.ready_at is None or now - self.ready_at < RING_READY or now < self.check_at:
            return None
        try:
            self.query()
        except OSError:
            return None
        value = int(path.read_text())
        if value and not self.interrupted(value):
            self.pending = self.wrote = False
            return None
        self.attempts += 1
        if self.attempts > RING_ATTEMPTS:
            LOG.warning("Ring brightness still %s after %s attempts", value, RING_ATTEMPTS)
            return None
        self.wrote, self.check_at = True, now + RING_CHECK
        self.fade(path, self.target)
        return self.target

    def dropped(self, now):
        """The controller can reconnect more than once after a wake and lose a restore that had already landed."""
        # The kernel sets a departing LED to 0, which a poll can catch.
        lit = self.value or (self.zero_at is not None and now - self.zero_at <= RING_DEPART)
        if not self.pending and lit and self.lit:
            LOG.info("Controller reconnected again after wake, checking ring brightness %s", self.lit)
            self.target, self.pending = self.lit, True
        if self.pending:
            self.attempts, self.check_at = 0, 0.0

    def resume(self, now):
        # A poll can miss the end of the fade, so rings still lit at the last poll count too.
        # Measured to the last poll, not now: CLOCK_MONOTONIC kept running for ~30 s of an 18 h s2idle sleep.
        dimmed = bool(self.value) or (self.zero_at is not None and self.polled_at - self.zero_at <= RING_FADE)
        LOG.info("Wake: ring brightness %s, last lit %s, dimmed for sleep %s, restore still due %s",
                 self.value, self.lit, dimmed, self.pending)
        if (dimmed or self.pending) and self.lit:
            self.wrote = self.wrote and self.pending
            self.target, self.attempts, self.pending = self.lit, 0, True
            self.resumed_until, self.check_at = now + RING_WAIT, 0.0
            self.ready_at = now + RING_RESUME_GRACE
        self.zero_at = None


RINGS = RingKeeper()


def ring_step():
    restored = RINGS.step(time.monotonic(), asleep_seconds(), read_prefs()["ring_restore"])
    if restored is not None:
        LOG.info("Ring brightness restored to %s after sleep", restored)


async def ring_loop():
    # Not under LOCK: panel calls hold it for seconds, and a missed poll can miss the brightness before Steam's fade.
    await forever("Ring brightness", lambda: asyncio.to_thread(ring_step),
                  lambda: asyncio.sleep(RING_FAST_POLL if RINGS.waking(time.monotonic()) else RING_POLL))


# The power button light's colours in Lenovo's user guide: blue, white, red and purple.
PROFILE_COLORS = {"Quiet": "0 60 255", "Balanced": "255 255 255", "Performance": "255 0 0", "Custom": "160 0 255"}
SYNC_POLL = 1
SYNC_WRITES = 5
SYNC_WINDOW = 60.0


def light_profile():
    """The firmware's mode, which the power button light follows."""
    profile = gamezone_profile()
    if profile is None and fan.available(SYS):
        return fan.thermal()
    return profile or kernel_profile()


class RingSync:
    """Gives the rings the power button light's colour. Brightness and effect stay as they are."""

    def __init__(self, query=ring_query):
        self.query = query
        self.reset()

    def reset(self):
        self.profile = self.seen = None
        self.writes, self.blocked = [], False

    def read(self):
        base = SYS / RING_LED
        return int((base / "brightness").read_text()), " ".join((base / "multi_intensity").read_text().split())

    def step(self, now, profile):
        """Returns the profile whose colour was written, or None."""
        if profile != self.profile:
            self.profile, self.writes, self.blocked = profile, [], False
        base = SYS / RING_LED
        if profile not in PROFILE_COLORS or RINGS.restoring(now) or not (base / "device/driver").exists():
            self.seen = None
            return None
        wanted = scale(PROFILE_COLORS[profile], base)
        previous, self.seen = self.seen, self.read()
        # A colour write also sends the brightness, so wait until a fade has settled and leave dark rings alone.
        if self.blocked or self.seen != previous or self.seen[1] == wanted or not self.seen[0]:
            return None
        self.writes = [at for at in self.writes if now - at < SYNC_WINDOW]
        if len(self.writes) >= SYNC_WRITES:
            self.blocked = True
            LOG.warning("Ring colour keeps changing back, left alone until the power profile changes")
            return None
        # The cached brightness can differ from the controller's, and the write would send the cached one.
        self.query()
        brightness, color = self.read()
        if not brightness or color == wanted:
            return None
        self.writes.append(now)
        (base / "multi_intensity").write_text(wanted + "\n")
        self.query()
        self.seen = self.read()
        return profile


SYNC = RingSync()


def sync_step():
    written = SYNC.step(time.monotonic(), light_profile())
    if written:
        LOG.info("Ring colour set for the %s profile", written)


async def sync_check():
    if read_prefs()["ring_sync"]:
        async with LOCK:
            await asyncio.to_thread(sync_step)


async def sync_loop():
    await forever("Ring colour", sync_check, lambda: asyncio.sleep(SYNC_POLL))


def show_ring_color():
    """Chroma and Rainbow ignore the ring colour."""
    effect = controls({"effect"}).get("effect")
    if effect and effect[2] in ("chroma", "rainbow"):
        write("effect", "monocolor")


def pref_rows():
    return [dict(id="pref/"+k, label=k, value=str(v).lower(), section="Prefs", options=["false","true"])
            for k, v in read_prefs().items() if type(v) is bool]


SWITCHES = {
    "charge_limit": ("Limit charging to 80%", "Power", lambda s: power.charge_limit(s)),
    "power_light": ("Power button light", "Power", lambda s: power.power_light(s)),
    "sleep_light": ("Light while asleep", "Power", lambda s: power.power_light(s, sleep=True)),
    "full_speed": ("Full fan speed", "Cooling", lambda s: power.full_speed(s)),
}


def switch_rows(*keys):
    """Firmware switches. One without an interface has no row; one that cannot be read right now is marked."""
    rows = []
    for key in keys:
        label, section, read = SWITCHES[key]
        row = dict(id=key, label=label, value="", section=section, options=["false", "true"])
        try:
            value = read(SYS)
        except (OSError, ValueError) as exc:
            LOG.warning("%s unavailable: %s", label, exc)
            rows.append(dict(row, unavailable=True))
        else:
            if value is not None:
                rows.append(dict(row, value=str(value).lower()))
    return rows


def boost_rows():
    if not boost.supported(SYS):
        return []
    labels = {"boost_slow": "Slow boost (SPPT)", "boost_fast": "Fast boost (FPPT)"}
    return [dict(id=key,label=label,value=str(offset),section="Boost",options=[str(c) for c in boost.CHOICES])
            for (key, label), offset in zip(labels.items(), boost_offsets())]


def wheel_rows():
    if not (input_manager() and native.device(SYS) and wheel.available()):
        return []
    return [dict(id="wheel_click",label="Wheel click",value=wheel_action(),section="Controller",options=wheel.OPTIONS)]


def rows_after(key):
    """The rows a change to `key` can affect, or None when everything has to be read again."""
    if key == "pref/ring_sync":
        rows = pref_rows() + driver_rows({*LIGHT, *COLOR_KEYS})
    elif key.startswith("pref/"):
        rows = pref_rows()
    elif key in SWITCHES:
        rows = switch_rows(key)
    elif key in ("boost_slow", "boost_fast"):
        rows = boost_rows()
    elif key == "wheel_click":
        rows = wheel_rows()
    elif key == "right_gyro":
        rows = gyro_rows()
    elif key in COLOR_KEYS:
        rows = driver_rows(COLOR_KEYS)
    elif key in ("brightness", "speed", "auto_sleep") or key in FIELDS:
        rows = driver_rows({key})
    elif key in LIGHT:
        rows = driver_rows({*LIGHT, *COLOR_KEYS})
    elif key == "fan_original":
        return []
    else:
        return None
    return rows or None


def change_setting(key, value):
    message = update(key, value)
    return dict(message=message, rows=rows_after(key))


def extra():
    rows = pref_rows()
    manager = input_manager()
    if manager:
        rows.append(dict(id="input_manager", label="Input manager", value=manager,
                         section="Info", options=[]))
    try:
        _,mode=controller_mode()
    except (OSError,ValueError):
        pass
    else:
        rows.append(dict(id="controller_os",label="Controller OS mode",value=mode,
                         section="Controller",options=["linux","windows"]))
    if native.device(SYS):
        rows.append(dict(id="firmware",label="Controller firmware",value="",section="Firmware",
                         options=list(native.plugin_fields(ACTIONS)),actions=list(ACTIONS)))
    rows.extend(wheel_rows())
    rows.extend(switch_rows("charge_limit", "power_light", "sleep_light"))
    if fan.supported(SYS):
        rows.extend(switch_rows("full_speed"))
        rows.append(dict(id="fan",label="Fan curve",value="Ready" if fan.available(SYS) else "Missing",
                         section="Cooling",options=list(fan.MODES.values()),
                         platform=kernel_profile()))
    rows.extend(boost_rows())
    node = pad.source(SYS)
    if (node and Path("/dev/uinput").exists()) or RELAY.status!="Stopped" or RELAY.error:
        rows.append(dict(id="relay",label="Virtual gamepad",value=RELAY.status,error=RELAY.error,
                         section="Input",options=["Start","Stop","Reset"]))
        for k,opts in pad.options().items():
            rows.append(dict(id="soft/"+k,label=k,value=RELAY.cfg[k],options=opts,
                             section="Buttons" if k.startswith("Map ") else "Analog"))
    return rows


def update(key,value):
    if key=="controller_os":
        if value not in ("linux","windows") or RELAY.status!="Stopped":
            raise ValueError("Stop the virtual gamepad and select Linux or Windows")
        path,current=controller_mode()
        if current!=value:
            try:
                legion_rear.rear_mode(SYS,legion_rear.rear_identity(SYS),value)
            except OSError as exc:
                raise OSError("Mode unverified. Press Refresh before retrying. "+str(exc)) from exc
        return ""
    if key.startswith("pref/"):
        if type(PREFS.get(key[5:])) is not bool or value not in ("true","false"):
            raise ValueError("Unknown preference")
        if key=="pref/ring_sync":
            if value=="true":
                show_ring_color()
            SYNC.reset()
        write_pref(key[5:], value=="true")
        if key=="pref/fan_restore":
            RESTORE.update(restored=False, blocked=False, note="")
        return ""
    if key=="fan_original":
        if value!="forget":
            raise ValueError("Unknown fan curve action")
        write_pref("fan_original", [])
        return ""
    if key in ("boost_slow","boost_fast"):
        if value not in map(str, boost.CHOICES) or not boost.supported(SYS):
            raise ValueError("Unavailable boost setting")
        write_pref(key, int(value))
        BOOST.reset()
        BOOST.step(SYS, *boost_offsets())
        return ""
    if key=="wheel_click":
        if value not in wheel.OPTIONS or not wheel.available():
            raise ValueError("Unavailable wheel click action")
        # Off is saved first, so the loop keeps trying if InputPlumber does not answer now.
        if value==wheel.OFF:
            write_pref(key, value)
        WHEEL.step(SYS, value)
        write_pref(key, value)
        return ""
    if key in ("charge_limit","power_light","sleep_light","full_speed"):
        if value not in ("true","false"):
            raise ValueError("Expected on or off")
        if key=="charge_limit":
            power.set_charge_limit(SYS,value=="true")
        elif key=="full_speed":
            power.set_full_speed(SYS,value=="true")
        else:
            power.set_power_light(SYS,value=="true",sleep=key=="sleep_light")
        return ""
    if key=="relay":
        if value=="Start":
            node = pad.source(SYS)
            if not node:
                raise ValueError("No unique XInput controller")
            RELAY.start(node)
        elif value in ("Stop","Reset"):
            RELAY.close()
            RELAY.error = ""
            if value=="Reset":
                RELAY.cfg = {k:v[0] for k,v in pad.options().items()}
        else:
            raise ValueError("Invalid relay command")
        return ""
    if key.startswith("soft/"):
        name = key[5:]
        if value not in pad.options().get(name,[]):
            raise ValueError("Invalid controller setting")
        RELAY.cfg = {**RELAY.cfg,name:value}
        return "" if RELAY.status=="Active" else "Saved. Applies when the virtual gamepad starts."
    if key=="right_gyro":
        if value not in ("true","false"):
            raise ValueError("Expected on or off")
        before = native.configure(SYS,ACTIONS,"Right gyro",None,"")
        native.configure(SYS,ACTIONS,"Right gyro",[value],before["token"])
        return ""
    return write(key,value)


@contextmanager
def settings_session():
    # Rebind may recreate the HID device in Linux mode. Preserve Windows only
    # across our own transaction, never across an unrelated reconnect.
    previous=None
    if fan.supported(SYS):
        try:
            path,mode=controller_mode()
            if mode=="windows":
                previous=(path.parent.parent,legion_usb.locate(SYS)[2:])
        except (ValueError,OSError):
            pass
    claimed=False
    try:
        with legion_usb.session(SYS) as send:
            claimed=True
            yield send
    finally:
        if claimed and previous is not None:
            try:
                legion_usb.settle(2)
                path,mode=controller_mode()
                if (path.parent.parent,legion_usb.locate(SYS)[2:])!=previous:
                    raise ValueError("Controller changed")
                if mode=="linux":
                    legion_rear.rear_mode(SYS,(path.parent.parent.parent,*previous[1]),"windows")
            except (OSError,ValueError) as exc:
                raise OSError("Windows mode unconfirmed. Press Refresh, then reload controller settings. "+str(exc)) from exc


def rear_record(key,target):
    label=NAMES[target]
    return dict(values=[label if target else "Unassigned"],
                token="01"+legion_rear.rear_row(key,target).hex(),transport="usb",rear=True)


def edit_rear(key,values,expected):
    if not isinstance(values,list) or len(values)!=1 or not isinstance(values[0],str):
        raise ValueError("Choose a rear button assignment")
    target=0 if values[0]=="Clear" else ACTIONS.get(values[0])
    if target is None or expected not in {
            "01"+legion_rear.rear_row(key,n).hex() for n in ACTIONS.values() if n!=target}:
        raise ValueError("Read the rear button again before editing")
    device=legion_rear.rear_identity(SYS)
    _,mode=legion_rear.rear_state(SYS,device)
    legion_rear.check_device(SYS,mode)
    try:
        with legion_rear.rear_session(SYS,device) as send:
            before=legion_rear.rear_snapshot(send)
            if "01"+before[key].hex()!=expected:
                raise ValueError("Mapping changed. Refresh before editing.")
            legion_rear.backup_edit(before,mode,key,target)
            legion_usb.checkpoint()
            if legion_rear.rear_snapshot(send)!=before:
                raise ValueError("Mappings changed during setup. No write.")
            wanted={**before,key:legion_rear.rear_row(key,target)}
            legion_rear.rear_write(send,key,target)
            if legion_rear.rear_snapshot(send)!=wanted:
                raise OSError("Unexpected mapping readback. Refresh before retrying.")
        legion_usb.checkpoint()
        with legion_rear.rear_session(SYS,device) as send:
            if legion_rear.rear_snapshot(send)!=wanted:
                raise OSError("Mappings changed after reconnect. Refresh before retrying.")
    finally:
        legion_rear.rear_mode(SYS,device,mode)
    return rear_record(key,target)


# On the test unit (8APU1) the controller stops answering on the claimed interface after a
# layout SET until it is claimed again, so in-session readback only adds delay.
CONFIRM_ON_NEW_SESSION = {"Layout"}


def confirm_writes(written):
    legion_usb.checkpoint()
    time.sleep(1)
    fields = native.plugin_fields(ACTIONS)
    with settings_session() as send:
        records = {name: native.transaction(send,fields[name],ACTIONS,None,"") for name in written}
    if any(bytes.fromhex(records[name]["token"]) != raw for name, raw in written.items()):
        raise OSError("Write not confirmed after reconnecting. Reload before retrying.")
    return records


def direct_batch(changes):
    """Runs every (name, values, expected token) in one claimed session: each claim pauses controller input."""
    fields = native.plugin_fields(ACTIONS)
    records, written = {}, {}
    try:
        with settings_session() as send:
            for name, values, expected in changes:
                legion_usb.checkpoint()
                spec = fields[name]
                try:
                    records[name] = native.transaction(send,spec,ACTIONS,values,expected,
                                                       confirm_elsewhere=spec[0] in CONFIRM_ON_NEW_SESSION)
                except native.UnverifiedWrite as exc:
                    if exc.written:
                        written[name] = exc.written
                    raise
                if values is not None:
                    written[name] = bytes.fromhex(records[name]["token"])
    except OSError as exc:
        if set(written) != {name for name, _, _ in changes}:
            raise
        # An acknowledged write can still fail its readback or the driver handback.
        LOG.warning("Confirming %s after: %s", ", ".join(written), exc)
        try:
            return confirm_writes(written)
        except OSError as confirm_error:
            raise exc from confirm_error
    if any([record.pop("unconfirmed", False) for record in records.values()]):
        return confirm_writes(written)
    return records


def direct_config(name, values, expected):
    return direct_batch([(name, values, expected)])[name]


ANALOG = tuple(f"{side} {kind}" for side in ("Left", "Right") for kind in ("Trigger", "Dead zone", "Curve"))


def save_analog(changes, transport):
    if not isinstance(changes, list) or not changes or any(
            not isinstance(c, list) or len(c)!=3 or c[0] not in ANALOG or c[1] is None for c in changes):
        raise ValueError("Unsupported controller settings")
    if len({c[0] for c in changes})!=len(changes):
        raise ValueError("Each setting can change only once")
    if transport=="usb":
        records = direct_batch(changes)
    elif transport=="hid":
        records = {}
        for name, values, expected in changes:
            legion_usb.checkpoint()
            records[name] = native.configure(SYS,ACTIONS,name,values,expected)
    else:
        raise ValueError("Read the controller before choosing a write connection")
    return {name: dict(record,transport=transport) for name, record in records.items()}


def route_config(name, values, expected, transport):
    # Only a failed GET can change transport. A SET may have already succeeded.
    if values is not None and name.startswith("Map "):
        if name[4:] in native.REAR and transport=="usb":
            return edit_rear(native.REAR[name[4:]],values,expected)
        raise ValueError("Only rear buttons are editable via Direct USB")
    if transport not in ("auto","hid","usb"):
        raise ValueError("Unknown controller connection")
    if transport=="auto" and values is not None:
        raise ValueError("Read the controller before choosing a write connection")
    if transport!="usb":
        try:
            result = native.configure(SYS,ACTIONS,name,values,expected)
            return dict(result,transport="hid")
        except TimeoutError:
            if transport!="auto" or values is not None:
                raise
    return dict(direct_config(name,values,expected),transport="usb")


def read_firmware_panel(mode):
    if mode not in ("hid","auto","usb"):
        raise ValueError("Unknown connection")
    fields = native.plugin_fields(ACTIONS)

    def collect(send=None):
        records = {}
        timeouts = 0
        for name,spec in fields.items():
            legion_usb.checkpoint()
            try:
                if send is None:
                    record = native.configure(SYS,ACTIONS,name,None,"")
                else:
                    record = native.transaction(send,spec,ACTIONS,None,"")
                records[name] = dict(record,transport="usb" if send else "hid")
                timeouts = 0
            except ValueError:
                # Unknown records stay unavailable, never writable.
                timeouts = 0
            except TimeoutError:
                if send is None and mode=="auto":
                    raise
                timeouts += 1
                if timeouts>=3:
                    break
        return records

    if mode!="usb":
        try:
            return mark_rear(collect())
        except TimeoutError:
            if mode!="auto":
                raise
    with settings_session() as send:
        result=collect(send)
    return mark_rear(result)


def mark_rear(result):
    """Rear mappings are edited over Direct USB whichever way they were read, on known firmware only."""
    try:
        _,os_mode=controller_mode()
        legion_rear.check_device(SYS,os_mode)
    except (OSError,ValueError):
        return result
    for label,key in native.REAR.items():
        name="Map "+label
        if name in result:
            raw=bytes.fromhex(result[name]["token"])
            record=rear_record(key,raw[3])
            if record["token"]==result[name]["token"]:
                result[name]=record
    return result


class Plugin:
    async def _main(self):
        self.restore = asyncio.create_task(restore_loop())
        self.rings = asyncio.create_task(ring_loop())
        self.sync = asyncio.create_task(sync_loop())
        self.boost = asyncio.create_task(boost_loop())
        self.updates = asyncio.create_task(update_loop())
        self.wheel = asyncio.create_task(wheel_loop())

    async def _unload(self):
        # Decky kills the process 5 s after asking it to stop, so a running controller operation is cut short.
        legion_usb.STOPPING.set()
        tasks = [t for t in (getattr(self, n, None) for n in ("restore", "rings", "sync", "boost", "updates", "wheel")) if t]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # No step needs LOCK, and one failing must not skip the others.
        for name, close in (("Boost", lambda: BOOST.close(SYS)), ("Virtual gamepad", RELAY.close), ("Wheel click", WHEEL.close),
                            ("Update download", discard_download)):
            try:
                await asyncio.to_thread(close)
            except Exception as exc:
                LOG.warning("%s not released on unload: %s", name, exc)
        async with LOCK:
            pass

    @logged
    async def firmware_panel(self, mode):
        async with LOCK:
            if RELAY.status=="Active":
                raise ValueError("Stop the virtual gamepad before reading firmware settings")
            return await asyncio.to_thread(read_firmware_panel,mode)

    @logged
    async def firmware(self, name, values, expected, transport="auto"):
        async with LOCK:
            if RELAY.status=="Active":
                raise ValueError("Stop the virtual gamepad before editing firmware settings")
            return await asyncio.to_thread(route_config,name,values,expected,transport)

    @logged
    async def analog(self, changes, transport):
        async with LOCK:
            if RELAY.status=="Active":
                raise ValueError("Stop the virtual gamepad before editing firmware settings")
            return await asyncio.to_thread(save_analog,changes,transport)

    @logged
    async def thermal(self, target, expected):
        async with LOCK:
            if not fan.available(SYS):
                raise ValueError("Requires Lenovo 8APU1 and acpi_call")
            # Writing the profile behind the kernel's back would fight power-profiles-daemon and Steam.
            if target is not None and kernel_profile() is not None:
                raise ValueError("The system manages the power profile. Change it in Steam's Performance settings.")
            return await asyncio.to_thread(fan.thermal,target,expected)

    @logged
    async def cooling(self, points, expected):
        async with LOCK:
            if not fan.available(SYS):
                raise ValueError("Fan controls unavailable")
            return await asyncio.to_thread(fan_table,points,expected)

    @logged
    async def frontend_ready(self):
        """Called when the frontend loads: hands over toasts it has not shown and lets later ones be emitted."""
        queued, TOASTS["queue"] = TOASTS["queue"], []
        TOASTS["ready"] = True
        return [body for _, body in queued]

    @logged
    async def toast_shown(self, toast_id):
        TOASTS["queue"] = [item for item in TOASTS["queue"] if item[0] != toast_id]

    @logged
    async def update_status(self, check):
        """The newer version, or "" when there is none. Only `check` contacts GitHub."""
        if check:
            await find_update()
        return UPDATE["release"]["version"] if UPDATE["release"] else ""

    @logged
    async def download_update(self):
        release = UPDATE["release"]
        if not release:
            raise ValueError("No newer version found. Check for updates again.")
        discard_download()
        UPDATE["file"] = await asyncio.to_thread(updater.download, release)
        return dict(artifact=f"file://{UPDATE['file']}", version=release["version"], sha256=release["sha256"])

    @logged
    async def telemetry(self):
        async with LOCK:
            result = await asyncio.to_thread(power.telemetry,SYS)
            kernel = kernel_profile()
            extra = {"kernel": kernel} if kernel else {}
            if RESTORE["note"]:
                extra["restore"] = RESTORE["note"]
            if BOOST.note:
                extra["boost"] = BOOST.note
            return {**result, **extra}

    @logged
    async def battery(self):
        return await asyncio.to_thread(power.battery,SYS)

    @logged
    async def settings(self):
        async with LOCK:
            return await asyncio.to_thread(lambda: snapshot()+extra())

    @logged
    async def change(self, key, value):
        async with LOCK:
            try:
                return await asyncio.to_thread(change_setting, key, value)
            finally:
                if key in ("boost_slow", "boost_fast"):
                    BOOST_WAKE.set()
                elif key == "wheel_click":
                    WHEEL_WAKE.set()
