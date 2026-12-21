"""Rear-button mappings and the controller OS mode they depend on, over Direct USB and the driver's sysfs."""
import json
import logging
import os
import re
import stat
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import legion_usb as usb
from legion_buttons import ACTIONS, LEFT, NAMES

LOG = logging.getLogger("Legate")
REAR_IDS=(28,29,30,33,34)
FIRMWARE_FILES = ("firmware_version","left_handle/firmware_version","right_handle/firmware_version")
# MCU, left and right versions whose rear mapping writes were verified on hardware. Mirrored in tools/legate-check.py.
REAR_FIRMWARE = {("260422a","260310a","260310a")}
# Distinct simple gamepad targets. Keep this plan fixed for recovery of v1 backups.
MULTI_PLAN={28:18,29:19,30:20,33:21,34:22}
BACKUPS = Path("/var/tmp")
EDIT_BACKUPS = 5
Y1_GET = bytes.fromhex("0500110b03011c").ljust(64,b"\0")


def mode_node(root):
    iface,*_=usb.locate(root)
    nodes=list(iface.glob("0003:17EF:61EB.*/os_mode"))
    if len(nodes)!=1:
        raise OSError("Expected one Lenovo os_mode control")
    return nodes[0]


def check_device(root,expected_mode="linux"):
    path=mode_node(root)
    checks={root/"class/dmi/id/sys_vendor":"LENOVO",root/"class/dmi/id/product_name":"83E1",
            path:expected_mode,path.parent/"mode":"xinput",path.parent/"fps_switch_status":"gamepad"}
    for field,expected in checks.items():
        if field.read_text().strip()!=expected:
            raise ValueError("Unexpected "+field.name+" (expected "+expected+"). No write.")
    firmware=tuple((path.parent/name).read_text().strip() for name in FIRMWARE_FILES)
    if firmware not in REAR_FIRMWARE:
        raise ValueError("Back-button writes are not verified on controller firmware "+" / ".join(firmware)+". No write.")
    return path


def rear_identity(root):
    iface,_,bus,address=usb.locate(root)
    return iface.parent,bus,address


def rear_state(root,device):
    # A rebind may temporarily remove the device's sysfs files.
    for attempt in range(8):
        try:
            found=rear_identity(root)
            path=mode_node(root)
            current=path.read_text().strip()
        except (OSError,ValueError) as exc:
            if attempt==7:
                raise
            LOG.info("Waiting for HID: %s",exc)
        else:
            if found!=device:
                raise OSError("USB identity changed. Stop and recover on the original device.")
            if current in ("windows","linux"):
                return path,current
            LOG.info("Unexpected os_mode %r on %s",current,path.parent.name)
        time.sleep(.25)
    raise OSError("No valid controller OS mode")


def rear_mode(root,device,target=None):
    path,current=rear_state(root,device)
    if not target:
        return path
    if target not in ("windows","linux"):
        raise ValueError("Invalid OS mode")
    # A newly created hidraw node is not proof the driver's setup has finished.
    # Allow one further mode request only after repeated contrary readback.
    for attempt in (1,2):
        if current!=target:
            LOG.info("%s os_mode %s → %s attempt %s",path.parent.name,current,target,attempt)
            data=target+"\n"
            if path.write_text(data)!=len(data):
                raise OSError("Incomplete OS mode write")
        stable=0
        readings=[]
        for _ in range(8):
            time.sleep(.3)
            new_path,current=rear_state(root,device)
            if new_path!=path:
                stable=0
                LOG.info("HID changed %s → %s",path.parent.name,new_path.parent.name)
                path=new_path
            readings.append(current)
            stable=stable+1 if current==target else 0
            if stable>=3:
                break
        LOG.debug("%s os_mode samples: %s",path.parent.name," ".join(readings))
        if stable>=3:
            return path
        if attempt==1:
            time.sleep(1)
            path,current=rear_state(root,device)
    raise OSError("Could not establish stable "+target+" mode. Last read: "+current)


def rear_row(key,target):
    if key not in REAR_IDS or target not in ACTIONS.values():
        raise ValueError("Unsupported rear assignment")
    return bytes([key,1,target,0,0,0,0])


def mapping_snapshot(send):
    rows={}
    for side,expected in ((3,LEFT),(4,set(NAMES)-LEFT-{0})):
        table=send(bytes([5,0,17,10,side,1]).ljust(64,b"\0"))
        if set(table)!=expected or any(len(row)!=7 or row[0]!=key for key,row in table.items()):
            raise ValueError("Unexpected table on side "+str(side))
        rows.update(table)
    single=send(Y1_GET)[:8]
    LOG.debug("Y1 single %s table %s",single.hex(" "),rows[28].hex(" "))
    if single!=b"\x01"+rows[28]:
        raise ValueError("Y1 individual and table reads disagree")
    return rows


