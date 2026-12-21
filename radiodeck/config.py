"""Settings storage. Everything lives in <app>/data so the install stays portable."""

import json
import os
import threading
from pathlib import Path

import sys

# In the packaged program (PyInstaller) the app folder is where RadioDeck.exe lives.
FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent


def _base_dir():
    """Where settings, logs and downloaded tools live.

    Portable/Windows installs keep them next to the app. A system install
    (e.g. the .deb in /opt/radiodeck) is read-only, so use the user's folder.
    """
    env = os.environ.get("RADIODECK_HOME")
    if env:
        return Path(env)
    if os.access(APP_DIR, os.W_OK):
        return APP_DIR
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "RadioDeck"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "radiodeck"


BASE_DIR = _base_dir()
DATA_DIR = BASE_DIR / "data"
LOG_DIR = DATA_DIR / "logs"
BIN_DIR = BASE_DIR / "bin"
APP_BIN_DIR = APP_DIR / "bin"
CONFIG_FILE = DATA_DIR / "config.json"

DEFAULTS = {
    "host": "127.0.0.1",
    "port": 5050,
    "default_gain": "auto",       # "auto" or a dB number such as 40
    "default_ppm": 0,
    "log_to_disk": False,
    "units": "imperial",
    "nws_enabled": True,           # fetch forecast/alerts from api.weather.gov (US only)
    "weather_sensor": "",
    "close_to_tray": None,         # closing the window keeps RadioDeck running in the tray
                                   # (None = Windows yes, Linux no, because not every Linux desktop shows tray icons)          # sensor key shown on the Weather page ("" = first starred)           # "imperial" (°F, mph, in, inHg) or "metric"          # append decoded events to data/logs/*.jsonl
    "station_lat": 34.9530,        # map centre (Santa Maria, CA area by default)
    "station_lon": -120.4357,
    "tool_paths": {},              # optional overrides: {"rtl_fm": "C:/sdr/rtl_fm.exe"}
    "acars_template": "{bin} -o 4 {gain_opt} -p {ppm} -r {device} {freqs}",
}

_lock = threading.Lock()
_settings = None


def _ensure_dirs():
    for d in (DATA_DIR, LOG_DIR, BIN_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load():
    global _settings
    with _lock:
        _ensure_dirs()
        data = dict(DEFAULTS)
        if CONFIG_FILE.exists():
            try:
                data.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass  # keep defaults if the file is damaged
        _settings = data
        return dict(_settings)


def get(key=None):
    if _settings is None:
        load()
    if key is None:
        return dict(_settings)
    return _settings.get(key, DEFAULTS.get(key))


def update(changes):
    """Merge changes (only known keys) and save to disk."""
    if _settings is None:
        load()
    with _lock:
        for k, v in changes.items():
            if k in DEFAULTS:
                _settings[k] = v
        _ensure_dirs()
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_settings, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG_FILE)
        return dict(_settings)
