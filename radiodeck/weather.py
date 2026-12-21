"""Weather extras: values worked out from your own sensor, plus the
National Weather Service forecast, alerts and official observations.

All the formulas are the standard NWS / meteorology ones:
- dew point: Magnus formula (a = 17.62, b = 243.12 °C)
- heat index: NWS Rothfusz regression (used at 80 °F and above)
- wind chill: NWS 2001 formula (used at 50 °F and below with wind of 3 mph or more)
Frost / fog / comfort labels are rules of thumb, not forecasts.
"""

import json
import math
import ssl
import threading
import time
import urllib.request

from . import __version__, config

UA = f"RadioDeck/{__version__} (github.com/ImmortalVenm/radiodeck)"
API = "https://api.weather.gov"


# ---------------------------------------------------------------- formulas
def c_to_f(c):
    return None if c is None else c * 9 / 5 + 32


def f_to_c(f):
    return None if f is None else (f - 32) * 5 / 9


def dew_point_c(temp_c, rh):
    if temp_c is None or rh is None or rh <= 0:
        return None
    a, b = 17.62, 243.12
    g = math.log(min(rh, 100) / 100) + a * temp_c / (b + temp_c)
    return b * g / (a - g)


def heat_index_f(t_f, rh):
    """NWS heat index in °F, or None below 80 °F where it doesn't apply."""
    if t_f is None or rh is None:
        return None
    simple = 0.5 * (t_f + 61 + (t_f - 68) * 1.2 + rh * 0.094)
    if (simple + t_f) / 2 < 80:
        return None
    hi = (-42.379 + 2.04901523 * t_f + 10.14333127 * rh - 0.22475541 * t_f * rh
          - 0.00683783 * t_f * t_f - 0.05481717 * rh * rh + 0.00122874 * t_f * t_f * rh
          + 0.00085282 * t_f * rh * rh - 0.00000199 * t_f * t_f * rh * rh)
    if rh < 13 and 80 <= t_f <= 112:
        hi -= ((13 - rh) / 4) * math.sqrt((17 - abs(t_f - 95)) / 17)
    elif rh > 85 and 80 <= t_f <= 87:
        hi += ((rh - 85) / 10) * ((87 - t_f) / 5)
    return hi


def wind_chill_f(t_f, wind_mph):
    if t_f is None or wind_mph is None or t_f > 50 or wind_mph < 3:
        return None
    v = wind_mph ** 0.16
    return 35.74 + 0.6215 * t_f - 35.75 * v + 0.4275 * t_f * v


def comfort(dew_f):
    if dew_f is None:
        return None
    if dew_f < 50:
        return "Dry"
    if dew_f < 60:
        return "Comfortable"
    if dew_f < 65:
        return "Getting humid"
    if dew_f < 70:
        return "Humid"
    return "Very humid"


def derive(temp_c, rh, wind_ms=None):
    """Everything we can work out from one reading."""
    t_f = c_to_f(temp_c)
    dp_c = dew_point_c(temp_c, rh)
    dp_f = c_to_f(dp_c)
    wind_mph = None if wind_ms is None else wind_ms * 2.23694
    hi = heat_index_f(t_f, rh)
    wc = wind_chill_f(t_f, wind_mph)
    if hi is not None:
        feels, why = hi, "heat index"
    elif wc is not None:
        feels, why = wc, "wind chill"
    else:
        feels, why = t_f, "same as the air temperature"
    flags = []
    if temp_c is not None and temp_c <= 0:
        flags.append({"level": "warn", "text": "Freezing now"})
    elif temp_c is not None and temp_c <= 3:
        flags.append({"level": "warn", "text": "Near freezing: frost possible on cold surfaces"})
    if dp_c is not None and temp_c is not None and rh is not None and temp_c - dp_c <= 1.5 and rh >= 90:
        flags.append({"level": "info", "text": "Air is nearly saturated: dew or fog likely"})
    return {
        "temp_c": temp_c, "humidity": rh, "dew_point_c": dp_c,
        "feels_like_c": f_to_c(feels), "feels_like_why": why,
        "comfort": comfort(dp_f), "flags": flags,
    }


