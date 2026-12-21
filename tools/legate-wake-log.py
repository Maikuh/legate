#!/usr/bin/env python3
"""Passive log of the controller across boot, sleep and wake. Read only: sends nothing to the controller.

Meant to run for days until the rare "controllers stay off" case happens:

    sudo python3 legate-wake-log.py                     run in the foreground (Ctrl+C to stop)
    sudo python3 legate-wake-log.py --mark "pads dead"  add a note to the running log

Logs only changes: USB presence, driver binding, the vendor hidraw node, whether 04 3c reports flow
(and their link-state bytes), the stick rings' cached brightness and colour, gamepad evdev activity,
InputPlumber, and matching kernel messages. Every resume or device change starts 90 s of per-second
detail. Never logs key codes or keyboard input.

--lighting also reads the rings' enabled, effect, mode, profile and speed 10 s after start and after each
resume. The driver answers those by querying the controller (read-only GETs), so it is off by default.
"""
import argparse
import errno
import os
import select
import struct
import sys
import time
from pathlib import Path

LOG = Path("/var/log/legate-wake.log")
MAX_LOG = 2 * 1024 * 1024
CONTROLLER = "0003:17EF:61EB."
VENDOR_PAGE = bytes.fromhex("06a0ff")
GAMEPAD = b"\x04\x3c"
BTN_SOUTH = 0x130
EV_KEY = 1
INPUT_EVENT = struct.Struct("llHHi")
# Lenovo marks both halves asleep after 3 s without a report (LEGOKZHandle watchdog).
REPORT_SILENCE = 3.0
FOCUS = 90.0
IDLE = 300.0
HEARTBEAT = 600.0
# If bytes 4/7/8 change this often they are not link states; stop logging them until the next heartbeat.
LINK_BUDGET = 30
# Lenovo reads byte 4 and the left/right link states from bytes 7 and 8 of this report.
STATE_BYTES = (4, 7, 8)
LEDS = "class/leds/go:rgb:joystick_rings"
# brightness and multi_intensity are the driver's cached values; reading them sends nothing.
LED_CACHED = ("brightness", "multi_intensity")
# Each of these makes the driver send a GET to the controller.
LED_QUERIED = ("enabled", "effect", "mode", "profile", "speed")
LIGHTING_DELAY = 10.0
# Controller replies to lighting commands, from anyone: hid-lenovo-go, InputPlumber or Steam writing hidraw.
CONFIG_REPLY = b"\x04\x00"
REPLY_NAMES = {0x04: "SET_FEATURE", 0x0f: "GET_RGB", 0x10: "SET_RGB"}
RGB_INDEX = {0x01: "all", 0x02: "mode", 0x03: "profile select", 0x04: "profile 1", 0x05: "profile 2", 0x06: "profile 3"}
REPLY_BUDGET = 60
# Plain "lenovo" also matches every ACPI table line at boot, so match the controller driver names only.
KMSG_WORDS = ("17ef", "hid-lenovo-go", "lenovo_go", "joystick_rings", "pm: suspend", "pm: resume",
              "usb disconnect", "new full-speed", "new high-speed", "reset full-speed", "reset high-speed",
              "inputplumber")


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


class Log:
    def __init__(self, path, echo):
        self.path, self.echo = path, echo

    def __call__(self, text):
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n"
        try:
            if self.path.exists() and self.path.stat().st_size > MAX_LOG:
                self.path.replace(self.path.with_name(self.path.name + ".1"))
            with self.path.open("a") as out:
                out.write(line)
        except OSError as exc:
            print(f"cannot write {self.path}: {exc}", file=sys.stderr)
        if self.echo:
            print(line, end="", flush=True)


def usb_devices(sys_root):
    found = set()
    for dev in (sys_root / "bus/usb/devices").glob("*"):
        if read(dev / "idVendor") == "17ef":
            found.add(f"{dev.name} 17ef:{read(dev / 'idProduct')}")
    return found


