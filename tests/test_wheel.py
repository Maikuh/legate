"""Wheel click mapping against a simulated InputPlumber and live report. No device or D-Bus."""
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import main
from main import wheel

PROFILE = """version: 1
kind: DeviceProfile
name: Default
mapping:
- name: LeftTop
  source_event:
    gamepad:
      button: LeftTop
  target_events:
  - gamepad:
      button: LeftPaddle1
"""
EMPTY = "version: 1\nkind: DeviceProfile\nname: Empty\nmapping: []\n"


def frame(pressed=False, head=b"\x04\x3c"):
    data = bytearray(64)
    data[:2] = head
    data[wheel.CLICK_BYTE] = wheel.CLICK_MASK if pressed else 0
    return bytes(data)


def until(check):
    end = time.monotonic() + 3
    while not check():
        if time.monotonic() > end:
            raise AssertionError("Timed out")
        time.sleep(.005)


class InputPlumber:
    """Answers the busctl calls Legate makes."""

    def __init__(self, node="hidraw1", profile=PROFILE):
        root = "/org/shadowblip/InputPlumber"
        self.other, self.pad = root + "/CompositeDevice0", root + "/CompositeDevice1"
        self.sources = {self.other: ["/dev/hidraw10"], self.pad: ["/dev/input/event3", "/dev/" + node]}
        self.profiles = {self.other: PROFILE, self.pad: profile}
        self.root, self.events, self.loads, self.fail = root, [], 0, {}

    def __call__(self, *args):
        for word, error in self.fail.items():
            if word in args:
                raise error
        if args[0] == "--list":
            return "\n".join(["/", self.root, self.root + "/Manager", *self.sources, self.pad + "/dbus0"]) + "\n"
        path = args[3]
        if path not in self.sources:
            raise wheel.BusError("Unknown object")
        if args[1] == "get-property":
            return json.dumps(dict(type="as", data=self.sources[path]))
        name = args[5]
        if name == "GetProfileYaml":
            return json.dumps(dict(type="s", data=[self.profiles[path]])) + "\n"
        if name == "LoadProfileFromYaml":
            self.loads += 1
            self.profiles[path] = args[7]
        elif name == "SendEvent":
            self.events.append((path, *args[7:]))
        return ""

    def blocked(self):
        return wheel.MARK in self.profiles[self.pad]


class Profile(unittest.TestCase):
    def test_the_block_is_added_once_and_removed_exactly(self):
        for profile in (PROFILE, EMPTY):
            blocked = wheel.with_block(profile)
            self.assertIn(wheel.BLOCK, blocked)
            self.assertEqual(wheel.with_block(blocked), blocked)
            self.assertEqual(wheel.without_block(blocked), profile)
            self.assertEqual(wheel.without_block(profile), profile)

    def test_changes_made_by_others_meanwhile_are_kept(self):
        extra = "- name: Theirs\n  source_event:\n    keyboard: KeyA\n  target_events:\n  - keyboard: KeyB\n"
        self.assertEqual(wheel.without_block(wheel.with_block(PROFILE) + extra), PROFILE + extra)

    def test_without_a_profile_a_minimal_one_is_loaded(self):
        self.assertTrue(wheel.with_block("null\n").endswith("mapping:\n" + wheel.BLOCK))

    def test_an_unknown_format_is_not_edited(self):
        with self.assertRaisesRegex(ValueError, "Unexpected InputPlumber profile"):
            wheel.with_block('{"mapping": []}')


