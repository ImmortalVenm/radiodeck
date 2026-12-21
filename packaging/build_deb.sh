#!/usr/bin/env bash
# Build dist/radiodeck_<version>_all.deb for Ubuntu 22.04+ / Debian 12+ / Raspberry Pi OS.
# Install with:  sudo apt install ./radiodeck_<version>_all.deb
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION="$(cat VERSION)"
PKG="build/radiodeck_${VERSION}_all"
rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" "$PKG/opt/radiodeck" "$PKG/usr/bin" "$PKG/usr/share/applications" \
         "$PKG/usr/share/icons/hicolor/256x256/apps" "$PKG/usr/share/doc/radiodeck" "$PKG/etc/modprobe.d"

# Program files
cp -r radiodeck run.py requirements.txt README.md LICENSE VERSION "$PKG/opt/radiodeck/"
find "$PKG/opt/radiodeck" -name __pycache__ -prune -exec rm -rf {} +

# Command-line launcher
cat > "$PKG/usr/bin/radiodeck" <<'EOF'
#!/bin/sh
# RadioDeck: opens in its own window with a tray icon.
#   radiodeck --server   no window (headless PC); open http://127.0.0.1:5050
# Settings/logs live in ~/.local/share/radiodeck (the program folder is read-only).
exec /usr/bin/python3 /opt/radiodeck/run.py "$@"
EOF
chmod 755 "$PKG/usr/bin/radiodeck"

# Menu entry + icon
cp packaging/icons/radiodeck.png "$PKG/usr/share/icons/hicolor/256x256/apps/radiodeck.png"
cat > "$PKG/usr/share/applications/radiodeck.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=RadioDeck
Comment=SDR signal monitor (pagers, sensors, aircraft, ships, APRS, weather)
Exec=radiodeck
Icon=radiodeck
Terminal=false
StartupWMClass=RadioDeck
Categories=HamRadio;Network;
EOF

# Stop the DVB TV driver from claiming RTL-SDR dongles
cat > "$PKG/etc/modprobe.d/radiodeck-blacklist-rtlsdr.conf" <<'EOF'
# Installed by RadioDeck: let RTL-SDR software use the dongle instead of the TV driver.
blacklist dvb_usb_rtl28xxu
blacklist rtl2832
blacklist rtl2830
EOF
echo "/etc/modprobe.d/radiodeck-blacklist-rtlsdr.conf" > "$PKG/DEBIAN/conffiles"

cat > "$PKG/usr/share/doc/radiodeck/copyright" <<'EOF'
RadioDeck - Copyright (c) 2026 James Trotter - MIT License (see /opt/radiodeck/LICENSE)
Bundles Leaflet (BSD-2-Clause), see /opt/radiodeck/radiodeck/static/vendor/leaflet/LICENSE
EOF

SIZE="$(du -sk "$PKG" | cut -f1)"
cat > "$PKG/DEBIAN/control" <<EOF
Package: radiodeck
Version: ${VERSION}
Section: hamradio
Priority: optional
Architecture: all
Installed-Size: ${SIZE}
Depends: python3 (>= 3.9), python3-flask (>= 2.0), rtl-sdr, multimon-ng
Recommends: rtl-433, python3-webview, python3-pystray, python3-pil, gir1.2-webkit2-4.1, gir1.2-ayatanaappindicator3-0.1
Suggests: dump1090-mutability
Maintainer: James Trotter <149183185+ImmortalVenm@users.noreply.github.com>
Homepage: https://github.com/ImmortalVenm/radiodeck
Description: Browser-based SDR signal monitor for RTL-SDR dongles
 RadioDeck decodes pagers (POCSAG/FLEX), 433 MHz sensors, aircraft (ADS-B),
 ships (AIS), ACARS, APRS and utility meters, and plays live audio, all from
 one app window. Start it from the app menu or with 'radiodeck'
 ('radiodeck --server' runs it without a window, for a headless PC).
 AIS-catcher, acarsdec and rtlamr are optional and installed separately.
EOF

cat > "$PKG/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
    # Free the dongle from the TV driver now (the blacklist covers future boots).
    modprobe -r dvb_usb_rtl28xxu 2>/dev/null || true
    command -v update-desktop-database >/dev/null && update-desktop-database -q || true
    echo "RadioDeck installed. Run 'radiodeck' (or find it in the app menu)."
    echo "Re-plug your RTL-SDR if it was connected during install."
fi
exit 0
EOF
cat > "$PKG/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
command -v update-desktop-database >/dev/null && update-desktop-database -q || true
exit 0
EOF
chmod 755 "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/postrm"

mkdir -p dist
dpkg-deb --root-owner-group --build "$PKG" "dist/radiodeck_${VERSION}_all.deb"
ls -l "dist/radiodeck_${VERSION}_all.deb"