# ---------------------------------------------------------------- NWS client
class NWS:
    """Small cached client for api.weather.gov (US locations only)."""

    TTL = {"points": 86400, "forecast": 1800, "hourly": 1800, "alerts": 120, "obs": 600, "stations": 86400}

    def __init__(self):
        self._cache = {}
        self._lock = threading.Lock()

    def _get(self, kind, url):
        now = time.time()
        with self._lock:
            hit = self._cache.get(url)
            if hit and now - hit[0] < self.TTL[kind]:
                return hit[1]
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/geo+json"})
        with urllib.request.urlopen(req, timeout=15, context=ssl.create_default_context()) as r:
            data = json.loads(r.read().decode("utf-8"))
        with self._lock:
            self._cache[url] = (now, data)
        return data

    def clear(self):
        with self._lock:
            self._cache.clear()

    def summary(self, lat, lon):
        out = {"errors": [], "fetched": time.time(), "source": "National Weather Service (api.weather.gov)"}
        lat, lon = round(float(lat), 4), round(float(lon), 4)
        try:
            p = self._get("points", f"{API}/points/{lat},{lon}")["properties"]
        except Exception as e:
            out["errors"].append(f"Location lookup failed ({e}). NWS covers US locations only.")
            return out
        rl = (p.get("relativeLocation") or {}).get("properties") or {}
        out["place"] = ", ".join(x for x in (rl.get("city"), rl.get("state")) if x)
        out["office"] = p.get("gridId")
        try:
            out["forecast"] = parse_forecast(self._get("forecast", p["forecast"]))
        except Exception as e:
            out["errors"].append(f"Forecast: {e}")
        try:
            out["alerts"] = parse_alerts(self._get("alerts", f"{API}/alerts/active?point={lat},{lon}"))
        except Exception as e:
            out["errors"].append(f"Alerts: {e}")
        try:
            st = self._get("stations", p["observationStations"])["features"]
            if st:
                sid = st[0]["properties"]["stationIdentifier"]
                obs = parse_observation(self._get("obs", f"{API}/stations/{sid}/observations/latest"))
                obs["station"] = sid
                obs["station_name"] = st[0]["properties"].get("name", sid)
                out["observation"] = obs
        except Exception as e:
            out["errors"].append(f"Observations: {e}")
        return out


def _qv(d, key):
    """Read an NWS quantitative value and convert it to our metric units."""
    q = d.get(key) or {}
    v, unit = q.get("value"), q.get("unitCode", "")
    if v is None:
        return None
    if unit.endswith("degF"):
        return f_to_c(v)
    if unit.endswith("km_h-1"):
        return v / 3.6
    if unit.endswith("m_s-1"):
        return v
    if unit.endswith(":Pa"):
        return v / 100          # -> hPa
    return v


def parse_observation(data):
    p = data.get("properties", {})
    return {
        "time": p.get("timestamp"), "text": p.get("textDescription") or "",
        "temp_c": _qv(p, "temperature"), "dew_point_c": _qv(p, "dewpoint"),
        "humidity": _qv(p, "relativeHumidity"), "wind_ms": _qv(p, "windSpeed"),
        "wind_dir": _qv(p, "windDirection"), "gust_ms": _qv(p, "windGust"),
        "pressure_hpa": _qv(p, "barometricPressure"), "visibility_m": _qv(p, "visibility"),
    }


def parse_forecast(data):
    out = []
    for per in (data.get("properties", {}).get("periods") or [])[:14]:
        pop = (per.get("probabilityOfPrecipitation") or {}).get("value")
        t = per.get("temperature")
        t_c = f_to_c(t) if per.get("temperatureUnit") == "F" else t
        out.append({
            "name": per.get("name"), "start": per.get("startTime"), "is_day": per.get("isDaytime"),
            "temp_c": t_c, "wind": f"{per.get('windDirection', '')} {per.get('windSpeed', '')}".strip(),
            "short": per.get("shortForecast", ""), "detail": per.get("detailedForecast", ""),
            "pop": pop,
        })
    return out


def parse_alerts(data):
    out = []
    for f in data.get("features") or []:
        p = f.get("properties", {})
        out.append({
            "event": p.get("event"), "headline": p.get("headline"), "severity": p.get("severity"),
            "urgency": p.get("urgency"), "areas": p.get("areaDesc"), "effective": p.get("effective"),
            "expires": p.get("expires") or p.get("ends"), "description": p.get("description") or "",
            "instruction": p.get("instruction") or "", "sender": p.get("senderName"),
        })
    return out


def frost_outlook(forecast):
    """Night periods in the NWS forecast with a low at or below 34 °F."""
    hits = []
    for p in forecast or []:
        if p.get("is_day") is False and p.get("temp_c") is not None and c_to_f(p["temp_c"]) <= 34:
            hits.append({"name": p["name"], "low_c": p["temp_c"]})
    return hits


nws = NWS()
