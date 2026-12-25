# RadioDeck

Browser-based SDR signal monitoring for **Windows 10/11** and **Ubuntu / Raspberry Pi OS**.
Plug in an RTL-SDR, open the web page, and decode pagers, weather sensors, aircraft, ships,
APRS, ACARS and utility meters, or just listen to a frequency. Everything runs in one dashboard.

Inspired by [iNTERCEPT](https://github.com/smittix/intercept) (Apache-2.0). This is an
independent, original implementation; no iNTERCEPT code is used.

![Sensors dashboard (demo mode)](docs/screenshots/sensors.png)

## How it works

RadioDeck is a small Python web server. When you press **Start** on a mode, it runs a
proven open-source decoder (rtl_fm, multimon-ng, rtl_433, dump1090, AIS-catcher, acarsdec or
rtlamr) against your RTL-SDR. It reads the decoder's output line by line, turns each decode
into a clean record, and streams it to your browser in real time. You get one consistent
interface instead of a separate command-line window for each decoder.

- **No cloud, no account.** Everything runs on your own PC, and nothing is uploaded anywhere.
- **Same app on Windows and Linux.** One codebase, with an installer for each.
- **Works from any device.** Use `--lan` and open it on a phone, tablet or another PC.

## Requirements

| | Minimum |
|---|---|
| OS | Windows 10/11 (64-bit), or Ubuntu / Debian / Raspberry Pi OS (64-bit) |
| Python | 3.9 or newer (the Windows installer can install it for you) |
| Radio | An RTL-SDR dongle (RTL2832U), e.g. RTL-SDR Blog V3/V4 or a Nooelec NESDR |
| Antenna | Matched to the band: ~1090 MHz for aircraft, ~162 MHz for AIS/weather, ~144 MHz for APRS, 433 MHz for sensors |
| Browser | Any current Chrome, Edge or Firefox |

## Features (v1.5.0)

| Mode | What it does | Decoder it runs |
|---|---|---|
| Pager | POCSAG 512/1200/2400 + FLEX messages | `rtl_fm` → `multimon-ng` |
| Sensors | 433/315/868/915 MHz weather stations, thermometers, tyre sensors (250+ protocols). Dashboard with a card per sensor: temperature/humidity charts (24 h / 7 days), wind compass, rain totals, pressure trend. You can name and star your own sensors and hide the neighbours'. History is saved. | `rtl_433` |
| Aircraft | ADS-B: tall live map next to the plane list. Click a plane (on the map or in the list) to highlight it and see its details. **Local** (runs dump1090) or **Remote** (reads port 30003 from another PC) | `dump1090` / `readsb` |
| Vessels | AIS ship map + table | `AIS-catcher` |
| ACARS | Aircraft VHF text messages, up to 8 channels | `acarsdec` |
| APRS | Ham packet positions on a map (plain, compressed and Mic-E) | `rtl_fm` → `multimon-ng` |
| Meters | ERT SCM/SCM+/IDM/R900 utility meter broadcasts | `rtl_tcp` → `rtlamr` |
| NOAA alerts | Decodes the digital SAME alert headers (warnings, watches, weekly tests) on NOAA Weather Radio, filtered to your counties. Works without internet | `rtl_fm` → `multimon-ng` |
| Listen | Tune and hear audio in the browser: NFM, WFM, AM, USB, LSB | `rtl_fm` |
| Weather | Your sensor with dew point, "feels like", comfort, frost and fog hints, vs yesterday, 30-day records and a daily high/low table. Next to it: the official National Weather Service conditions, forecast and alerts, plus one-click NOAA Weather Radio channels | your sensor + api.weather.gov |
| Space weather | Kp index, NOAA R/S/G scales, 10.7 cm flux for HF propagation | NOAA SWPC (internet) |

Also included:
- Device detection, plus a lock so two modes can't fight over one dongle
- CSV export per mode, plus optional logging of every decode to `data/logs/*.jsonl`
- Tools page that shows which decoders are installed and how to get the missing ones
- `--demo` mode with simulated data, for trying the UI without an SDR
- `--lan` to open it from a phone, iPad or another PC on your network

## Screenshots

| Weather | |
|---|---|
| ![Weather](docs/screenshots/weather.png) | |

| Aircraft | Pager |
|---|---|
| ![Aircraft](docs/screenshots/aircraft.png) | ![Pager](docs/screenshots/pager.png) |
| **Dashboard** | **Tools & settings** |
| ![Dashboard](docs/screenshots/dashboard.png) | ![Tools](docs/screenshots/tools.png) |

*Screenshots taken in `--demo` mode with simulated data.*

## Install: the easy way (installers)

Download from the **[Releases page](https://github.com/ImmortalVenm/radiodeck/releases)**:

| System | File | How |
|---|---|---|
| Windows 10/11 | `RadioDeck-<version>-Setup.exe` | Double-click it. No admin rights and **no Python** needed: RadioDeck is a standalone program. It adds Start Menu and desktop shortcuts, plus an uninstaller under *Settings → Apps*. During setup, a window downloads the decoder programs. |
| Ubuntu 22.04+ / Debian 12+ / Raspberry Pi OS | `radiodeck_<version>_all.deb` | `sudo apt install ./radiodeck_<version>_all.deb`, then open **RadioDeck** from the app menu. rtl-sdr, multimon-ng, rtl_433 and the app-window packages install automatically. |

The installers are built automatically by GitHub Actions (`.github/workflows/build.yml`) on GitHub's own
Windows and Ubuntu machines, and attached to each release when it's published.

Windows may show **"Windows protected your PC"** because the installer isn't code-signed.
Click **More info → Run anyway**.

The `.deb` keeps your settings in `~/.local/share/radiodeck`. To remove it: `sudo apt remove radiodeck`.

## Install: Windows (script)

1. Install the **WinUSB driver** for your dongle with [Zadig](https://zadig.akeo.ie) if you haven't already.
   (If SDR#, SDR++ or SDR Console already work with the dongle, this is done.)
2. Download or clone this repo, e.g. to `C:\SDR\radiodeck`.
3. Double-click **`install\install_windows.bat`**.
   - It installs Python 3.12 via winget if needed, creates `.venv`, and installs Flask.
   - It downloads the latest Windows builds of rtl-sdr (RTL-SDR Blog), rtl_433, AIS-catcher,
     rtlamr and multimon-ng from their GitHub releases into `bin\`, when a Windows zip exists.
   - It creates a **RadioDeck** desktop shortcut.
4. Double-click the shortcut. Your browser opens at `http://127.0.0.1:5050`.

> Some projects don't publish Windows builds (notably **acarsdec**, and sometimes **multimon-ng**
> and **dump1090**). The installer warns you about these. You can copy any `.exe` into `bin\`
> and it will be found automatically. For aircraft on Windows, the easiest route is the
> **Remote** source pointed at a Linux box that runs dump1090.

## Install: Ubuntu / Debian / Raspberry Pi OS (script)

```bash
git clone https://github.com/ImmortalVenm/radiodeck.git
cd radiodeck
./install/install_linux.sh            # core: pager, sensors, APRS, listen, ADS-B
./install/install_linux.sh --all      # also builds AIS-catcher, acarsdec, installs rtlamr
./start.sh
```

Installer options: `--with-ais`, `--with-acars`, `--with-meters`, `--rtlsdr-blog` (builds the
RTL-SDR Blog driver; **required for the Blog V4**, optional for V3), `--service` (runs at boot
with LAN access), `--no-blacklist`.

The installer blacklists the `dvb_usb_rtl28xxu` TV driver. **Unplug and re-plug the dongle,
or reboot, afterwards.**

## Running

RadioDeck opens in **its own window**, like any other program, with a **tray icon** (by the clock).

- **Close the window:** on Windows, RadioDeck keeps running in the tray, so sensor history and alerts keep
  recording. Click the tray icon to open it again, or right-click it → **Quit RadioDeck** to stop it.
  You can change this under *Tools & settings*. On Linux, closing quits by default, because not every
  Linux desktop shows tray icons.
- **Start it again** while it's running: the open window comes back. You don't get a second copy.

Options (add them to the shortcut, or after `radiodeck` / `start.sh` / `start.bat`):

```
--demo          simulated data, no SDR needed
--lan           let other devices on your network open it (http://<this PC's IP>:5050)
--server        no window: just the web server (for a headless PC, e.g. over SSH)
--port 5051     use a different port
```

With `--lan` there is **no login**, so only use it on a network you trust.

## Tips

- **One dongle = one mode at a time.** Stop one mode before starting another on the same SDR.
  With two dongles, pick a different "SDR device #" for each mode.
- **Gain:** start with `auto`, then try fixed values (e.g. 30–45 dB) if decoding is weak.
- **PPM:** the RTL-SDR Blog V3 has a 1 PPM TCXO, so 0 is usually right. Cheap dongles may need
  a correction. Set the default under *Tools & settings*.
- **Aircraft from another PC:** set Source = `remote`, Host = that PC's IP, Port = `30003`.
  The other PC must run dump1090 with `--net`.
- **Map centre:** set your station latitude/longitude under *Tools & settings*.
- **Your sensors:** on the Sensors page, click ☆ on your own sensors and click a name to rename it.
  **Forget other sensors** deletes everything you haven't starred, **Clear list** empties the raw table, and
  sensors not heard for 24 hours are hidden by themselves. The **Frequencies** panel on the right shows
  how many sensors were heard on each band; click a band to see only its sensors.
- **Two bands with one dongle:** pick a "(hop)" frequency such as `433.92 + 315 (hop)` and rtl_433 switches
  between them (every 30 s by default). It only hears one band at a time, so some messages are missed.
- **Utility meters:** many electric smart meters (for example PG&E's Silver Spring Networks meters) and
  encrypted gas meters can't be read by radio. Water meters (R900) and older ERT meters often can.
  Once one is starred, everything else (neighbours' thermometers, passing cars' tyre sensors) is folded away.
  AcuRite tower sensors show the A/B/C switch letter as "ch".
- **Weather page:** the forecast, alerts and official conditions come from the National Weather Service (US only, internet needed) for the station location set under *Tools & settings*. You can turn that off there.
- **NOAA alerts:** SAME county codes look like `006083` (Santa Barbara County) and `006079` (San Luis Obispo County). This is a hobby decoder, so don't rely on it for your safety.
- **Units:** US (°F, mph, in, inHg) or metric, under *Tools & settings*. Sensor history is kept for 30 days in `data/sensors.db`.
- **ACARS:** acarsdec forks use different command-line options. If yours isn't the
  TLeconte 3.x version, edit the *ACARS command template* setting. Placeholders:
  `{bin} {gain_opt} {gain} {ppm} {device} {freqs}`.
- **Listen:** the browser plays the audio. Click the page once first if your browser
  blocks autoplay.

## Troubleshooting

| Problem | Fix |
|---|---|
| "No RTL-SDR found" | Windows: run Zadig (WinUSB). Linux: re-plug after install, check `rtl_test`. |
| `usb_claim_interface error -6` | Another program (SDR#, SDR++, dump1090, or another mode) is using the dongle. |
| Mode stops right away | Open **Decoder log** under the table to see the decoder's own error message. |
| Tool shows ❌ on the Tools page | Follow the hint shown, or copy the program into `bin/`, or set a full path in `data/config.json` → `tool_paths`. |
| Map tiles missing | Map tiles come from OpenStreetMap, so that part needs internet. |

## Project layout

```
run.py                  start the web server
radiodeck/app.py          Flask routes + live event stream (Server-Sent Events)
radiodeck/modes/*.py      one file per decoder mode (command builder + output parser + demo data)
radiodeck/process.py      runs decoder programs and pipes them together (Windows + Linux)
radiodeck/devices.py      dongle detection and per-device lock
radiodeck/tools.py        finds decoder programs (bin/, PATH, ~/go/bin, config overrides)
radiodeck/static, templates   web UI (plain JS, Leaflet bundled locally)
install/                Windows and Linux install scripts
packaging/              PyInstaller recipe, Setup.exe (NSIS) and .deb build scripts, app icon
.github/workflows/      automatic installer builds
radiodeck/desktop.py    app window + tray icon
tests/                  parser tests:  python tests/test_parsers.py
```

Build the installers yourself (GitHub Actions normally does this):

```bash
# Ubuntu .deb (on Linux)
./packaging/build_deb.sh                                  # -> dist/radiodeck_<version>_all.deb

# Windows Setup.exe (on Windows, with Python 3.12 and NSIS installed)
pip install -r requirements.txt pyinstaller
pyinstaller packaging/radiodeck.spec --noconfirm          # -> dist/RadioDeck/RadioDeck.exe
makensis /DVERSION=1.4.0 packaging\windows\radiodeck.nsi  # -> dist/RadioDeck-1.4.0-Setup.exe
```

To add a mode, copy `radiodeck/modes/sensors.py`, change `build_commands`, `parse_line`,
`fields` and `columns`, then register it in `radiodeck/modes/__init__.py`. The UI builds itself
from those definitions.

## Legal

Receiving radio signals is legal in most places, but some laws restrict **using or sharing the
contents** of what you hear. In the US, for example, the ECPA covers pager and cellular
traffic. Check your local laws. Don't transmit, and don't act on intercepted private
messages.

## Credits & licences

RadioDeck is MIT licensed (see `LICENSE`). It runs, but does not include, these
separately licensed programs: rtl-sdr, multimon-ng, rtl_433, dump1090/readsb, AIS-catcher,
acarsdec and rtlamr. Leaflet (BSD-2-Clause) is bundled in `radiodeck/static/vendor/leaflet`.
Space weather data comes from NOAA SWPC.
