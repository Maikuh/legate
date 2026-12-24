"""Offline replay of the five-button command including USB rebinds."""
from contextlib import contextmanager
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from main import legion_rear as rear,legion_usb as usb,LEFT,NAMES
from tests.diagnostic import diag


class RearDiagnostic(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.mode=self.root/"os_mode"
        self.mode.write_text("windows")
        (self.root/"os_mode_index").write_text("linux windows")
        self.rows={key:bytes([key,1,0,0,0,0,0]) for key in NAMES if key}
        self.rows[28]=diag.Y1_A_ROW
        self.rows[33]=rear.rear_row(33,19)
        self.original=self.rows.copy()
        self.writes=[]
        self.prompts=[]
        for p in (patch.object(rear,"rear_identity",return_value=(self.root,1,11)),
                  patch.object(rear,"mode_node",return_value=self.mode),
                  patch.object(rear,"check_device"),patch.object(usb,"session",self.session),
                  patch.object(rear,"rear_backup"),patch.object(usb.time,"sleep"),
                  patch.object(diag,"rear_measure",side_effect=self.measure),
                  patch("builtins.print"),patch("builtins.input",return_value="TEST REAR")):
            p.start()
            self.addCleanup(p.stop)

    @contextmanager
    def session(self,root):
        self.assertEqual(self.mode.read_text().strip(),"linux")
        yield self.send

    def send(self,p):
        self.assertEqual(len(p),64)
        side=p[4]
        if p[2:4]==b"\x11\x0a":
            return {k:v for k,v in self.rows.items() if (side==3)==(k in LEFT)}
        if p[2:4]==b"\x11\x0b":
            return b"\x01"+self.rows[p[6]]
        self.assertEqual(p[2],18)
        offset=6 if p[3]==11 else 8
        if offset==8:
            self.assertEqual(p[3:8],bytes([10,side,1,17,1]))
        key=p[offset]
        self.assertIn(key,(28,29,30,33,34))
        self.assertEqual(side,3 if key in (28,29) else 4)
        self.rows[key]=p[offset:offset+7]
        self.writes.append((key,self.rows[key][2]))
        self.assertLessEqual(sum(self.original[k]!=v for k,v in self.rows.items()),getattr(self,"max_changes",1))
        return bytes(59)

    def measure(self,root,device,key,checkpoint):
        rear.rear_mode(root,device,"windows")
        self.prompts.append(key)
        if key!="A":
            code=next(k for k in rear.REAR_IDS if NAMES[k]==key)
            self.assertEqual(self.rows[code],rear.rear_row(code,18))
        return key!="Y2"

    def test_every_button_even_after_missing_output(self):
        diag.test_rear(self.root)
        self.assertEqual(self.prompts,["A","Y1","Y2","Y3","M2","M3"])
        self.assertEqual(self.rows,self.original)
        self.assertEqual(self.mode.read_text().strip(),"windows")
        self.assertEqual(self.writes,[(29,18),(29,0),(30,18),(30,0),(33,18),(33,19),(34,18),(34,0)])

    def test_interruption_in_windows_mode(self):
        self.mode.write_text("linux")
        def stop(*args):
            result=self.measure(*args)
            if args[2]=="Y2":
                raise KeyboardInterrupt
            return result
        with patch.object(diag,"rear_measure",side_effect=stop),self.assertRaises(KeyboardInterrupt):
            diag.test_rear(self.root)
        self.assertEqual(self.mode.read_text().strip(),"linux")
        self.assertEqual(self.rows,self.original)

    def test_baseline_failure(self):
        with patch.object(diag,"rear_measure",return_value=False),self.assertRaises(OSError):
            diag.test_rear(self.root)
        self.assertFalse(self.writes)
        self.assertEqual(self.mode.read_text().strip(),"windows")

    def test_uncertain_set(self):
        def failed(send,key,target):
            usb_write(send,key,target)
            if target==18:
                raise OSError("lost SET response")
        usb_write=rear.rear_write
        with patch.object(rear,"rear_write",side_effect=failed), self.assertRaises(OSError):
            diag.test_rear(self.root)
        self.assertEqual(self.rows,self.original)
        self.assertEqual(self.writes,[(29,18),(29,0)])

    def test_independent_change(self):
        self.rows[30]=rear.rear_row(30,19)
        with self.assertRaises(OSError):
            diag.rear_restore(self.send,self.original,30)
        self.assertFalse(self.writes)

    def test_manual_recovery(self):
        self.rows[34]=rear.rear_row(34,18)
        with patch.object(rear,"load_rear_backup",return_value=(self.original,"linux",rear.backup_plan({}))),patch("builtins.input",return_value="RESTORE REAR"):
            diag.test_rear(self.root,"backup")
        self.assertEqual(self.writes,[(34,0)])
        self.assertEqual(self.mode.read_text().strip(),"linux")

    def test_raw_and_physical_evidence(self):
        def phase(a=0,rear=0):
            packet=bytearray(64)
            packet[:2]=bytes([4,60])
            packet[19:21]=bytes([a,rear])
            return [bytes(packet)]*4
        samples=[set(),{"A"},set()]
        for key,held in [("A",phase(128)),("Y1",phase(0,128)),("Y2",phase(0,64))]:
            frames=[phase(),held,phase()]
            self.assertTrue(diag.rear_result(key,frames,samples))
            self.assertFalse(diag.rear_result(key,frames,[set(),set(),set()]))
            self.assertFalse(diag.rear_result(key,frames,[set(),{"A"},{"A"}]))
        self.assertFalse(diag.rear_result("Y1",[phase(),phase(128),phase()],samples))
        self.assertFalse(diag.rear_result("M3",[phase(),phase(),phase()],samples))

    def test_mode_settles_late(self):
        device=rear.rear_identity(self.root)
        readings=["linux","linux","windows","linux","windows","windows","windows"]
        with patch.object(rear,"rear_state",side_effect=[(self.mode,m) for m in readings]) as read:
            self.assertEqual(rear.rear_mode(self.root,device,"windows"),self.mode)
            self.assertEqual(read.call_count,len(readings))

    def test_mode_reset_once(self):
        device=rear.rear_identity(self.root)
        readings=["linux"]*10+["windows"]*3
        with patch.object(rear,"rear_state",side_effect=[(self.mode,m) for m in readings]),patch.object(Path,"write_text",return_value=8) as write:
            rear.rear_mode(self.root,device,"windows")
            self.assertEqual(write.call_count,2)

    def test_mode_rejected_before_mapping(self):
        def stuck(root,device,key,checkpoint):
            rear.rear_mode(root,device,"windows")
        self.mode.write_text("linux")
        with patch.object(rear,"rear_state",return_value=(self.mode,"linux")),patch.object(diag,"rear_measure",side_effect=stuck),patch.object(Path,"write_text",return_value=8) as write:
            with self.assertRaisesRegex(OSError,"stable windows"):
                diag.test_rear(self.root)
            self.assertEqual(write.call_count,2)
            self.assertFalse(self.writes)

    def test_check_backup_get_only(self):
        self.mode.write_text("linux")
        with patch.object(rear,"load_rear_backup",return_value=(self.original,"linux",rear.backup_plan({}))),patch.object(rear,"rear_mode",side_effect=AssertionError):
            diag.check_rear("backup",self.root)
            self.rows[33]=rear.rear_row(33,18)
            with self.assertRaisesRegex(OSError,"Mapping differences"):
                diag.check_rear("backup",self.root)
        self.assertEqual(self.writes,[])

    def test_zero_header_after_m2_clear(self):
        self.original[33]=rear.rear_row(33,0)
        self.rows[33]=rear.rear_row(33,18)
        failed=[]
        def send(p):
            if self.writes and p[2:4]==bytes.fromhex("110a") and not failed:
                failed.append(True)
                return usb.read_table(lambda:bytes(59))
            return self.send(p)
        diag.rear_restore(send,self.original,33)
        self.assertTrue(failed)
        self.assertEqual(self.rows,self.original)
        self.assertEqual(self.writes,[(33,0)])

    def test_persistent_zero_header_stops(self):
        with patch.object(rear,"read_rear_once",side_effect=ValueError("Unexpected table header 00 00 00")) as read:
            with self.assertRaises(ValueError):
                rear.rear_snapshot(self.send)
            self.assertEqual(read.call_count,3)
        self.assertFalse(self.writes)

    def test_late_press(self):
        import itertools
        ticks=itertools.count()
        calls=itertools.count()
        frame=bytes.fromhex("043c").ljust(64,bytes(1))
        with patch.object(usb.time,"monotonic",side_effect=lambda:next(ticks)*.01),patch.object(diag.select,"select",return_value=([5],[],[])),patch.object(diag.os,"read",return_value=frame),patch.object(diag,"held_buttons",side_effect=lambda *_:set() if next(calls)<170 else {"A"}):
            frames,buttons=diag.rear_phase(5,6,"hold",True,lambda:None)
            self.assertGreater(len(frames),3)
            self.assertEqual(buttons,{"A"})

    def test_plugin_roundtrips(self):
        import main
        with patch.object(rear,"backup_edit"):
            for k in rear.REAR_IDS:
                name="Map "+NAMES[k]
                self.rows[k]=rear.rear_row(k,0)
                before=self.rows.copy()
                token="01"+before[k].hex()
                for label,target in main.ACTIONS.items():
                    if target==0:
                        continue
                    assigned=main.route_config(name,[label],token,"usb")
                    self.assertEqual(self.rows[k],rear.rear_row(k,target))
                    self.assertEqual(assigned["values"],[label])
                    self.assertEqual(self.mode.read_text().strip(),"windows")
                    cleared=main.route_config(name,["Clear"],assigned["token"],"usb")
                    self.assertEqual(cleared["token"],token)
                    self.assertEqual(self.rows,before)
                self.rows[k]=self.original[k]

    def test_plugin_stale(self):
        import main
        with self.assertRaisesRegex(ValueError,"Mapping changed"):
            main.route_config("Map M2",["A"],"0121010000000000","usb")
        self.assertFalse(self.writes)
        self.assertEqual(self.mode.read_text().strip(),"windows")

    def test_rear_masks(self):
        for k,bit in zip(rear.REAR_IDS,(128,64,32,8,4)):
            empty=[bytes(64)]*4
            held=[bytes(20)+bytes([bit])+bytes(43)]*4
            self.assertTrue(diag.rear_result(NAMES[k],[empty,held,empty],[set(),{"A"},set()]))
            self.assertFalse(diag.rear_result(NAMES[k],[empty,held,empty],[set(),set(),set()]))

    def run_multi(self,stop=None):
        self.max_changes=5
        plan={28:18,29:19,30:20,33:21,34:22}
        def measure(root,device,key,checkpoint,output="A",active_path=None):
            if key=="A":
                return self.measure(root,device,key,checkpoint)
            self.assertEqual(active_path,self.mode)
            self.assertEqual(self.mode.read_text().strip(),"windows")
            self.assertEqual({k:self.rows[k][2] for k in plan},plan)
            self.prompts.append((key,output))
            if key==stop:
                raise KeyboardInterrupt
            return key!="Y3"
        with patch.object(diag,"rear_measure",side_effect=measure),patch("builtins.input",return_value="TEST MULTI"):
            diag.test_rear(self.root,multi=True)

    def test_multi_all_live_and_exact_restore(self):
        self.rows[28]=self.original[28]=rear.rear_row(28,0)
        self.run_multi()
        self.assertEqual(self.prompts,["A",("Y1","A"),("Y2","B"),("Y3","X"),("M2","Y"),("M3","LB")])
        self.assertEqual(self.writes,[(28,18),(29,19),(30,20),(33,21),(34,22),
                                     (34,0),(33,19),(30,0),(29,0),(28,0)])
        self.assertEqual(self.rows,self.original)
        self.assertEqual(self.mode.read_text().strip(),"windows")

    def test_multi_cancel(self):
        self.mode.write_text("linux")
        with self.assertRaises(KeyboardInterrupt):
            self.run_multi("Y2")
        self.assertEqual(self.rows,self.original)
        self.assertEqual(self.mode.read_text().strip(),"linux")
        self.assertNotIn((28,18),self.writes)

    def test_partial_assignment(self):
        write=rear.rear_write
        def lose_reply(send,k,target):
            write(send,k,target)
            if k==30 and target==20:
                raise OSError("lost reply")
        with patch.object(rear,"rear_write",side_effect=lose_reply),self.assertRaisesRegex(OSError,"lost reply"):
            self.run_multi()
        self.assertEqual(self.rows,self.original)
        self.assertEqual(self.writes,[(29,19),(30,20),(30,0),(29,0)])

    def test_restore_continues_past_failure(self):
        write=rear.rear_write
        def fail(send,k,target):
            if k==33 and target==19:
                raise OSError("unavailable")
            write(send,k,target)
        with patch.object(rear,"rear_write",side_effect=fail),self.assertRaisesRegex(OSError,"INCOMPLETE: M2"):
            self.run_multi()
        self.assertEqual(self.rows,{**self.original,33:rear.rear_row(33,21)})
        self.assertEqual(self.mode.read_text().strip(),"windows")

    def test_multi_recovery(self):
        self.max_changes=5
        self.rows[29]=rear.rear_row(29,19)
        self.rows[34]=rear.rear_row(34,22)
        with patch.object(rear,"load_rear_backup",return_value=(self.original,"linux",rear.MULTI_PLAN)),patch("builtins.input",return_value="RESTORE REAR"):
            diag.test_rear(self.root,"backup")
        self.assertEqual(self.rows,self.original)
        self.assertEqual(self.mode.read_text().strip(),"linux")

    def test_multi_wrong_output_or_button(self):
        for key,mask,target in zip(["Y1","Y2","Y3","M2","M3"],[128,64,32,8,4],["A","B","X","Y","LB"]):
            idle=[bytes(64)]*8
            pressed=[bytes(20)+bytes([mask])+bytes(43)]*8
            frames=[idle,pressed,idle]
            self.assertTrue(diag.rear_result(key,frames,[set(),{target},set()],target))
            self.assertFalse(diag.rear_result(key,frames,[set(),{"RB"},set()],target))
            self.assertFalse(diag.rear_result("M2" if key!="M2" else "Y1",frames,[set(),{target},set()],target))

    def test_multi_cli(self):
        with patch.object(diag.sys,"platform","linux"),patch.object(diag.sys,"argv",["legion_usb.py","--test-rear-multi"]),patch.object(diag,"test_rear") as run:
            diag.main()
            run.assert_called_once_with(multi=True)

    def test_multi_rejects_unrelated_recovery(self):
        self.rows[29]=rear.rear_row(29,19)
        self.rows[30]=rear.rear_row(30,22)
        with patch.object(rear,"load_rear_backup",return_value=(self.original,"linux",rear.MULTI_PLAN)),patch("builtins.input",return_value="RESTORE REAR"),self.assertRaisesRegex(OSError,"Unexpected differences"):
            diag.test_rear(self.root,"backup")
        self.assertFalse(self.writes)

    def test_decky_concurrent_handheld_plan(self):
        import main
        plan=[(28,"A",18),(29,"B",19),(30,"X",20),(33,"Y",21),(34,"LB",22)]
        self.max_changes=5
        for key,_,_ in plan:
            self.rows[key]=rear.rear_row(key,0)
        self.original=self.rows.copy()
        for mode in ("linux","windows"):
            self.mode.write_text(mode)
            expected=self.original.copy()
            with patch.object(rear,"backup_edit"):
                for key,label,target in plan+[(k,"Clear",0) for k,_,_ in reversed(plan)]:
                    token="01"+expected[key].hex()
                    record=main.route_config("Map "+NAMES[key],[label],token,"usb")
                    expected[key]=rear.rear_row(key,target)
                    self.assertEqual(record["token"],"01"+expected[key].hex())
                    self.assertEqual(self.rows,expected)
                    self.assertEqual(self.mode.read_text().strip(),mode)
            self.assertEqual(self.rows,self.original)

    def test_edit_backup_restores_only_that_edit(self):
        self.rows[30]=self.original[30]=rear.rear_row(30,19)
        plan=rear.backup_plan({"plan":"edit","edit":[30,20]})
        with patch.object(rear,"load_rear_backup",return_value=(self.original,"linux",plan)),patch("builtins.input",return_value="RESTORE REAR"):
            self.rows[30]=rear.rear_row(30,21)
            with self.assertRaisesRegex(OSError,"Refusing"):
                diag.test_rear(self.root,"backup")
            self.assertFalse(self.writes)
            self.rows[30]=rear.rear_row(30,20)
            diag.test_rear(self.root,"backup")
        self.assertEqual(self.writes,[(30,19)])

    def test_stopping_before_the_set_writes_nothing(self):
        import main
        self.addCleanup(usb.STOPPING.clear)
        self.rows[30]=rear.rear_row(30,0)
        with patch.object(rear,"backup_edit",side_effect=lambda *_:usb.STOPPING.set()):
            with self.assertRaisesRegex(OSError,"Legate is stopping"):
                main.route_config("Map Y3",["A"],"01"+self.rows[30].hex(),"usb")
        self.assertFalse(self.writes)
        self.assertEqual(self.mode.read_text().strip(),"windows","the original mode is put back")


class Backups(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        for p in (patch.object(rear,"BACKUPS",self.root),patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)
        self.rows={key:rear.rear_row(key,0) if key in rear.REAR_IDS else bytes([key,1,0,0,0,0,0]) for key in NAMES if key}

    def test_edits_are_pruned_but_diagnostic_backups_stay(self):
        import json,os
        kept=Path(rear.rear_backup(self.rows,"linux"))
        names=[]
        for age in range(8):
            names.append(Path(rear.backup_edit(self.rows,"windows",28,18)))
            os.utime(names[-1],(1000+age,1000+age))
        left=set(self.root.iterdir())
        self.assertIn(kept,left)
        self.assertEqual(len(left),1+rear.EDIT_BACKUPS)
        self.assertIn(names[-1],left)
        data=json.loads(names[-1].read_text())
        self.assertEqual((data["mode"],rear.backup_plan(data)),("windows",{28:18}))

    def test_bad_plans_are_refused(self):
        for data in ({"plan":"other"},{"plan":"edit"},{"plan":"edit","edit":[28,99]},{"plan":"edit","edit":[18,18]},{"plan":"edit","edit":["28",18]}):
            with self.assertRaises(ValueError):
                rear.backup_plan(data)


class Firmware(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        hid=self.root/"hid"
        for name,value in (("class/dmi/id/sys_vendor","LENOVO"),("class/dmi/id/product_name","83E1"),("hid/os_mode","linux"),
                           ("hid/mode","xinput"),("hid/fps_switch_status","gamepad"),("hid/firmware_version","260422a"),
                           ("hid/left_handle/firmware_version","260310a"),("hid/right_handle/firmware_version","260310a")):
            (self.root/name).parent.mkdir(parents=True,exist_ok=True)
            (self.root/name).write_text(value)
        self.mcu=hid/"firmware_version"
        node=patch.object(rear,"mode_node",return_value=hid/"os_mode")
        node.start()
        self.addCleanup(node.stop)

    def test_only_verified_firmware_may_write(self):
        rear.check_device(self.root)
        self.mcu.write_text("270101a")
        with self.assertRaisesRegex(ValueError,"not verified on controller firmware 270101a"):
            rear.check_device(self.root)

    def test_rear_mappings_read_over_hidraw_stay_editable(self):
        import main
        raw="01"+rear.rear_row(28,18).hex()
        def configure(sys,actions,name,values,expected):
            if name!="Map Y1":
                raise ValueError("unknown record")
            return dict(values=["A"],token=raw,readonly=True)
        with patch.object(main,"SYS",self.root),patch.object(main.native,"configure",configure), \
             patch.object(main,"controller_mode",return_value=(None,"linux")):
            self.assertEqual(main.read_firmware_panel("auto")["Map Y1"],dict(values=["A"],token=raw,transport="usb",rear=True))
            self.mcu.write_text("270101a")
            self.assertNotIn("rear",main.read_firmware_panel("auto")["Map Y1"])
