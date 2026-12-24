#!/usr/bin/env python3
"""Command-line diagnostic for the controller's configuration protocol (17ef:61eb), run from a clone of the repository.

--test-rear, --test-rear-multi, --restore-rear and --clear-y1 write mappings and the OS mode.
--compare-windows and --restore-linux write the OS mode only.
"""
import argparse
import logging
import os
import select
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "py_modules"))
import legion_rear as rear
import legion_usb as usb
from legion_buttons import LEFT, NAMES, PAD_KEYS

REQUESTED = [28,29,30,33,34,18,19]


def queries(extended=False):
    yield "Rumble control","0500050200",1
    for side,label in [(3,"Left"),(4,"Right")]:
        yield label+" trigger",f"05000902{side:02x}",2
        yield label+" dead zone",f"05000b02{side:02x}",2
        yield label+" stick curve",f"05000b03{side:02x}",15
    buttons = REQUESTED.copy()
    if extended:
        buttons.extend(sorted(set(NAMES)-set(REQUESTED)-{0}))
    for code in buttons:
        side = 3 if code in LEFT else 4
        yield NAMES[code]+" mapping",f"0500110b{side:02x}01{code:02x}",8


QUERIES = list(queries())


def describe(request,raw):
    if request[2]==5:
        return {1:"Off",2:"Low",3:"Medium",4:"High"}.get(raw[0],"Unknown level")
    if request[2]==9:
        return f"start {raw[0]}%, full at {100-raw[1]}%" if sum(raw)<100 else "Unknown range"
    if request[2:4]==bytes([11,2]):
        return f"{raw[0]+1}%" if raw[0]<99 else "Unknown dead zone"
    if request[2]==11:
        if raw[0]==1 and raw[3]==2 and not any(raw[6:]):
            return f"({raw[1]}, {raw[2]}) ({raw[4]}, {raw[5]})"
        return "Unknown curve"
    if raw[:2]!=request[5:7]:
        return "Unexpected mapping echo"
    if raw[2]!=1 or any(raw[4:]):
        return "Complex mapping"
    if raw[3]==0 and raw[1] in (24,32):
        return "Default (RB)"
    if raw[3]==0:
        return "No target returned"
    return NAMES.get(raw[3],"Unknown target")


def probe(send,extended=False):
    records=list(queries(extended))
    delivered=0
    for label,prefix,size in records:
        req=bytes.fromhex(prefix).ljust(64,b"\0")
        try:
            raw=send(req)[:size]
            print(f"{label:20} {raw.hex(' ')} | {describe(req,raw)}",flush=True)
            delivered+=1
        except TimeoutError:
            print(f"{label:20} TIMEOUT",flush=True)
    print(f"Matched replies {delivered}/{len(records)}",flush=True)


def compare_rb(send):
    # GET only. Compare single records on either side of a bulk read.
    for step in ("before","table","after"):
        try:
            if step=="table":
                rows=send(bytes.fromhex("0500110a0401").ljust(64,b"\0"))
                print("Right table IDs:",bytes(sorted(rows)).hex(" "))
                for code in (18,24,25,32):
                    print(NAMES.get(code,"M1"),"table",rows[code].hex(" ") if code in rows else "missing")
            else:
                for code in (18,24,25):
                    request=bytes([5,0,17,11,4,1,code]).ljust(64,b"\0")
                    print(NAMES[code],step,send(request)[1:8].hex(" "))
        except (TimeoutError,ValueError) as exc:
            print(step,str(exc))


def key_mask(text, bits):
    # sysfs prints most significant word first, omitting each word's leading zeros.
    result = 0
    for word in text.split():
        result = (result << bits) | int(word,16)
    return result


def find_pads(root,quiet=False):
    import struct
    candidates = []
    for node in sorted((root/"class/input").glob("event*")):
        dev = node/"device"
        try:
            ids = [(dev/"id"/k).read_text().strip().lower() for k in ("bustype","vendor","product")]
            words = (dev/"capabilities/key").read_text()
            mask = key_mask(words,struct.calcsize("@L")*8)
            physical = "/usb" in str(dev.resolve())
            missing = [name for name,code in (("A",304),("LB",310),("RB",311)) if not mask & (1<<code)]
            if ids[1]!="17ef" and len(missing)==3:
                continue
            reasons = []
            if ids!=["0003","17ef","61eb"]:
                reasons.append("different input ID")
            if not physical:
                reasons.append("no physical USB path")
            if missing:
                reasons.append("missing "+"/".join(missing))
            if not quiet:
                print(node.name,":".join(ids),(dev/"name").read_text().strip(),
                  " | ",", ".join(reasons) if reasons else "matched")
            if not reasons:
                candidates.append(node)
        except (ValueError,OSError) as exc:
            print(node.name,"inventory error",exc)
    return candidates


