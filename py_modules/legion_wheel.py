"""Wheel click mapping through InputPlumber: drops its middle click and sends the chosen button or key instead."""
import json
import logging
import os
import re
import select
import shutil
import subprocess
import threading
from pathlib import Path

import legion_native as native

LOG = logging.getLogger("Legate")
OFF = "Off"
GAMEPAD = {"A": "South", "B": "East", "X": "North", "Y": "West", "LB": "LeftBumper", "RB": "RightBumper",
           "L3": "LeftStick", "R3": "RightStick", "Up": "DPadUp", "Down": "DPadDown", "Left": "DPadLeft",
           "Right": "DPadRight", "View": "Select", "Menu": "Start"}
TRIGGERS = {"LT": "LeftTrigger", "RT": "RightTrigger"}
KEYS = {"Escape": "KeyEsc", "Enter": "KeyEnter", "Space": "KeySpace", "Tab": "KeyTab",
        "Volume up": "KeyVolumeUp", "Volume down": "KeyVolumeDown", "Mute": "KeyMute"}
TARGETS = {**{name: "Gamepad:Button:" + code for name, code in GAMEPAD.items()},
           **{name: "Gamepad:Trigger:" + code for name, code in TRIGGERS.items()},
           **{name: "Keyboard:" + code for name, code in KEYS.items()}}
OPTIONS = [OFF, *TARGETS]

SERVICE = "org.shadowblip.InputPlumber"
DEVICE = "org.shadowblip.Input.CompositeDevice"
CALL_TIMEOUT = 2
CLICK_BYTE, CLICK_MASK = 21, 0x80

# InputPlumber 0.86.1 rejects middle click in its event filter and cannot translate mouse sources in a profile,
# but a profile mapping without targets drops the event.
MARK = "- name: Legate wheel click\n"
BLOCK = MARK + "  source_event:\n    mouse:\n      button: Middle\n  target_events: []\n"
OWN = re.compile(re.escape(MARK) + r"(?: .*\n?)*")


class BusError(OSError):
    pass


def available():
    return shutil.which("busctl") is not None


def busctl(*args):
    # Decky's bundled libraries would otherwise be loaded by the system's busctl.
    env = {key: value for key, value in os.environ.items() if key != "LD_LIBRARY_PATH"}
    try:
        result = subprocess.run(["busctl", "--system", "--auto-start=no", *args],
                                capture_output=True, text=True, timeout=CALL_TIMEOUT, env=env, check=False)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("InputPlumber did not answer") from exc
    if result.returncode:
        raise BusError(result.stderr.strip() or "InputPlumber refused the request")
    return result.stdout


def method(path, name, *args):
    reply = busctl("--json=short", "call", SERVICE, path, DEVICE, name, *args).strip()
    return json.loads(reply)["data"] if reply else []


def composites():
    try:
        paths = busctl("--list", "tree", SERVICE).split()
    except (BusError, FileNotFoundError):
        return []
    return [path for path in paths if re.search(r"/CompositeDevice\d+$", path)]


def handles(path, node):
    reply = busctl("--json=short", "get-property", SERVICE, path, DEVICE, "SourceDevicePaths")
    return "/dev/" + node in json.loads(reply)["data"]


def with_block(profile):
    if MARK in profile:
        return profile
    if profile.strip() in ("", "null"):
        return "version: 1\nkind: DeviceProfile\nname: Legate\nmapping:\n" + BLOCK
    changed, count = re.subn(r"^mapping:(?: \[\])?\n", lambda _: "mapping:\n" + BLOCK, profile, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("Unexpected InputPlumber profile")
    return changed


def without_block(profile):
    kept = OWN.sub("", profile)
    return re.sub(r"^mapping:\n(?!- )", "mapping: []\n", kept, flags=re.MULTILINE)


def change_profile(path, edit):
    before = method(path, "GetProfileYaml")[0]
    wanted = edit(before)
    if wanted != before:
        method(path, "LoadProfileFromYaml", "s", wanted)


def send(path, action, pressed):
    if action in TRIGGERS:
        value = ("d", "1.0" if pressed else "0.0")
    else:
        value = ("b", "true" if pressed else "false")
    method(path, "SendEvent", "sv", TARGETS[action], *value)


class WheelClick:
    def __init__(self, dev=Path("/dev")):
        self.dev = dev
        self.guard = threading.Lock()
        # None until checked: a killed Legate can leave its profile mapping behind.
        self.own: bool | None = None
        self.closed = False
        self.action = OFF
        self.node: str | None = None
        self.path: str | None = None
        self.worker: threading.Thread | None = None
        self.stop = threading.Event()

    def step(self, sys, action):
        """Sets the mapping up, or again after a reconnect or an InputPlumber restart."""
        with self.guard:
            if self.closed:
                return
            if action == OFF:
                self._release()
                return
            try:
                self._follow(sys, action)
            except (OSError, ValueError):
                # Never leave the click dropped with nothing sent in its place.
                self._release()
                raise

    def _follow(self, sys, action):
        node = native.device(sys)
        if not node:
            raise OSError("Controller not found")
        self.action = action
        reading = node.name == self.node and self.worker and self.worker.is_alive()
        if not reading or not handles(self.path, node.name):
            self._stop_reader()
            path = next((path for path in composites() if handles(path, node.name)), None)
            if not path:
                raise OSError("InputPlumber is not handling the controller")
            self._start_reader(node.name, path)
        self.own = True
        change_profile(self.path, with_block)

    def _start_reader(self, node, path):
        fd = os.open(self.dev / node, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        self.stop.clear()
        self.node, self.path = node, path
        self.worker = threading.Thread(target=self._run, args=(fd, path), daemon=True)
        self.worker.start()

    def _stop_reader(self):
        self.stop.set()
        if self.worker:
            self.worker.join(CALL_TIMEOUT)
            if self.worker.is_alive():
                raise OSError("Wheel reader still closing")
        self.worker = self.node = self.path = None

    def _release(self):
        self._stop_reader()
        if self.own is not False:
            for path in composites():
                change_profile(path, without_block)
            self.own = False

    def _run(self, fd, path):
        sent = None
        try:
            for pressed in clicks(fd, self.stop):
                if pressed:
                    sent = self.action
                    self._send(path, sent, True)
                elif sent:
                    self._send(path, sent, False)
                    sent = None
        except OSError as exc:
            LOG.info("Wheel reader stopped: %s", exc)
        finally:
            os.close(fd)
            if sent:
                self._send(path, sent, False)

    @staticmethod
    def _send(path, action, pressed):
        try:
            send(path, action, pressed)
        except OSError as exc:
            LOG.warning("Wheel click %s not sent: %s", action, exc)

    def close(self):
        with self.guard:
            self.closed = True
            self._release()


def clicks(fd, stop):
    """Yields each change of the wheel button from the live gamepad report."""
    held = None
    while not stop.is_set():
        if not select.select([fd], [], [], .2)[0]:
            continue
        frame = os.read(fd, 128)
        if not frame:
            return
        if len(frame) != 64 or frame[:2] != b"\x04\x3c":
            continue
        pressed = bool(frame[CLICK_BYTE] & CLICK_MASK)
        # A wheel already held when reading starts is not a new click.
        if held is not None and pressed != held:
            yield pressed
        held = pressed
