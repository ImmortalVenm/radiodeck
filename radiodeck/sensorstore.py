"""History and names for 433 MHz sensors, kept in a small SQLite database.

Readings from rtl_433 come in many shapes (temperature_C or temperature_F,
wind in km/h or m/s...). normalize() turns them into one set of metric
columns; the browser converts to the units you choose.
"""

import json
import math
import sqlite3
import threading
import time
from datetime import datetime, timedelta

from . import config

KEEP_DAYS = 30
DEDUP_SECONDS = 5          # most sensors repeat each message 2-3 times in a row

COLUMNS = ("temp_c", "humidity", "wind_ms", "gust_ms", "wind_dir", "rain_mm", "pressure_hpa")


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _first(d, *pairs):
    """pairs of (field name, multiplier or function); returns the first one present."""
    for name, conv in pairs:
        v = _num(d.get(name))
        if v is not None:
            return conv(v) if callable(conv) else v * conv
    return None


def normalize(d):
    """rtl_433 JSON -> dict of metric values (missing ones are None)."""
    return {
        "temp_c": _first(d, ("temperature_C", 1), ("temperature_F", lambda f: (f - 32) * 5 / 9)),
        "humidity": _first(d, ("humidity", 1)),
        "wind_ms": _first(d, ("wind_avg_m_s", 1), ("wind_avg_km_h", 1 / 3.6), ("wind_avg_mi_h", 0.44704),
                          ("wind_speed_m_s", 1), ("wind_speed_km_h", 1 / 3.6)),
        "gust_ms": _first(d, ("wind_max_m_s", 1), ("wind_max_km_h", 1 / 3.6), ("wind_max_mi_h", 0.44704),
                          ("gust_speed_m_s", 1), ("gust_speed_km_h", 1 / 3.6)),
        "wind_dir": _first(d, ("wind_dir_deg", 1)),
        "rain_mm": _first(d, ("rain_mm", 1), ("rain_in", 25.4)),
        # barometric only; tyre sensors use pressure_kPa / pressure_PSI and are left in the raw data
        "pressure_hpa": _first(d, ("pressure_hPa", 1)),
    }


def sensor_key(d):
    return f"{d.get('model', '?')}|{d.get('id', '')}|{d.get('channel', '')}"


# Common ISM bands for rtl_433 devices (MHz) and what usually lives there (US unless noted)
BANDS = [
    ("315", 315.0, "Car key fobs, US tyre sensors"),
    ("345", 345.0, "Home security sensors (doors, windows, motion)"),
    ("433.92", 433.92, "Weather sensors, thermometers, doorbells"),
    ("868", 868.3, "European devices"),
    ("915", 915.0, "Weather stations, utility meters"),
]


def band_of(mhz):
    """Name of the band a frequency (MHz) belongs to, or '' if unknown."""
    try:
        f = float(mhz)
    except (TypeError, ValueError):
        return ""
    if f > 10000:                      # given in Hz
        f /= 1e6
    best = min(BANDS, key=lambda b: abs(b[1] - f))
    return best[0] if abs(best[1] - f) <= (14 if best[0] == "915" else 6) else f"{f:.2f}"


def _midnight(ts):
    t = datetime.fromtimestamp(ts)
    return datetime(t.year, t.month, t.day).timestamp()


def _rain_total(values):
    """Sum of increases in a cumulative rain counter (survives counter resets)."""
    total, prev = 0.0, None
    for v in values:
        if prev is not None and v >= prev:
            total += v - prev
        prev = v
    return total