def held_buttons(fd,keys):
    import fcntl
    # Linux EVIOCGKEY(96), KEY_CNT = 768. Only report gamepad buttons.
    bits = int.from_bytes(fcntl.ioctl(fd,0x80604518,bytes(96)),"little")
    return {label for code,label in keys.items() if bits & (1<<code)}


def watch_buttons(root=Path("/sys"),targets=("A","LB","RB","M1")):
    import struct
    import fcntl
    event = struct.Struct("@llHHi")
    candidates = find_pads(root)
    if len(candidates)!=1:
        raise OSError(f"Found {len(candidates)} matching physical Xbox pads. No input events read. Share the inventory above.")
    node = candidates[0]
    # EVIOCGKEY may flush queued events on its own file description.
    path = "/dev/input/"+node.name
    with open(path,"rb",buffering=0) as pad, open(path,"rb",buffering=0) as state:
        if os.fstat(pad.fileno()).st_rdev != os.fstat(state.fileno()).st_rdev:
            raise OSError("Controller changed")
        fd = pad.fileno()
        if struct.unpack("=4H",fcntl.ioctl(fd,0x80084502,bytes(8)))[:3]!=(3,0x17ef,0x61eb):
            raise OSError("Controller changed")
        print(node.name,(node/"device/name").read_text().strip(),flush=True)
        keys = PAD_KEYS
        for target in targets:
            print("Hold",target,"for 1 second, then release (4 seconds total)",flush=True)
            held = set()
            end = time.monotonic()+4
            seen = []
            while time.monotonic()<end:
                held.update(held_buttons(state.fileno(),keys))
                if not select.select([fd],[],[],.02)[0]:
                    continue
                block = os.read(fd,event.size*128)
                if not block:
                    raise OSError("Disconnected")
                for _,_,kind,code,value in event.iter_unpack(block):
                    if kind==0 and code==3:
                        raise OSError("Input overflow. Retry.")
                    if kind==1 and code in keys and value in (0,1):
                        seen.append(keys[code]+(" down" if value else " up"))
            print(target,"=>",", ".join(seen) or "no events","| sampled:",", ".join(sorted(held)) or "none",flush=True)
            time.sleep(.5)


def compare_y1(send):
    for step in ("before","table","after"):
        try:
            if step=="table":
                rows=send(bytes.fromhex("0500110a0301").ljust(64,b"\0"))
                print("Left table IDs:",bytes(sorted(rows)).hex(" "))
                for code in (28,29):
                    print(NAMES[code],"table",rows[code].hex(" ") if code in rows else "missing")
            else:
                raw=send(rear.Y1_GET)[:8]
                print("Y1",step,raw.hex(" "))
        except (TimeoutError,ValueError) as exc:
            print(step,str(exc))


def stable_changes(before, held, after):
    """Bits constant in each window that flipped only while held."""
    if min(len(before),len(held),len(after))<3:
        return "too few reports"
    changes=[]
    for offset,values in enumerate(zip(*(before+after+held))):
        rest=values[0]
        active=values[-1]
        mask=rest^active
        for value in values[:len(before)+len(after)]:
            mask &= ~(rest^value)
        for value in values[len(before)+len(after):]:
            mask &= ~(active^value)
        if mask:
            changes.append(f"b{offset}:{rest&mask:02x}>{active&mask:02x}")
    return " ".join(changes) or "no stable change"


def report_header(data):
    # hid-lenovo-go command_report: report_id is byte 0, command family is byte 1.
    return data[:2] if len(data)==64 and data[0]==4 else data[:1]


def config_header(header):
    return header in (b"\x04\x00", b"\x04\x06")


def raw_window(inputs,pad,prompt,mode_check=None):
    print(prompt,flush=True)
    counts: dict[tuple, int] = {}
    reports: dict[tuple, list[bytes]] = {}
    buttons: set[str] = set()
    start=time.monotonic()
    checked=False
    sampled=[]
    while time.monotonic()-start<2.5:
        if mode_check and not checked and time.monotonic()-start>=1:
            mode_check()
            checked=True
        if pad is not None and time.monotonic()-start>=(1.2 if mode_check else .4):
            held=held_buttons(pad,PAD_KEYS)
            buttons.update(held)
            if mode_check:
                sampled.append(held)
        for fd in select.select(list(inputs),[],[],.02)[0]:
            try:
                data=os.read(fd,512)
            except BlockingIOError:
                continue
            if not data:
                raise OSError("HID disconnected")
            name,vendor=inputs[fd]
            # Count transitions immediately. Never print keyboard or mouse payloads.
            header=report_header(data) if vendor else None
            kind=(name,len(data),header)
            counts[kind]=counts.get(kind,0)+1
            if vendor and not config_header(header) and time.monotonic()-start>=1.2:
                reports.setdefault(kind,[]).append(data)
    if mode_check and (len(sampled)<3 or any(s!=buttons for s in sampled)):
        buttons.add("unstable")
    return counts,reports,buttons


