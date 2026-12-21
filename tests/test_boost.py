import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import main
import legion_boost as boost

TDP, SLOW, FAST = boost.LIMITS
MAXIMUM = {TDP: 30, SLOW: 35, FAST: 41}


class Headroom(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.boost = boost.Boost()
        for item in (patch.object(main, "SYS", self.root), patch.object(main, "BOOST", self.boost),
                     patch.object(boost, "WRITE_GAP", 0),
                     patch.dict("os.environ", DECKY_PLUGIN_SETTINGS_DIR=temp.name)):
            item.start()
            self.addCleanup(item.stop)
        self.file("class/dmi/id/sys_vendor", "LENOVO")
        self.file("class/dmi/id/product_name", "83E1")
        self.file("class/platform-profile/platform-profile-0/name", "amd-pmf")
        self.file("class/platform-profile/platform-profile-0/profile", "balanced")
        self.file("class/platform-profile/platform-profile-1/name", "lenovo-wmi-gamezone")
        self.profile("custom")
        for name in boost.LIMITS:
            self.file(f"{boost.ATTRIBUTES}/{name}/min_value", "5")
            self.file(f"{boost.ATTRIBUTES}/{name}/max_value", str(MAXIMUM[name]))
        self.steam(15)

    def file(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content + "\n")

    def profile(self, value):
        self.file("class/platform-profile/platform-profile-1/profile", value)

    def limits(self, *values):
        for name, value in zip(boost.LIMITS, values):
            self.file(f"{boost.ATTRIBUTES}/{name}/current_value", str(value))

    def steam(self, tdp):
        self.limits(tdp, tdp, tdp)

    def step(self, slow=0, fast=0, now=0):
        self.boost.step(self.root, slow, fast, now)
        return boost.current(self.root)

    def test_off_never_writes(self):
        with patch.object(boost, "write") as write:
            self.assertEqual(self.step(), (15, 15, 15))
            self.limits(15, 20, 25)
            self.step()
        write.assert_not_called()

    def test_follows_steam_and_never_writes_the_tdp(self):
        self.assertEqual(self.step(5, 10), (15, 20, 25))
        self.assertIn("20 W SPPT, 25 W FPPT", self.boost.note)
        self.steam(8)
        self.assertEqual(self.step(5, 10), (8, 13, 18))
        tdp = self.root / boost.ATTRIBUTES / TDP / "current_value"
        tdp.chmod(0o444)
        self.assertEqual(self.step(3, 3), (8, 11, 11))

    def test_order_and_maximums(self):
        self.assertEqual(self.step(10, 3), (15, 25, 25), "fast is never below slow")
        self.steam(30)
        self.assertEqual(self.step(10, 10), (30, 35, 40))
        self.assertEqual(boost.target(self.root, 34, 10, 10), (34, 35, 41))

    def test_slow_never_exceeds_fast_between_writes(self):
        seen = []
        with patch.object(boost.time, "sleep", lambda _: seen.append(boost.current(self.root))):
            for offsets in ((10, 10), (0, 3), (5, 10), (10, 0), (0, 0)):
                self.step(*offsets)
        self.assertTrue(seen)
        self.assertTrue(all(slow <= fast for _, slow, fast in seen), seen)

    def test_other_tools_values_are_left_alone(self):
        self.limits(15, 22, 28)
        self.assertEqual(self.step(5, 10), (15, 22, 28))
        self.assertIn("Another tool", self.boost.note)
        self.assertEqual(self.step(), (15, 22, 28), "turning off does not touch them either")

    def test_recovers_when_steam_changes_the_tdp_mid_write(self):
        self.step(5, 10)
        self.limits(10, 10, 25)
        self.assertEqual(self.step(5, 10), (10, 15, 20))

    def test_headroom_from_before_a_plugin_restart_is_recognised(self):
        self.limits(15, 20, 25)
        self.assertEqual(self.step(5, 10), (15, 20, 25))
        self.assertEqual(self.step(), (15, 15, 15))

    def test_waits_for_custom(self):
        self.profile("balanced")
        self.assertEqual(self.step(5, 10), (15, 15, 15))
        self.assertIn("Custom", self.boost.note)
        self.profile("custom")
        self.step(5, 10)
        self.profile("balanced")
        self.assertEqual(self.step(), (15, 20, 25))
        self.profile("custom")
        self.assertEqual(self.step(), (15, 15, 15), "turned off once writes are possible again")

    def test_stops_fighting_another_tool(self):
        for now in range(boost.CONTEST_COUNT):
            self.assertEqual(self.step(5, 10, now * 2), (15, 20, 25))
            self.steam(15)
        self.assertEqual(self.step(5, 10, 20), (15, 15, 15))
        self.assertIn("another tool keeps resetting", self.boost.note)
        self.assertEqual(self.step(5, 10, 500), (15, 15, 15))
        self.boost.reset()
        self.assertEqual(self.step(5, 10, 501), (15, 20, 25))

    def test_moving_the_steam_slider_is_not_a_fight(self):
        for tdp in range(8, 28):
            self.steam(tdp)
            self.assertEqual(self.step(3, 3), (tdp, tdp + 3, tdp + 3))

    def test_unconfirmed_writes_stop_after_three(self):
        with patch.object(boost, "write", side_effect=lambda s, now, wanted: self.limits(15, 16, 17)):
            for _ in range(boost.MAX_FAILURES):
                self.steam(15)
                with self.assertRaises(OSError):
                    self.step(5, 10)
        self.steam(15)
        self.assertEqual(self.step(5, 10), (15, 15, 15))
        self.assertIn("Couldn't set boost", self.boost.note)

    def test_unload_hands_back_flat_limits(self):
        self.step(5, 10)
        self.boost.close(self.root)
        self.assertEqual(boost.current(self.root), (15, 15, 15))
        self.assertEqual(self.step(5, 10), (15, 15, 15), "a late poll does not raise them again")

    def test_unload_leaves_other_values(self):
        self.step(5, 10)
        self.limits(15, 22, 28)
        self.boost.close(self.root)
        self.assertEqual(boost.current(self.root), (15, 22, 28))

    def test_settings_rows_and_changes(self):
        rows = {r["id"]: r for r in main.extra()}
        self.assertEqual((rows["boost_slow"]["label"], rows["boost_fast"]["label"]),
                         ("Slow boost (SPPT)", "Fast boost (FPPT)"))
        self.assertEqual((rows["boost_slow"]["value"], rows["boost_fast"]["value"]), ("0", "0"))
        main.update("boost_fast", "10")
        self.assertEqual(boost.current(self.root), (15, 15, 25))
        self.assertEqual({r["id"]: r for r in main.extra()}["boost_fast"]["value"], "10")
        main.update("boost_fast", "0")
        self.assertEqual(boost.current(self.root), (15, 15, 15))
        for bad in ("7", "-5", "true"):
            with self.assertRaises(ValueError):
                main.update("boost_fast", bad)

    def test_a_damaged_preference_counts_as_off(self):
        main.write_pref("boost_slow", 99)
        self.assertEqual(main.boost_offsets(), [0, 0])

    def test_hidden_on_other_models(self):
        self.file("class/dmi/id/product_name", "83L3")
        self.assertNotIn("boost_slow", {r["id"] for r in main.extra()})
        with self.assertRaises(ValueError):
            main.update("boost_slow", "5")


if __name__ == "__main__":
    unittest.main()
