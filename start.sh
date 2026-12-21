#!/usr/bin/env bash
# Start RadioDeck (app window + tray). Options: --demo  --lan  --server  --port 5051
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Not installed yet. Run ./install/install_linux.sh first."; exit 1
fi
exec .venv/bin/python run.py "$@"
