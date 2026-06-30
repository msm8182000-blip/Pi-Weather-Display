"""
ui/hourly_chart.py — compact hourly strip (replaces the tall 24-hour chart).

A short, ~115px card drawn with QPainter, three stacked rows:

  • time labels at 3-hour intervals (Now, then every 3 h),
  • the condition icon for each stop,
  • a smooth blue arc through the stops' temperatures with a dot at each stop and
    the single peak temperature labelled above the highest point.

Colours come from the active mode's palette (ui/theme.py): a blue line over a
soft blue fade, the precip/dot accent, white text.  Data is the existing hourly
series — no new fetches.
"""

from __future__ import annotations

from typing import List

from PyQt6.QtCore import Qt, QPointF, QRectF
from PyQt6.QtGui import (QPainter, QColor, QFont, QPen, QBrush, QPainterPath,
                         QLinearGradient)
from PyQt6.QtWidgets import QWidget

from .. import config
from . import theme
from .icons import icon_pix


def _smooth_path(pts: List[QPointF]) -> QPainterPath:
    """Catmull-Rom spline through the points, emitted as cubic béziers."""
    path = QPainterPath()
    if not pts:
        return path
    path.moveTo(pts[0])
    n = len(pts)
    for i in range(n - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1 = pts[i]
        p2 = pts[i + 1]
        p3 = pts[i + 2] if i + 2 < n else p2
        c1 = QPointF(p1.x() + (p2.x() - p0.x()) / 6.0,
                     p1.y() + (p2.y() - p0.y()) / 6.0)
        c2 = QPointF(p2.x() - (p3.x() - p1.x()) / 6.0,
                     p2.y() - (p3.y() - p1.y()) / 6.0)
        path.cubicTo(c1, c2, p2)
    return path


class HourlyTempChart(QWidget):
    """Compact hourly strip: 3-hourly time labels + icons + a temperature arc."""

    _HEIGHT     = 118     # fixed, compact
    _STEP_HOURS = 3       # one stop every 3 hours
    _MAX_STOPS  = 8       # cap so labels/icons stay legible

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # Explicit transparent stylesheet overrides any inherited background-color
        # so the inset card paints cleanly.
        self.setStyleSheet("background: transparent;")
        self._hours: List[dict] = []
        self._pal = theme.DARK
        self.setFixedHeight(self._HEIGHT)

    # ── Public API ────────────────────────────────────────────────────────────

    def set_mode(self, mode: str):
        self._pal = theme.palette(mode)
        self.update()

    def set_data(self, hours24):
        self._hours = [h for h in (hours24 or []) if h.get("temp") is not None]
        self.update()

    # ── Paint ─────────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        hrs = self._hours
        W, H = self.width(), self.height()
        if len(hrs) < 2 or W < 60:
            return

        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            pal = self._pal

            # ── Inset card ──────────────────────────────────────────────────
            inset = QRectF(0.5, 0.5, W - 1, H - 1)
            card = QPainterPath()
            card.addRoundedRect(inset, 14, 14)
            p.fillPath(card, QColor(pal.tile_bg))
            pen = QPen(QColor(pal.tile_border)); pen.setWidthF(1.0)
            p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(card)

            # ── 3-hour stops ────────────────────────────────────────────────
            stops = [i for i in range(len(hrs)) if i % self._STEP_HOURS == 0]
            stops = stops[:self._MAX_STOPS]
            n = len(stops)
            if n < 2:
                return

            padx = 18
            xs = [padx + k * (W - 2 * padx) / (n - 1) for k in range(n)]
            temps = [hrs[i]["temp"] for i in stops]
            lo, hi = min(temps), max(temps)
            span = (hi - lo) or 1.0

            arc_top, arc_bot = H - 44, H - 14        # the curve's vertical band

            def yat(t):
                return arc_bot - (t - lo) / span * (arc_bot - arc_top)

            pts = [QPointF(xs[k], yat(temps[k])) for k in range(n)]
            curve = _smooth_path(pts)

            # Area fill under the arc (curve colour → transparent)
            fill = QPainterPath(curve)
            fill.lineTo(pts[-1].x(), arc_bot)
            fill.lineTo(pts[0].x(), arc_bot)
            fill.closeSubpath()
            grad = QLinearGradient(0, arc_top, 0, arc_bot)
            top_c = QColor(pal.curve_fill)
            bot_c = QColor(pal.curve_fill); bot_c.setAlpha(0)
            grad.setColorAt(0.0, top_c)
            grad.setColorAt(1.0, bot_c)
            p.fillPath(fill, QBrush(grad))

            # Arc line
            pen = QPen(QColor(pal.curve)); pen.setWidthF(2.0)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(curve)

            # ── Rows: time labels (top) + icons (middle) ────────────────────
            f_time = QFont(config.FONT_FAMILY); f_time.setPointSizeF(8.5)
            time_y, icon_y, ICON = 6, 20, 26
            for k, i in enumerate(stops):
                x = xs[k]
                p.setFont(f_time)
                p.setPen(QColor(pal.text_sub))
                p.drawText(QRectF(x - 28, time_y, 56, 12),
                           int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                           hrs[i]["label"])
                pm = icon_pix(hrs[i]["code"], hrs[i].get("is_day", 1), ICON)
                if not pm.isNull():
                    p.drawPixmap(int(x - pm.width() / 2), icon_y, pm)

            # ── Dots at each stop ───────────────────────────────────────────
            p.setPen(Qt.PenStyle.NoPen)
            for k in range(n):
                p.setBrush(QBrush(QColor(pal.dot)))
                p.drawEllipse(pts[k], 3.5, 3.5)
            # Brighter, larger "now" dot at the first stop.
            p.setBrush(QBrush(QColor(pal.now_dot)))
            p.drawEllipse(pts[0], 4.6, 4.6)
            if pal.now_ring.alpha() > 0:
                ring = QPen(QColor(pal.now_ring)); ring.setWidthF(1.6)
                p.setPen(ring); p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(pts[0], 5.1, 5.1)
                p.setPen(Qt.PenStyle.NoPen)

            # ── Peak temperature label above the highest point ──────────────
            kmax = max(range(n), key=lambda k: temps[k])
            f_peak = QFont(config.FONT_FAMILY); f_peak.setPointSizeF(11.0)
            f_peak.setBold(True)
            p.setFont(f_peak)
            p.setPen(QColor(pal.text))
            px = pts[kmax].x()
            py = pts[kmax].y() - 17
            if py < icon_y + ICON - 2:           # don't collide with the icon row
                py = icon_y + ICON - 2
            p.drawText(QRectF(px - 30, py, 60, 15),
                       int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                       f"{temps[kmax]:.0f}°")
        finally:
            p.end()
