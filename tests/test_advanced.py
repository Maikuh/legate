import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from main import pad, fan, reports, REAR, ACTIONS


class Hardware(unittest.TestCase):
    def test_rear(self):
        for button,(side,code) in REAR.items():
            for target,action in ACTIONS.items():
                packet, = reports(button,target)
                self.assertEqual(len(packet),64)
                self.assertEqual(packet[:8],bytes((5,7,108,2,side,code,action,1)))
        self.assertEqual(reports("Y1","A")[0][:8].hex(),"05076c02031c1201")
        self.assertEqual(reports("M3","Menu")[0][:8].hex(),"05076c0204222401")
        with self.assertRaises(ValueError):
            reports("M1","A")

    def test_sticks(self):
        self.assertEqual(reports("Left stick dead zone","5")[0].hex(),"05063f06030401")
        self.assertEqual(reports("Right stick curve","Precision")[0].hex(),"05093f02041814080401")
        with self.assertRaises(ValueError):
            reports("Left stick dead zone","100")


class Input(unittest.TestCase):
    def setUp(self):
        self.cfg = pad.Relay().cfg

    def test_identity(self):
        axes = {0:-32768,1:32767,2:145,3:800,4:-300,5:200,16:-1,17:1}
        out = pad.transform({304},axes,self.cfg)
        self.assertEqual({a:out[3,a] for a in axes},axes)
        self.assertEqual(out[1,304],1)

    def test_all_routes(self):
        for source in pad.BUTTONS:
            keys,axes = set(),{}
            if source in pad.KEYS:
                keys.add(pad.KEYS[source])
            elif source in pad.HAT:
                a,v = pad.HAT[source]
                axes[a]=v
            else:
                axes[2 if source=="LT" else 5]=255
            for dest in pad.BUTTONS+["Disabled"]:
                out = pad.transform(keys,axes,{**self.cfg,"Map "+source:dest})
                self.assertEqual(sum(abs(v) for v in out.values()),
                                 255 if dest in ("LT","RT") else int(dest!="Disabled"))
                if dest in pad.KEYS:
                    self.assertEqual(out[1,pad.KEYS[dest]],1)
                elif dest in pad.HAT:
                    a,v=pad.HAT[dest]
                    self.assertEqual(out[3,a],v)
                elif dest!="Disabled":
                    self.assertEqual(out[3,2 if dest=="LT" else 5],255)

    def test_shared_button(self):
        self.cfg["Map B"]="A"
        for keys in ({304,305},{305},{304},set()):
            self.assertEqual(pad.transform(keys,{},self.cfg)[1,304],int(bool(keys)))

    def test_curve(self):
        self.cfg.update({"LT dead zone":"10","LT full at":"80","Left dead zone":"20"})
        for mode in pad.CURVES:
            self.cfg["LT curve"]=mode
            vals=[pad.transform(set(),{2:v},self.cfg)[3,2] for v in range(256)]
            self.assertEqual(vals,sorted(vals))
            self.assertEqual((vals[25],vals[204]),(0,255))
        self.assertEqual(pad.transform(set(),{0:4000,1:4000},self.cfg)[3,0],0)

    def test_stream(self):
        r,w=os.pipe()
        dst,out=os.pipe()
        try:
            os.write(w,b"".join(pad.EVENT.pack(0,0,*e) for e in
                     [(1,304,1),(0,0,0),(1,304,0),(0,0,0)]))
            os.close(w)
            relay=pad.Relay()
            relay.cfg["Map A"]="Y"
            relay.stream(r,out)
            os.close(out)
            self.assertEqual([v[2:] for v in pad.EVENT.iter_unpack(os.read(dst,4096))],
                             [(1,308,1),(0,0,0),(1,308,0),(0,0,0)])
        finally:
            os.close(r)
            os.close(dst)

    def test_discovery(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for i in range(2):
                node=root/f"class/input/event{i}"
                for key,value in zip(("id/bustype","id/vendor","id/product","capabilities/abs"),
                                     ("0003","17ef","6182","3003f")):
                    path=node/"device"/key
                    path.parent.mkdir(parents=True,exist_ok=True)
                    path.write_text(value)
                self.assertEqual(pad.source(root),node if not i else None)


class Cooling(unittest.TestCase):
    def test_pack(self):
        packet=fan.encode(fan.DEFAULT)
        self.assertEqual(len(packet),52)
        self.assertEqual(packet[:10].hex(),"ff010a0000002c003000", "Legion Space template header")
        self.assertEqual(packet[26:33].hex(),"010a0000000a00")
        for preset in fan.PRESETS.values():
            fan.encode(preset)
        for bad in ([100]*9,[0]*10,[100]*10,[55,48]+[100]*8,[True]*10,
                    [44,48,55,60,71,79,87,87,100,87],[45,48,55,60,71,79,87,87,100,100]):
            with self.assertRaises(ValueError):
                fan.encode(bad)
        firmware=(5,5,5,10,30,55,70,85,100,115)
        self.assertEqual(len(fan.encode(firmware,firmware)),52, "the firmware's own table can be restored")
        with self.assertRaises(ValueError):
            fan.encode(firmware,fan.DEFAULT)

    def test_read(self):
        data=struct.pack("<22I",10,*fan.DEFAULT,10,*fan.TEMPS)
        reply="{"+", ".join(f"0x{v:02x}" for v in data)+"}"
        with patch.object(fan,"call",side_effect=["0xff",reply]):
            self.assertEqual(fan.current(),fan.DEFAULT)
        with patch.object(fan,"call",side_effect=["0xff",reply[:250]]):
            with self.assertRaises(ValueError):
                fan.current()

    def test_read_firmware_default_is_shown(self):
        low=(5,5,5,10,30,55,70,85,100,115)
        data=struct.pack("<22I",10,*low,10,*fan.TEMPS)
        reply="{"+", ".join(f"0x{v:02x}" for v in data)+"}"
        with patch.object(fan,"call",side_effect=["0xff",reply]):
            self.assertEqual(fan.current(),low)

    def test_read_out_of_range_names_values(self):
        data=struct.pack("<22I",10,*([1200]*10),10,*fan.TEMPS)
        reply="{"+", ".join(f"0x{v:02x}" for v in data)+"}"
        with patch.object(fan,"call",side_effect=["0xff",reply]):
            with self.assertRaisesRegex(ValueError,r"\[1200"):
                fan.current()

    def test_stale(self):
        with patch.object(fan,"current",return_value=fan.DEFAULT),patch.object(fan,"call") as call:
            with self.assertRaises(ValueError):
                fan.apply(fan.DEFAULT,[100]*10)
            call.assert_not_called()

    def test_verify(self):
        with patch.object(fan,"current",return_value=fan.DEFAULT),patch.object(fan,"call") as call:
            with self.assertRaises(OSError):
                fan.apply(list(fan.PRESETS["Maximum"]),fan.DEFAULT)
            call.assert_called_once()

class RelayLifecycle(unittest.TestCase):
    def test_emergency_stop(self):
        relay=pad.Relay()
        with patch.object(pad.select,"select",return_value=([],[],[])), \
             patch.object(pad.time,"monotonic",side_effect=[100,101,103]), \
             patch.object(pad,"emit",return_value={}):
            relay.stream(-1,-1,{314,315},{})
        self.assertFalse(relay.stop.is_set())

    def test_overflow(self):
        with patch.object(pad.select,"select",return_value=([1],[],[])), \
             patch.object(os,"read",return_value=pad.EVENT.pack(0,0,0,3,0)):
            with self.assertRaises(OSError):
                pad.Relay().stream(1,2)

    def test_uinput(self):
        with patch.object(pad,"ioctl") as ioctl,patch.object(os,"write",return_value=1116) as write:
            pad.create_pad(7)
            self.assertEqual(len(write.call_args.args[1]),1116)
            ioctl.assert_called_with(7,0x5501)