class Mapping(unittest.TestCase):
    def setUp(self):
        self.plumber = InputPlumber()
        self.node = Path("/sys/class/hidraw/hidraw1")
        self.links = []
        for target, value in ((wheel, dict(busctl=self.plumber)), (wheel.native, dict(device=lambda _: self.node))):
            patcher = patch.multiple(target, **value)
            patcher.start()
            self.addCleanup(patcher.stop)
        opener = patch.object(wheel.os, "open", side_effect=self.connect)
        self.opened = opener.start()
        self.addCleanup(opener.stop)
        self.wheel = wheel.WheelClick()
        self.addCleanup(self.shut)

    def shut(self):
        self.plumber.fail = {}
        self.wheel.close()
        for link in self.links:
            link.close()

    def connect(self, *_):
        near, far = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.links.append(far)
        return near.detach()

    def play(self, *frames):
        for data in frames:
            self.links[-1].send(data)

    def test_a_click_is_held_and_released_as_the_chosen_action(self):
        self.wheel.step("sys", "A")
        self.assertTrue(self.plumber.blocked(), "the middle click is dropped")
        self.assertEqual(self.plumber.profiles[self.plumber.other], PROFILE, "other devices are left alone")
        self.play(frame(), frame(True), frame(True), frame(head=b"\x04\x00"), b"\x04\x3c", frame(True))
        until(lambda: len(self.plumber.events) == 1)
        self.play(frame())
        until(lambda: len(self.plumber.events) == 2)
        self.assertEqual(self.plumber.events, [(self.plumber.pad, "Gamepad:Button:South", "b", "true"),
                                               (self.plumber.pad, "Gamepad:Button:South", "b", "false")])

    def test_triggers_are_analog(self):
        self.wheel.step("sys", "RT")
        self.play(frame(), frame(True), frame())
        until(lambda: len(self.plumber.events) == 2)
        self.assertEqual([event[1:] for event in self.plumber.events],
                         [("Gamepad:Trigger:RightTrigger", "d", "1.0"), ("Gamepad:Trigger:RightTrigger", "d", "0.0")])

    def test_a_wheel_already_held_is_not_a_click(self):
        self.wheel.step("sys", "A")
        self.play(frame(True), frame(), frame(True))
        until(lambda: self.plumber.events)
        self.assertEqual([event[-1] for event in self.plumber.events], ["true"])

    def test_changing_the_action_while_held_releases_the_old_one(self):
        self.wheel.step("sys", "A")
        self.play(frame(), frame(True))
        until(lambda: self.plumber.events)
        self.wheel.step("sys", "Escape")
        self.play(frame(), frame(True))
        until(lambda: len(self.plumber.events) == 3)
        self.assertEqual([event[1::2] for event in self.plumber.events], [
            ("Gamepad:Button:South", "true"), ("Gamepad:Button:South", "false"), ("Keyboard:KeyEsc", "true")])

    def test_off_and_unload_release_the_button_and_restore_the_profile(self):
        for finish in (lambda w: w.step("sys", wheel.OFF), lambda w: w.close()):
            with self.subTest(finish=finish):
                self.plumber.events.clear()
                self.wheel = wheel.WheelClick()
                self.wheel.step("sys", "A")
                self.play(frame(), frame(True))
                until(lambda: self.plumber.events)
                finish(self.wheel)
                self.assertEqual(self.plumber.events[-1][-1], "false")
                self.assertEqual(self.plumber.profiles[self.plumber.pad], PROFILE)
                self.assertIsNone(self.wheel.worker)

    def test_nothing_restarts_after_unload(self):
        self.wheel.close()
        self.wheel.step("sys", "A")
        self.assertFalse(self.plumber.blocked())
        self.opened.assert_not_called()

    def test_off_clears_what_a_killed_legate_left_and_then_stays_quiet(self):
        self.plumber.profiles[self.plumber.pad] = wheel.with_block(PROFILE)
        self.wheel.step("sys", wheel.OFF)
        self.assertEqual(self.plumber.profiles[self.plumber.pad], PROFILE)
        self.plumber.fail = {"tree": AssertionError("asked again")}
        self.wheel.step("sys", wheel.OFF)

    def test_repeated_steps_load_the_profile_once_and_again_after_a_reset(self):
        for _ in range(3):
            self.wheel.step("sys", "A")
        self.assertEqual((self.plumber.loads, self.opened.call_count), (1, 1))
        self.plumber.profiles[self.plumber.pad] = PROFILE
        self.wheel.step("sys", "A")
        self.assertTrue(self.plumber.blocked())

    def test_reading_resumes_after_a_reconnect(self):
        self.wheel.step("sys", "A")
        self.play(frame(), frame(True))
        until(lambda: self.plumber.events)
        self.links[-1].close()
        self.wheel.stop.set()
        self.wheel.worker.join(3)
        self.assertEqual(self.plumber.events[-1][-1], "false", "a lost controller releases the button")
        self.node = Path("/sys/class/hidraw/hidraw4")
        self.plumber.sources[self.plumber.pad] = ["/dev/hidraw4"]
        self.wheel.step("sys", "A")
        self.assertEqual(self.opened.call_count, 2)
        self.assertEqual(self.wheel.node, "hidraw4")

    def test_a_renumbered_device_is_followed(self):
        self.wheel.step("sys", "A")
        sources = self.plumber.sources
        pad, other = self.plumber.pad, self.plumber.other
        sources[pad], sources[other] = sources[other], sources[pad]
        self.plumber.profiles[pad] = PROFILE
        self.wheel.step("sys", "A")
        self.assertEqual(self.wheel.path, other)
        self.assertIn(wheel.MARK, self.plumber.profiles[other])
        self.assertEqual(self.plumber.profiles[pad], PROFILE)

    def test_a_failure_never_leaves_the_click_dropped(self):
        self.wheel.step("sys", "A")
        self.node = None
        with self.assertRaisesRegex(OSError, "Controller not found"):
            self.wheel.step("sys", "A")
        self.assertFalse(self.plumber.blocked())
        self.assertIsNone(self.wheel.worker)

    def test_a_controller_inputplumber_does_not_handle_is_refused(self):
        self.plumber.sources[self.plumber.pad] = []
        with self.assertRaisesRegex(OSError, "not handling the controller"):
            self.wheel.step("sys", "A")
        self.assertEqual(self.plumber.loads, 0)

    def test_a_failed_send_does_not_stop_the_reader(self):
        self.wheel.step("sys", "A")
        self.plumber.fail = {"SendEvent": TimeoutError("InputPlumber did not answer")}
        with self.assertLogs(wheel.LOG, "WARNING"):
            self.play(frame(), frame(True), frame())
            time.sleep(.1)
        self.plumber.fail = {}
        self.play(frame(True))
        until(lambda: self.plumber.events)