def bound_controllers(sys_root):
    return {p.name for p in (sys_root / "bus/hid/drivers/hid-lenovo-go").glob(CONTROLLER + "*")}


def vendor_hidraw(sys_root):
    for node in sorted((sys_root / "class/hidraw").glob("hidraw*")):
        device = (node / "device").resolve()
        if not device.name.startswith(CONTROLLER):
            continue
        try:
            descriptor = (device / "report_descriptor").read_bytes()
        except OSError:
            continue
        if descriptor.startswith(VENDOR_PAGE) and b"\x85\x05" in descriptor:
            return node.name
    return None


def has_key(bitmap, code):
    # sysfs prints unsigned longs, most significant word first, without leading zeros.
    bits = struct.calcsize("L") * 8
    words = bitmap.split()[::-1]
    index, bit = divmod(code, bits)
    return index < len(words) and bool(int(words[index], 16) >> bit & 1)


def gamepads(sys_root):
    found = {}
    for node in (sys_root / "class/input").glob("event*"):
        keys = read(node / "device/capabilities/key")
        if keys and has_key(keys, BTN_SOUTH):
            found[node.name] = read(node / "device/name") or "?"
    return found


def inputplumber(proc_root):
    for proc in proc_root.glob("[0-9]*"):
        if read(proc / "comm") == "inputplumber":
            return True
    return False


def led_cached(sys_root):
    led = sys_root / LEDS
    if not led.exists():
        return None
    return " ".join(f"{name}={read(led / name)}" for name in LED_CACHED)


def led_queried(sys_root):
    led = sys_root / LEDS
    values = []
    for name in LED_QUERIED:
        try:
            values.append(f"{name}={(led / name).read_text().strip()}")
        except OSError as exc:
            values.append(f"{name}=error({exc.strerror or exc})")
    return " ".join(values)


def snapshot(sys_root, proc_root):
    return {
        "usb": usb_devices(sys_root),
        "driver": bound_controllers(sys_root),
        "hidraw": vendor_hidraw(sys_root),
        "gamepads": gamepads(sys_root),
        "led": led_cached(sys_root),
        "inputplumber": inputplumber(proc_root),
    }


def describe_change(key, old, new):
    if isinstance(new, set):
        parts = [f"-{v}" for v in sorted(old - new)] + [f"+{v}" for v in sorted(new - old)]
        return f"{key} " + " ".join(parts)
    if isinstance(new, dict):
        parts = [f"-{k} ({old[k]})" for k in sorted(old.keys() - new.keys())]
        parts += [f"+{k} ({new[k]})" for k in sorted(new.keys() - old.keys())]
        return f"{key} " + " ".join(parts)
    return f"{key} {old} -> {new}"


def changes(old, new):
    return [describe_change(k, old[k], new[k]) for k in new if old.get(k) != new[k]]


def suspended_seconds():
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)


def kmsg_line(record):
    head, _, message = record.partition(";")
    fields = head.split(",")
    message = message.split("\n", 1)[0]
    if len(fields) < 3 or not any(w in message.lower() for w in KMSG_WORDS):
        return None
    return f"kernel [{int(fields[2]) / 1e6:.3f}] {message}"


