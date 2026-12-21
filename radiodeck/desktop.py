"""RadioDeck as a desktop program: its own window plus a tray icon.

- The web server runs inside the program (no console window, no browser tab).
- The window uses the system's web view: WebView2 (Edge) on Windows,
  WebKitGTK on Linux.
- Closing the window can keep RadioDeck running in the tray, so sensor history
  and alerts keep recording. "Quit RadioDeck" in the tray menu really stops it.
- Starting RadioDeck a second time brings the open window back instead of
  starting a second copy.
- If the window can't be shown (no desktop, missing packages), it falls back to
  opening your web browser, like before.

    radiodeck              # window + tray
    radiodeck --demo       # simulated data
    radiodeck --server     # no window: just the web server (for a headless PC)
    radiodeck --lan        # let phones/other PCs on your network open it
"""

import argparse
import atexit
import json
import logging
import os
import signal
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

from . import APP_NAME, __version__, config

log = logging.getLogger("radiodeck")


# ---------------------------------------------------------------- helpers
def _setup_logging():
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = config.LOG_DIR / "radiodeck.log"
    # A windowed program has no console: send anything printed to the log file.
    if sys.stdout is None or sys.stderr is None or config.FROZEN:
        f = open(path, "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or f
        sys.stderr = sys.stderr or f
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(path, encoding="utf-8")] +
                 ([logging.StreamHandler(sys.stderr)] if sys.stderr and not config.FROZEN else []))
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    logging.getLogger("pywebview").setLevel(logging.DEBUG)
    # Record crashes deep inside Windows/GTK libraries (which skip normal error handling).
    try:
        import faulthandler
        _setup_logging.crash_file = open(config.LOG_DIR / "crash.log", "a", encoding="utf-8")
        _setup_logging.crash_file.write(f"--- start {time.strftime('%Y-%m-%d %H:%M:%S')} pid {os.getpid()}\n")
        _setup_logging.crash_file.flush()
        faulthandler.enable(_setup_logging.crash_file, all_threads=True)
    except Exception:
        pass
    sys.excepthook = lambda t, v, tb: log.critical("Unhandled error", exc_info=(t, v, tb))
    threading.excepthook = lambda a: log.critical("Unhandled error in thread %s", a.thread.name,
                                                  exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def _other_instance(port):
    """True if a RadioDeck is already answering on this port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/info", timeout=1.5) as r:
            return json.loads(r.read().decode()).get("app") == APP_NAME
    except Exception:
        return False


INSTANCE_FILE = config.DATA_DIR / "instance.json"


def _running_port(default_port):
    """Port of an already-running RadioDeck (it may have had to use another port), or None."""
    ports = [default_port]
    try:
        ports.insert(0, int(json.loads(INSTANCE_FILE.read_text())["port"]))
    except Exception:
        pass
    for p in dict.fromkeys(ports):
        if _other_instance(p):
            return p
    return None


def _port_free(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if not sys.platform.startswith("win"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # ignore old closed connections
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def _free_port(host):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


def _icon_image():
    from PIL import Image
    meipass = getattr(sys, "_MEIPASS", "")
    for p in (config.APP_DIR / "packaging" / "icons" / "radiodeck.png",
              os.path.join(meipass, "packaging", "icons", "radiodeck.png"),
              config.APP_DIR / "radiodeck" / "static" / "favicon.png",
              os.path.join(os.path.dirname(__file__), "static", "favicon.png")):
        if os.path.exists(p):
            return Image.open(p)
    return Image.new("RGBA", (64, 64), (54, 194, 255, 255))


def _window_icon_path():
    """Window icon file: Windows needs a real .ico (a PNG crashes its icon loader), Linux uses the PNG."""
    name = "radiodeck.ico" if sys.platform.startswith("win") else "radiodeck.png"
    meipass = getattr(sys, "_MEIPASS", "")
    for folder in (config.APP_DIR / "packaging" / "icons", os.path.join(meipass, "packaging", "icons")):
        p = os.path.join(str(folder), name)
        if os.path.exists(p):
            return p
    return None


def _close_to_tray():
    v = config.get("close_to_tray")
    return (sys.platform.startswith("win")) if v is None else bool(v)


# ---------------------------------------------------------------- app
class Desktop:
    def __init__(self, url, server, stop_all):
        self.url, self.server, self.stop_all = url, server, stop_all
        self.window = None
        self.tray = None
        self.quitting = False

    # window ----------------------------------------------------------
    def show(self):
        if self.window:
            try:
                self.window.show()
                self.window.restore()
            except Exception as e:
                log.warning("show window: %s", e)

    def _on_closing(self):
        if self.quitting or not self.tray or not _close_to_tray():
            return True
        log.info("Window closed: RadioDeck keeps running in the tray")
        threading.Thread(target=self.window.hide, daemon=True).start()
        return False          # cancel the close, just hide

    def quit(self, *_):
        if self.quitting:
            return
        self.quitting = True
        log.info("Quitting RadioDeck")
        try:
            self.stop_all()
        finally:
            if self.tray:
                try:
                    self.tray.stop()
                except Exception:
                    pass
            if self.window:
                try:
                    self.window.destroy()
                except Exception:
                    pass
            threading.Thread(target=self.server.shutdown, daemon=True).start()

    # tray ------------------------------------------------------------
    def make_tray(self):
        try:
            import pystray
        except Exception as e:
            log.info("No tray icon (%s)", e)
            return None
        menu = pystray.Menu(
            pystray.MenuItem("Open RadioDeck", lambda *_: self.show(), default=True),
            pystray.MenuItem("Open in web browser", lambda *_: webbrowser.open(self.url)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit RadioDeck", self.quit),
        )
        try:
            icon = pystray.Icon("radiodeck", _icon_image(), f"{APP_NAME} {__version__}", menu)
            if sys.platform.startswith("win"):
                threading.Thread(target=icon.run, daemon=True).start()   # win32 tray has its own loop
            else:
                icon.run_detached()     # joins the GTK main loop the window starts
            return icon
        except Exception as e:
            log.info("Tray icon unavailable (%s)", e)
            return None

    def run(self):
        log.info("Loading the window library")
        import webview
        log.info("pywebview %s", getattr(webview, "__version__", "?"))
        self.window = webview.create_window(
            APP_NAME, self.url, width=1440, height=920, min_size=(900, 600),
            background_color="#0d1117")
        self.window.events.closing += self._on_closing
        self.window.events.closed += lambda: self.quit()
        log.info("Starting the tray icon")
        self.tray = self.make_tray()
        log.info("Tray icon %s", "running" if self.tray else "not available")
        kwargs = {}
        icon = _window_icon_path()
        if icon:
            kwargs["icon"] = icon
        log.info("Opening the window")
        try:
            webview.start(debug=bool(os.environ.get("RADIODECK_DEBUG")), **kwargs)
        except TypeError:
            webview.start(debug=bool(os.environ.get("RADIODECK_DEBUG")))   # older pywebview: no icon option
        log.info("Window loop ended")


# ---------------------------------------------------------------- entry
def main(argv=None):
    s = config.load()
    ap = argparse.ArgumentParser(prog="radiodeck", description=f"{APP_NAME} {__version__}")
    ap.add_argument("--host", default=s["host"], help="address to listen on (default %(default)s)")
    ap.add_argument("--port", type=int, default=s["port"], help="port (default %(default)s)")
    ap.add_argument("--lan", action="store_true", help="listen on all interfaces (0.0.0.0)")
    ap.add_argument("--demo", action="store_true", help="simulated data, no hardware needed")
    ap.add_argument("--server", action="store_true", help="no window: run only the web server")
    ap.add_argument("--no-browser", action="store_true", help="with --server: don't open a browser")
    ap.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = ap.parse_args(argv)
    _setup_logging()
    if args.no_browser:
        args.server = True          # old start scripts / services used --no-browser for "no window"
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        args.server = True          # no desktop (e.g. a headless PC over SSH)

    # Second launch? Bring the running copy's window back and stop here.
    running = None if args.server else _running_port(args.port)
    if running:
        log.info("RadioDeck is already running on port %s: showing its window", running)
        try:
            urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{running}/api/desktop/show", data=b"{}", method="POST"), timeout=2)
        except Exception:
            webbrowser.open(f"http://127.0.0.1:{running}")
        return 0

    from werkzeug.serving import make_server
    from .app import app, stop_all

    host = "0.0.0.0" if args.lan else args.host
    port = args.port
    if not _port_free(host, port):
        if args.server:
            print(f"Port {port} is in use. Try --port with another number.", file=sys.stderr)
            return 1
        port = _free_port(host)
        log.info("Port %s busy, using %s", args.port, port)
    app.config["DEMO"] = args.demo
    server = make_server(host, port, app, threaded=True)
    url = f"http://127.0.0.1:{port}"
    atexit.register(stop_all)
    log.info("%s %s%s on %s", APP_NAME, __version__, " (DEMO)" if args.demo else "", url)
    if host == "0.0.0.0":
        log.info("LAN access is ON: other devices can open this page. There is no login.")

    if not args.server:
        try:
            import webview  # noqa: F401
        except Exception as e:
            log.warning("No app window available (%s); opening the web browser instead", e)
            args.server = True

    if args.server:
        print(f"{APP_NAME} {__version__}{' (DEMO MODE)' if args.demo else ''}: open {url}  (Ctrl+C to quit)")
        if not args.no_browser:
            threading.Timer(1.5, lambda: webbrowser.open(url)).start()
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop_all()
        return 0

    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        INSTANCE_FILE.write_text(json.dumps({"port": port, "pid": os.getpid()}))
        atexit.register(lambda: INSTANCE_FILE.unlink(missing_ok=True))
    except OSError:
        pass
    desk = Desktop(url, server, stop_all)
    app.config["DESKTOP"] = desk
    try:
        desk.run()
    except Exception as e:
        log.exception("App window failed (%s); falling back to the web browser", e)
        webbrowser.open(url)
        try:
            while not desk.quitting:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    finally:
        desk.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
