"""
__main__.py -- Entry point for Weather Kiosk v2.

Run with:
    python run.py
    python -m weather_kiosk
    python -m weather_kiosk --fullscreen   (Pi kiosk mode)
"""

import sys
import threading
import argparse

# Force UTF-8 stdout/stderr.  The Windows console defaults to cp1252, which
# cannot encode the non-ASCII characters (→, em-dash, °) in our log prints —
# an un-encodable print raises UnicodeEncodeError and kills the daemon thread
# that emitted it.  That is exactly what was silently killing the lightning
# feed on Windows.  reconfigure() is a no-op where UTF-8 is already in use.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from PyQt6.QtWidgets import QApplication

from .state          import BoardState
from .ui.main_window import MainWindow
from .data.nhc       import nhc_loop
from .data.radar     import radar_loop
from .data.weather   import weather_loop
from .data.lightning import lightning_loop
from .data.basemap   import basemap_loop
from .data.alerts    import alerts_loop
from .fonts          import install_fonts
from .               import config


def _start_daemon(target, *args, name=""):
    t = threading.Thread(target=target, args=args, name=name, daemon=True)
    t.start()
    return t


def main():
    parser = argparse.ArgumentParser(description="Weather Kiosk v2")
    parser.add_argument("--fullscreen",   action="store_true")
    parser.add_argument("--no-nhc",       action="store_true")
    parser.add_argument("--no-radar",     action="store_true")
    parser.add_argument("--no-lightning", action="store_true")
    parser.add_argument("--no-alerts",    action="store_true")
    args = parser.parse_args()

    if args.no_nhc:       config.ENABLE_NHC_TRACKER = False
    if args.no_radar:     config.ENABLE_RADAR        = False
    if args.no_lightning: config.ENABLE_LIGHTNING    = False
    if args.no_alerts:    config.ENABLE_ALERTS       = False

    app = QApplication(sys.argv)
    app.setApplicationName("Weather Kiosk")

    # Register the bundled SF Pro fonts with Qt BEFORE any widget is built, so
    # every widget inherits it as the default UI font.
    install_fonts(app)

    state  = BoardState()
    window = MainWindow(state)
    window.resize(config.WINDOW_W, config.WINDOW_H)

    if args.fullscreen or _is_pi():
        window.showFullScreen()
    else:
        window.show()
        print("[kiosk] windowed — drag the splitter handles to resize panels; "
              "drag the window edge to resize (stays 16:9). "
              "Keys: F fullscreen · L aspect-lock · R reset layout · "
              "M cycle theme · Esc quit")

    _start_daemon(basemap_loop,   state, name="basemap")
    _start_daemon(weather_loop,   state, name="weather")
    _start_daemon(nhc_loop,       state, name="nhc")
    _start_daemon(radar_loop,     state, name="radar")
    _start_daemon(lightning_loop, state, name="lightning")
    _start_daemon(alerts_loop,    state, name="alerts")

    print("[kiosk] running")
    sys.exit(app.exec())


def _is_pi():
    try:
        with open("/proc/cpuinfo") as f:
            return "raspberry" in f.read().lower()
    except Exception:
        return False


if __name__ == "__main__":
    main()
