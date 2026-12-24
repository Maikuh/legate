from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from main import ACTIONS, native as n, fan


class Native(unittest.TestCase):
    def setUp(self):
        self.spec = n.fields(ACTIONS)

    def test_headers(self):
        for name,query,write,before,values in [
            ("Left Trigger","0500090203","05000a02030514","0000",[5,80]),
            ("Right Dead zone","05000b0204","05000c020409ff","04ff",[10]),
            ("Right Curve","05000b0304","05000c0304013c32025a55","013c3c025a5a"+"00"*9,[60,50,90,85]),
            ("Map A","0500110b040112","0500120b0401120113","0112011200000000",["B"]),
            ("Map Y1","0500110b03011c","0500120b03011c0112","011c010000000000",["A"])
        ]:
            spec = self.spec[name]
            original = bytes.fromhex(before)
            self.assertEqual(n.packet(spec),bytes.fromhex(query).ljust(64,b"\0"))
            encoded = n.encode(spec,values,original,ACTIONS)
            self.assertEqual(n.packet(spec,encoded),bytes.fromhex(write).ljust(64,b"\0"))
            self.assertEqual(n.decode(spec,encoded,ACTIONS),values)

    def test_mappings(self):
        keys = [v for v in self.spec.values() if v[0]=="Button"]
        self.assertEqual(len(keys),30)
        for spec in keys:
            for action in ACTIONS:
                raw = n.encode(spec,[action],None,ACTIONS)
                self.assertEqual(n.decode(spec,raw,ACTIONS),[action])

    def test_reject_complex(self):
        for record in ("0112021200000000","0112011213000000","0113011200000000","0212011200000000"):
            with self.assertRaises(ValueError):
                n.decode(self.spec["Map A"],bytes.fromhex(record),ACTIONS)

    def test_unknown_extra_points(self):
        with self.assertRaises(ValueError):
            n.decode(self.spec["Left Curve"],bytes.fromhex("013c3c025a5a036464"+"00"*6),ACTIONS)

    def test_bad_ranges(self):
        for key,values in [("Left Trigger",[45,45]),("Left Curve",[90,1,33,60]),
                           ("Left Dead zone",[0]),("Right Trigger",[True,99])]:
            with self.assertRaises(ValueError):
                n.encode(self.spec[key],values,b"\x04\xff",ACTIONS)

    def test_stale(self):
        with patch.object(n,"exchange",return_value=bytes([0,0])) as ex:
            with self.assertRaises(ValueError):
                n.transaction(0,self.spec["Left Trigger"],ACTIONS,[10,90],"0564")
            self.assertEqual(ex.call_count,1)

    def test_verified(self):
        with patch.object(n,"exchange",side_effect=[bytes([0,0]),bytes(1),bytes([10,10])]) as ex:
            result=n.transaction(0,self.spec["Right Trigger"],ACTIONS,[10,90],"0000")
            self.assertEqual(result,dict(values=[10,90],token="0a0a"))
            self.assertEqual(ex.call_count,3)

    def test_unverified(self):
        for replies in [[bytes([0,0]),bytes([1])],[bytes([0,0]),bytes(1),bytes([0,0])]]:
            with patch.object(n,"exchange",side_effect=replies):
                with self.assertRaises(OSError):
                    n.transaction(0,self.spec["Left Trigger"],ACTIONS,[10,90],"0000")

    def test_filter(self):
        data=n.packet(self.spec["Right Trigger"])
        with patch.object(n.os,"write",return_value=64),patch.object(n.select,"select",return_value=([1],[],[])), \
             patch.object(n.os,"read",side_effect=[bytes(64),n.packet(self.spec["Left Trigger"]),b"\x04"+data[1:]]):
            self.assertEqual(n.exchange(1,data),bytes(59))

    def test_identity(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            for i,pid in enumerate(["6182","61EB","61EB"]):
                node = root/f"class/hidraw/hidraw{i}"
                node.mkdir(parents=True)
                dev = root/f"0003:17EF:{pid}.000{i}"
                dev.mkdir()
                (node/"device").symlink_to(dev)
                (dev/"report_descriptor").write_bytes(bytes.fromhex("06a0ff0901a1018505"))
                self.assertEqual(n.device(root),node if i==1 else None)


class Thermal(unittest.TestCase):
    def test_switch(self):
        with patch.object(fan,"call",side_effect=["0x2","0x0","0xff"]) as cmd:
            self.assertEqual(fan.thermal("Custom","Balanced"),"Custom")
            self.assertEqual(cmd.call_args_list[1].args[0],"WMAA 0 0x2c 0xff")

    def test_stale_or_invalid(self):
        for mode,old,target in [("0x2","Quiet","Custom"),("0x4","Quiet","Custom"),("0x1","Quiet","bad")]:
            with patch.object(fan,"call",return_value=mode) as cmd:
                with self.assertRaises(ValueError):
                    fan.thermal(target,old)
                self.assertEqual(cmd.call_count,1)

    def test_mismatch(self):
        with patch.object(fan,"call",side_effect=["0x2","0x0","0x2"]):
            with self.assertRaises(OSError):
                fan.thermal("Custom","Balanced")


class Layout(unittest.TestCase):
    """Bytes from LEGOKZHandle.dll selectors 0x68 (get) and 0x6f (set)."""
    def setUp(self):
        self.n = n
        self.spec = n.plugin_fields(ACTIONS)["Button layout"]

    def test_packets_match_legion_space(self):
        self.assertEqual(self.n.packet(self.spec)[:6], bytes.fromhex("050011060000"))
        self.assertEqual(self.n.packet(self.spec, bytes([2]))[:6], bytes.fromhex("050012060002"))
        self.assertNotIn("Button layout", self.n.fields(ACTIONS), "diagnostic probe set unchanged")

    def test_decode_and_reject_unknown(self):
        self.assertEqual(self.n.decode(self.spec, bytes([2]), ACTIONS), ["Swapped"])
        self.assertEqual(self.n.decode(self.spec, bytes([1]), ACTIONS), ["Standard"])
        with self.assertRaises(ValueError):
            self.n.decode(self.spec, bytes([0]), ACTIONS)

    def test_write_verifies(self):
        state = {"v": 2}
        sent = []
        def send(data):
            sent.append(data[:6])
            if data[2] == 18:
                state["v"] = data[5]
                return bytes([0]) + bytes(58)
            return bytes([state["v"]]) + bytes(58)
        record = self.n.transaction(send, self.spec, ACTIONS, None, "")
        self.assertEqual(record["values"], ["Swapped"])
        record = self.n.transaction(send, self.spec, ACTIONS, ["Standard"], record["token"])
        self.assertEqual(record["values"], ["Standard"])
        self.assertIn(bytes.fromhex("050012060001"), sent)
        with self.assertRaises(ValueError):
            self.n.transaction(send, self.spec, ACTIONS, ["Swapped"], "02")


class RightGyro(unittest.TestCase):
    """MCU_CONFIG SET/GET_FEATURE_STATUS (4/3), sub 05 gyro enable, device 04 right."""
    spec = n.DRIVER_GAPS["Right gyro"]

    def test_packets(self):
        self.assertEqual(n.packet(self.spec)[:5], bytes.fromhex("0500030504"))
        self.assertEqual(n.packet(self.spec, bytes([2]))[:6], bytes.fromhex("050004050402"))
        self.assertNotIn("Right gyro", n.plugin_fields(ACTIONS), "firmware panel reads unchanged")

    def test_write_verifies_and_rejects_unknown(self):
        state = {"v": 1}
        def send(data):
            if data[2] == 4:
                state["v"] = data[5]
                return bytes(59)
            return bytes([state["v"]]) + bytes(58)
        record = n.transaction(send, self.spec, ACTIONS, None, "")
        self.assertEqual(record["values"], ["true"])
        record = n.transaction(send, self.spec, ACTIONS, ["false"], record["token"])
        self.assertEqual((record["values"], state["v"]), (["false"], 2))
        state["v"] = 0
        with self.assertRaises(ValueError):
            n.transaction(send, self.spec, ACTIONS, None, "")


class ConfirmWrite(unittest.TestCase):
    """direct_config: acknowledged writes are confirmed on a fresh connection, never retried."""
    def run_with(self, sessions, values=("Standard",), token="02", in_session=True):
        import main
        if in_session:
            patcher = patch.object(main, "CONFIRM_ON_NEW_SESSION", set())
            patcher.start()
            self.addCleanup(patcher.stop)
        from contextlib import contextmanager
        opened = []
        @contextmanager
        def session():
            send, fail_on_exit = sessions[len(opened)]
            opened.append(send)
            yield send
            if fail_on_exit:
                raise OSError("Driver did not reattach")
        with patch.object(main, "settings_session", session), patch.object(main.time, "sleep"):
            return main.direct_config("Button layout", list(values), token), opened

    def device(self, value, readback_fails=False, ack=0):
        state = {"v": value, "writes": 0, "reads": 0}
        def send(data):
            if data[2] == 18:
                state["writes"] += 1
                state["v"] = data[5]
                return bytes([ack]) + bytes(58)
            state["reads"] += 1
            if readback_fails and state["writes"]:
                raise TimeoutError("No matching interrupt reply")
            return bytes([state["v"]]) + bytes(58)
        return send, state

    def test_readback_failure_confirmed_later(self):
        send, state = self.device(2, readback_fails=True)
        fresh, _ = self.device(1)
        record, opened = self.run_with([(send, False), (fresh, False)])
        self.assertEqual(record["values"], ["Standard"])
        self.assertEqual((state["writes"], len(opened)), (1, 2), "one SET, then a read-only session")

    def test_exit_failure_after_verified_write(self):
        send, state = self.device(2)
        fresh, _ = self.device(1)
        record, opened = self.run_with([(send, True), (fresh, False)])
        self.assertEqual(record["values"], ["Standard"])
        self.assertEqual(state["writes"], 1)

    def test_fresh_read_disagrees(self):
        send, _ = self.device(2, readback_fails=True)
        fresh, _ = self.device(2)
        with self.assertRaisesRegex(OSError, "Write unverified"):
            self.run_with([(send, False), (fresh, False)])

    def test_rejected_write_not_rechecked(self):
        send, _ = self.device(2, ack=1)
        with self.assertRaisesRegex(OSError, "Nonzero status"):
            self.run_with([(send, False)])

    def test_transient_readback_stays_in_session(self):
        send, state = self.device(2)
        original = send
        misses = {"n": 1}
        def flaky(data):
            if data[2] != 18 and state["writes"] and misses["n"]:
                misses["n"] -= 1
                raise TimeoutError("No matching interrupt reply")
            return original(data)
        record, opened = self.run_with([(flaky, False)])
        self.assertEqual(record["values"], ["Standard"])
        self.assertEqual((state["writes"], len(opened)), (1, 1), "one SET, no second session")

    def test_layout_confirms_on_new_session_without_reading_first(self):
        send, state = self.device(2)
        fresh, fresh_state = self.device(1)
        record, opened = self.run_with([(send, False), (fresh, False)], in_session=False)
        self.assertEqual(record["values"], ["Standard"])
        self.assertNotIn("unconfirmed", record)
        self.assertEqual((state["writes"], state["reads"], fresh_state["reads"]), (1, 1, 1),
                         "one GET before the SET, none after it, one on the new session")

    def test_layout_new_session_disagrees(self):
        send, _ = self.device(2)
        fresh, _ = self.device(2)
        with self.assertRaisesRegex(OSError, "not confirmed after reconnecting"):
            self.run_with([(send, False), (fresh, False)], in_session=False)


class AnalogBatch(unittest.TestCase):
    """Several analog changes share one USB session."""

    def setUp(self):
        import main
        from contextlib import contextmanager
        self.main = main
        self.state = {("Trigger", 3): bytes([0, 0]), ("Trigger", 4): bytes([0, 0]), ("Dead zone", 3): bytes([0, 255])}
        self.sessions, self.writes = [], []
        self.fail_exit = False
        self.lose_reply = None

        @contextmanager
        def session():
            self.sessions.append(1)
            yield self.send
            if self.fail_exit and len(self.sessions) == 1:
                raise OSError("Driver did not reattach")

        for item in (patch.object(main, "settings_session", session), patch.object(main.time, "sleep")):
            item.start()
            self.addCleanup(item.stop)

    def send(self, data):
        kind = "Trigger" if data[2] in (9, 10) else "Dead zone"
        key = kind, data[4]
        if data[2] in (10, 12):
            self.state[key] = data[5:7]
            self.writes.append(key)
            if self.lose_reply == key:
                raise TimeoutError("No matching interrupt reply")
            return bytes(59)
        return self.state[key] + bytes(57)

    def save(self, *changes, transport="usb"):
        return self.main.save_analog([list(c) for c in changes], transport)

    def test_one_session_for_all_changes(self):
        records = self.save(("Left Trigger", [5, 80], "0000"), ("Right Trigger", [10, 90], "0000"), ("Left Dead zone", [10], "00ff"))
        self.assertEqual({k: r["values"] for k, r in records.items()},
                         {"Left Trigger": [5, 80], "Right Trigger": [10, 90], "Left Dead zone": [10]})
        self.assertEqual({r["transport"] for r in records.values()}, {"usb"})
        self.assertEqual((len(self.sessions), len(self.writes)), (1, 3))

    def test_a_stale_record_stops_the_rest(self):
        with self.assertRaisesRegex(ValueError, "Setting changed"):
            self.save(("Left Trigger", [5, 80], "0000"), ("Right Trigger", [10, 90], "0101"), ("Left Dead zone", [10], "00ff"))
        self.assertEqual(self.writes, [("Trigger", 3)])

    def test_a_failed_handback_is_confirmed_once_without_rewriting(self):
        self.fail_exit = True
        records = self.save(("Left Trigger", [5, 80], "0000"), ("Left Dead zone", [10], "00ff"))
        self.assertEqual(records["Left Dead zone"]["values"], [10])
        self.assertEqual((len(self.sessions), len(self.writes)), (2, 2))

    def test_an_unanswered_set_is_reported_and_not_resent(self):
        self.lose_reply = "Trigger", 3
        with self.assertRaisesRegex(OSError, "Write unverified"):
            self.save(("Left Trigger", [5, 80], "0000"), ("Left Dead zone", [10], "00ff"))
        self.assertEqual((len(self.sessions), self.writes), (1, [("Trigger", 3)]))

    def test_other_records_and_connections_are_refused(self):
        good = ("Left Trigger", [5, 80], "0000")
        for changes in ([], [("Map Y1", ["A"], "")], [("Button layout", ["Swapped"], "01")], [good, good], [("Left Trigger", None, "")]):
            with self.assertRaises(ValueError):
                self.save(*changes)
        with self.assertRaises(ValueError):
            self.save(good, transport="auto")
        self.assertEqual(self.sessions, [])