def raw_sequence(inputs,pad):
    print("Keep still. Hold each button until RELEASE. Counts = rest / hold / release.")
    repeated: dict[tuple, list[set[str]]]={}
    rest=raw_window(inputs,pad,"Release all buttons")
    for key in ("A","Y1","Y2","Y1","A"):
        active=raw_window(inputs,pad,"HOLD "+key+" only")
        released=raw_window(inputs,pad,"RELEASE "+key)
        phases=(rest,active,released)
        kinds=sorted(set().union(*(p[0] for p in phases)))
        print(key,"pad:",["+".join(sorted(p[2])) or "-" for p in phases] if pad is not None else "unavailable")
        if not kinds:
            print(key,"no HID reports")
        for kind in kinds:
            name,size,header=kind
            counts=[p[0].get(kind,0) for p in phases]
            info=""
            if header is not None:
                info="id "+header.hex(" ")+" "
                if config_header(header):
                    info+="config"
                else:
                    changes=stable_changes(*(p[1].get(kind,[]) for p in phases))
                    info+=changes
                    if key in ("A","Y1"):
                        bits=set(changes.split()) if changes.startswith("b") else set()
                        repeated.setdefault((key,kind),[]).append(bits)
            print(key,name,str(size)+"B",counts,info)
        rest=released
    for (key,(name,_,header)),runs in repeated.items():
        if len(runs)==2:
            print(key,"repeated",name,header.hex(" ")," ".join(sorted(runs[0]&runs[1])) or "none")


def raw_buttons(root=Path("/sys")):
    from contextlib import ExitStack
    iface,*_=usb.locate(root)
    nodes=[]
    for node in sorted((root/"class/hidraw").glob("hidraw*")):
        hid=(node/"device").resolve()
        if hid.name.startswith("0003:17EF:61EB.") and hid.parent.parent==iface.parent:
            nodes.append((node,hid))
    vendor=[hid for _,hid in nodes if hid.parent==iface]
    if len(vendor)!=1:
        raise OSError("Expected a single vendor hidraw node")
    base=vendor[0]
    for attr in ("os_mode","mode","fps_switch_status","firmware_version",
                 "left_handle/firmware_version","right_handle/firmware_version"):
        try:
            print(attr,(base/attr).read_text().strip())
        except OSError as exc:
            print(attr,exc.strerror)
    with ExitStack() as stack:
        def open_node(path):
            fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
            stack.callback(os.close,fd)
            return fd
        inputs={}
        for node,hid in nodes:
            print(node.name,hid.name,sorted(ep.name for ep in hid.parent.glob("ep_*")))
            inputs[open_node("/dev/"+node.name)]=(node.name,hid==base)
        pads=[p for p in find_pads(root) if iface.parent in (p/"device").resolve().parents]
        pad=open_node("/dev/input/"+pads[0].name) if len(pads)==1 else None
        raw_sequence(inputs,pad)


def change_mode(path,target):
    data=target+"\n"
    if path.write_text(data)!=len(data):
        raise OSError("Incomplete OS mode write")
    time.sleep(.5)
    if path.read_text().strip()!=target:
        raise OSError("Could not verify "+target+" mode")


def restore_linux(root,port=None):
    last=None
    for _ in range(10):
        try:
            path=rear.mode_node(root)
            if port is not None and path.parent.parent.parent!=port:
                raise OSError("USB port changed")
            mode=path.read_text().strip()
            if mode in ("linux","windows"):
                break
            last="Unknown mode "+mode
        except OSError as exc:
            last=str(exc)
        time.sleep(.3)
    else:
        raise OSError("Cannot verify current mode: "+str(last))
    if mode=="windows":
        change_mode(path,"linux")
    print("Verified os_mode linux",flush=True)


