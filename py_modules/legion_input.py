"""Linux x86-64 evdev to uinput relay. No grab until explicitly started."""
import math
import os
import select
import struct
import threading
import time
from fcntl import ioctl
from pathlib import Path

KEYS = dict(A=304,B=305,X=307,Y=308,LB=310,RB=311,View=314,Menu=315,
            Guide=316,L3=317,R3=318)
HAT = {"Up":(17,-1),"Down":(17,1),"Left":(16,-1),"Right":(16,1)}
BUTTONS = [*KEYS,*HAT,"LT","RT"]
AXES = [0,1,2,3,4,5,16,17]
EVENT = struct.Struct("@llHHi")
CURVES = {"Linear":1, "Precision":1.6, "Quick":0.65, "Fine":2.2}


def source(sys):
    found = []
    for node in (sys/"class/input").glob("event*"):
        dev = node/"device"
        try:
            ids = [(dev/"id"/k).read_text().strip().lower() for k in ("bustype","vendor","product")]
            if ids[:2] != ["0003","17ef"] or ids[2] not in ("6182","61eb"):
                continue
            if int((dev/"capabilities/abs").read_text().strip(),16) != 0x3003f:
                continue
            found.append(node)
        except (OSError,ValueError):
            continue
    return found[0] if len(found)==1 else None


def options():
    fields = {"Map "+b: [b]+[a for a in BUTTONS+["Disabled"] if a!=b] for b in BUTTONS}
    for side in ("Left","Right","LT","RT"):
        fields[side+" curve"] = list(CURVES)
        fields[side+" dead zone"] = [str(i) for i in range(0,41,2)]
        fields[side+" full at"] = [str(i) for i in range(100,49,-5)]
    return fields


def response(v, side, cfg):
    lo = int(cfg[side+" dead zone"])/100
    hi = int(cfg[side+" full at"])/100
    return max(0,min(1,(v-lo)/(hi-lo)))**CURVES[cfg[side+" curve"]]


def transform(keys, axes, cfg):
    pressed = {b for b,k in KEYS.items() if k in keys}
    pressed.update(b for b,(a,v) in HAT.items() if axes.get(a)==v)
    out = {}
    for side,a in (("Left",0),("Right",3)):
        x,y = axes.get(a,0),axes.get(a+1,0)
        r = math.hypot(x,y)
        gain = response(r/32767,side,cfg)*32767/r if r else 0
        if cfg[side+" curve"]=="Linear" and cfg[side+" dead zone"]=="0" and cfg[side+" full at"]=="100":
            gain = 1
        out[a],out[a+1] = round(x*gain),round(y*gain)
    for name,a in (("LT",2),("RT",5)):
        value = round(255*response(axes.get(a,0)/255,name,cfg))
        dest = cfg["Map "+name]
        if dest in ("LT","RT"):
            target = 2 if dest=="LT" else 5
            out[target] = max(out.get(target,0),value)
        elif value >= 128:
            pressed.add(name)
    active = {cfg["Map "+b] for b in pressed}
    for name,a in (("LT",2),("RT",5)):
        out[a] = 255 if name in active else out.get(a,0)
    out[16] = int("Right" in active)-int("Left" in active)
    out[17] = int("Down" in active)-int("Up" in active)
    return {(1,k):int(b in active) for b,k in KEYS.items()} | {(3,a):v for a,v in out.items()}


def create_pad(fd):
    for ev in (1,3):
        ioctl(fd,0x40045564,ev)
    for code in KEYS.values():
        ioctl(fd,0x40045565,code)
    upper,lower = [0]*64,[0]*64
    for a in AXES:
        ioctl(fd,0x40045567,a)
        lower[a],upper[a] = (0,255) if a in (2,5) else (-1,1) if a>=16 else (-32768,32767)
    # Linux uinput_user_dev with a distinct virtual bus and product identity.
    data = struct.pack("=80s4HI256i",b"Legate Gamepad",6,0x17ef,0,1,0,
                       *upper,*lower,*([0]*128))
    if os.write(fd,data)!=len(data):
        raise OSError("Incomplete virtual pad setup")
    ioctl(fd,0x5501)