class Watcher:
    def __init__(self, log, sys_root=Path("/sys"), proc_root=Path("/proc"), dev_root=Path("/dev"), lighting=False):
        self.log, self.sys, self.proc, self.dev = log, sys_root, proc_root, dev_root
        self.lighting = lighting
        self.lighting_at = None
        self.state = snapshot(sys_root, proc_root)
        self.hid_fd = self.hid_name = None
        self.event_fds = {}
        self.last_report = self.link = self.link_now = None
        self.link_changes = self.replies = 0
        self.flowing = False
        self.active = {}
        self.counts = {}
        self.focus_until = 0.0
        self.kmsg = None

    def start(self):
        self.log(f"start boot={read(self.proc / 'sys/kernel/random/boot_id')} uptime={read(self.proc / 'uptime')}")
        for key, value in self.state.items():
            self.log(f"{key} {sorted(value) if isinstance(value, set) else value}")
        self.open_kmsg()
        self.reopen()
        self.focus("start")

    def focus(self, reason):
        self.focus_until = time.monotonic() + FOCUS
        if self.lighting and reason in ("start", "resume"):
            self.lighting_at = time.monotonic() + LIGHTING_DELAY
        self.counts = {}
        self.log(f"detail {int(FOCUS)} s ({reason})")

    def open_kmsg(self):
        try:
            self.kmsg = os.open(self.dev / "kmsg", os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            self.log(f"kmsg unavailable: {exc}")
            return
        uptime = float((read(self.proc / "uptime") or "0 0").split()[0])
        if uptime > 300:
            os.lseek(self.kmsg, 0, os.SEEK_END)

    def reopen(self):
        name = self.state["hidraw"]
        if name != self.hid_name or self.hid_fd is None:
            if self.hid_fd is not None:
                os.close(self.hid_fd)
            self.hid_fd, self.hid_name = self.open_node(name), name
            self.last_report = self.link = self.link_now = None
        for node in set(self.event_fds) - set(self.state["gamepads"]):
            os.close(self.event_fds.pop(node))
        for node in set(self.state["gamepads"]) - set(self.event_fds):
            fd = self.open_node(node)
            if fd is not None:
                self.event_fds[node] = fd

    def open_node(self, name):
        if name is None:
            return None
        try:
            return os.open(self.dev / ("input/" + name if name.startswith("event") else name),
                           os.O_RDONLY | os.O_NONBLOCK)
        except OSError as exc:
            self.log(f"cannot open {name}: {exc}")
            return None

    def count(self, key, amount=1):
        self.counts[key] = self.counts.get(key, 0) + amount

    def on_hid(self):
        if self.hid_fd is None:
            return
        try:
            data = os.read(self.hid_fd, 64)
        except OSError as exc:
            if exc.errno != errno.EAGAIN:
                self.log(f"{self.hid_name} read failed: {exc}")
                os.close(self.hid_fd)
                self.hid_fd = None
            return
        header = data[:2]
        self.count("hid " + header.hex(" "))
        if header == CONFIG_REPLY and len(data) >= 11 and data[2] in REPLY_NAMES:
            self.log_reply(data)
        if header != GAMEPAD or len(data) < 9:
            return
        self.last_report = time.monotonic()
        if not self.flowing:
            self.flowing = True
            self.log("04 3c reports started")
        self.link_now = tuple(data[i] for i in STATE_BYTES)

    def log_reply(self, data):
        self.replies += 1
        if self.replies > REPLY_BUDGET + 1:
            return
        if self.replies > REPLY_BUDGET:
            self.log("lighting replies muted until next heartbeat")
            return
        name = REPLY_NAMES[data[2]]
        index = RGB_INDEX.get(data[3], f"{data[3]:02x}") if name != "SET_FEATURE" else f"feature {data[3]:02x}"
        self.log(f"reply {name} {index} dev {data[4]:02x} data {data[5:11].hex(' ')}")

    def log_link(self):
        if self.link_now is None or self.link_now == self.link:
            return
        self.link_changes += 1
        if self.link_changes <= LINK_BUDGET:
            hexed = lambda link: " ".join(f"{b:02x}" for b in link)
            self.log(f"04 3c bytes 4/7/8 {hexed(self.link_now)}" + ("" if self.link is None else f" (was {hexed(self.link)})"))
        elif self.link_changes == LINK_BUDGET + 1:
            self.log("04 3c bytes 4/7/8 change too often to be link states; muted until next heartbeat")
        self.link = self.link_now

    def on_event(self, node, fd):
        try:
            data = os.read(fd, INPUT_EVENT.size * 64)
        except OSError as exc:
            if exc.errno != errno.EAGAIN:
                os.close(self.event_fds.pop(node))
            return
        events = [INPUT_EVENT.unpack_from(data, i) for i in range(0, len(data) - INPUT_EVENT.size + 1, INPUT_EVENT.size)]
        presses = sum(1 for _, _, kind, _, value in events if kind == EV_KEY and value == 1)
        self.count(f"{node} events", len(events))
        self.count(f"{node} presses", presses)
        if node not in self.active:
            self.log(f"{node} ({self.state['gamepads'].get(node)}) active")
        self.active[node] = time.monotonic()

    def on_kmsg(self):
        if self.kmsg is None:
            return
        while True:
            try:
                record = os.read(self.kmsg, 8192).decode(errors="replace")
            except OSError as exc:
                if exc.errno == errno.EPIPE:
                    continue
                return
            line = kmsg_line(record)
            if line:
                self.log(line)

    def tick(self, now):
        self.log_link()
        if self.lighting_at is not None and now >= self.lighting_at:
            self.lighting_at = None
            self.log("lighting " + led_queried(self.sys))
            # GET replies refresh the driver's cached brightness and colour; attribute that here, not to a writer.
            cached = led_cached(self.sys)
            if cached != self.state["led"]:
                self.log(f"led refreshed by lighting read: {self.state['led']} -> {cached}")
                self.state["led"] = cached
        if self.flowing and self.last_report and now - self.last_report > REPORT_SILENCE:
            self.flowing = False
            self.log(f"04 3c reports stopped ({REPORT_SILENCE:.0f} s silent)")
        for node, seen in list(self.active.items()):
            if now - seen > IDLE:
                del self.active[node]
                self.log(f"{node} idle {int(IDLE)} s")
        new = snapshot(self.sys, self.proc)
        diff = changes(self.state, new)
        self.state = new
        if diff:
            for line in diff:
                self.log(line)
            self.reopen()
            self.focus("device change")
        if now < self.focus_until:
            self.log("1s " + (" ".join(f"{k}={v}" for k, v in sorted(self.counts.items())) or "nothing"))
        self.counts = {}

    def run(self):
        self.start()
        suspended = suspended_seconds()
        next_tick = next_beat = time.monotonic()
        while True:
            fds = [fd for fd in [self.hid_fd, self.kmsg, *self.event_fds.values()] if fd is not None]
            for fd in select.select(fds, [], [], .25)[0]:
                if fd == self.hid_fd:
                    self.on_hid()
                elif fd == self.kmsg:
                    self.on_kmsg()
                else:
                    node = next((n for n, f in self.event_fds.items() if f == fd), None)
                    if node:
                        self.on_event(node, fd)
            now = time.monotonic()
            slept = suspended_seconds() - suspended
            if slept > 1:
                suspended += slept
                self.log(f"resume after {slept:.0f} s asleep")
                self.focus("resume")
            if now >= next_tick:
                next_tick = now + 1
                self.tick(now)
            if now >= next_beat:
                next_beat = now + HEARTBEAT
                self.link_changes = self.replies = 0
                self.log(f"alive reports={'flowing' if self.flowing else 'silent'} active={sorted(self.active) or '-'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--log", type=Path, default=LOG, help=f"log file (default {LOG}, rotated at 2 MB)")
    parser.add_argument("--lighting", action="store_true",
                        help="after start and each resume, read ring settings (queries the controller)")
    parser.add_argument("--mark", metavar="TEXT", help="append a note to the log and exit")
    args = parser.parse_args()
    log = Log(args.log, echo=sys.stdout.isatty() and not args.mark)
    if args.mark:
        log("MARK " + args.mark)
        return
    try:
        Watcher(log, lighting=args.lighting).run()
    except KeyboardInterrupt:
        log("stop")


if __name__ == "__main__":
    main()
