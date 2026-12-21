#!/usr/bin/env bash
# Build dist/RadioDeck-<version>-Setup.exe with NSIS (sudo apt install nsis, or NSIS on Windows).
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION="$(cat VERSION)"
if [ ! -f dist/RadioDeck/RadioDeck.exe ]; then
  echo "dist/RadioDeck/RadioDeck.exe not found. Build it on Windows with PyInstaller first"
  echo "(see README), or let GitHub Actions build the installer."; exit 1
fi
mkdir -p dist
makensis -V2 -DVERSION="$VERSION" packaging/windows/radiodeck.nsi
ls -l "dist/RadioDeck-$VERSION-Setup.exe"
