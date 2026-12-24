import os
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
import main
from main import pad


class Relay(unittest.TestCase):
    """Runs the real worker thread over pipes standing in for the evdev and uinput nodes."""

    def setUp(self):
        self.relay = pad.Relay()
        self.source, self.feed = os.pipe()
        self.output, self.sink = os.pipe()
        self.pid = 0x61EB
        self.grabbed = threading.Event()
        self.real_open = open
        for item in (patch("builtins.open", self.open), patch.object(pad.os, "open", return_value=self.sink),
                     patch.object(pad, "create_pad"), patch.object(pad, "ioctl", self.ioctl)):
            item.start()
            self.addCleanup(item.stop)
        self.addCleanup(self.relay.close)
        self.addCleanup(self.close_pipes)

    def close_pipes(self):
        for fd in (self.feed, self.output):
            try:
                os.close(fd)
            except OSError:
                pass

    def open(self, name, *args, **kwargs):
        if str(name).startswith("/dev/input/"):
            return os.fdopen(self.source, "rb", buffering=0)
        return self.real_open(name, *args, **kwargs)

    def ioctl(self, fd, request, arg):
        if request == 0x80084502:
            return struct.pack("4H", 3, 0x17EF, self.pid, 0)
        if request == 0x40044590:
            self.grabbed.set()
            return 0
        if request == 0x80604518:
            return bytes(96)
        axis = request - 0x80184540
        low, high = (0, 255) if axis in (2, 5) else (-1, 1) if axis >= 16 else (-32768, 32767)
        return struct.pack("6i", 0, low, high, 0, 0, 0)

    def test_start_relays_and_stops_cleanly(self):
        self.relay.start(Path("event3"))
        self.assertEqual(self.relay.status, "Active")
        self.assertTrue(self.grabbed.is_set())
        os.write(self.feed, pad.EVENT.pack(0, 0, 1, 304, 1) + pad.EVENT.pack(0, 0, 0, 0, 0))
        self.assertEqual(pad.EVENT.unpack(os.read(self.output, pad.EVENT.size))[2:], (1, 304, 1))
        self.relay.close()
        self.assertEqual((self.relay.status, self.relay.error), ("Stopped", ""))

    def test_a_lost_controller_leaves_a_plain_stopped_state(self):
        self.relay.start(Path("event3"))
        os.write(self.feed, pad.EVENT.pack(0, 0, 0, 3, 0))
        self.relay.worker.join(2)
        self.assertEqual((self.relay.status, self.relay.error), ("Stopped", "Input overflow"))

    def test_a_refused_start_reports_why_and_grabs_nothing(self):
        self.pid = 0x1234
        with self.assertRaisesRegex(RuntimeError, "identity changed"):
            self.relay.start(Path("event3"))
        self.assertEqual(self.relay.status, "Stopped")
        self.assertFalse(self.grabbed.is_set())


class RelayErrors(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.relay = pad.Relay()
        self.relay.error = "No such device"
        for item in (patch.object(main, "SYS", Path(temp.name)), patch.object(main, "RELAY", self.relay)):
            item.start()
            self.addCleanup(item.stop)

    def test_an_old_error_does_not_block_the_mode_switch(self):
        with patch.object(main, "controller_mode", return_value=(Path("os_mode"), "windows")):
            self.assertEqual(main.update("controller_os", "windows"), "")

    def test_the_error_is_shown_until_dismissed(self):
        row = {r["id"]: r for r in main.extra()}["relay"]
        self.assertEqual((row["value"], row["error"]), ("Stopped", "No such device"))
        main.update("relay", "Stop")
        self.assertNotIn("relay", {r["id"] for r in main.extra()})
