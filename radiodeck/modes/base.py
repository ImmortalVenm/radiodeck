"""Shared logic for every decoder mode."""

import random
import threading
import time

from .. import config, devices, tools
from ..events import bus
from ..process import Pipeline


def mhz(value, default):
    """'152.0075', '152.0075M', '152007500' -> 152.0075 (float MHz)."""
    s = str(value if value not in (None, "") else default).strip().upper().rstrip("MHZ").strip()
    f = float(s)
    if f > 10000:          # given in Hz
        f = f / 1e6
    if not (0.5 <= f <= 6000):
        raise ValueError(f"Frequency {value} MHz is outside 0.5-6000 MHz")
    return f


def fmt_m(f):
    return f"{f:.6f}".rstrip("0").rstrip(".") + "M"


def gain_value(v):
    v = str(v if v not in (None, "") else config.get("default_gain")).strip().lower()
    if v in ("", "auto", "agc"):
        return None
    g = float(v)
    if not (0 <= g <= 60):
        raise ValueError("Gain must be 0-60 dB or 'auto'")
    return g


def int_value(v, default, lo, hi, label):
    try:
        n = int(float(v if v not in (None, "") else default))
    except ValueError as e:
        raise ValueError(f"{label} must be a whole number") from e
    if not (lo <= n <= hi):
        raise ValueError(f"{label} must be between {lo} and {hi}")
    return n


# Plain-English explanations for the usual "can't open the dongle" messages
_DONGLE_ERRORS = [
    (("usb_open error -3", "LIBUSB_ERROR_ACCESS", "usb_open error -12"),
     "Windows/Linux won't let RadioDeck open the dongle. Unplug it and plug it back in, close other SDR "
     "programs (SDR#, SDR++, Skywave SDR), and on Windows make sure it uses the WinUSB driver (Zadig)."),
    (("usb_claim_interface error -6", "LIBUSB_ERROR_BUSY", "Device or resource busy"),
     "The dongle is busy: another program or another RadioDeck page is using it. Stop that first."),
    (("No supported devices found", "No matching devices found", "no rtlsdr devices"),
     "No dongle found. Check it's plugged in, then press Re-scan devices on the Dashboard."),
    (("Failed to open rtlsdr device", "Failed to open device", "usb_open error"),
     "Couldn't open the dongle. Unplug it and plug it back in, and close other SDR programs. "
     "On Windows it needs the WinUSB driver (Zadig)."),
]


def dongle_hint(lines):
    text = " ".join(lines)
    for needles, msg in _DONGLE_ERRORS:
        if any(n.lower() in text.lower() for n in needles):
            return msg
    return ""


DEVICE_FIELD = {"name": "device", "label": "SDR device #", "type": "number", "default": 0}
GAIN_FIELD = {"name": "gain", "label": "Gain (dB or auto)", "type": "text", "default": "auto"}
PPM_FIELD = {"name": "ppm", "label": "PPM correction", "type": "number", "default": 0}


class Mode:
    name = "base"
    title = "Base"
    description = ""
    fields = []
    columns = []          # [(key, label)]
    key = None            # row key for "upsert" tables (aircraft ICAO, MMSI...)
    has_map = False
    uses_sdr = True
    required_tools = []

    def __init__(self):
        self.pipeline = None
        self.demo_thread = None
        self.running = False
        self.demo = False
        self.device = None
        self.started_at = None
        self.count = 0
        self.last_error = ""
        self.params = {}
        self._stop_evt = threading.Event()

    # ---- describe for the UI ----
    def describe(self):
        return {
            "name": self.name, "title": self.title, "description": self.description,
            "fields": self.fields, "columns": self.columns, "key": self.key,
            "has_map": self.has_map, "uses_sdr": self.uses_sdr,
            "required_tools": self.required_tools,
            "missing_tools": [t for t in self.required_tools if not tools.find(t)],
        }

    def status(self):
        return {
            "running": self.running, "demo": self.demo, "device": self.device,
            "started_at": self.started_at, "count": self.count,
            "last_error": self.last_error, "params": self.params,
        }

    # ---- to override ----
    def build_commands(self, p):
        raise NotImplementedError

    def parse_line(self, line):
        """Return a dict, a list of dicts, or None."""
        raise NotImplementedError

    def demo_lines(self):
        """Yield raw tool-output lines for demo mode (exercises the real parser)."""
        return iter(())

    # ---- lifecycle ----
    def start(self, params, demo=False):
        if self.running:
            raise RuntimeError(f"{self.title} is already running")
        self.params = dict(params)
        self.demo = demo
        self.last_error = ""
        self.count = 0
        self._stop_evt.clear()
        if self.uses_sdr:
            self.device = int_value(params.get("device"), 0, 0, 31, "Device")
        if not demo:
            missing = [t for t in self.required_tools if not tools.find(t)]
            if missing:
                raise RuntimeError("Missing program(s): " + ", ".join(missing) +
                                   ". See the Tools page for install steps.")
        if self.uses_sdr and not demo:
            devices.claim(self.device, self.title)
        try:
            if demo:
                self.demo_thread = threading.Thread(target=self._run_demo, daemon=True)
                self.demo_thread.start()
            else:
                self._start_real(params)
        except Exception:
            if self.uses_sdr and not demo:
                devices.release(self.device, self.title)
            raise
        self.running = True
        self.started_at = time.time()
        self._publish_status()

    def _start_real(self, params):
        cmds = self.build_commands(params)
        self.log(" | ".join(" ".join(c) for c in cmds))
        self.pipeline = Pipeline(cmds, on_line=self.handle_line, on_log=self.log,
                                 on_exit=self._on_exit).start()

    def stop(self):
        self._stop_evt.set()
        if self.pipeline:
            self.pipeline.stop()
            self.pipeline = None
        self._cleanup()
        was = self.running
        self.running = False
        if self.uses_sdr and self.device is not None and not self.demo:
            devices.release(self.device, self.title)
        if was:
            self._publish_status()

    def _cleanup(self):
        """Hook for subclasses (extra threads, sockets)."""

    def _on_exit(self, last_lines):
        hint = dongle_hint(last_lines)
        self.last_error = (hint + " Details: " if hint else "Decoder stopped unexpectedly. ") + " / ".join(last_lines)
        self.running = False
        self._cleanup()
        if self.uses_sdr and self.device is not None:
            devices.release(self.device, self.title)
        self._publish_status()

    def _run_demo(self):
        for line in self.demo_lines():
            if self._stop_evt.is_set():
                break
            if line is None:
                continue
            self.handle_line(line)
            self._stop_evt.wait(random.uniform(0.4, 2.0))

    # ---- helpers ----
    def handle_line(self, line):
        result = self.parse_line(line)
        if not result:
            return
        for item in (result if isinstance(result, list) else [result]):
            self.emit(item)

    def emit(self, item):
        self.count += 1
        bus.publish(self.name, "event", item)

    def log(self, text):
        bus.publish(self.name, "log", text, keep=False)

    def _publish_status(self):
        bus.publish(self.name, "status", self.status(), keep=False)
