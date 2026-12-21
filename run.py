#!/usr/bin/env python3
"""Start RadioDeck.

    python run.py              # app window + tray icon
    python run.py --demo       # simulated data, no SDR needed
    python run.py --server     # no window: web server only (open http://127.0.0.1:5050)
    python run.py --lan        # allow phones/tablets/other PCs on your network
"""

import sys

from radiodeck.desktop import main

if __name__ == "__main__":
    sys.exit(main())