class Busctl(unittest.TestCase):
    def test_decky_libraries_are_not_passed_on(self):
        done = subprocess.CompletedProcess([], 0, "ok", "")
        with patch.dict(os.environ, LD_LIBRARY_PATH="/tmp/_MEI"), \
             patch.object(wheel.subprocess, "run", return_value=done) as run:
            self.assertEqual(wheel.busctl("tree"), "ok")
        self.assertNotIn("LD_LIBRARY_PATH", run.call_args.kwargs["env"])
        self.assertIn("--auto-start=no", run.call_args.args[0])

    def test_a_system_without_busctl_has_nothing_to_release(self):
        with patch.object(wheel.subprocess, "run", side_effect=FileNotFoundError("busctl")):
            wheel.WheelClick().close()

    def test_failures_become_os_errors(self):
        failed = subprocess.CompletedProcess([], 1, "", "Access denied\n")
        with patch.object(wheel.subprocess, "run", return_value=failed), \
             self.assertRaisesRegex(wheel.BusError, "Access denied"):
            wheel.busctl("tree")
        with patch.object(wheel.subprocess, "run", side_effect=subprocess.TimeoutExpired("busctl", 2)), \
             self.assertRaisesRegex(TimeoutError, "did not answer"):
            wheel.busctl("tree")


class Setting(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.wheel = Mock(own=False)
        for patcher in (patch.dict(os.environ, DECKY_PLUGIN_SETTINGS_DIR=folder.name),
                        patch.object(main, "WHEEL", self.wheel), patch.object(main, "LOG", Mock()),
                        patch.object(main, "LOCK", asyncio.Lock()), patch.object(main, "WHEEL_WAKE", asyncio.Event()),
                        patch.object(main, "input_manager", return_value="InputPlumber"),
                        patch.object(main.native, "device", return_value=Path("hidraw1")),
                        patch.object(wheel, "available", return_value=True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def change(self, value):
        return await main.Plugin().change("wheel_click", value)

    async def test_off_by_default_then_saved(self):
        self.assertEqual(main.wheel_rows()[0]["value"], wheel.OFF)
        result = await self.change("Mute")
        self.assertEqual([row["value"] for row in result["rows"]], ["Mute"])
        self.wheel.step.assert_called_once_with(main.SYS, "Mute")
        self.assertEqual(main.read_prefs()["wheel_click"], "Mute")

    async def test_a_failed_action_is_not_saved_but_off_is(self):
        await self.change("A")
        self.wheel.step.side_effect = TimeoutError("InputPlumber did not answer")
        for value, saved in (("B", "A"), (wheel.OFF, wheel.OFF)):
            with self.assertRaises(TimeoutError):
                await self.change(value)
            self.assertEqual(main.read_prefs()["wheel_click"], saved)

    async def test_unknown_values_are_refused(self):
        with self.assertRaises(ValueError):
            await self.change("Scroll up")
        main.write_pref("wheel_click", "Scroll up")
        self.assertEqual(main.wheel_action(), wheel.OFF)

    async def test_hidden_without_inputplumber_a_controller_or_busctl(self):
        for target, name, value in ((main, "input_manager", None), (main.native, "device", None),
                                    (wheel, "available", False)):
            with patch.object(target, name, return_value=value):
                self.assertEqual(main.wheel_rows(), [])

    async def test_the_loop_sleeps_while_off_and_wakes_on_change(self):
        with patch.object(main, "WHEEL_POLL", .01):
            task = asyncio.create_task(main.wheel_loop())
            await asyncio.sleep(.1)
            self.assertEqual(self.wheel.step.call_count, 1)
            await self.change("A")
            await asyncio.sleep(.1)
            self.assertGreater(self.wheel.step.call_count, 3)
            task.cancel()


if __name__ == "__main__":
    unittest.main()
