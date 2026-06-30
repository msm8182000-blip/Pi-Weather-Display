"""
fonts.py — register the bundled Inter Display font (SIL OFL) with Qt.

The shipped Inter Display weights live in assets/fonts/.  Call install_fonts(app)
once at startup — AFTER the QApplication exists but BEFORE any widgets are built —
so every widget inherits it as the default UI font (via app.setFont()).
"""

from __future__ import annotations

import glob
import os

from . import config


def _font_files() -> list:
    """Every bundled face (.otf first so the OpenType weights win, then .ttf)."""
    return (sorted(glob.glob(os.path.join(config.FONT_DIR, "*.otf"))) +
            sorted(glob.glob(os.path.join(config.FONT_DIR, "*.ttf"))))


def install_fonts(app=None) -> None:
    files = _font_files()
    if not files:
        print(f"[fonts] no font files found in {config.FONT_DIR}")
        return
    _install_qt(app, files)


def _install_qt(app, files) -> None:
    from PyQt6.QtGui import QFontDatabase, QFont
    n = sum(1 for f in files if QFontDatabase.addApplicationFont(f) != -1)
    if app is not None:
        app.setFont(QFont(config.FONT_FAMILY))   # default font for every widget
    print(f"[fonts] Qt registered {n}/{len(files)} faces; UI font = {config.FONT_FAMILY!r}")
