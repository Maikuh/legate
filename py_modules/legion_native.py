"""KZ2 XInput configuration. No input grab, virtual device or firmware upload."""
import os
import select
import stat
import time
from pathlib import Path

LEFT = {3,4,5,6,7,13,14,15,16,22,23,28,29,35,36}
RIGHT = {8,9,10,11,12,18,19,20,21,24,25,30,32,33,34}
REAR = {"Y1":28,"Y2":29,"Y3":30,"M2":33,"M3":34}
# get command, set command, subcommand, record size
OPS = {"Trigger":(9,10,2,2), "Dead zone":(11,12,2,2),
       "Curve":(11,12,3,15), "Button":(17,18,11,8), "Layout":(17,18,6,1),
       "Gyro":(3,4,5,1)}
# Legion Space "Switch Button Layout": View<->Legion L and Menu<->Legion R.
# LEGOKZHandle.dll Get/SetLegionLRAndMenuViewMode -> 05 00 11 06 / 05 00 12 06 00 {1,2}.
LAYOUT = {1:"Standard", 2:"Swapped"}
# MCU feature status: sub 05 is gyro enable, 01 on / 02 off. hid-lenovo-go's right
# imu_enabled node addresses bypass (03) instead, so the plugin sends this itself.
GYRO = {1:"true", 2:"false"}
DRIVER_GAPS = {"Right gyro": ("Gyro",4,0)}


def device(sys):
    matches = []
    for node in (sys/"class/hidraw").glob("hidraw*"):
        dev = (node/"device").resolve()
        if not dev.name.startswith("0003:17EF:61EB."):
            continue
        try:
            desc = (dev/"report_descriptor").read_bytes()
            if desc.startswith(bytes.fromhex("06 a0 ff")) and b"\x85\x05" in desc:
                matches.append(node)
        except OSError:
            pass
    return matches[0] if len(matches)==1 else None


def fields(actions):
    result = {}
    for side,name in [(3,"Left"),(4,"Right")]:
        for kind in ("Trigger","Dead zone","Curve"):
            result[name+" "+kind] = (kind,side,0)
    for name,code in {**actions,**REAR,"M1":32}.items():
        if code in LEFT|RIGHT:
            result["Map "+name] = ("Button",3 if code in LEFT else 4,code)
    return result


def plugin_fields(actions):
    """Fields the plugin reads; fields() stays the diagnostic's probe set."""
    return {**fields(actions), "Button layout": ("Layout",0,0)}


def packet(spec, payload=None):
    kind,side,code = spec
    get,set_cmd,sub,size = OPS[kind]
    if payload is not None and len(payload)!=size:
        raise ValueError("Incorrect payload length")
    query = bytes([1,code]) if kind=="Button" else b""
    return (bytes([5,0,get if payload is None else set_cmd,sub,side])+
            (query if payload is None else payload)).ljust(64,b"\0")


def exchange(fd, data):
    if os.write(fd,data)!=64:
        raise OSError("Short controller report")
    deadline = time.monotonic()+.65
    while time.monotonic()<deadline:
        if not select.select([fd],[],[],max(0,deadline-time.monotonic()))[0]:
            break
        try:
            reply = os.read(fd,128)
        except BlockingIOError:
            continue
        if not reply:
            raise OSError("Disconnected")
        if len(reply)==64 and reply[1:5]==data[1:5]:
            return reply[5:]
    raise TimeoutError("No matching controller response. Check the HID driver and other controller tools.")


def decode(spec, raw, actions):
    kind,_,code = spec
    if len(raw)!=OPS[kind][3]:
        raise ValueError("Incomplete controller response")
    if kind=="Button":
        if raw[:3]==bytes([1,code,1]) and raw[3] in actions.values() and not any(raw[4:]):
            return [next(k for k,v in actions.items() if v==raw[3])]
    elif kind=="Layout":
        if raw[0] in LAYOUT:
            return [LAYOUT[raw[0]]]
    elif kind=="Gyro":
        if raw[0] in GYRO:
            return [GYRO[raw[0]]]
    elif kind=="Trigger":
        if raw[0]+raw[1]<100:
            return [raw[0],100-raw[1]]
    elif kind=="Dead zone":
        if raw[0]<99:
            return [raw[0]+1]
    elif raw[0]==1 and raw[3]==2 and not any(raw[6:]):
        if raw==bytes([1,0,0,2])+bytes(11):
            return [0,0,0,0]
        if raw[1]<raw[4]<=100 and raw[2]<=raw[5]<=100:
            return [raw[1],raw[2],raw[4],raw[5]]
    raise ValueError("Unsupported controller record. No further writes allowed for this format.")


