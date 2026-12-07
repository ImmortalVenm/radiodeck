"""Find the external decoder programs on Windows or Linux."""

import os
import shutil
import sys

from . import config

IS_WINDOWS = sys.platform.startswith("win")

# Each tool: candidate executable names, what it is used for, and install hints.
TOOLS = {
    "rtl_fm": {
        "names": ["rtl_fm"],
        "used_by": "Pager, APRS, Listen",
        "linux": "sudo apt install rtl-sdr",
        "windows": "Included in the RTL-SDR Blog Windows release (install_windows.ps1 downloads it).",
    },
    "rtl_test": {
        "names": ["rtl_test"],
        "used_by": "Device detection",
        "linux": "sudo apt install rtl-sdr",
        "windows": "Included in the RTL-SDR Blog Windows release.",
    },
    "rtl_tcp": {
        "names": ["rtl_tcp"],
        "used_by": "Utility meters (feeds rtlamr)",
        "linux": "sudo apt install rtl-sdr",
        "windows": "Included in the RTL-SDR Blog Windows release.",
    },
    "multimon-ng": {
        "names": ["multimon-ng"],
        "used_by": "Pager (POCSAG/FLEX), APRS",
        "linux": "sudo apt install multimon-ng",
        "windows": "Build with MSYS2 or download a Windows build, then place multimon-ng.exe in the bin folder.",
    },
    "rtl_433": {
        # Windows zips can contain several builds; only the -rtlsdr one can open a dongle
        "names": ["rtl_433-rtlsdr", "rtl_433"],
        "used_by": "433/315/868/915 MHz sensors",
        "linux": "sudo apt install rtl-433",
        "windows": "Windows zip from github.com/merbanan/rtl_433/releases (installer tries to download it).",
    },
    "dump1090": {
        "names": ["dump1090", "dump1090-fa", "dump1090-mutability", "readsb"],
        "used_by": "Aircraft (ADS-B) - local mode only",
        "linux": "sudo apt install dump1090-mutability  (or build dump1090 from source)",
        "windows": "Optional. Use 'Remote' source to read from a dump1090 running on another PC (port 30003).",
    },
    "AIS-catcher": {
        "names": ["AIS-catcher", "ais-catcher"],
        "used_by": "Vessels (AIS)",
        "linux": "Build from github.com/jvde-github/AIS-catcher (install_linux.sh --with-ais)",
        "windows": "Windows zip from github.com/jvde-github/AIS-catcher/releases (installer tries to download it).",
    },
    "acarsdec": {
        "names": ["acarsdec"],
        "used_by": "ACARS aircraft messages",
        "linux": "Build from github.com/TLeconte/acarsdec (install_linux.sh --with-acars)",
        "windows": "No official Windows build. Place acarsdec.exe in the bin folder if you have one.",
    },
    "rtlamr": {
        "names": ["rtlamr"],
        "used_by": "Utility meters",
        "linux": "sudo apt install golang && go install github.com/bemasher/rtlamr@latest",
        "windows": "Windows zip from github.com/bemasher/rtlamr/releases (installer tries to download it).",
    },
}


def _search_dirs():
    dirs = []
    for base in dict.fromkeys([config.BIN_DIR, config.APP_BIN_DIR]):
        dirs.append(str(base))
        # Windows zips are often extracted into sub-folders of bin/
        if base.exists():
            for root, subdirs, _files in os.walk(base):
                for s in subdirs:
                    dirs.append(os.path.join(root, s))
    home_go = os.path.join(os.path.expanduser("~"), "go", "bin")
    dirs.append(home_go)
    return dirs


def find(tool):
    """Return the full path to a tool, or None."""
    override = (config.get("tool_paths") or {}).get(tool)
    if override and os.path.isfile(override):
        return override
    info = TOOLS.get(tool, {"names": [tool]})
    extra = os.pathsep.join(_search_dirs())
    path = extra + os.pathsep + os.environ.get("PATH", "")
    for name in info["names"]:
        found = shutil.which(name, path=path)
        if found:
            return found
    return None


def status():
    out = []
    for key, info in TOOLS.items():
        p = find(key)
        out.append({
            "tool": key,
            "found": bool(p),
            "path": p or "",
            "used_by": info["used_by"],
            "install": info["windows"] if IS_WINDOWS else info["linux"],
        })
    return out