class Relay:
    def __init__(self):
        self.cfg = {k:v[0] for k,v in options().items()}
        self.worker = None
        self.stop = threading.Event()
        self.status = "Stopped"
        self.error = ""

    def close(self):
        self.stop.set()
        if self.worker:
            self.worker.join(1)
            if self.worker.is_alive():
                raise RuntimeError("Input worker still closing")

    def start(self,node):
        self.close()
        self.stop.clear()
        self.status = "Starting"
        self.error = ""
        ready = threading.Event()
        self.worker = threading.Thread(target=self.run,args=(node,ready),daemon=True)
        self.worker.start()
        if not ready.wait(2):
            self.close()
            raise RuntimeError("Input startup timed out")
        if self.status!="Active":
            raise RuntimeError(self.error or "Input worker stopped")

    def run(self,node,ready):
        try:
            with open("/dev/input/"+node.name,"rb",buffering=0) as src, os.fdopen(os.open("/dev/uinput",os.O_WRONLY | os.O_NONBLOCK),"wb",buffering=0) as dst:
                fd = src.fileno()
                bus,vid,pid,_ = struct.unpack("4H",ioctl(fd,0x80084502,bytes(8)))
                if (bus,vid)!=(3,0x17ef) or pid not in (0x6182,0x61eb):
                    raise ValueError("Controller identity changed")
                for a in AXES:
                    _,minimum,maximum,*_ = struct.unpack("6i",ioctl(fd,0x80184540+a,bytes(24)))
                    if (minimum,maximum) != ((0,255) if a in (2,5) else (-1,1) if a>=16 else (-32768,32767)):
                        raise ValueError("Unexpected axis range")
                create_pad(dst.fileno())
                ioctl(fd,0x40044590,1)  # EVIOCGRAB, released when src closes
                # Seed held inputs. An unchanged axis may never emit another event.
                bits = int.from_bytes(ioctl(fd,0x80604518,bytes(96)),"little")
                keys = {k for k in KEYS.values() if bits & (1<<k)}
                axes = {a:struct.unpack("6i",ioctl(fd,0x80184540+a,bytes(24)))[0]
                        for a in AXES}
                self.status = "Active"
                ready.set()
                self.stream(fd,dst.fileno(),keys,axes)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
        finally:
            self.status = "Stopped"
            ready.set()

    def stream(self,fd,dst,keys=None,axes=None):
        keys,axes = keys or set(),axes or {}
        prev = emit(dst,{},transform(keys,axes,self.cfg))
        started = None
        last = None
        while not self.stop.is_set():
            if select.select([fd],[],[],.05)[0]:
                batch = os.read(fd,EVENT.size*128)
                if not batch:
                    return
                for _,_,kind,code,value in EVENT.iter_unpack(batch):
                    if kind==0 and code==3:
                        raise OSError("Input overflow")
                    if kind==1:
                        (keys.add if value else keys.discard)(code)
                    elif kind==3:
                        axes[code]=value
                    elif kind==0 and code==0:
                        last = self.cfg
                        prev = emit(dst,prev,transform(keys,axes,last))
            if last is not self.cfg:
                last = self.cfg
                prev = emit(dst,prev,transform(keys,axes,last))
            if {314,315} <= keys:
                started = started or time.monotonic()
                if time.monotonic()-started >= 2:
                    return
            else:
                started = None


def emit(dst,prev,state):
    data = b"".join(EVENT.pack(0,0,k,c,v) for (k,c),v in state.items() if prev.get((k,c),0)!=v)
    if data:
        data += EVENT.pack(0,0,0,0,0)
        if os.write(dst,data)!=len(data):
            raise OSError("Short virtual input write")
    return state
