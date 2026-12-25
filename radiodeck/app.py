"""Flask web server: REST API + Server-Sent Events + the single-page UI."""

import json
import platform
import queue

from flask import Flask, Response, jsonify, render_template, request, stream_with_context

from . import APP_NAME, __version__, config, devices, sensorstore, spaceweather, tools, weather
from .events import bus
from .modes import MODES

app = Flask(__name__)
app.config["DEMO"] = False


def _err(msg, code=400):
    return jsonify({"ok": False, "error": str(msg)}), code


def _mode(name):
    m = MODES.get(name)
    if not m:
        raise KeyError(name)
    return m


@app.get("/")
def index():
    return render_template("index.html", app_name=APP_NAME, version=__version__)


@app.get("/api/info")
def info():
    return jsonify({"app": APP_NAME, "version": __version__, "demo": app.config["DEMO"],
                    "desktop": bool(app.config.get("DESKTOP")),
                    "platform": f"{platform.system()} {platform.release()}",
                    "python": platform.python_version(), "settings": config.get()})


@app.get("/api/modes")
def list_modes():
    return jsonify([dict(m.describe(), status=m.status()) for m in MODES.values()])


@app.post("/api/modes/<name>/start")
def start_mode(name):
    try:
        m = _mode(name)
        m.start(request.get_json(silent=True) or {}, demo=app.config["DEMO"])
        return jsonify({"ok": True, "status": m.status()})
    except KeyError:
        return _err("Unknown mode", 404)
    except (RuntimeError, ValueError) as e:
        return _err(e)


@app.post("/api/modes/<name>/stop")
def stop_mode(name):
    try:
        m = _mode(name)
    except KeyError:
        return _err("Unknown mode", 404)
    m.stop()
    return jsonify({"ok": True, "status": m.status()})


@app.get("/api/modes/<name>/recent")
def recent(name):
    if name not in MODES:
        return _err("Unknown mode", 404)
    return jsonify(bus.recent(name, int(request.args.get("limit", 500))))


@app.post("/api/modes/<name>/clear")
def clear(name):
    if name not in MODES:
        return _err("Unknown mode", 404)
    bus.clear(name)
    for attr in ("aircraft", "vessels", "stations", "meters"):
        if hasattr(MODES[name], attr):
            getattr(MODES[name], attr).clear()
    return jsonify({"ok": True})


