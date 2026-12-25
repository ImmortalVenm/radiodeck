"""Detect RTL-SDR dongles and stop two modes from using the same one."""

import re
import subprocess
import sys
import threading
import time

from . import tools

_DEV_RE = re.compile(r"^\s*(\d+):\s+(.+?)(?:,\s*SN:\s*(\S+))?\s*$")
_cache = {"time": 0, "devices": []}
_owners = {}          # device index -> mode name
_known_names = {}     # device index -> (name, serial) last read successfully
_lock = threading.Lock()


def _readable(text):
    """True if text looks like a real name (printable letters, at least 3 of them)."""
    if "\ufffd" in text:
        return False
    if any(ord(c) < 32 or 127 <= ord(c) < 160 for c in text):
        return False
    return sum(c.isalnum() for c in text) >= 3


def parse_rtl_test(text):
    """Parse the 'Found N device(s):' list printed by rtl_test."""
    devices = []
    in_list = False
    for line in text.splitlines():
        if "Found" in line and "device" in line:
            in_list = True
            continue
        if in_list:
            m = _DEV_RE.match(line)
            if m:
                name, serial = m.group(2).strip(), (m.group(3) or "")
                if not _readable(name):
                    # rtl_test couldn't read the dongle's stored name (it's busy, stuck or has the wrong driver)
                    name, serial = "RTL-SDR (name unreadable)", ""
                elif not _readable(serial):
                    serial = ""
                devices.append({"index": int(m.group(1)), "name": name, "serial": serial})
            elif line.strip():
                break
    return devices


def detect(force=False):
    if not force and time.time() - _cache["time"] < 10:
        return _cache["devices"]
    exe = tools.find("rtl_test")
    devices = []
    if exe:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0
        try:
            # rtl_test keeps running; we only need its first lines, so cap it at 3 s.
            p = subprocess.Popen([exe, "-t"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 creationflags=flags)
            try:
                out, _ = p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                out, _ = p.communicate()
            devices = parse_rtl_test(out.decode("utf-8", "replace"))
        except OSError:
            pass
    with _lock:
        for d in devices:
            d["in_use_by"] = _owners.get(d["index"], "")
            # While RadioDeck itself uses a dongle, rtl_test can't read its name: reuse the last good one
            if d["name"].endswith("(name unreadable)") and d["index"] in _known_names:
                d["name"], d["serial"] = _known_names[d["index"]]
            elif not d["name"].endswith("(name unreadable)"):
                _known_names[d["index"]] = (d["name"], d["serial"])
    _cache.update(time=time.time(), devices=devices)
    return devices


def claim(index, mode):
    with _lock:
        owner = _owners.get(index)
        if owner and owner != mode:
            raise RuntimeError(f"SDR #{index} is already in use by {owner}. Stop that first.")
        _owners[index] = mode


def release(index, mode):
    with _lock:
        if _owners.get(index) == mode:
            del _owners[index]


def owners():
    with _lock:
        return dict(_owners)
