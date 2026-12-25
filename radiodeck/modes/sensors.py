"""ISM-band sensors (weather stations, thermometers, tyre sensors...) via rtl_433."""

import json
import math
import random
import time
from datetime import datetime

import re

from .. import sensorstore, tools
from ..sensorstore import band_of
from .base import DEVICE_FIELD, GAIN_FIELD, PPM_FIELD, Mode, fmt_m, gain_value, int_value, mhz

TUNED_RE = re.compile(r"Tuned to\s+([\d.]+)\s*MHz", re.I)

# Demo devices: your own AcuRite tower sensor, a 5-in-1 weather station, and
# some "neighbours" so the starred / hidden behaviour can be tried out.
DEMO_TOWER = {"model": "Acurite-Tower", "id": 12345, "channel": "A"}
DEMO_5N1 = {"model": "Acurite-5n1", "id": 2041, "channel": "C"}
DEMO_OTHERS = [{"model": "LaCrosse-TX141THBv2", "id": 77, "channel": 0},
               {"model": "Acurite-Tower", "id": 9031, "channel": "B"}]


def _demo_weather(ts):
    """A believable day/night cycle for the demo history."""
    hour = datetime.fromtimestamp(ts).hour + datetime.fromtimestamp(ts).minute / 60
    temp_f = 56 + 10 * math.sin((hour - 9) / 24 * 2 * math.pi) + random.uniform(-0.4, 0.4)
    hum = max(25, min(98, 70 - 20 * math.sin((hour - 9) / 24 * 2 * math.pi) + random.uniform(-2, 2)))
    wind_kmh = max(0, 12 + 10 * math.sin((hour - 13) / 24 * 2 * math.pi) + random.uniform(-4, 4))
    return temp_f, hum, wind_kmh


