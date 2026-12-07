"""Aircraft tracking from dump1090's SBS/BaseStation feed (port 30003).

Source 'local' starts dump1090 on this PC. Source 'remote' just connects to a
dump1090 that is already running on another computer (e.g. a Linux laptop or Pi).
"""

import math
import os
import random
import socket
import threading
import time
from datetime import datetime

from .. import tools
from ..process import Pipeline
from .base import DEVICE_FIELD, GAIN_FIELD, Mode, gain_value, int_value
from .. import config


def _num(s, cast=float):
    try:
        return cast(s) if s not in ("", None) else None
    except ValueError:
        return None


class AdsbMode(Mode):
    name = "adsb"
    title = "Aircraft"
    description = "Track aircraft (ADS-B 1090 MHz). Run dump1090 here, or read one on another PC."
    required_tools = []
    fields = [
        {"name": "source", "label": "Source", "type": "select", "default": "local",
         "options": ["local", "remote"]},
        {"name": "host", "label": "Remote host (dump1090 PC)", "type": "text", "default": "192.168.1.50",
         "show_if": {"source": "remote"}},
        {"name": "port", "label": "SBS port", "type": "number", "default": 30003},
        dict(DEVICE_FIELD, show_if={"source": "local"}), dict(GAIN_FIELD, show_if={"source": "local"}),
    ]
    columns = [("icao", "ICAO"), ("callsign", "Callsign"), ("altitude", "Alt ft"),
               ("speed", "Speed kt"), ("track", "Track°"), ("vrate", "V/S fpm"),
               ("squawk", "Squawk"), ("lat", "Lat"), ("lon", "Lon"), ("msgs", "Msgs")]
    key = "icao"
    has_map = True

    def __init__(self):
        super().__init__()
        self.aircraft = {}
        self._last_emit = {}
        self._sock = None
        self._reader = None

    def start(self, params, demo=False):
        local = params.get("source", "local") == "local"
        self.uses_sdr = local
        self.required_tools = ["dump1090"] if local else []
        self.aircraft.clear()
        self._last_emit.clear()
        super().start(params, demo)

    def _dump1090_cmd(self, p):
        exe = tools.find("dump1090")
        base = os.path.basename(exe).lower()
        cmd = [exe]
        if "readsb" in base or "-fa" in base:
            cmd += ["--device-type", "rtlsdr", "--device", str(self.device)]
        else:
            cmd += ["--device-index", str(self.device)]
        g = gain_value(p.get("gain"))
        cmd += ["--gain", str(g) if g is not None else "-10"]   # -10 = auto in dump1090 forks
        cmd += ["--net", "--quiet"]
        return cmd

    def _start_real(self, p):
        port = int_value(p.get("port"), 30003, 1, 65535, "Port")
        if p.get("source", "local") == "local":
            cmd = self._dump1090_cmd(p)
            self.log(" ".join(cmd))
            self.pipeline = Pipeline([cmd], on_log=self.log, on_exit=self._on_exit).start()
            host = "127.0.0.1"
        else:
            host = (p.get("host") or "").strip()
            if not host:
                raise ValueError("Enter the remote host running dump1090")
        self._reader = threading.Thread(target=self._read_sbs, args=(host, port), daemon=True)
        self._reader.start()

    def _read_sbs(self, host, port):
        first = True
        while not self._stop_evt.is_set():
            try:
                if first and self.pipeline:
                    self._stop_evt.wait(2)  # give local dump1090 time to open its port
                first = False
                self._sock = socket.create_connection((host, port), timeout=10)
                self._sock.settimeout(30)
                self.log(f"Connected to SBS feed {host}:{port}")
                buf = b""
                while not self._stop_evt.is_set():
                    chunk = self._sock.recv(4096)
                    if not chunk:
                        raise ConnectionError("feed closed")
                    buf += chunk
                    *lines, buf = buf.split(b"\n")
                    for ln in lines:
                        self.handle_line(ln.decode("ascii", "replace"))
            except (OSError, ConnectionError) as e:
                if self._stop_evt.is_set():
                    break
                self.log(f"SBS feed {host}:{port} - {e}. Retrying in 5 s")
                self._stop_evt.wait(5)
            finally:
                if self._sock:
                    try:
                        self._sock.close()
                    except OSError:
                        pass
                    self._sock = None

    def _cleanup(self):
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass

    def parse_line(self, line):
        parts = line.strip().split(",")
        if len(parts) < 11 or parts[0] != "MSG":
            return None
        icao = parts[4].strip().upper()
        if not icao:
            return None
        a = self.aircraft.setdefault(icao, {"icao": icao, "callsign": "", "altitude": None,
                                            "speed": None, "track": None, "vrate": None,
                                            "squawk": "", "lat": None, "lon": None, "msgs": 0})
        a["msgs"] += 1
        get = lambda i: parts[i].strip() if len(parts) > i else ""
        if get(10):
            a["callsign"] = get(10)
        for key, idx, cast in (("altitude", 11, int), ("speed", 12, float), ("track", 13, float),
                               ("lat", 14, float), ("lon", 15, float), ("vrate", 16, int)):
            v = _num(get(idx), cast)
            if v is not None:
                a[key] = round(v, 4) if cast is float else v
        if get(17):
            a["squawk"] = get(17)
        a["seen"] = time.time()
        now = time.time()
        if now - self._last_emit.get(icao, 0) < 1.0:   # at most 1 update/s per aircraft
            return None
        self._last_emit[icao] = now
        # prune aircraft not heard for 2 minutes
        for k in [k for k, v in self.aircraft.items() if now - v.get("seen", now) > 120]:
            self.aircraft.pop(k, None)
            self._last_emit.pop(k, None)
        return dict(a)

    def demo_lines(self):
        lat0, lon0 = config.get("station_lat"), config.get("station_lon")
        planes = [{"icao": f"A{random.randint(10000, 99999)}", "cs": cs,
                   "lat": lat0 + random.uniform(-1, 1), "lon": lon0 + random.uniform(-1, 1),
                   "hdg": random.uniform(0, 360), "alt": random.randint(3000, 38000),
                   "spd": random.randint(180, 480)} for cs in ("SWA1234", "UAL88", "N172SP", "AAL2210", "SKW5501")]
        while True:
            p = random.choice(planes)
            p["lat"] += math.cos(math.radians(p["hdg"])) * 0.01
            p["lon"] += math.sin(math.radians(p["hdg"])) * 0.01
            d = datetime.now()
            ds, ts = d.strftime("%Y/%m/%d"), d.strftime("%H:%M:%S.000")
            yield (f"MSG,3,1,1,{p['icao']},1,{ds},{ts},{ds},{ts},{p['cs']},{p['alt']},{p['spd']},"
                   f"{p['hdg']:.1f},{p['lat']:.5f},{p['lon']:.5f},{random.choice([0, 64, -128])},"
                   f"{random.choice(['1200', '4521', ''])},0,0,0,0")
            # bypass the per-aircraft throttle so demo stays lively
            self._last_emit.pop(p["icao"], None)
