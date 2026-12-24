"""Replay 8APU1 / 61eb records and guard the GET-only fallback."""
import unittest
from unittest.mock import patch,Mock
import main
from main import native as n


class Captured(unittest.TestCase):
    def test_reports(self):
        for name,raw,shown in [
            ("Left Trigger","0000",[0,100]),
            ("Left Dead zone","0000",[1]),
            ("Left Curve","010000020000"+"00"*9,[0,0,0,0]),
            ("Map Y1","011c010000000000",["No target returned"]),
        ]:
            spec=n.fields(main.ACTIONS)[name]
            result=n.transaction(lambda _,raw=raw:bytes.fromhex(raw),spec,main.ACTIONS,None,"")
            self.assertEqual(result["values"],shown)
            self.assertEqual(result["token"],raw)
            self.assertEqual(result.get("readonly",False),name in ("Left Curve","Map Y1"))

    def test_readonly(self):
        raw=bytes([1,0,0,2])+bytes(11)
        send=Mock(return_value=raw)
        with self.assertRaises(ValueError):
            n.transaction(send,("Curve",3,0),main.ACTIONS,[20,20,80,80],raw.hex())
        send.assert_called_once()

    def test_trigger_ranges(self):
        spec=("Trigger",3,0)
        for start in range(100):
            for end in range(start+1,101):
                raw=n.encode(spec,[start,end],None,main.ACTIONS)
                self.assertEqual(raw,bytes([start,100-end]))
                self.assertEqual(n.decode(spec,raw,main.ACTIONS),[start,end])
        with self.assertRaises(ValueError):
            n.decode(spec,bytes([5,95]),main.ACTIONS)

    def test_hid_first(self):
        with patch.object(n,"configure",return_value={}),patch.object(main,"direct_config") as usb:
            self.assertEqual(main.route_config("Left Trigger",None,"","auto")["transport"],"hid")
            usb.assert_not_called()

    def test_fallback(self):
        with patch.object(n,"configure",side_effect=TimeoutError()),patch.object(main,"direct_config",return_value={}) as usb:
            self.assertEqual(main.route_config("Left Trigger",None,"","auto")["transport"],"usb")
            usb.assert_called_once_with("Left Trigger",None,"")

    def test_no_fallback(self):
        for mode,data,err in [("auto",None,ValueError()),("auto",None,PermissionError()),
                              ("hid",None,TimeoutError()),("hid",[0,100],TimeoutError()),
                              ("auto",[0,100],ValueError())]:
            with patch.object(n,"configure",side_effect=err),patch.object(main,"direct_config") as usb:
                with self.assertRaises(type(err)):
                    main.route_config("Left Trigger",data,"0000",mode)
                usb.assert_not_called()

    def test_write_transport(self):
        with patch.object(n,"configure") as hid,patch.object(main,"direct_config",side_effect=TimeoutError()) as usb:
            with self.assertRaises(TimeoutError):
                main.route_config("Left Trigger",[5,95],"0000","usb")
            usb.assert_called_once_with("Left Trigger",[5,95],"0000")
            hid.assert_not_called()

class ControllerMode(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name)
        self.path=base/"os_mode"
        for name,value in (("os_mode","linux"),("mode","xinput"),("fps_switch_status","gamepad"),("os_mode_index","windows linux")):
            (base/name).write_text(value)
        for p in (patch.object(main.fan,"supported",return_value=True),patch.object(main.legion_rear,"mode_node",return_value=self.path),patch.object(main.legion_rear,"rear_identity",return_value=(base,1,11)),patch.object(main.time,"sleep"),patch.object(main,"RELAY",Mock(status="Stopped"))):
            p.start()
            self.addCleanup(p.stop)

    def test_switch_and_return(self):
        main.update("controller_os","windows")
        self.assertEqual(self.path.read_text().strip(),"windows")
        (self.path.parent/"mode").unlink()
        main.update("controller_os","linux")
        self.assertEqual(self.path.read_text().strip(),"linux")

    def test_reject(self):
        for value in ("other","windows"):
            if value=="windows":
                main.RELAY.status="Active"
            with self.assertRaises(ValueError):
                main.update("controller_os",value)
        self.assertEqual(self.path.read_text(),"linux")

    def test_fps(self):
        (self.path.parent/"fps_switch_status").write_text("fps")
        with self.assertRaises(ValueError):
            main.update("controller_os","windows")
        self.assertEqual(self.path.read_text(),"linux")
