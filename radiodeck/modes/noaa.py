"""NOAA Weather Radio SAME alerts: rtl_fm | multimon-ng -a EAS.

Weather radio stations send a short digital header (SAME) before every
warning and test. multimon-ng prints it as
    EAS: ZCZC-WXR-RWT-006083-006079+0030-3551800-KLOX/NWS-
Each header is sent 3 times, so repeats are folded into one alert.
"""

import itertools
import random
import re
import time
from datetime import datetime, timedelta, timezone

from .. import tools
from .base import DEVICE_FIELD, GAIN_FIELD, PPM_FIELD, Mode, fmt_m, gain_value, int_value, mhz

NWR_FREQS = ["162.400", "162.425", "162.450", "162.475", "162.500", "162.525", "162.550"]

ORGS = {"WXR": "National Weather Service", "EAS": "Broadcast station", "CIV": "Civil authorities",
        "PEP": "National alert (Primary Entry Point)", "EAN": "Emergency Action Notification"}

EVENTS = {
    "TOR": "Tornado Warning", "TOA": "Tornado Watch", "SVR": "Severe Thunderstorm Warning",
    "SVA": "Severe Thunderstorm Watch", "SVS": "Severe Weather Statement", "SPS": "Special Weather Statement",
    "FFW": "Flash Flood Warning", "FFA": "Flash Flood Watch", "FFS": "Flash Flood Statement",
    "FLW": "Flood Warning", "FLA": "Flood Watch", "FLS": "Flood Statement",
    "WSW": "Winter Storm Warning", "WSA": "Winter Storm Watch", "BZW": "Blizzard Warning",
    "SQW": "Snow Squall Warning", "ECW": "Extreme Cold Warning", "ECA": "Extreme Cold Watch",
    "HWW": "High Wind Warning", "HWA": "High Wind Watch", "EWW": "Extreme Wind Warning",
    "DSW": "Dust Storm Warning", "FRW": "Fire Warning", "SMW": "Special Marine Warning",
    "HUW": "Hurricane Warning", "HUA": "Hurricane Watch", "HLS": "Hurricane Local Statement",
    "TRW": "Tropical Storm Warning", "TRA": "Tropical Storm Watch",
    "SSW": "Storm Surge Warning", "SSA": "Storm Surge Watch",
    "TSW": "Tsunami Warning", "TSA": "Tsunami Watch", "EQW": "Earthquake Warning",
    "AVW": "Avalanche Warning", "AVA": "Avalanche Watch",
    "EVI": "Evacuation Immediate", "CEM": "Civil Emergency Message", "LAE": "Local Area Emergency",
    "CAE": "Child Abduction Emergency", "BLU": "Blue Alert", "SPW": "Shelter in Place Warning",
    "HMW": "Hazardous Materials Warning", "NUW": "Nuclear Power Plant Warning",
    "RHW": "Radiological Hazard Warning", "CDW": "Civil Danger Warning", "LEW": "Law Enforcement Warning",
    "TOE": "911 Telephone Outage Emergency", "ADR": "Administrative Message",
    "EAN": "Emergency Action Notification", "NPT": "National Periodic Test",
    "RWT": "Required Weekly Test", "RMT": "Required Monthly Test", "DMO": "Practice/Demo Warning",
}
TESTS = {"RWT", "RMT", "DMO", "NPT"}

# Local counties by SAME code (state 06 = California); anything else shows its code.
COUNTIES = {"006083": "Santa Barbara Co.", "006079": "San Luis Obispo Co.", "006111": "Ventura Co.",
            "006029": "Kern Co.", "006053": "Monterey Co.", "006037": "Los Angeles Co."}

HEADER_RE = re.compile(r"ZCZC-([A-Z]{3})-([A-Z]{3})-((?:\d{6}-?)+)\+(\d{4})-(\d{7})-([^-]{1,8})-?")


