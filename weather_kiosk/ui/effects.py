"""
ui/effects.py — small shared Qt graphics-effect factories.

make_shadow() builds the one faint dark drop shadow the left-card panels use to
keep white text legible over any card background.  A QGraphicsDropShadowEffect can
only attach to a single widget, so each label gets its own instance from here.
"""

from __future__ import annotations

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QGraphicsDropShadowEffect


def make_shadow(blur: float) -> QGraphicsDropShadowEffect:
    """A faint, always-dark drop shadow (offset 1,1) so white text stays legible
    over any card.  Callers may re-tune blur/offset/colour per mode afterwards."""
    eff = QGraphicsDropShadowEffect()
    eff.setBlurRadius(blur)
    eff.setOffset(1.0, 1.0)
    eff.setColor(QColor(0, 0, 0, 90))
    return eff
