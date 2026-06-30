"""
ui/icons.py — shared weather-icon pixmap loader + cache.

The conditions card, the hourly strip and the daily outlook all draw the same
Google set-2 weather icons keyed by WMO code.  One loader + one QPixmap cache
serves all of them (keyed by filename + pixel size), so an icon is decoded and
scaled at most once per size.
"""

from __future__ import annotations

import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap

from .. import config

_PIX: dict = {}


def icon_pix(code: int, is_day: int, px: int) -> QPixmap:
    """Return the weather icon for `code` (night variant when `is_day` is falsy),
    scaled to px×px and cached.  Falls back to cloudy.png for unknown codes."""
    fname = (config.WMO_ICON_NIGHT.get(code) if not is_day else None) \
            or config.WMO_ICON_DAY.get(code, "cloudy.png")
    key = (fname, px)
    if key not in _PIX:
        pm = QPixmap(os.path.join(config.WX_ICON_DIR, fname))
        if not pm.isNull():
            pm = pm.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        _PIX[key] = pm
    return _PIX[key]