def compare_windows(root=Path("/sys")):
    import signal
    path=rear.mode_node(root)
    port=path.parent.parent.parent
    if (path.read_text().strip()!="linux" or
        (path.parent/"mode").read_text().strip()!="xinput" or
        (path.parent/"fps_switch_status").read_text().strip()!="gamepad" or
        not {"windows","linux"}<=set((path.parent/"os_mode_index").read_text().split())):
        raise OSError("Requires Linux mode, XInput, gamepad and both OS choices")
    pads=[p for p in find_pads(root) if port in (p/"device").resolve().parents]
    if len(pads)!=1:
        raise OSError("Expected one matching physical pad before testing")
    print("Temporary OS mode change. If interrupted without verification, use sudo python3 tools/legate-diagnostic.py --restore-linux on this controller.",flush=True)
    def interrupt(signum,frame):
        raise KeyboardInterrupt
    signals=(signal.SIGINT,signal.SIGTERM,signal.SIGHUP)
    old={sig:signal.getsignal(sig) for sig in signals}
    try:
        for sig in signals:
            signal.signal(sig,interrupt)
        try:
            change_mode(path,"windows")
            if rear.mode_node(root)!=path or (path.parent/"mode").read_text().strip()!="xinput":
                raise OSError("Controller or input mode changed")
            raw_buttons(root)
            if path.read_text().strip()!="windows":
                raise OSError("Mode changed during test. Results inconclusive.")
        finally:
            for sig in signals:
                signal.signal(sig,signal.SIG_IGN)
            try:
                restore_linux(root,port)
            except OSError as exc:
                raise OSError("LINUX MODE UNCONFIRMED. Use --restore-linux on the same controller. "+str(exc)) from exc
    finally:
        for sig,handler in old.items():
            signal.signal(sig,handler)


Y1_CLEAR_ROW = bytes.fromhex("1c 01 00 00 00 00 00")
Y1_A_ROW = bytes.fromhex("1c 01 12 00 00 00 00")
# KZ2 selector 73, left, gamepad, page 1 of 1, one seven-byte entry.
Y1_CLEAR_PACKET = (bytes.fromhex("05 00 12 0a 03 01 11 01")+Y1_CLEAR_ROW).ljust(64,b"\0")


def verify_y1(send,before,target):
    after=rear.mapping_snapshot(send)
    changed=[NAMES[k] for k in before if after[k]!=before[k]]
    print("Changed since backup:",", ".join(changed) or "none",flush=True)
    if after!={**before,28:target}:
        raise OSError("Y1 write unverified. Stop here and keep the backup.")


def verify_clear(send,before):
    verify_y1(send,before,Y1_CLEAR_ROW)


def clear_y1_once(send,backup):
    return edit_y1_once(send,Y1_CLEAR_ROW,backup)


def edit_y1_once(send,target,backup):
    if target not in (Y1_A_ROW,Y1_CLEAR_ROW):
        raise ValueError("Unsupported Y1 assignment")
    before=rear.mapping_snapshot(send)
    if before[28]==target:
        print("Y1 already matches. No write.")
        return None
    if before[28] not in (Y1_CLEAR_ROW,Y1_A_ROW):
        raise ValueError("Unexpected Y1 assignment. No write.")
    backup(before)
    if rear.mapping_snapshot(send)!=before:
        raise OSError("Mappings changed during setup. No write.")
    # Only the individual A assignment and the one-row table clear were tested.
    packet=Y1_CLEAR_PACKET if target==Y1_CLEAR_ROW else bytes.fromhex("0500120b03011c0112").ljust(64,b"\0")
    print("Sending one Y1 update. Do not interrupt.",flush=True)
    try:
        ack=send(packet)
        print("SET reply prefix",ack[:8].hex(" "),flush=True)
    except OSError as exc:
        print("SET reply unavailable:",exc,"Checking readback without retrying.",flush=True)
    time.sleep(.25)
    verify_y1(send,before,target)
    return before


def recover_y1(root=Path("/sys")):
    path=rear.check_device(root)
    print("Experimental Y1 recovery. Close games, Decky panel and controller utilities.")
    if input("Type CLEAR Y1 to remove the stored A assignment: ")!="CLEAR Y1":
        raise ValueError("Cancelled. No write.")
    if rear.mode_node(root)!=path or path.read_text().strip()!="linux":
        raise ValueError("Device or mode changed. No write.")
    with usb.session(root) as send:
        before=clear_y1_once(send,lambda rows:rear.rear_backup(rows,"linux",edit=(28,0)))
    print("usbhid and hidraw restored",flush=True)
    if before is not None:
        time.sleep(.5)
        with usb.session(root) as send:
            verify_clear(send,before)
        print("usbhid and hidraw restored. Y1 clear verified across rebind, 29 other rows unchanged.")


