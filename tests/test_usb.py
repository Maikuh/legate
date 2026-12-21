import ctypes as c
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from main import legion_rear as rear,legion_usb as usb,native,ACTIONS,LEFT,NAMES
from tests.diagnostic import diag


class DirectUSB(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        node=self.root/"class/hidraw/hidraw1"
        node.mkdir(parents=True)
        self.iface=self.root/"usb/1-3:1.2"
        dev=self.iface/"0003:17EF:61EB.0022"
        (dev/"hidraw/hidraw1").mkdir(parents=True)
        (node/"device").symlink_to(dev)
        (dev/"report_descriptor").write_bytes(bytes.fromhex("06a0ff0901a1018505"))
        (self.iface/"driver").symlink_to(self.root/"usbhid")
        for name,value in [("bInterfaceClass","03"),("bInterfaceNumber","02"),("../busnum","1"),("../devnum","11")]:
            (self.iface/name).write_text(value)
        for ep in ("03","83"):
            folder=self.iface/("ep_"+ep)
            folder.mkdir()
            (folder/"bEndpointAddress").write_text(ep)
            (folder/"bmAttributes").write_text("03")
        self.lib=Mock()
        for name in ("init","claim_interface","release_interface","set_auto_detach_kernel_driver"):
            getattr(self.lib,name).return_value=0
        self.lib.kernel_driver_active.return_value=1
        self.lib.get_bus_number.return_value=1
        self.lib.get_device_address.return_value=11
        self.lib.open_device_with_vid_pid.return_value=42

    def test_lifecycle(self):
        with patch.object(usb,"library",return_value=self.lib):
            with self.assertRaises(TimeoutError):
                with usb.session(self.root):
                    raise TimeoutError()
        self.lib.claim_interface.assert_called_once_with(42,2)
        self.lib.release_interface.assert_called_once_with(42,2)
        self.lib.close.assert_called_once_with(42)
        self.lib.exit.assert_called_once()

    def test_wrong_endpoint(self):
        (self.iface/"ep_83/bEndpointAddress").write_text("84")
        with self.assertRaises(OSError):
            usb.locate(self.root)

    def test_restore(self):
        self.lib.kernel_driver_active.side_effect=[1,0]
        with usb.claim(self.lib,42,2,self.iface):
            pass
        self.lib.attach_kernel_driver.assert_called_once_with(42,2)

    def test_probe(self):
        actual=[bytes.fromhex(prefix).ljust(64,b"\0") for _,prefix,_ in diag.queries(True)]
        expected=[native.packet(spec) for spec in native.fields(ACTIONS).values()]
        self.assertEqual(len(actual),37)
        self.assertCountEqual(actual[1:],expected)
        self.assertEqual(len(diag.QUERIES),14)
        self.assertEqual([label for label,_,_ in diag.QUERIES[7:]],
                         [k+" mapping" for k in ["Y1","Y2","Y3","M2","M3","A","B"]])
        self.assertEqual(actual[0][:5],bytes.fromhex("0500050200"))

    def test_probe_partial(self):
        import io
        from contextlib import redirect_stdout
        def send(req):
            if req[2]==11:
                raise TimeoutError()
            if req[2]==17:
                return req[5:7]+bytes([1,18])+bytes(55)
            return bytes(59)
        out=io.StringIO()
        with redirect_stdout(out):
            diag.probe(send)
        self.assertIn("start 0%, full at 100%",out.getvalue())
        self.assertEqual(out.getvalue().count("TIMEOUT"),4)
        self.assertIn("01 13 01 12 00 00 00 00 | A",out.getvalue())
        self.assertIn("10/14",out.getvalue())

    def test_single_session(self):
        import main
        def reply(req):
            if req[2]==17:
                return req[5:7]+bytes([1])+bytes(56)
            if req[2:4]==bytes([11,3]):
                return bytes([1,0,0,2])+bytes(55)
            return bytes(59)
        with patch.object(native,"configure",side_effect=TimeoutError()),patch.object(usb,"session") as session:
            send=session.return_value.__enter__.return_value
            send.side_effect=reply
            records=main.read_firmware_panel("auto")
            self.assertEqual(len(records),36)
            self.assertEqual(records["Map Y1"]["values"],["No target returned"])
            self.assertEqual(records["Right Trigger"]["values"],[0,100])
            self.assertEqual(send.call_count,37)  # 36 + button layout (unknown reply, skipped)
            session.assert_called_once()
            session.return_value.__exit__.assert_called_once()

    def test_exchange(self):
        def io(handle,ep,buf,size,count,ms):
            count._obj.value=64
            if ep==131:
                buf.raw=bytes.fromhex("04000902030514").ljust(64,b"\0")
            return 0
        self.lib.interrupt_transfer.side_effect=io
        send=lambda data:usb.exchange(self.lib,42,data)
        result=native.transaction(send,("Trigger",3,0),ACTIONS,None,"")
        self.assertEqual(result["values"],[5,80])
        self.assertEqual(self.lib.interrupt_transfer.call_count,2)

    def test_timeout(self):
        def io(handle,ep,buf,size,count,ms):
            count._obj.value=64
            return -7 if ep==131 else 0
        self.lib.interrupt_transfer.side_effect=io
        with self.assertRaises(TimeoutError):
            usb.exchange(self.lib,42,native.packet(("Trigger",3,0)))

class Comparison(unittest.TestCase):
    def test_table(self):
        rows=iter([bytes.fromhex("01210112011200000000"),bytes.fromhex("01220118011800000000")])
        self.assertEqual(usb.read_table(lambda:next(rows))[24].hex(),"18011800000000")
    def test_incomplete(self):
        with self.assertRaises(ValueError):
            usb.read_table(lambda:bytes.fromhex("01220118011800000000"))
    def test_zero(self):
        from main import route_config
        spec=("Button",4,24)
        raw=bytes.fromhex("0118010000000000")
        result=native.transaction(lambda _:raw,spec,ACTIONS,None,"")
        self.assertTrue(result["readonly"])
        self.assertEqual(result["values"],["Default (RB)"])
        with self.assertRaises(ValueError):
            route_config("Map RB",["A"],"","usb")

class PhysicalPad(unittest.TestCase):
    def test_word_offsets(self):
        for bits,text in [(64,"7cdb000000000000 0 0 0 0"),(32,"7cdb0000 0 0 0 0 0 0 0 0 0")]:
            mask = diag.key_mask(text,bits)
            self.assertEqual(mask,0x7cdb<<304)
            self.assertTrue(all(mask & (1<<code) for code in (304,310,311)))

    def test_only_physical_pad(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for i,path in enumerate(["usb1/1-3","virtual/input","usb1/1-4"]):
                node = root/"class/input"/f"event{i}"
                node.mkdir(parents=True)
                dev = root/path
                (node/"device").symlink_to(dev)
                (dev/"id").mkdir(parents=True)
                (dev/"capabilities").mkdir()
                for k,v in zip(("bustype","vendor","product"),("0003","17ef","61eb")):
                    (dev/"id"/k).write_text(v)
                (dev/"name").write_text("Test pad")
                (dev/"capabilities/key").write_text("7cdb000000000000 0 0 0 0" if i!=2 else "10000 0")
            self.assertEqual(diag.find_pads(root),[root/"class/input/event0"])

    def test_button_loop(self):
        import io, os, struct
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as tmp:
            node = Path(tmp)/"event3"
            (node/"device").mkdir(parents=True)
            (node/"device/name").write_text("Generic X-Box pad")
            reader,writer = os.pipe()
            output = io.StringIO()
            with os.fdopen(reader,"rb",0) as pad, os.fdopen(writer,"wb",0) as out:
                def prompt(text):
                    if text.startswith("Hold "):
                        code = {"A":304,"LB":310,"RB":311,"M1":311}[text.split()[1]]
                        out.write(b"".join(struct.pack("@llHHi",0,0,1,code,v) for v in (1,0)))
                    return io.StringIO.write(output,text)
                with patch.object(diag,"find_pads",return_value=[node]), \
                     patch("builtins.open",return_value=pad), \
                     patch("fcntl.ioctl",return_value=struct.pack("=4H",3,0x17ef,0x61eb,0)), \
                     patch.object(usb.time,"monotonic",side_effect=[0,1,5]*4), \
                     patch.object(usb.time,"sleep"),patch("builtins.print",side_effect=lambda *a,**kw:prompt(" ".join(map(str,a))+"\n")):
                    diag.watch_buttons()
            for source,target in (("A","A"),("LB","LB"),("RB","RB"),("M1","RB")):
                self.assertIn(f"{source} => {target} down, {target} up",output.getvalue())

    def test_silent_stream(self):
        import struct,io
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as tmp:
            node=Path(tmp)/"event3"
            (node/"device").mkdir(parents=True)
            (node/"device/name").write_text("Test pad")
            replies=[struct.pack("=4H",3,0x17ef,0x61eb,0)]+[(1<<n).to_bytes(96,"little") for n in (304,310,311)]+[bytes(96)]
            output=io.StringIO()
            with patch.object(diag,"find_pads",return_value=[node]),patch("builtins.open",return_value=open("/dev/null","rb")),patch("fcntl.ioctl",side_effect=replies),patch.object(diag.select,"select",return_value=([],[],[])),patch.object(usb.time,"monotonic",side_effect=[0,1,5]*4),patch.object(usb.time,"sleep"),redirect_stdout(output):
                diag.watch_buttons()
            for key in ("A","LB","RB","M1"):
                self.assertIn(key+" => no events | sampled: "+("none" if key=="M1" else key),output.getvalue())

class Y1Test(unittest.TestCase):
    def test_get_only(self):
        send=Mock(side_effect=[bytes(8),TimeoutError(),bytes(8)])
        diag.compare_y1(send)
        self.assertEqual([c.args[0][:6].hex() for c in send.call_args_list],
                         ["0500110b0301","0500110a0301","0500110b0301"])

    def test_mapping_lock(self):
        from main import route_config
        for value in (["A"],{"restore":"011c010000000000"}):
            with self.assertRaises(ValueError):
                route_config("Map Y1",value,"","usb")
            send=Mock(return_value=bytes.fromhex("011c011200000000"))
            with self.assertRaises(ValueError):
                native.transaction(send,("Button",3,28),ACTIONS,value,"011c011200000000")
            send.assert_called_once_with(rear.Y1_GET)

class RawButtons(unittest.TestCase):
    def test_bits(self):
        rest=[bytes([7,x]) for x in (0,1,0)]
        held=[bytes([7,x]) for x in (8,9,8)]
        self.assertEqual(diag.stable_changes(rest,held,rest),"b1:00>08")
        self.assertEqual(diag.stable_changes(held,rest,held),"b1:08>00")
        self.assertEqual(diag.stable_changes(rest,held,held),"no stable change")
        self.assertEqual(diag.stable_changes(rest,[],rest),"too few reports")

    def test_passive(self):
        with patch.object(diag.sys,"argv",["legion_usb.py","--raw-buttons"]),patch.object(diag.sys,"platform","linux"),patch.object(diag,"raw_buttons") as watch,patch.object(usb,"session") as session:
            diag.main()
            watch.assert_called_once_with()
            session.assert_not_called()

    def test_silent_a_does_not_skip_y1(self):
        empty=({}, {}, set())
        edge=({("hidraw0",8,None):1},{},set())
        with patch.object(diag,"raw_window",side_effect=[empty]*3+[edge]+[empty]*7) as sample,patch("builtins.print") as output:
            diag.raw_sequence({},5)
            self.assertEqual(sample.call_count,11)
            output.assert_any_call("Y1","hidraw0","8B",[0,1,0],"")

    def test_early_packet_counted(self):
        with patch.object(usb.time,"monotonic",side_effect=[0,.1,.2,3]),patch.object(diag.select,"select",return_value=([7],[],[])),patch.object(diag.os,"read",return_value=bytes([7,1])),patch("builtins.print"):
            self.assertEqual(diag.raw_window({7:("hidraw1",True)},None,"A"),({("hidraw1",2,bytes([7])):1},{},set()))

    def test_family_filter(self):
        packets=[bytes([4,family,8]).ljust(64,bytes(1)) for family in (0,6,60)]
        with patch.object(usb.time,"monotonic",side_effect=[0,1.3,1.4,1.5,1.6,3]),patch.object(diag.select,"select",return_value=([7],[],[])),patch.object(diag.os,"read",side_effect=packets),patch("builtins.print"):
            counts,reports,_=diag.raw_window({7:("hidraw1",True)},None,"Y1")
        self.assertEqual(len(counts),3)
        self.assertEqual(reports,{("hidraw1",64,bytes([4,60])):[packets[2]]})

    def test_repeated_gamepad_bit(self):
        kind=("hidraw1",64,bytes([4,60]))
        def phase(value):
            report=bytes([4,60,value]).ljust(64,bytes(1))
            return {kind:4},{kind:[report]*4},set()
        with patch.object(diag,"raw_window",side_effect=[phase(v) for v in (0,1,0,8,0,16,0,8,0,1,0)]),patch("builtins.print") as output:
            diag.raw_sequence({},5)
            output.assert_any_call("Y1","repeated","hidraw1","04 3c","b2:00>08")
            output.assert_any_call("A","repeated","hidraw1","04 3c","b2:00>01")

class ModeCompare(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.hid=self.root.resolve()/"usb"/"iface"/"hid"
        self.hid.mkdir(parents=True)
        self.mode=self.hid/"os_mode"
        for name,value in (("os_mode","linux"),("mode","xinput"),("fps_switch_status","gamepad"),("os_mode_index","windows linux")):
            (self.hid/name).write_text(value)
        for mocker in (patch.object(rear,"mode_node",return_value=self.mode),patch.object(diag,"find_pads",return_value=[self.hid]),patch.object(usb.time,"sleep")):
            mocker.start()
            self.addCleanup(mocker.stop)

    def test_normal_and_interrupted(self):
        for failure in (None,KeyboardInterrupt,OSError):
            def sample(root):
                self.assertEqual(self.mode.read_text().strip(),"windows")
                if failure:
                    raise failure()
            with patch.object(diag,"raw_buttons",side_effect=sample):
                if failure:
                    with self.assertRaises(failure):
                        diag.compare_windows(self.root)
                else:
                    diag.compare_windows(self.root)
            self.assertEqual(self.mode.read_text().strip(),"linux")

    def test_wrong_initial_mode(self):
        self.mode.write_text("windows")
        with self.assertRaises(OSError):
            diag.compare_windows(self.root)
        self.assertEqual(self.mode.read_text(),"windows")

    def test_other_port(self):
        self.mode.write_text("windows")
        with self.assertRaises(OSError):
            diag.restore_linux(self.root,self.root/"other")
        self.assertEqual(self.mode.read_text(),"windows")

class Y1Recovery(unittest.TestCase):
    def setUp(self):
        self.rows={k:bytes([k,1,0,0,0,0,0]) for k in NAMES if k}
        self.rows[28]=diag.Y1_A_ROW
        self.writes=[]
        self.backup=Mock()
        timer=patch.object(usb.time,"sleep")
        timer.start()
        self.addCleanup(timer.stop)

    def send(self,p):
        if p==rear.Y1_GET:
            return bytes([1])+self.rows[28]
        if p[2:4]==bytes.fromhex("110a"):
            return {k:r for k,r in self.rows.items() if (k in LEFT)==(p[4]==3)}
        self.backup.assert_called_once()
        self.assertEqual(p,bytes.fromhex("0500120a030111011c010000000000").ljust(64,bytes(1)))
        self.writes.append(p)
        self.rows[28]=p[8:15]
        return bytes(59)

    def test_clear_once(self):
        before=diag.clear_y1_once(self.send,self.backup)
        diag.verify_clear(self.send,before)
        diag.clear_y1_once(self.send,self.backup)
        self.assertEqual(len(self.writes),1)
        self.assertEqual(self.rows[28].hex(),"1c010000000000")

    def test_other_target_and_incomplete(self):
        self.rows[28]=bytes.fromhex("1c011300000000")
        with self.assertRaises(ValueError):
            diag.clear_y1_once(self.send,self.backup)
        self.rows[28]=diag.Y1_A_ROW
        del self.rows[24]
        with self.assertRaises(ValueError):
            diag.clear_y1_once(self.send,self.backup)
        self.assertFalse(self.writes)

    def test_conflict(self):
        def conflict(rows):
            self.rows[24]=bytes.fromhex("18011800000000")
        with self.assertRaises(OSError):
            diag.clear_y1_once(self.send,conflict)
        self.assertFalse(self.writes)

    def test_unrelated_change(self):
        def send(p):
            data=self.send(p)
            if self.writes:
                self.rows[24]=bytes.fromhex("18011800000000")
            return data
        with self.assertRaises(OSError):
            diag.clear_y1_once(send,self.backup)
        self.assertEqual(len(self.writes),1)

    def test_ack_timeout_no_retry(self):
        def send(p):
            data=self.send(p)
            if p==diag.Y1_CLEAR_PACKET:
                raise TimeoutError
            return data
        diag.clear_y1_once(send,self.backup)
        self.assertEqual(len(self.writes),1)

    def test_failed_clear(self):
        def send(p):
            data=self.send(p)
            if p==diag.Y1_CLEAR_PACKET:
                self.rows[28]=diag.Y1_A_ROW
                return bytes([1])
            return data
        with self.assertRaises(OSError):
            diag.clear_y1_once(send,self.backup)
        self.assertEqual(len(self.writes),1)

class PluginRear(unittest.TestCase):
    def test_locked(self):
        import main
        with patch.object(usb,"session") as session:
            for name,target,token,transport in [
                ("Map Y2","A","011c010000000000","usb"),
                ("Map Y1","A","011c011200000000","usb"),
                ("Map Y1","Macro","011c010000000000","usb"),
                ("Map M1","A","0120010000000000","usb"),
                ("Map Y1","Clear","011c011200000000","hid")]:
                with self.assertRaises(ValueError):
                    main.route_config(name,[target],token,transport)
            session.assert_not_called()

    def test_rebind(self):
        import main
        path=Path("/port/iface/hid/os_mode")
        for new_address in (11,12):
            with patch.object(main.fan,"supported",return_value=True),patch.object(main,"controller_mode",side_effect=[(path,"windows"),(path,"linux")]),patch.object(usb,"locate",side_effect=[(None,2,1,11),(None,2,1,new_address)]),patch.object(usb,"session"),patch.object(rear,"rear_mode") as write,patch.object(usb.time,"sleep"):
                if new_address==11:
                    with main.settings_session():
                        pass
                    write.assert_called_once_with(main.SYS,(path.parent.parent.parent,1,11),"windows")
                else:
                    with self.assertRaises(OSError):
                        with main.settings_session():
                            pass
                    write.assert_not_called()
