"""Parser tests. Run:  python -m pytest tests   (or: python tests/test_parsers.py)"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from radiodeck.devices import parse_rtl_test
from radiodeck.modes.acars import AcarsMode
from radiodeck.modes.adsb import AdsbMode
from radiodeck.modes.ais import AisMode
from radiodeck.modes.aprs import AprsMode, parse_mic_e, parse_position
from radiodeck.modes.base import fmt_m, mhz
from radiodeck.modes.meters import MetersMode
from radiodeck.modes.pager import PagerMode
from radiodeck.modes.sensors import SensorsMode


def test_freq():
    assert mhz("152.0075", 1) == 152.0075
    assert mhz("433.92M", 1) == 433.92
    assert mhz("162550000", 1) == 162.55
    assert fmt_m(144.39) == "144.39M"


def test_rtl_test():
    out = """Found 2 device(s):
  0:  Realtek, RTL2838UHIDIR, SN: 00000001
  1:  RTLSDRBlog, Blog V4, SN: 00000102

Using device 0: Generic RTL2832U OEM"""
    d = parse_rtl_test(out)
    assert len(d) == 2 and d[1]["serial"] == "00000102" and d[0]["name"].startswith("Realtek")


def test_pager():
    p = PagerMode()
    r = p.parse_line("POCSAG1200: Address: 1234567  Function: 3  Alpha:   HELLO WORLD<NUL><NUL>")
    assert r["address"] == "1234567" and r["message"] == "HELLO WORLD" and r["type"] == "Alpha"
    r = p.parse_line("POCSAG512: Address:  204812  Function: 0")
    assert r["type"] == "Tone"
    r = p.parse_line("FLEX|2026-11-26 19:02:11|1600/2/K/A|08.112|001992431|ALN|HVAC ALARM")
    assert r["address"] == "1992431" and r["message"] == "HVAC ALARM" and r["protocol"] == "FLEX 1600"
    r = p.parse_line("FLEX: 2026-11-26 19:03:40 3200/4/C/A 02.021 [000771100] ALN TEST PAGE")
    assert r["address"] == "771100" and r["message"] == "TEST PAGE"
    assert p.parse_line("multimon-ng 1.3.1") is None


def test_sensors():
    s = SensorsMode()
    r = s.parse_line(json.dumps({"model": "Acurite-Tower", "id": 5, "temperature_C": 20.1,
                                 "humidity": 50, "battery_ok": 1}))
    assert r["model"] == "Acurite-Tower" and "temp °C: 20.1" in r["summary"] and r["battery"] == "OK"


def test_adsb():
    a = AdsbMode()
    r = a.parse_line("MSG,3,1,1,A1B2C3,1,2026/11/26,19:00:00.000,2026/11/26,19:00:00.000,,35000,,,34.95000,-120.43000,,,0,0,0,0")
    assert r["icao"] == "A1B2C3" and r["altitude"] == 35000 and r["lat"] == 34.95
    a._last_emit.clear()
    r = a.parse_line("MSG,1,1,1,A1B2C3,1,,,,,SWA1234 ,,,,,,,,,,,")
    assert r["callsign"] == "SWA1234" and r["altitude"] == 35000   # earlier data kept


def test_ais():
    a = AisMode()
    a.parse_line(json.dumps({"mmsi": 366999001, "type": 5, "shipname": "SEA OTTER"}))
    r = a.parse_line(json.dumps({"mmsi": 366999001, "type": 1, "lat": 34.5, "lon": -120.9, "speed": 9.1}))
    assert r["name"] == "SEA OTTER" and r["lat"] == 34.5
    r = a.parse_line(json.dumps({"mmsi": 1, "lat": 91, "lon": 181}))
    assert r["lat"] is None


def test_aprs_positions():
    lat, lon, sym, c = parse_position("!3457.18N/12026.14W>Hello")
    assert abs(lat - 34.953) < 0.001 and abs(lon + 120.4357) < 0.001 and c == "Hello"
    lat, lon, _, _ = parse_position("@092345z3457.18N/12026.14W_weather")
    assert abs(lat - 34.953) < 0.001
    # compressed example from the APRS 1.01 spec: /5L!!<*e7> = 49°30.00'N 72°45.00'W
    lat, lon, _, _ = parse_position("!/5L!!<*e7>7P[")
    assert abs(lat - 49.5) < 0.01 and abs(lon + 72.75) < 0.01
    # Mic-E example from the APRS spec: dest S32UVT = 33°25.64'N, lon 112°07.74'W
    r = parse_mic_e("S32UVT", "`(_fn\"Oj/")
    assert r and abs(r[0] - 33.42733) < 0.001 and abs(r[1] + 112.129) < 0.001


def test_aprs_line():
    a = AprsMode()
    r = a.parse_line("APRS: K6ABC-9>APDW16,WIDE1-1,WIDE2-1:!3457.18N/12026.14W>Mobile")
    assert r["callsign"] == "K6ABC-9" and r["dest"] == "APDW16" and r["comment"] == "Mobile"
    assert a.parse_line("AFSK1200: fm K6ABC-9 to APDW16") is None


def test_acars():
    a = AcarsMode()
    r = a.parse_line(json.dumps({"freq": 131.55, "tail": ".N8325S", "flight": "WN1462", "label": "H1", "text": "HI"}))
    assert r["tail"] == "N8325S" and r["flight"] == "WN1462"
    a.device = 0
    cmd = a.build_commands({"freqs": "131.550 130.025", "gain": "auto", "ppm": 0})[0]
    assert "-g" not in cmd and cmd[-2:] == ["131.550", "130.025"]
    cmd = a.build_commands({"freqs": "131.550", "gain": "40", "ppm": 2})[0]
    assert cmd[cmd.index("-g") + 1] == "400"


def test_meters():
    m = MetersMode()
    r = m.parse_line(json.dumps({"Type": "SCM", "Message": {"ID": 123, "Type": 7, "Consumption": 4500}}))
    assert r["meter_id"] == "123" and r["consumption"] == 4500 and r["ert_type"] == 7


def test_pager_command():
    p = PagerMode()
    p.device = 1
    import radiodeck.tools as t
    orig = t.find
    t.find = lambda name: name
    try:
        rtl, mm = p.build_commands({"freq": "152.0075", "gain": "35", "ppm": 3, "squelch": 0, "protocols": "all"})
    finally:
        t.find = orig
    assert rtl[:5] == ["rtl_fm", "-d", "1", "-f", "152.0075M"] and "-g" in rtl and rtl[-1] == "-"
    assert "FLEX" in mm and "POCSAG1200" in mm and mm[-1] == "-"


def test_sensor_normalize():
    from radiodeck.sensorstore import normalize
    n = normalize({"temperature_F": 50, "humidity": 60, "wind_avg_km_h": 36, "wind_max_mi_h": 10,
                   "wind_dir_deg": 270, "rain_in": 1, "pressure_kPa": 230})
    assert abs(n["temp_c"] - 10) < 0.01 and n["humidity"] == 60 and abs(n["wind_ms"] - 10) < 0.01
    assert abs(n["gust_ms"] - 4.4704) < 0.001 and n["wind_dir"] == 270 and abs(n["rain_mm"] - 25.4) < 0.01
    assert n["pressure_hpa"] is None          # tyre pressure is not barometric


def test_sensor_store(tmp_path=None):
    import tempfile, time
    from pathlib import Path
    from radiodeck.sensorstore import SensorStore, _rain_total
    d = Path(tempfile.mkdtemp())
    st = SensorStore(d / "t.db")
    now = time.time()
    base = {"model": "Acurite-Tower", "id": 1, "channel": "A", "battery_ok": 1}
    for i in range(30):
        st.add(dict(base, temperature_C=10 + i * 0.1, humidity=50), now - 3600 + i * 120)
    st.add(dict(base, temperature_C=99), now - 3600 + 29 * 120 + 1)   # duplicate within 5 s: not stored
    key = "Acurite-Tower|1|A"
    assert st.set_meta(key, name="Porch", starred=True)
    s = st.summary(now)[0]
    assert s["name"] == "Porch" and s["starred"] and s["count"] == 31
    assert abs(s["latest"]["temp_c"] - 12.9) < 0.01 and abs(s["temp_max_24h"] - 12.9) < 0.01
    assert s["temp_trend_1h"] is not None and s["temp_trend_1h"] > 2.5
    assert len(st.history(key, 24)) == 30
    assert _rain_total([1, 2, 5, 0.5, 1.5]) == 5.0     # counter reset handled
    assert not st.set_meta("nope", starred=True)


def test_sensors_mode_logs_text():
    from radiodeck.modes.sensors import SensorsMode
    m = SensorsMode()
    assert m.parse_line("rtl_433 version 25.12") is None


def test_weather_formulas():
    from radiodeck.weather import dew_point_c, heat_index_f, wind_chill_f, derive
    assert abs(dew_point_c(20, 50) - 9.26) < 0.1            # standard Magnus result
    assert heat_index_f(70, 50) is None                      # doesn't apply below 80 F
    assert abs(heat_index_f(90, 70) - 105.9) < 1.0           # NWS heat index chart: 90 F / 70 % = 106 F
    assert abs(wind_chill_f(30, 20) - 17.4) < 0.5            # NWS wind chill chart: 30 F / 20 mph = 17 F
    assert wind_chill_f(60, 20) is None
    d = derive(2.0, 95)
    assert any("frost" in f["text"].lower() for f in d["flags"]) and any("fog" in f["text"].lower() for f in d["flags"])
    assert derive(20, 40)["feels_like_why"] == "same as the air temperature"


def test_nws_parsing():
    import json, os
    from radiodeck.weather import parse_forecast, parse_observation, frost_outlook
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
    fc = parse_forecast(json.load(open(os.path.join(here, "nws_forecast.json"))))
    assert fc and fc[0]["name"] and fc[0]["temp_c"] is not None and "short" in fc[0]
    ob = parse_observation(json.load(open(os.path.join(here, "nws_observation.json"))))
    assert ob["temp_c"] is not None and 900 < ob["pressure_hpa"] < 1100 and ob["wind_ms"] is not None
    assert frost_outlook([{"name": "Tonight", "is_day": False, "temp_c": 0.5}])[0]["name"] == "Tonight"


def test_same_alerts():
    from radiodeck.modes.noaa import NoaaMode, parse_header
    a = parse_header("EAS: ZCZC-WXR-FFW-006083+0300-3551800-KLOX/NWS-")
    assert a["event"] == "Flash Flood Warning" and a["areas"] == "Santa Barbara Co." and not a["is_test"]
    assert a["issued"].startswith(str(__import__("datetime").datetime.now().year)) or a["issued"]
    m = NoaaMode(); m.params = {"watch": "006083"}
    line = "EAS: ZCZC-WXR-RWT-006083-006079+0030-3551800-KLOX/NWS-"
    assert m.parse_line(line)["event"] == "Required Weekly Test"
    assert m.parse_line(line) is None                          # repeated header folded
    assert m.parse_line("EAS: ZCZC-WXR-TOR-048113+0030-3551800-KFWD/NWS-") is None   # Texas: not watched
    assert m.parse_line("EAS: NNNN") is None


def test_bands_and_forget():
    import tempfile, time
    from pathlib import Path
    from radiodeck.sensorstore import SensorStore, band_of
    assert band_of(433.92) == "433.92" and band_of(315.0) == "315" and band_of("914.9") == "915"
    assert band_of(162.55) == "162.55" and band_of(None) == ""
    st = SensorStore(Path(tempfile.mkdtemp()) / "b.db")
    now = time.time()
    st.add({"model": "Acurite-Tower", "id": 1, "channel": "A", "temperature_C": 9}, now, band="433.92")
    st.add({"model": "Schrader", "id": "X1", "pressure_kPa": 230}, now, band="315")
    st.add({"model": "Acurite-Tower", "id": 1, "channel": "A", "temperature_C": 9.5}, now + 60)   # band kept
    st.set_meta("Acurite-Tower|1|A", starred=True)
    bands = {s["key"]: s["band"] for s in st.summary()}
    assert bands["Acurite-Tower|1|A"] == "433.92" and bands["Schrader|X1|"] == "315"
    assert st.forget_others() == 1
    assert [s["key"] for s in st.summary()] == ["Acurite-Tower|1|A"]


def test_sensor_hopping_command():
    import radiodeck.tools as t
    from radiodeck.modes.sensors import SensorsMode
    orig = t.find
    t.find = lambda name: name
    try:
        m = SensorsMode(); m.device = 0
        cmd = m.build_commands({"freq": "433.92 + 315 (hop)", "hop": 20, "ppm": 0, "gain": "auto"})[0]
    finally:
        t.find = orig
    assert cmd.count("-f") == 2 and cmd[cmd.index("-H") + 1] == "20"
    m.parse_line("Tuned to 315.000MHz.")
    assert m.tuned == "315" and m.status()["bands"] == ["433.92", "315"]


def test_dongle_names_and_errors():
    from radiodeck.devices import parse_rtl_test
    from radiodeck.modes.base import dongle_hint
    d = parse_rtl_test("Found 1 device(s):\n  0:  ]\ufffd\u00ee\ufffdr, , SN: \n")
    assert d[0]["name"] == "RTL-SDR (name unreadable)"
    assert "WinUSB" in dongle_hint(["[rtl_433] usb_open error -3"])
    assert "busy" in dongle_hint(["usb_claim_interface error -6"])
    assert dongle_hint(["all good"]) == ""


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} tests passed")