def parse_header(text, now=None):
    m = HEADER_RE.search(text)
    if not m:
        return None
    org, event, areas, dur, issued, sender = m.groups()
    now = now or datetime.now(timezone.utc)
    codes = [a for a in areas.split("-") if a]
    try:
        doy, hh, mm = int(issued[:3]), int(issued[3:5]), int(issued[5:7])
        year = now.year - (1 if doy > now.timetuple().tm_yday + 1 else 0)   # header from late last year
        start = datetime(year, 1, 1, tzinfo=timezone.utc) + timedelta(days=doy - 1, hours=hh, minutes=mm)
        end = start + timedelta(hours=int(dur[:2]), minutes=int(dur[2:]))
        start_s, end_s = start.isoformat(), end.isoformat()
    except ValueError:
        start_s = end_s = ""
    return {
        "header": m.group(0).rstrip("-"),
        "event_code": event, "event": EVENTS.get(event, f"Unknown event ({event})"),
        "org": ORGS.get(org, org), "areas": ", ".join(COUNTIES.get(c, c) for c in codes),
        "area_codes": codes, "issued": start_s, "expires": end_s,
        "sender": sender.strip(), "is_test": event in TESTS,
    }


def _matches(code, watch):
    """SAME code PSSCCC: P = part of county (0 = all), SS = state, CCC = county (000 = whole state)."""
    if len(code) != 6 or len(watch) != 6:
        return False
    return code[1:] == watch[1:] or (code[3:] == "000" and code[1:3] == watch[1:3])


class NoaaMode(Mode):
    name = "noaa"
    title = "NOAA alerts"
    description = ("Decode the digital SAME alert headers on NOAA Weather Radio (tests, watches and warnings). "
                   "Works without internet. Don't rely on it for your safety: it can miss alerts.")
    required_tools = ["rtl_fm", "multimon-ng"]
    fields = [
        {"name": "freq", "label": "Weather radio channel (MHz)", "type": "select", "default": "162.550",
         "options": NWR_FREQS},
        {"name": "watch", "label": "Only my counties (SAME codes, blank = all)", "type": "text",
         "default": "006083 006079"},
        DEVICE_FIELD, GAIN_FIELD, PPM_FIELD,
    ]
    columns = [("event", "Alert"), ("areas", "Areas"), ("issued_local", "Issued"),
               ("expires_local", "Until"), ("org", "From"), ("sender", "Station")]

    def __init__(self):
        super().__init__()
        self._seen = {}

    def build_commands(self, p):
        f = mhz(p.get("freq"), "162.550")
        rtl = [tools.find("rtl_fm"), "-d", str(self.device), "-f", fmt_m(f), "-M", "fm",
               "-s", "22050", "-p", str(int_value(p.get("ppm"), 0, -200, 200, "PPM"))]
        g = gain_value(p.get("gain"))
        if g is not None:
            rtl += ["-g", str(g)]
        rtl += ["-"]
        mm = [tools.find("multimon-ng"), "-t", "raw", "-a", "EAS", "-"]
        return [rtl, mm]

    def parse_line(self, line):
        line = line.strip()
        if "NNNN" in line:
            self.log("End of alert message (NNNN)")
            return None
        if "ZCZC" not in line:
            return None
        a = parse_header(line)
        if not a:
            self.log("Could not read alert header: " + line[:120])
            return None
        now = time.time()
        if now - self._seen.get(a["header"], 0) < 600:     # repeats of the same header
            return None
        self._seen[a["header"]] = now
        watch = [w for w in str(self.params.get("watch") or "").replace(",", " ").split() if w]
        if watch and not any(_matches(c, w) for c in a["area_codes"] for w in watch):
            self.log(f"Ignored (not your counties): {a['event']} for {a['areas']}")
            return None
        for k in ("issued", "expires"):
            try:
                a[k + "_local"] = datetime.fromisoformat(a[k]).astimezone().strftime("%a %H:%M")
            except ValueError:
                a[k + "_local"] = ""
        return a

    def demo_lines(self):
        for i in itertools.count():
            t = datetime.now(timezone.utc)
            stamp = f"{t.timetuple().tm_yday:03d}{t.hour:02d}{t.minute:02d}"
            ev = "RWT" if i % 3 == 0 else random.choice(["FFA", "HWW", "SPS"])
            hdr = f"EAS: ZCZC-WXR-{ev}-006083-006079+0100-{stamp}-KLOX/NWS-"
            for _ in range(3):
                yield hdr
            yield "EAS: NNNN"