def rear_snapshot(send):
    # A zero header after SET is not a valid page. Discard the whole
    # incomplete snapshot and request fresh tables, never repeat a write.
    for attempt in range(3):
        try:
            return read_rear_once(send)
        except (TimeoutError,ValueError) as exc:
            if attempt==2 or (isinstance(exc,ValueError) and not str(exc).startswith("Unexpected table header")):
                raise
            LOG.info("Incomplete GET: %s Retrying reads only.",exc)
            time.sleep(.5*(attempt+1))
    raise AssertionError("unreachable")


def read_rear_once(send):
    rows=mapping_snapshot(send)
    for key in REAR_IDS:
        row=rows[key]
        if row!=rear_row(key,row[2]):
            raise ValueError("Complex mapping on "+NAMES[key])
        if key!=28:
            query=bytes([5,0,17,11,3 if key in LEFT else 4,1,key]).ljust(64,b"\0")
            if send(query)[:8]!=b"\x01"+row:
                raise ValueError(NAMES[key]+" table and individual reads disagree")
    return rows


def rear_write(send,key,target):
    row=rear_row(key,target)
    side=3 if key in LEFT else 4
    # Individual assignment, one-row table clear. Never replay a full table.
    prefix=bytes([5,0,18,11,side,1]) if target else bytes([5,0,18,10,side,1,17,1])
    LOG.info("%s → %s",NAMES[key],NAMES[target] if target else "clear")
    try:
        reply=send((prefix+row).ljust(64,b"\0"))
        LOG.info("SET status %s",reply[:1].hex())
    except OSError as exc:
        LOG.warning("SET uncertain, checking without retry: %s",exc)
    time.sleep(.25)


@contextmanager
def rear_session(root,device):
    rear_mode(root,device,"linux")
    check_device(root)
    try:
        with usb.session(root) as send:
            yield send
    finally:
        # Also wait on the error path, before trying to undo a temporary mapping.
        usb.settle(2)


def backup_edit(rows,mode,key,target):
    """Recovery file for one panel edit. Only edit backups are pruned, never those of a diagnostic run."""
    name=rear_backup(rows,mode,edit=(key,target))
    old=sorted(BACKUPS.glob("legion-rear-edit-*.json"),key=lambda p:p.lstat().st_mtime,reverse=True)
    for path in old[EDIT_BACKUPS:]:
        path.unlink(missing_ok=True)
    return name


def rear_backup(rows,mode,multi=False,edit=None):
    data=dict(mode=mode,plan="edit" if edit else "distinct-v1" if multi else "single-a",
              rows=[r.hex() for _,r in sorted(rows.items())])
    if edit:
        data["edit"]=list(edit)
    with tempfile.NamedTemporaryFile(prefix="legion-rear-edit-" if edit else "legion-rear-",suffix=".json",dir=BACKUPS,
                                     mode="w",delete=False) as f:
        json.dump(data,f)
        f.flush()
        os.fsync(f.fileno())
        LOG.info("Emergency recovery on this device only: sudo python3 tools/legate-diagnostic.py --restore-rear %s",f.name)
        return f.name


def load_rear_backup(name):
    if not re.fullmatch(r"/var/tmp/legion-rear-(edit-)?[a-z0-9_]+\.json",name):
        raise ValueError("Use the exact printed backup path")
    with os.fdopen(os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        info=os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o077 or info.st_size>4096:
            raise ValueError("Expected a private root-owned recovery file")
        data=json.load(f)
    if not isinstance(data,dict) or data.get("mode") not in ("linux","windows") or not isinstance(data.get("rows"),list):
        raise ValueError("Invalid recovery data")
    rows={}
    for value in data["rows"]:
        if not isinstance(value,str) or len(value)!=14:
            raise ValueError("Invalid backup row")
        row=bytes.fromhex(value)
        if len(row)!=7 or row[0] in rows:
            raise ValueError("Invalid backup table")
        rows[row[0]]=row
    if set(rows)!=set(NAMES)-{0} or any(rows[k]!=rear_row(k,rows[k][2]) for k in REAR_IDS):
        raise ValueError("Unsupported backup")
    return rows,data["mode"],backup_plan(data)


def backup_plan(data):
    """The temporary target each source may hold; recovery refuses anything else."""
    plan=data.get("plan","single-a")
    if plan=="single-a":
        return {key:18 for key in REAR_IDS}
    if plan=="distinct-v1":
        return MULTI_PLAN
    edit=data.get("edit")
    if plan!="edit" or not isinstance(edit,list) or len(edit)!=2 or any(type(v) is not int for v in edit):
        raise ValueError("Unknown backup plan")
    rear_row(*edit)
    return {edit[0]:edit[1]}
