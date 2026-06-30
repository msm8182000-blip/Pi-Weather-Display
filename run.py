#!/usr/bin/env python3
"""
run.py — Launch the Weather Kiosk.
Double-click this file, or run: python run.py
"""
import sys
import os
import traceback

# Put this folder on the path so the weather_kiosk package is importable.
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

_LOG = os.path.join(_HERE, "crash_log.txt")


def _write_log(text: str):
    try:
        with open(_LOG, "w", encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass


try:
    from weather_kiosk.__main__ import main
    main()

except Exception:
    tb = traceback.format_exc()
    print(tb, file=sys.stderr)
    _write_log(tb)

    # Try to show a Qt message box if possible
    try:
        from PyQt6.QtWidgets import QApplication, QMessageBox
        _app = QApplication.instance() or QApplication(sys.argv)
        msg = QMessageBox()
        msg.setWindowTitle("Weather Kiosk — Startup Error")
        msg.setIcon(QMessageBox.Icon.Critical)
        msg.setText("The kiosk failed to start. See crash_log.txt for details.")
        msg.setDetailedText(tb)
        msg.exec()
    except Exception:
        # Qt not available — keep the console window open so the user can read the error
        print("\n--- Error written to crash_log.txt ---")
        input("\nPress Enter to close...")

    sys.exit(1)