def watch_mode(root=Path("/sys")):
    print("Watching for 90 seconds. Switch modes in Decky, close the panel, then open Controller Test.",flush=True)
    start=time.monotonic()
    previous=None
    last=-10
    while time.monotonic()-start<90:
        elapsed=int(time.monotonic()-start)
        try:
            path=rear.mode_node(root)
            state=(path.parent.name,path.read_text().strip())
        except (ValueError,OSError) as exc:
            state=("unavailable",str(exc))
        if state!=previous or elapsed-last>=10:
            print(f"{elapsed:2d}s",*state,flush=True)
            previous=state
            last=elapsed
        time.sleep(.75)


def check_rear(name,root=Path("/sys")):
    original,mode,_=rear.load_rear_backup(name)
    device=rear.rear_identity(root)
    rear.check_device(root)  # Linux only. Never issue an OS mode SET here.
    with usb.session(root) as send:
        single=send(bytes.fromhex("0500110b040121").ljust(64,b"\0"))[:8]
        print("M2 individual:",single.hex(" "),"backup:",(b"\x01"+original[33]).hex(" "),flush=True)
        current=rear.rear_snapshot(send)
        if single!=b"\x01"+current[33] or rear.rear_snapshot(send)!=current:
            raise OSError("Readbacks disagree. No writes. Keep the backup.")
    print("usbhid and hidraw restored",flush=True)
    time.sleep(2)
    _,observed=rear.rear_state(root,device)
    print("OS mode:",observed,"backup:",mode)
    changed=[k for k in original if current[k]!=original[k]]
    for k in changed:
        print(NAMES[k],"current",current[k].hex(" "),"backup",original[k].hex(" "))
    if changed:
        raise OSError("Mapping differences found. No writes. Keep the backup.")
    print("All 30 mappings match the backup. No mapping recovery needed.")


