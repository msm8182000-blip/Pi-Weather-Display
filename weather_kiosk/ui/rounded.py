"""
ui/rounded.py — shared helper to give a widget rounded-card corners.

Qt widgets are rectangular.  The map panel clips its painting to a rounded rect
(max_radius, from config.CARD_RADIUS_FRAC); for the floating panels (the left card
and the alert ticker) we instead mask the whole widget to a rounded-rectangle
region so every panel reads as the same rounded card.

Call apply_rounded_mask() from a widget's resizeEvent so the mask tracks size.
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QPainterPath, QRegion

from .. import config


def max_radius(w: int, h: int) -> int:
    """The roundest a w×h rounded rectangle can be: min(w,h)/2 is the geometric
    maximum (the short side becomes a semicircle), scaled by CARD_RADIUS_FRAC."""
    if w <= 0 or h <= 0:
        return 0
    return int(min(w, h) / 2.0 * config.CARD_RADIUS_FRAC)


def apply_rounded_mask(widget, radius: Optional[int] = None) -> None:
    """Mask `widget` to a rounded rectangle.  Radius defaults to max_radius()."""
    w, h = widget.width(), widget.height()
    if w <= 0 or h <= 0:
        return
    r = max_radius(w, h) if radius is None else radius
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), r, r)
    # A polygon approximation of the rounded path -> 1-bit mask region.
    widget.setMask(QRegion(path.toFillPolygon().toPolygon()))