@app.get("/api/modes/<name>/export.csv")
def export(name):
    if name not in MODES:
        return _err("Unknown mode", 404)
    return Response(bus.export_csv(name), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=radiodeck-{name}.csv"})


@app.get("/api/stream")
def stream():
    def gen():
        q = bus.subscribe()
        try:
            yield "retry: 3000\n\n"
            while True:
                try:
                    msg = q.get(timeout=15)
                    yield f"data: {json.dumps(msg, default=str)}\n\n"
                except queue.Empty:
                    yield ": keep-alive\n\n"
        finally:
            bus.unsubscribe(q)
    return Response(stream_with_context(gen()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/listen/audio")
def listen_audio():
    m = MODES["listen"]
    if m.running:
        m.stop()
    try:
        m.start(dict(request.args), demo=app.config["DEMO"])
    except (RuntimeError, ValueError) as e:
        return _err(e)

    def gen():
        try:
            yield from m.audio_chunks()
        finally:
            m.stop()
    return Response(stream_with_context(gen()), mimetype="application/octet-stream",
                    headers={"Cache-Control": "no-cache", "X-Sample-Rate": "24000"})


@app.get("/api/devices")
def list_devices():
    if app.config["DEMO"]:
        return jsonify([{"index": 0, "name": "Demo RTL-SDR (simulated)", "serial": "00000001",
                         "in_use_by": devices.owners().get(0, "")}])
    return jsonify(devices.detect(force=request.args.get("refresh") == "1"))


@app.get("/api/tools")
def list_tools():
    return jsonify(tools.status())


@app.route("/api/settings", methods=["GET", "POST"])
def settings():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        try:
            if "default_ppm" in data:
                data["default_ppm"] = int(data["default_ppm"])
            for k in ("station_lat", "station_lon"):
                if k in data:
                    data[k] = float(data[k])
            if "port" in data:
                data["port"] = int(data["port"])
            for k in ("log_to_disk", "nws_enabled", "close_to_tray"):
                if k in data:
                    data[k] = bool(data[k])
            if "units" in data and data["units"] not in ("imperial", "metric"):
                return _err("Units must be imperial or metric")
        except (TypeError, ValueError):
            return _err("Invalid number in settings")
        return jsonify({"ok": True, "settings": config.update(data)})
    return jsonify(config.get())


@app.get("/api/sensors")
def sensors_summary():
    bands = [{"band": b, "mhz": f, "about": about} for b, f, about in sensorstore.BANDS]
    return jsonify({"sensors": sensorstore.get(app.config["DEMO"]).summary(), "units": config.get("units"),
                    "bands": bands, "status": MODES["sensors"].status()})


@app.post("/api/sensors/forget_others")
def sensors_forget_others():
    """Delete every sensor that isn't starred (neighbours, passing cars...)."""
    n = sensorstore.get(app.config["DEMO"]).forget_others()
    return jsonify({"ok": True, "forgotten": n})


@app.get("/api/sensors/history")
def sensors_history():
    key = request.args.get("key", "")
    try:
        hours = max(1, min(24 * 30, int(request.args.get("hours", 24))))
    except ValueError:
        return _err("hours must be a number")
    return jsonify(sensorstore.get(app.config["DEMO"]).history(key, hours))


@app.post("/api/sensors/meta")
def sensors_meta():
    data = request.get_json(silent=True) or {}
    key = data.get("key", "")
    store = sensorstore.get(app.config["DEMO"])
    if data.get("forget"):
        store.forget(key)
        return jsonify({"ok": True})
    if not store.set_meta(key, name=data.get("name"), starred=data.get("starred")):
        return _err("Unknown sensor", 404)
    return jsonify({"ok": True})


@app.get("/api/weather/local")
def weather_local():
    store = sensorstore.get(app.config["DEMO"])
    sensors = [s for s in store.summary() if s["latest"]["temp_c"] is not None]
    choice = request.args.get("key") or config.get("weather_sensor")
    pick = next((s for s in sensors if s["key"] == choice), None) or \
        next((s for s in sensors if s["starred"]), None) or (sensors[0] if sensors else None)
    out = {"sensors": [{"key": s["key"], "label": s["name"] or f"{s['model']} ch {s['channel']} id {s['id']}",
                        "starred": s["starred"]} for s in sensors],
           "units": config.get("units"), "selected": None}
    if pick:
        lt = pick["latest"]
        out["selected"] = {
            "key": pick["key"], "label": pick["name"] or pick["model"], "model": pick["model"],
            "last_seen": pick["last_seen"], "latest": lt, "battery_ok": pick["battery_ok"],
            "temp_min_24h": pick["temp_min_24h"], "temp_max_24h": pick["temp_max_24h"],
            "temp_trend_1h": pick["temp_trend_1h"],
            "derived": weather.derive(lt["temp_c"], lt["humidity"], lt["wind_ms"]),
            "stats": store.weather_stats(pick["key"]),
        }
    return jsonify(out)


@app.get("/api/weather/nws")
def weather_nws():
    if not config.get("nws_enabled"):
        return jsonify({"disabled": True})
    if request.args.get("refresh") == "1":
        weather.nws.clear()
    data = weather.nws.summary(config.get("station_lat"), config.get("station_lon"))
    data["frost"] = weather.frost_outlook(data.get("forecast"))
    return jsonify(data)


@app.get("/api/spaceweather")
def space_weather():
    return jsonify(spaceweather.summary(force=request.args.get("refresh") == "1"))


@app.post("/api/desktop/show")
def desktop_show():
    """A second launch of RadioDeck asks the running one to show its window."""
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return _err("Not allowed", 403)
    desk = app.config.get("DESKTOP")
    if desk:
        desk.show()
    return jsonify({"ok": bool(desk)})


def stop_all():
    for m in MODES.values():
        try:
            m.stop()
        except Exception:
            pass
