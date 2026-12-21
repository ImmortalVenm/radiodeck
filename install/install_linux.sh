#!/usr/bin/env bash
# RadioDeck installer for Ubuntu / Debian / Raspberry Pi OS.
#
#   ./install/install_linux.sh                 core install (pager, sensors, APRS, listen, ADS-B)
#   ./install/install_linux.sh --all           also build AIS-catcher, acarsdec and rtlamr
#   options: --with-ais --with-acars --with-meters --rtlsdr-blog --service --no-blacklist
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="$HOME/.cache/radiodeck-src"
WITH_AIS=0; WITH_ACARS=0; WITH_METERS=0; RTLSDR_BLOG=0; SERVICE=0; BLACKLIST=1

for a in "$@"; do
  case "$a" in
    --all) WITH_AIS=1; WITH_ACARS=1; WITH_METERS=1 ;;
    --with-ais) WITH_AIS=1 ;;
    --with-acars) WITH_ACARS=1 ;;
    --with-meters) WITH_METERS=1 ;;
    --rtlsdr-blog) RTLSDR_BLOG=1 ;;
    --service) SERVICE=1 ;;
    --no-blacklist) BLACKLIST=0 ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "Unknown option: $a"; exit 1 ;;
  esac
done

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[!] %s\033[0m\n' "$*"; }

if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as your normal user (it will ask for sudo when needed)."; exit 1
fi

say "Installing system packages (sudo password may be requested)"
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip git build-essential cmake pkg-config \
  libusb-1.0-0-dev rtl-sdr librtlsdr-dev multimon-ng \
  python3-webview python3-pystray python3-pil gir1.2-webkit2-4.1 gir1.2-ayatanaappindicator3-0.1 \
  || sudo apt-get install -y python3 python3-venv python3-pip git build-essential cmake pkg-config \
  libusb-1.0-0-dev rtl-sdr librtlsdr-dev multimon-ng

# rtl_433 package name differs between releases
if apt-cache show rtl-433 >/dev/null 2>&1; then sudo apt-get install -y rtl-433
else warn "rtl-433 package not found in apt - Sensors mode needs rtl_433 built from source."; fi

# dump1090 (any fork) for local ADS-B
if ! command -v dump1090 >/dev/null && ! command -v dump1090-fa >/dev/null && ! command -v dump1090-mutability >/dev/null && ! command -v readsb >/dev/null; then
  if apt-cache show dump1090-mutability >/dev/null 2>&1; then sudo apt-get install -y dump1090-mutability
  else warn "No dump1090 package found. Aircraft mode can still use 'remote' source, or build dump1090 yourself."; fi
fi

if [ "$RTLSDR_BLOG" -eq 1 ]; then
  say "Building RTL-SDR Blog drivers (needed for RTL-SDR Blog V4; optional for V3)"
  mkdir -p "$SRC_DIR"; cd "$SRC_DIR"
  [ -d rtl-sdr-blog ] || git clone --depth 1 https://github.com/rtlsdrblog/rtl-sdr-blog
  cd rtl-sdr-blog && mkdir -p build && cd build
  cmake .. -DINSTALL_UDEV_RULES=ON -DDETACH_KERNEL_DRIVER=ON && make -j"$(nproc)"
  sudo make install && sudo cp ../rtl-sdr.rules /etc/udev/rules.d/ && sudo ldconfig
fi

if [ "$WITH_AIS" -eq 1 ]; then
  say "Building AIS-catcher"
  mkdir -p "$SRC_DIR"; cd "$SRC_DIR"
  [ -d AIS-catcher ] || git clone --depth 1 https://github.com/jvde-github/AIS-catcher
  cd AIS-catcher && mkdir -p build && cd build && cmake .. && make -j"$(nproc)" && sudo make install
fi

if [ "$WITH_ACARS" -eq 1 ]; then
  say "Building acarsdec"
  mkdir -p "$SRC_DIR"; cd "$SRC_DIR"
  [ -d acarsdec ] || git clone --depth 1 https://github.com/TLeconte/acarsdec
  cd acarsdec && mkdir -p build && cd build && cmake .. -Drtl=ON && make -j"$(nproc)" && sudo make install \
    || warn "acarsdec build failed - ACARS mode will be unavailable. See README troubleshooting."
fi

if [ "$WITH_METERS" -eq 1 ]; then
  say "Installing rtlamr (Go)"
  sudo apt-get install -y golang-go
  go install github.com/bemasher/rtlamr@latest || warn "rtlamr install failed."
fi

if [ "$BLACKLIST" -eq 1 ]; then
  say "Stopping the TV-tuner kernel driver from grabbing the SDR"
  echo -e "blacklist dvb_usb_rtl28xxu\nblacklist rtl2832\nblacklist rtl2830" | sudo tee /etc/modprobe.d/blacklist-rtlsdr.conf >/dev/null
  sudo modprobe -r dvb_usb_rtl28xxu 2>/dev/null || true
fi
getent group plugdev >/dev/null && sudo usermod -aG plugdev "$USER" || true

say "Creating Python environment"
cd "$APP_DIR"
python3 -m venv --system-site-packages .venv   # sees the system's app-window packages
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install -r requirements.txt
chmod +x start.sh

say "Adding a menu launcher"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/radiodeck.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=RadioDeck
Comment=SDR signal monitoring
Exec=$APP_DIR/start.sh
Icon=$APP_DIR/packaging/icons/radiodeck.png
Terminal=false
Categories=HamRadio;Network;
EOF

if [ "$SERVICE" -eq 1 ]; then
  say "Installing systemd user service (starts at login, LAN access on)"
  mkdir -p "$HOME/.config/systemd/user"
  cat > "$HOME/.config/systemd/user/radiodeck.service" <<EOF
[Unit]
Description=RadioDeck
After=network-online.target

[Service]
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/run.py --lan --server --no-browser
Restart=on-failure

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now radiodeck.service
  sudo loginctl enable-linger "$USER" || true
fi

say "Checking tools"
.venv/bin/python - <<'EOF'
from radiodeck import tools
for t in tools.status():
    print(("  OK   " if t["found"] else "  --   ") + t["tool"].ljust(12) + (t["path"] or t["install"]))
EOF

say "Done!"
echo "Unplug and re-plug the SDR (or reboot) so the driver changes take effect."
echo "Start with:   ./start.sh         (or ./start.sh --lan for other devices, ./start.sh --demo to test)"
