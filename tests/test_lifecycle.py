import asyncio
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch
import main
from main import legion_usb as usb


class Lifecycle(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.boost = main.boost.Boost()
        self.addCleanup(usb.STOPPING.clear)
        for item in (patch.object(main, "SYS", self.root), patch.object(main, "BOOST", self.boost),
                     patch.object(main, "LOCK", asyncio.Lock()), patch.object(main, "BOOST_WAKE", asyncio.Event()),
                     patch.object(main, "WHEEL", main.wheel.WheelClick()), patch.object(main, "WHEEL_WAKE", asyncio.Event()),
                     patch.dict("os.environ", DECKY_PLUGIN_SETTINGS_DIR=str(self.root / "settings"))):
            item.start()
            self.addCleanup(item.stop)

    async def test_unload_stops_the_loops(self):
        plugin = main.Plugin()
        with patch.object(main, "ring_step"), patch.object(main.updater, "newer", return_value=None):
            await plugin._main()
            await asyncio.sleep(0.05)
            self.assertFalse(plugin.boost.done())
            await plugin._unload()
        self.assertTrue(all(t.cancelled() for t in (plugin.restore, plugin.rings, plugin.sync, plugin.boost, plugin.updates)))

    async def test_a_stuck_gamepad_does_not_keep_boost_applied(self):
        with patch.object(self.boost, "close") as close, \
             patch.object(main.RELAY, "close", side_effect=RuntimeError("Input worker still closing")):
            await main.Plugin()._unload()
        close.assert_called_once_with(self.root)

    async def test_unload_interrupts_a_running_read_and_waits_for_it(self):
        started, released = threading.Event(), []

        @contextmanager
        def session():
            try:
                yield lambda _: bytes(59)
            finally:
                released.append(True)

        def transaction(*_):
            started.set()
            self.assertTrue(usb.STOPPING.wait(2))
            return {"values": [0], "token": "00"}

        plugin = main.Plugin()
        with patch.object(main, "settings_session", session), patch.object(main.native, "transaction", transaction):
            read = asyncio.create_task(plugin.firmware_panel("usb"))
            await asyncio.to_thread(started.wait, 2)
            with self.assertLogs(main.LOG, "ERROR"):
                await plugin._unload()
            self.assertEqual(released, [True], "the interface is handed back before unload returns")
            with self.assertRaisesRegex(OSError, "Legate is stopping"):
                await read

    async def test_a_loop_survives_any_failure_and_logs_a_repeat_once(self):
        runs = []

        async def check():
            runs.append(1)
            raise ConnectionError("gone") if len(runs) < 3 else TypeError("bug")

        with self.assertLogs(main.LOG, "WARNING") as logs:
            task = asyncio.create_task(main.forever("Test", check, lambda: asyncio.sleep(0)))
            while len(runs) < 6:
                await asyncio.sleep(0)
            self.assertFalse(task.done())
            task.cancel()
        self.assertEqual(len(logs.records), 2)

    async def test_boost_loop_sleeps_while_off_and_wakes_on_change(self):
        steps = []
        with patch.object(main.boost, "supported", return_value=True), \
             patch.object(self.boost, "step", side_effect=lambda *a: steps.append(a[1:])), \
             patch.object(main, "BOOST_POLL", 0.01), patch.object(main, "LOG", Mock()):
            task = asyncio.create_task(main.boost_loop())
            await asyncio.sleep(0.1)
            self.assertEqual(steps, [(0, 0)])
            await main.Plugin().change("boost_fast", "5")
            await asyncio.sleep(0.1)
            self.assertGreater(steps.count((0, 5)), 2)
            task.cancel()


class Settle(unittest.TestCase):
    def test_stopping_shortens_the_wait_but_keeps_a_minimum(self):
        self.addCleanup(usb.STOPPING.clear)
        for stopping, waits in ((False, 20), (True, 10)):
            if stopping:
                usb.STOPPING.set()
            with patch.object(usb.time, "sleep") as sleep:
                usb.settle(2)
            self.assertEqual(sleep.call_count, waits)
