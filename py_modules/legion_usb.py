"""Direct USB transport for the controller's configuration interface (17ef:61eb), through libusb."""
import ctypes as c
import threading
import time
from contextlib import contextmanager
from pathlib import Path

P, I = c.c_void_p, c.c_int
REF = c.POINTER
# Set once when the plugin unloads.
STOPPING = threading.Event()
SETTLE_MINIMUM = 1


def checkpoint():
    if STOPPING.is_set():
        raise OSError("Interrupted because Legate is stopping. Read the controller again.")


def settle(seconds):
    """Waits for the driver after a rebind. Unloading shortens it, but its setup still needs a moment."""
    for step in range(round(seconds*10)):
        if STOPPING.is_set() and step>=SETTLE_MINIMUM*10:
            return
        time.sleep(.1)


def locate(root):
    matches = []
    for node in (root/"class/hidraw").glob("hidraw*"):
        hid = (node/"device").resolve()
        if not hid.name.startswith("0003:17EF:61EB."):
            continue
        iface = hid.parent
        usb = iface.parent
        desc = (hid/"report_descriptor").read_bytes()
        if not desc.startswith(b"\x06\xa0\xff") or b"\x85\x05" not in desc:
            continue
        endpoints = {int((e/"bEndpointAddress").read_text(),16):
                     int((e/"bmAttributes").read_text(),16)&3 for e in iface.glob("ep_*")}
        if endpoints!={3:3,131:3} or int((iface/"bInterfaceClass").read_text(),16)!=3:
            continue
        if (iface/"driver").resolve().name!="usbhid":
            continue
        matches.append((iface,int((iface/"bInterfaceNumber").read_text(),16),
                        int((usb/"busnum").read_text()),int((usb/"devnum").read_text())))
    if len(matches)!=1:
        raise OSError("Expected one 17ef:61eb vendor interface with interrupt endpoints 03/83")
    return matches[0]


def library():
    lib = c.CDLL("libusb-1.0.so.0")
    def bind(name, result, *args):
        fn = getattr(lib,"libusb_"+name)
        fn.argtypes,fn.restype = args,result
        setattr(lib,name,fn)
    bind("init",I,REF(P))
    bind("exit",None,P)
    bind("open_device_with_vid_pid",P,P,c.c_uint16,c.c_uint16)
    bind("get_device",P,P)
    for name in ("get_bus_number","get_device_address"):
        bind(name,c.c_uint8,P)
    for name in ("kernel_driver_active","claim_interface","release_interface",
                 "attach_kernel_driver","set_auto_detach_kernel_driver"):
        bind(name,I,P,I)
    bind("interrupt_transfer",I,P,c.c_uint8,P,I,REF(I),c.c_uint)
    bind("close",None,P)
    bind("error_name",c.c_char_p,I)
    return lib


def check(lib,result,what):
    if result<0:
        raise OSError(what+" "+lib.error_name(result).decode())


@contextmanager
def claim(lib,h,number,iface):
    if lib.kernel_driver_active(h,number)!=1:
        raise OSError("USB interface already detached or unavailable")
    check(lib,lib.set_auto_detach_kernel_driver(h,1),"Enable automatic reattachment")
    claimed = False
    try:
        check(lib,lib.claim_interface(h,number),"Claim configuration interface")
        claimed = True
        yield
    finally:
        result = lib.release_interface(h,number) if claimed else 0
        if lib.kernel_driver_active(h,number)==0:
            lib.attach_kernel_driver(h,number)
        until = time.monotonic()+2
        while time.monotonic()<until:
            if (iface/"driver").resolve().name=="usbhid" and any(iface.glob("0003:17EF:61EB.*/hidraw/hidraw*")):
                break
            time.sleep(.05)
        else:
            raise OSError("Driver restoration unconfirmed. Stop testing and reboot if controller settings are missing.")
        check(lib,result,"Release configuration interface")


@contextmanager
def session(root=Path("/sys")):
    iface,number,bus,address = locate(root)
    lib = library()
    ctx = P()
    check(lib,lib.init(c.byref(ctx)),"USB initialization")
    try:
        h = lib.open_device_with_vid_pid(ctx,0x17ef,0x61eb)
        if not h:
            raise OSError("Cannot open controller. Check USB permissions.")
        try:
            dev = lib.get_device(h)
            if (lib.get_bus_number(dev),lib.get_device_address(dev))!=(bus,address):
                raise OSError("USB identity changed")
            with claim(lib,h,number,iface):
                yield lambda request: exchange(lib,h,request)
        finally:
            lib.close(h)
    finally:
        lib.exit(ctx)


def exchange(lib,h,request):
    if len(request)!=64 or request[:2]!=b"\x05\0":
        raise ValueError("Invalid USB report")
    count = I()
    data = c.create_string_buffer(request,64)
    check(lib,lib.interrupt_transfer(h,3,data,64,c.byref(count),500),"USB output")
    if count.value!=64:
        raise OSError("Incomplete USB output")
    if request[2:4]==b"\x11\x0a":
        return read_table(lambda:receive(lib,h,request))
    return receive(lib,h,request)


def receive(lib,h,request):
    data = c.create_string_buffer(64)
    count = I()
    deadline = time.monotonic()+.85
    while time.monotonic()<deadline:
        ms = max(1,int((deadline-time.monotonic())*1000))
        result = lib.interrupt_transfer(h,0x83,data,64,c.byref(count),ms)
        if result==-7:
            break
        check(lib,result,"USB input")
        reply = data.raw
        if count.value==64 and reply[:5]==b"\x04"+request[1:5]:
            return reply[5:]
    raise TimeoutError("No matching interrupt reply")


def read_table(next_reply):
    rows = {}
    total = None
    for index in range(1,16):
        body = next_reply()
        pages,part = divmod(body[1],16)
        size = body[2]
        if (body[0]!=1 or part!=index or pages<part or size>8
                or total not in (None,pages)):
            raise ValueError("Unexpected table header "+body[:3].hex(" "))
        total = pages
        for pos in range(3,3+7*size,7):
            row = body[pos:pos+7]
            if row[0] in rows:
                raise ValueError("Duplicate button ID")
            rows[row[0]] = row
        if index==total:
            return rows
    raise ValueError("Incomplete table")