class SensorStore:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._last = {}            # key -> ts of last stored reading (dedup)
        self._db = None

    def _conn(self):
        if self._db is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(str(self.path), check_same_thread=False)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS sensors (
                    key TEXT PRIMARY KEY, model TEXT, sid TEXT, channel TEXT,
                    name TEXT DEFAULT '', starred INTEGER DEFAULT 0,
                    first_seen REAL, last_seen REAL, count INTEGER DEFAULT 0, last_json TEXT);
                CREATE TABLE IF NOT EXISTS readings (
                    key TEXT, ts REAL, temp_c REAL, humidity REAL, wind_ms REAL, gust_ms REAL,
                    wind_dir REAL, rain_mm REAL, pressure_hpa REAL, battery_ok INTEGER, rssi REAL);
                CREATE INDEX IF NOT EXISTS idx_readings ON readings(key, ts);
            """)
            cols = [r[1] for r in self._db.execute("PRAGMA table_info(sensors)")]
            if "band" not in cols:                      # added in 1.5.0
                self._db.execute("ALTER TABLE sensors ADD COLUMN band TEXT DEFAULT ''")
            self._db.execute("DELETE FROM readings WHERE ts < ?", (time.time() - KEEP_DAYS * 86400,))
            self._db.commit()
        return self._db

    # ---------- writing ----------
    def add(self, d, ts=None, band=""):
        """Store one rtl_433 message. Returns the sensor key."""
        ts = ts or time.time()
        key = sensor_key(d)
        n = normalize(d)
        batt = d.get("battery_ok")
        batt = None if batt is None else int(bool(_num(batt)))
        with self._lock:
            db = self._conn()
            db.execute("""INSERT INTO sensors(key, model, sid, channel, first_seen, last_seen, count, last_json, band)
                          VALUES(?,?,?,?,?,?,1,?,?)
                          ON CONFLICT(key) DO UPDATE SET last_seen=excluded.last_seen,
                          count=count+1, last_json=excluded.last_json,
                          band=CASE WHEN excluded.band != '' THEN excluded.band ELSE band END""",
                       (key, str(d.get("model", "?")), str(d.get("id", "")), str(d.get("channel", "")),
                        ts, ts, json.dumps(d), band or ""))
            if ts - self._last.get(key, 0) >= DEDUP_SECONDS:
                self._last[key] = ts
                db.execute("INSERT INTO readings VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           (key, ts, *[n[c] for c in COLUMNS], batt, _num(d.get("rssi"))))
            db.commit()
        return key

    def add_many(self, rows, band=""):
        """Bulk insert (used to fill demo history): rows = [(ts, rtl_433 dict)]."""
        for ts, d in rows:
            self._last.pop(sensor_key(d), None)
            self.add(d, ts, band=band)

    def forget_others(self):
        """Delete every sensor that isn't starred, with its history. Returns how many."""
        with self._lock:
            db = self._conn()
            keys = [r[0] for r in db.execute("SELECT key FROM sensors WHERE starred=0")]
            for k in keys:
                db.execute("DELETE FROM readings WHERE key=?", (k,))
                db.execute("DELETE FROM sensors WHERE key=?", (k,))
                self._last.pop(k, None)
            db.commit()
            return len(keys)

    def set_meta(self, key, name=None, starred=None):
        with self._lock:
            db = self._conn()
            if name is not None:
                db.execute("UPDATE sensors SET name=? WHERE key=?", (str(name)[:60], key))
            if starred is not None:
                db.execute("UPDATE sensors SET starred=? WHERE key=?", (1 if starred else 0, key))
            db.commit()
            return db.execute("SELECT COUNT(*) FROM sensors WHERE key=?", (key,)).fetchone()[0] == 1

    def forget(self, key):
        with self._lock:
            db = self._conn()
            db.execute("DELETE FROM readings WHERE key=?", (key,))
            db.execute("DELETE FROM sensors WHERE key=?", (key,))
            db.commit()

    # ---------- reading ----------
    def _rows(self, key, since):
        db = self._conn()
        cur = db.execute(f"SELECT ts, {', '.join(COLUMNS)}, battery_ok FROM readings "
                         "WHERE key=? AND ts>=? ORDER BY ts", (key, since))
        return [dict(zip(("ts",) + COLUMNS + ("battery_ok",), r)) for r in cur.fetchall()]

    def summary(self, now=None):
        """Every sensor with its latest values and today's/24 h statistics."""
        now = now or time.time()
        out = []
        with self._lock:
            db = self._conn()
            sensors = db.execute("SELECT key, model, sid, channel, name, starred, first_seen, last_seen, count, last_json, band "
                                 "FROM sensors ORDER BY starred DESC, last_seen DESC").fetchall()
            for key, model, sid, ch, name, starred, first, last, count, raw, band in sensors:
                rows = self._rows(key, now - 7 * 86400)
                day = [r for r in rows if r["ts"] >= now - 86400]
                today = [r for r in rows if r["ts"] >= _midnight(now)]
                latest = {c: None for c in COLUMNS}
                for r in reversed(rows):           # newest non-empty value of each column
                    for c in COLUMNS:
                        if latest[c] is None and r[c] is not None:
                            latest[c] = r[c]
                s = {
                    "key": key, "model": model, "id": sid, "channel": ch, "name": name or "", "band": band or "",
                    "starred": bool(starred), "first_seen": first, "last_seen": last, "count": count,
                    "latest": latest, "battery_ok": next((r["battery_ok"] for r in reversed(rows)
                                                          if r["battery_ok"] is not None), None),
                    "raw": json.loads(raw) if raw else {},
                    "has": [c for c in COLUMNS if latest[c] is not None],
                }
                temps = [r["temp_c"] for r in day if r["temp_c"] is not None]
                s["temp_min_24h"] = min(temps) if temps else None
                s["temp_max_24h"] = max(temps) if temps else None
                s["temp_trend_1h"] = self._trend(rows, "temp_c", now, 3600)
                s["pressure_trend_3h"] = self._trend(rows, "pressure_hpa", now, 3 * 3600)
                gusts = [r["gust_ms"] for r in today if r["gust_ms"] is not None]
                s["gust_max_today"] = max(gusts) if gusts else None
                if latest["rain_mm"] is not None:
                    days = []
                    start = _midnight(now)
                    for i in range(6, -1, -1):
                        lo = (datetime.fromtimestamp(start) - timedelta(days=i)).timestamp()
                        hi = (datetime.fromtimestamp(start) - timedelta(days=i - 1)).timestamp()
                        vals = [r["rain_mm"] for r in rows if lo <= r["ts"] < hi and r["rain_mm"] is not None]
                        days.append({"date": datetime.fromtimestamp(lo).strftime("%a"), "mm": round(_rain_total(vals), 2)})
                    s["rain_days"] = days
                out.append(s)
        return out

    @staticmethod
    def _trend(rows, col, now, window):
        pts = [(r["ts"], r[col]) for r in rows if r[col] is not None and r["ts"] >= now - window * 1.5]
        if len(pts) < 2 or pts[-1][0] - pts[0][0] < window * 0.5:
            return None
        old = min(pts, key=lambda p: abs(p[0] - (pts[-1][0] - window)))
        return pts[-1][1] - old[1]

    def history(self, key, hours=24, points=300):
        """Readings for charts, averaged into at most `points` buckets."""
        now = time.time()
        since = now - hours * 3600
        with self._lock:
            rows = self._rows(key, since)
        if len(rows) <= points:
            return rows
        size = (now - since) / points
        buckets = {}
        for r in rows:
            buckets.setdefault(int((r["ts"] - since) // size), []).append(r)
        out = []
        for i in sorted(buckets):
            b = buckets[i]
            avg = {"ts": sum(r["ts"] for r in b) / len(b)}
            for c in COLUMNS:
                vals = [r[c] for r in b if r[c] is not None]
                if c == "rain_mm":
                    avg[c] = vals[-1] if vals else None
                elif c == "gust_ms":
                    avg[c] = max(vals) if vals else None
                else:
                    avg[c] = sum(vals) / len(vals) if vals else None
            out.append(avg)
        return out

    def weather_stats(self, key, days=14, now=None):
        """Daily highs/lows, 30-day records and 'same time yesterday' for one sensor."""
        now = now or time.time()
        with self._lock:
            rows = self._rows(key, now - KEEP_DAYS * 86400)
        out = {"daily": [], "records": {}, "yesterday": None}
        if not rows:
            return out
        # daily table (newest first)
        start = _midnight(now)
        for i in range(days):
            lo = (datetime.fromtimestamp(start) - timedelta(days=i)).timestamp()
            hi = (datetime.fromtimestamp(start) - timedelta(days=i - 1)).timestamp()
            day = [r for r in rows if lo <= r["ts"] < hi]
            temps = [r["temp_c"] for r in day if r["temp_c"] is not None]
            hums = [r["humidity"] for r in day if r["humidity"] is not None]
            if not temps and not hums:
                continue
            out["daily"].append({
                "date": datetime.fromtimestamp(lo).strftime("%a %b %d"),
                "high_c": max(temps) if temps else None, "low_c": min(temps) if temps else None,
                "hum_avg": sum(hums) / len(hums) if hums else None, "readings": len(day),
            })
        # records over everything stored
        for col, label in (("temp_c", "temp"), ("humidity", "humidity")):
            pts = [(r["ts"], r[col]) for r in rows if r[col] is not None]
            if pts:
                hi_pt, lo_pt = max(pts, key=lambda p: p[1]), min(pts, key=lambda p: p[1])
                out["records"][label] = {"high": hi_pt[1], "high_ts": hi_pt[0], "low": lo_pt[1], "low_ts": lo_pt[0]}
        out["history_days"] = round((now - rows[0]["ts"]) / 86400, 1)
        # the reading closest to this time yesterday (within 30 minutes)
        target = now - 86400
        near = [r for r in rows if abs(r["ts"] - target) <= 1800 and r["temp_c"] is not None]
        if near:
            best = min(near, key=lambda r: abs(r["ts"] - target))
            out["yesterday"] = {"ts": best["ts"], "temp_c": best["temp_c"], "humidity": best["humidity"]}
        return out

    def is_empty(self):
        with self._lock:
            return self._conn().execute("SELECT COUNT(*) FROM readings").fetchone()[0] == 0


_stores = {}


def get(demo=False):
    """One store for real data and a separate one for demo mode."""
    name = "sensors-demo.db" if demo else "sensors.db"
    if name not in _stores:
        _stores[name] = SensorStore(config.DATA_DIR / name)
    return _stores[name]