def rear_phase(fd,pad,prompt,hold,check,output="A"):
    # Wait for the user instead of assuming the hold starts at a fixed time.
    print(prompt,flush=True)
    wanted={output} if hold else set()
    keys=PAD_KEYS
    start=time.monotonic()
    deadline=start+(10 if hold else 6)
    poll=start
    since=None
    frames: list[bytes]=[]
    seen=set()
    while time.monotonic()<deadline:
        now=time.monotonic()
        if now>=poll:
            check()
            poll=now+.8
        if not select.select([fd],[],[],.04)[0]:
            continue
        try:
            frame=os.read(fd,512)
        except BlockingIOError:
            continue
        if not frame:
            raise OSError("Vendor interface disconnected")
        if len(frame)!=64 or frame[:2]!=b"\x04\x3c":
            continue
        active=held_buttons(pad,keys)
        seen.update(active)
        if active!=wanted or now-start<.25:
            since=None
            frames=[]
            continue
        if since is None:
            since=now
        frames.append(frame)
        if now-since>=.65 and len(frames)>=12:
            # Exclude the transition between USB and evdev reports.
            return frames[len(frames)//3:],wanted
    print("Timed out waiting for", "steady "+output if hold else "release", "saw",sorted(seen),flush=True)
    return [],seen|{"unstable"}


def rear_measure(root,device,key,checkpoint=lambda:None,output="A",active_path=None):
    import fcntl,struct
    print("Testing",key,"→",output,flush=True)
    path=active_path or rear.rear_mode(root,device,"windows")
    def check():
        checkpoint()
        actual,mode=rear.rear_state(root,device)
        if actual!=path or mode!="windows":
            raise OSError(f"{key}: expected {path.parent.name} windows, got {actual.parent.name} {mode}")
    nodes=list(path.parent.glob("hidraw/hidraw*"))
    pads=[p for p in find_pads(root,quiet=True) if device[0] in (p/"device").resolve().parents]
    if len(nodes)!=1 or len(pads)!=1:
        raise OSError("Missing unique physical Xbox pad or vendor interface")
    with open("/dev/input/"+pads[0].name,"rb",buffering=0) as pad:
        if struct.unpack("=4H",fcntl.ioctl(pad.fileno(),0x80084502,bytes(8)))[:3]!=(3,0x17ef,0x61eb):
            raise OSError("Physical pad changed")
        fd=os.open("/dev/"+nodes[0].name,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
        try:
            print(key,"windows",path.parent.name,pads[0].name,flush=True)
            windows=[]
            for prompt,hold in (("Release all buttons",False),("HOLD "+key+" only until RELEASE",True),("RELEASE "+key,False)):
                check()
                windows.append(rear_phase(fd,pad.fileno(),prompt,hold,check,output))
            check()
        finally:
            os.close(fd)
    return rear_result(key,[w[0] for w in windows],[w[1] for w in windows],output)


def rear_result(key,frames,samples,output="A"):
    changes=stable_changes(*frames)
    raw_bit={"A":"b19:00>80","Y1":"b20:00>80","Y2":"b20:00>40",
             "Y3":"b20:00>20","M2":"b20:00>08","M3":"b20:00>04"}.get(key)
    valid=raw_bit is not None and raw_bit in changes.split()
    if key!="A" and any(frame[19]&128 for frame in frames[1]):
        valid=False
    if key!="A" and raw_bit:
        mask=int(raw_bit.split(">")[1],16)
        valid=valid and all((frame[20]&0xec)==mask for frame in frames[1])
    ok=valid and samples==[set(),{output},set()]
    reason="PASS" if ok else "UNCONFIRMED"
    if not valid:
        reason+=" (raw input missing or unexpected)"
    if samples!=[set(),{output},set()]:
        reason+=" (expected Xbox "+output+" only during hold)"
    print(key,reason,"pad",[sorted(s) for s in samples],"raw",changes,flush=True)
    return ok


def rear_restore(send,original,key,target=18):
    current=rear.rear_snapshot(send)
    if current[key]!=original[key]:
        if current[key]!=rear.rear_row(key,target):
            raise OSError("Unexpected "+NAMES[key]+" mapping. Refusing to overwrite.")
        rear.rear_write(send,key,original[key][2])
        current=rear.rear_snapshot(send)
    if current!=original:
        raise OSError("Unexpected changes: "+", ".join(NAMES[k] for k in original if current[k]!=original[k]))


def rear_round(root,device,original,key,checkpoint=lambda:None):
    name=NAMES[key]
    target=rear.rear_row(key,18)
    attempted=False
    try:
        with rear.rear_session(root,device) as send:
            if rear.rear_snapshot(send)!=original:
                raise OSError("Mappings changed before "+name)
            checkpoint()
            if original[key]!=target:
                attempted=True
                rear.rear_write(send,key,18)
                if rear.rear_snapshot(send)!={**original,key:target}:
                    raise OSError(name+" assignment failed readback")
            print(name,"stored A verified",flush=True)
        checkpoint()
        return rear_measure(root,device,name,checkpoint)
    finally:
        if attempted:
            with rear.rear_session(root,device) as send:
                rear_restore(send,original,key)
            print(name,"restored, all 30 rows match",flush=True)


def restore_multi(send,original,attempted):
    # Only undo a row if it still holds our exact temporary assignment.
    # Failure on one key must not strand the other temporary assignments.
    for key in reversed(attempted):
        try:
            current=rear.rear_snapshot(send)
            if current[key]==original[key]:
                continue
            if current[key]!=rear.rear_row(key,rear.MULTI_PLAN[key]):
                print(NAMES[key],"changed independently, skipping",flush=True)
                continue
            rear.rear_write(send,key,original[key][2])
            if rear.rear_snapshot(send)[key]!=original[key]:
                print(NAMES[key],"restore not confirmed",flush=True)
        except (OSError,ValueError) as exc:
            print(NAMES[key],"restore error:",exc,flush=True)
    final=rear.rear_snapshot(send)
    changed=[NAMES[k] for k in original if final[k]!=original[k]]
    if changed:
        raise OSError("RESTORE INCOMPLETE: "+", ".join(changed)+". Keep the backup.")
    print("All 30 original rows match before rebind.",flush=True)


def verify_after_rebind(root,device,original):
    with rear.rear_session(root,device) as send:
        if rear.rear_snapshot(send)!=original:
            raise OSError("Restoration mismatch after rebind")
    print("All 30 mappings verified after rebind. usbhid and hidraw restored.",flush=True)


def multi_round(root,device,original,checkpoint):
    attempted=[]
    expected=original.copy()
    results={}
    try:
        with rear.rear_session(root,device) as send:
            for key,target in rear.MULTI_PLAN.items():
                if rear.rear_snapshot(send)!=expected:
                    raise OSError("Unexpected change before "+NAMES[key])
                checkpoint()
                row=rear.rear_row(key,target)
                if expected[key]!=row:
                    attempted.append(key)
                    rear.rear_write(send,key,target)
                    expected[key]=row
                if rear.rear_snapshot(send)!=expected:
                    raise OSError("Combined readback failed after "+NAMES[key])
        checkpoint()
        # Verify the combined state again on a new USB session before any holds.
        with rear.rear_session(root,device) as send:
            if rear.rear_snapshot(send)!=expected:
                raise OSError("Combined mappings did not survive rebind")
        print("All five assignments verified together. No more mapping writes until cleanup.",flush=True)
        path=rear.rear_mode(root,device,"windows")
        for key,target in rear.MULTI_PLAN.items():
            checkpoint()
            if rear.rear_state(root,device)!=(path,"windows"):
                raise OSError("Controller rebound or mode changed between holds")
            name=NAMES[key]
            output=NAMES[target]
            results[name+" → "+output]=rear_measure(root,device,name,checkpoint,output,path)
        return results
    finally:
        if attempted:
            print("Restoring original assignments…",flush=True)
            with rear.rear_session(root,device) as send:
                restore_multi(send,original,attempted)
        verify_after_rebind(root,device,original)


def test_rear(root=Path("/sys"),recovery=None,multi=False):
    import signal
    device=rear.rear_identity(root)
    path=rear.rear_mode(root,device)
    mode=path.read_text().strip()
    rear.check_device(root,mode)
    if not {"linux","windows"}<=set((path.parent/"os_mode_index").read_text().split()):
        raise ValueError("Missing OS mode choices")
    if recovery:
        original,mode,plan=rear.load_rear_backup(recovery)
    print("Original mode to restore:",mode,flush=True)
    print("Experimental controller writes. Close games, Decky panel and other controller tools.")
    if multi:
        print("Simultaneous plan:",", ".join(NAMES[k]+" → "+NAMES[v] for k,v in rear.MULTI_PLAN.items()))
    confirm="RESTORE REAR" if recovery else ("TEST MULTI" if multi else "TEST REAR")
    if input("Type "+confirm+" to proceed: ")!=confirm:
        raise ValueError("Cancelled. No write.")
    if not recovery and rear.rear_mode(root,device).read_text().strip()!=mode:
        raise OSError("Mode changed before test")
    signals=(signal.SIGINT,signal.SIGTERM,signal.SIGHUP)
    previous={sig:signal.getsignal(sig) for sig in signals}
    # Never interrupt an in-flight write, driver release or rollback.
    cancelled=False
    def interrupt(signum,frame):
        nonlocal cancelled
        cancelled=True
    def checkpoint():
        if cancelled:
            raise KeyboardInterrupt
    try:
        for sig in signals:
            signal.signal(sig,interrupt)
        try:
            if recovery:
                with rear.rear_session(root,device) as send:
                    current=rear.rear_snapshot(send)
                    changed=[k for k in current if original[k]!=current[k]]
                    if changed and plan==rear.MULTI_PLAN:
                        if any(k not in plan or current[k]!=rear.rear_row(k,plan[k]) for k in changed):
                            raise OSError("Unexpected differences from backup. No recovery write.")
                        restore_multi(send,original,changed)
                    elif changed:
                        if len(changed)!=1 or changed[0] not in plan:
                            raise OSError("Changes exceed one rear edit. No recovery write.")
                        rear_restore(send,original,changed[0],plan[changed[0]])
            else:
                with rear.rear_session(root,device) as send:
                    original=rear.rear_snapshot(send)
                    rear.rear_backup(original,mode,multi)
                if not rear_measure(root,device,"A",checkpoint):
                    raise OSError("Physical A baseline failed. No mapping writes.")
                if multi:
                    results=multi_round(root,device,original,checkpoint)
                else:
                    results={}
                    for key in rear.REAR_IDS:
                        checkpoint()
                        results[NAMES[key]]=rear_round(root,device,original,key,checkpoint)
                print("Physical output:",", ".join(k+(" PASS" if ok else " UNCONFIRMED")
                                                   for k,ok in results.items()),flush=True)
            if recovery or not multi:
                verify_after_rebind(root,device,original)
        finally:
            for sig in signals:
                signal.signal(sig,signal.SIG_IGN)
            try:
                rear.rear_mode(root,device,mode)
            except (OSError,ValueError) as exc:
                raise OSError("Original OS mode unconfirmed. Keep the backup. "+str(exc)) from exc
            print("Verified original os_mode",mode,flush=True)
    finally:
        for sig,handler in previous.items():
            signal.signal(sig,handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe",action="store_true",help="temporarily claim only the configuration interface")
    parser.add_argument("--all",action="store_true",help="also query all remaining gamepad mappings")
    parser.add_argument("--rb",action="store_true",help="compare individual and bulk right-controller GETs")
    parser.add_argument("--buttons",action="store_true",help="observe physical gamepad buttons after any requested USB probe")
    parser.add_argument("--check-y1",action="store_true",help="read Y1 and sample physical buttons after USB release")
    parser.add_argument("--raw-buttons",action="store_true",help="sample Lenovo HID traffic and Xbox buttons without detaching the driver")
    parser.add_argument("--compare-windows",action="store_true",help="temporarily write Windows OS mode, sample buttons and restore Linux")
    parser.add_argument("--restore-linux",action="store_true",help="restore Linux OS mode on the connected 61eb controller")
    parser.add_argument("--clear-y1",action="store_true",help="experimental one-row recovery for the 8APU1 Y1 to A test")
    parser.add_argument("--watch-mode",action="store_true",help="read driver OS mode for 90 seconds without changing it")
    parser.add_argument("--test-rear",action="store_true",help="test Y1/Y2/Y3/M2/M3 to A in Windows mode and restore")
    parser.add_argument("--restore-rear",metavar="BACKUP",help="recover an interrupted rear test using the printed backup")
    parser.add_argument("--check-rear",metavar="BACKUP",help="compare all mappings against a rear backup using GET only in Linux mode")
    parser.add_argument("--test-rear-multi",action="store_true",help="map all five together to A/B/X/Y/LB, verify physical output and restore")
    opts = parser.parse_args()
    if opts.test_rear_multi:
        if not sys.platform.startswith("linux") or sys.argv[1:]!=["--test-rear-multi"]:
            parser.error("Use --test-rear-multi alone on Linux")
        return test_rear(multi=True)
    if opts.check_rear is not None:
        if not sys.platform.startswith("linux") or sys.argv[1:]!=["--check-rear",opts.check_rear]:
            parser.error("Use --check-rear BACKUP alone on Linux")
        return check_rear(opts.check_rear)
    if opts.test_rear or opts.restore_rear is not None:
        if not sys.platform.startswith("linux") or not (
                sys.argv[1:]==["--test-rear"] or
                (opts.restore_rear and sys.argv[1:]==["--restore-rear",opts.restore_rear])):
            parser.error("Use one full rear test or recovery command alone on Linux")
        return test_rear(recovery=opts.restore_rear)
    if opts.clear_y1 or opts.watch_mode:
        if len(sys.argv)!=2 or not sys.platform.startswith("linux") or sys.argv[1] not in ("--clear-y1","--watch-mode"):
            parser.error("Use this option alone and spelled in full on Linux")
        return recover_y1() if opts.clear_y1 else watch_mode()
    if opts.compare_windows or opts.restore_linux:
        if len(sys.argv)!=2 or not sys.platform.startswith("linux") or sys.argv[1] not in ("--compare-windows","--restore-linux"):
            parser.error("Use the full OS mode option alone on Linux")
        return compare_windows() if opts.compare_windows else restore_linux(Path("/sys"))
    if opts.raw_buttons:
        if len(sys.argv)!=2 or not sys.platform.startswith("linux"):
            parser.error("Use --raw-buttons alone on Linux")
        return raw_buttons()
    if opts.check_y1:
        if opts.probe or opts.rb or opts.buttons or opts.all or not sys.platform.startswith("linux"):
            parser.error("Use --check-y1 alone on Linux")
        with usb.session() as send:
            compare_y1(send)
        print("usbhid and hidraw restored",flush=True)
        return watch_buttons(targets=("A","Y1","Y2","Y1"))
    if opts.rb and not opts.probe:
        parser.error("--rb requires --probe")
    if opts.all and not opts.probe:
        parser.error("--all requires --probe")
    if not sys.platform.startswith("linux"):
        raise OSError("Run on the Linux handheld")
    if opts.buttons and not opts.probe:
        return watch_buttons()
    iface,number,bus,address = usb.locate(Path("/sys"))
    print("17ef:61eb",iface.name,"interface",number,"bus",bus,"device",address,flush=True)
    if not opts.probe:
        return None
    with usb.session() as send:
        if opts.rb:
            compare_rb(send)
        else:
            probe(send,opts.all)
    print("usbhid and hidraw restored")
    if opts.buttons:
        watch_buttons()
    return None


if __name__=="__main__":
    # The rear-mapping code reports its progress through logging.
    logging.basicConfig(level=logging.DEBUG,format="%(message)s",stream=sys.stdout)
    try:
        main()
    except (OSError,ValueError,EOFError) as exc:
        raise SystemExit(str(exc)) from exc
    except KeyboardInterrupt:
        raise SystemExit("Interrupted. Check restoration messages above.") from None