def encode(spec, values, before, actions):
    kind,_,code = spec
    if not isinstance(values,list):
        raise ValueError("Invalid fields")
    if kind=="Button":
        if len(values)==1 and values[0] in actions:
            return bytes([1,code,1,actions[values[0]],0,0,0,0])
    elif kind=="Layout":
        codes = {v:k for k,v in LAYOUT.items()}
        if len(values)==1 and values[0] in codes:
            return bytes([codes[values[0]]])
    elif kind=="Gyro":
        codes = {v:k for k,v in GYRO.items()}
        if len(values)==1 and values[0] in codes:
            return bytes([codes[values[0]]])
    elif all(type(n)==int and 0<=n<=100 for n in values):
        if kind=="Trigger" and len(values)==2 and values[0]<values[1]:
            return bytes([values[0],100-values[1]])
        if kind=="Dead zone" and len(values)==1 and 1<=values[0]<=99:
            return bytes([values[0]-1,before[1]])
        if kind=="Curve" and len(values)==4:
            x,y,u,v = values
            if x<u and y<=v:
                return bytes([1,x,y,2,u,v])+bytes(9)
    raise ValueError("Check point order and range")


# After the button-layout SET the test unit (83E1) ignored a GET at 60 ms but answered
# a second later. Only GETs repeat; a SET is never resent.
READBACK_DELAYS = (.06, .3, .6)


def settle(read):
    for delay in READBACK_DELAYS:
        time.sleep(delay)
        try:
            return read()
        except TimeoutError as exc:
            last = exc
    raise last


def transaction(fd,spec,actions,values,expected,confirm_elsewhere=False):
    """confirm_elsewhere: after an acknowledged SET, skip the in-session readback and
    return the record marked unconfirmed for the caller to verify on a new connection."""
    send = fd if callable(fd) else lambda data: exchange(fd,data)
    def read():
        record = send(packet(spec))[:OPS[spec[0]][3]]
        return record,decode(spec,record,actions)
    before,display = read()
    if spec[0]=="Button":
        if values is not None:
            raise ValueError("Firmware mappings are read-only")
        if before[3]==0:
            display=["Default (RB)" if spec[2] in (24,32) else "No target returned"]
        return dict(values=display,token=before.hex(),readonly=True)
    if spec[0]=="Curve" and display==[0,0,0,0]:
        if values is not None:
            raise ValueError("Zero-point curve is read-only until hardware behavior is verified")
        return dict(values=display,token=before.hex(),readonly=True)
    if values is not None:
        if before.hex()!=expected:
            raise ValueError("Setting changed. Read again before applying.")
        after = encode(spec,values,before,actions)
        if after!=before:
            acknowledged = False
            try:
                ack = send(packet(spec,after))
                if ack[0]!=0:
                    raise OSError("Nonzero status")
                acknowledged = True
                if confirm_elsewhere:
                    return dict(values=decode(spec,after,actions),token=after.hex(),unconfirmed=True)
                actual,display = settle(read)
                if actual!=after:
                    raise OSError("Readback mismatch")
                before = actual
            except Exception as exc:
                error = OSError("Write unverified. Read again before retrying. "+str(exc))
                # Lets the caller confirm an acknowledged write on a fresh connection.
                error.written = after if acknowledged else None
                raise error from exc
    return dict(values=display,token=before.hex())


def configure(sys,actions,name,values,expected):
    spec = {**plugin_fields(actions), **DRIVER_GAPS}[name]
    node = device(sys)
    if not node:
        raise OSError("No unique KZ2 XInput interface")
    fd = os.open(Path("/dev")/node.name,os.O_RDWR|os.O_NONBLOCK|os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        identity = f"{os.major(info.st_rdev)}:{os.minor(info.st_rdev)}"
        if not stat.S_ISCHR(info.st_mode) or device(sys)!=node or (node/"dev").read_text().strip()!=identity:
            raise OSError("Device changed")
        return transaction(fd,spec,actions,values,expected)
    finally:
        os.close(fd)
