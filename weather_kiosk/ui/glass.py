"""
ui/glass.py — cross-platform frosted-glass card treatment, painted in Qt.

No OS dependency: a floating panel grabs the slice of map behind it
(GlassBackdrop), calls frost() to blur it (a cheap downscale→upscale, far cheaper
on a GPU-free Pi than a true Gaussian), then paint_glass() lays a palette-coloured
darkening scrim + paint_overlay()'s brightening tint and a 1px edge highlight on
top.  The crisp content is drawn afterwards, so only the background reads as glass.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QRectF, QPoint, QRect
from PyQt6.QtGui import QImage, QPainter, QColor, QPen, QLinearGradient, QBrush

from .. import config
from .rounded import max_radius


def frost(src: QImage, scale: float | None = None) -> QImage:
    """Blur `src` by scaling it down and back up with smooth interpolation."""
    if scale is None:
        scale = config.GLASS_BLUR_SCALE
    w, h = src.width(), src.height()
    if w <= 0 or h <= 0:
        return src
    sw = max(1, int(w * scale))
    sh = max(1, int(h * scale))
    small = src.scaled(sw, sh, Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
    return small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)


def paint_overlay(painter: QPainter, w: int, h: int):
    """Lay the glass tint + edge highlight over an already-frosted card."""
    if w <= 0 or h <= 0:
        return
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = max_radius(w, h)
    rect = QRectF(0, 0, w, h)

    # 1) Brightening frost tint across the whole card.
    painter.fillRect(rect, QColor(*config.GLASS_TINT))

    # 2) 1px highlight along the rounded edge (the widget mask clips to this).
    pen = QPen(QColor(*config.GLASS_EDGE))
    pen.setWidthF(1.2)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(QRectF(0.7, 0.7, w - 1.4, h - 1.4), r, r)


def paint_backdrop(painter: QPainter, w: int, h: int, backdrop) -> bool:
    """Draw the frosted map snapshot as a glass panel's background.

    Returns True if it painted (glass enabled and a backdrop is available), else
    False so the caller can fall back to a solid fill.  The panel's rounded mask
    clips the image to the card corners; the caller lays its scrim + paint_overlay
    on top, then draws its crisp content."""
    if w <= 0 or h <= 0 or backdrop is None:
        return False
    if not getattr(config, "GLASS_PANELS", False):
        return False
    painter.drawImage(0, 0, backdrop)
    return True


def paint_glass(painter: QPainter, w: int, h: int, pal, backdrop) -> bool:
    """Full glass-panel background: blurred map backdrop + a palette-coloured
    darkening scrim (GLASS_SCRIM_ALPHA) + an edge rim.  Shared by the left card and
    the quiet alert ticker so the two read as exactly the same material.  Returns
    True if it painted (glass on + a backdrop available); False ⇒ the caller falls
    back to a solid fill.  The caller draws its content on top either way."""
    if not paint_backdrop(painter, w, h, backdrop):
        return False
    alpha = getattr(config, "GLASS_SCRIM_ALPHA", 175)
    rect = QRectF(0, 0, w, h)
    if getattr(pal, "grad_top", None) is not None:
        grad = QLinearGradient(0, 0, 0, h)
        c0 = QColor(pal.grad_top);    c0.setAlpha(alpha)
        c1 = QColor(pal.grad_bottom); c1.setAlpha(alpha)
        grad.setColorAt(0.0, c0); grad.setColorAt(1.0, c1)
        painter.fillRect(rect, QBrush(grad))
    else:
        c = QColor(pal.bg); c.setAlpha(alpha)
        painter.fillRect(rect, c)
    paint_overlay(painter, w, h)
    return True


class GlassBackdrop:
    """Caches a frosted snapshot of the pixels behind a floating glass panel.

    The panel owns one, points it at the widget it floats over (the map) via
    set_source(), and calls refresh(owner) from a timer / its resizeEvent to
    recapture; its paintEvent then draws image().  Capture = grab the source at
    the panel's on-screen rect, then frost().  Because the map is near-static
    (it only changes on radar / basemap ticks), a few refreshes a second is
    plenty — far cheaper than blurring every frame.
    """

    def __init__(self):
        self._source = None
        self._img: QImage | None = None

    def set_source(self, source) -> None:
        self._source = source

    def refresh(self, owner) -> None:
        src = self._source
        w, h = owner.width(), owner.height()
        win = owner.window()
        if src is None or win is None or w <= 0 or h <= 0:
            self._img = None
            return
        # The panel's origin in the source widget's coordinates (both map to the
        # common window), so we grab exactly the slice of map behind the panel.
        off = owner.mapTo(win, QPoint(0, 0)) - src.mapTo(win, QPoint(0, 0))
        pm = src.grab(QRect(off.x(), off.y(), w, h))
        self._img = None if pm.isNull() else frost(pm.toImage())

    def image(self) -> "QImage | None":
        return self._img