class SensorsMode(Mode):
    name = "sensors"
    title = "Sensors"
    description = "Decode 433 / 315 / 868 / 915 MHz devices with rtl_433 (250+ protocols)."
    required_tools = ["rtl_433"]
    fields = [
        {"name": "freq", "label": "Frequency (MHz)", "type": "select", "default": "433.92",
         "options": ["433.92", "315", "345", "915", "868.3",
                     "433.92 + 315 (hop)", "433.92 + 915 (hop)", "433.92 + 345 (hop)", "315 + 345 + 433.92 (hop)"]},
        {"name": "hop", "label": "Hop every (seconds)", "type": "number", "default": 30,
         "show_if": {"freq": "__hop__"}},
        DEVICE_FIELD, GAIN_FIELD, PPM_FIELD,
    ]
    columns = [("band", "MHz"), ("model", "Model"), ("id", "ID"), ("channel", "Ch"), ("summary", "Readings"),
               ("battery", "Battery"), ("rssi", "RSSI")]

    def __init__(self):
        super().__init__()
        self.freqs = []
        self.tuned = ""

    @staticmethod
    def _freq_list(value):
        """'433.92' -> [433.92]; '433.92 + 315 (hop)' -> [433.92, 315.0]"""
        text = str(value or "433.92").replace("(hop)", "")
        return [mhz(x, "433.92") for x in text.split("+") if x.strip()][:4]

    def status(self):
        st = super().status()
        st["bands"] = [band_of(f) for f in self.freqs]
        st["tuned"] = self.tuned
        return st

    def build_commands(self, p):
        self.freqs = self._freq_list(p.get("freq"))
        self.tuned = band_of(self.freqs[0])
        cmd = [tools.find("rtl_433"), "-d", str(self.device)]
        for f in self.freqs:
            cmd += ["-f", fmt_m(f)]
        if len(self.freqs) > 1:
            cmd += ["-H", str(int_value(p.get("hop"), 30, 5, 3600, "Hop time"))]
        cmd += ["-p", str(int_value(p.get("ppm"), 0, -200, 200, "PPM")),
               "-F", "json", "-F", "log",          # -F log: show rtl_433's own errors in the decoder log
               "-M", "time:iso", "-M", "level"]
        g = gain_value(p.get("gain"))
        if g is not None:
            cmd += ["-g", str(g)]
        return [cmd]

    SKIP = {"time", "model", "id", "channel", "battery_ok", "rssi", "snr", "noise", "mic",
            "mod", "freq", "freq1", "freq2", "protocol"}

    def parse_line(self, line):
        line = line.strip()
        if not line.startswith("{"):
            m = TUNED_RE.search(line)
            if m:                   # rtl_433 says which band it is listening to (changes when hopping)
                self.tuned = band_of(m.group(1))
                self._publish_status()
            self.log(line)          # rtl_433 status / error text
            return None
        try:
            d = json.loads(line)
        except ValueError:
            return None
        if "model" not in d:
            return None
        heard = d.get("freq") or d.get("freq1")
        band = band_of(heard) if heard else (self.tuned or (band_of(self.freqs[0]) if self.freqs else ""))
        key = sensorstore.get(self.demo).add(d, band=band)
        readings = []
        for k, v in d.items():
            if k in self.SKIP:
                continue
            label = (k.replace("temperature_C", "temp °C").replace("temperature_F", "temp °F")
                     .replace("humidity", "hum %").replace("_", " "))
            readings.append(f"{label}: {v}")
        batt = d.get("battery_ok")
        return {
            "key": key, "model": d.get("model", "?"), "id": str(d.get("id", "")),
            "channel": str(d.get("channel", "")), "summary": ", ".join(readings),
            "battery": "" if batt is None else ("OK" if batt else "LOW"),
            "rssi": d.get("rssi", ""), "band": band,
        }

    # ---------- demo ----------
    def start(self, params, demo=False):
        self.freqs = self._freq_list(params.get("freq"))
        self.tuned = band_of(self.freqs[0])
        if demo:
            self._seed_demo_history()
        super().start(params, demo)

    def _seed_demo_history(self):
        store = sensorstore.get(True)
        if not store.is_empty():
            return
        now = time.time()
        rows, rain = [], 0.0
        t = now - 7 * 86400
        while t < now:
            temp_f, hum, wind = _demo_weather(t)
            if random.random() < 0.03:
                rain += random.uniform(0.2, 2.5)
            rows.append((t, dict(DEMO_TOWER, battery_ok=1, temperature_C=round((temp_f - 32) / 1.8 + 1.2, 1),
                                 humidity=int(hum))))
            rows.append((t + 20, dict(DEMO_5N1, battery_ok=1, temperature_F=round(temp_f, 1),
                                      humidity=int(hum), wind_avg_km_h=round(wind, 1),
                                      wind_max_km_h=round(wind * 1.6, 1),
                                      wind_dir_deg=random.choice([270, 292.5, 315]), rain_mm=round(rain, 1))))
            t += 600   # every 10 minutes
        store.add_many(rows, band="433.92")
        store.set_meta(sensorstore.sensor_key(DEMO_TOWER), name="Back porch (demo)", starred=True)
        store.set_meta(sensorstore.sensor_key(DEMO_5N1), name="Roof weather station (demo)", starred=True)
        self._demo_rain = rain

    def demo_lines(self):
        rain = getattr(self, "_demo_rain", 10.0)
        while True:
            now = time.time()
            temp_f, hum, wind = _demo_weather(now)
            choice = random.random()
            if choice < 0.35:
                d = dict(DEMO_TOWER, battery_ok=1, temperature_C=round((temp_f - 32) / 1.8 + 1.2, 1), humidity=int(hum))
            elif choice < 0.7:
                if random.random() < 0.05:
                    rain += 0.3
                d = dict(DEMO_5N1, battery_ok=1, temperature_F=round(temp_f, 1), humidity=int(hum),
                         wind_avg_km_h=round(wind, 1), wind_max_km_h=round(wind * 1.6, 1),
                         wind_dir_deg=random.choice([270, 292.5, 315]), rain_mm=round(rain, 1))
            elif choice < 0.9:
                d = dict(random.choice(DEMO_OTHERS), battery_ok=random.choice([0, 1]),
                         temperature_C=round(random.uniform(14, 22), 1), humidity=random.randint(40, 80), freq=433.92)
            elif choice < 0.95:
                d = {"model": "Schrader-EG53MA4", "id": "A1B2C3", "pressure_kPa": round(random.uniform(220, 240), 1),
                     "temperature_C": 21, "freq": 315.0}
            else:
                d = {"model": "Honeywell-Security", "id": 612833, "channel": 8, "event": 4,
                     "state": random.choice(["open", "closed"]), "freq": 345.0}
            d["time"] = datetime.now().isoformat(timespec="seconds")
            d["rssi"] = round(random.uniform(-20, -5), 1)
            yield json.dumps(d)
