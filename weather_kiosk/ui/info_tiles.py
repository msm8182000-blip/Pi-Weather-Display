"""
ui/info_tiles.py — the three compact graphical tiles under the hourly curve.

A row of equal-width cards that fills the dead space between the temperature
curve and the weekly outlook:

  • SunArcTile      — a sunrise→sunset dome with the sun at the current position
                      and a "Sunrise/Sunset in …" countdown.
  • HumidityTile    — a ~270° arc gauge with the humidity % in the centre.
  • WindCompassTile — a compass with N/E/S/W, a rim indicator pointing at the
                      wind source, and the direction + speed in the centre.

Each tile is a rounded card whose fill, border and text colours come from the
active mode's palette (ui/theme.py): a faint white tint on the dark panel, a more
opaque frosted card over the sky-blue day gradient (so the sky shows through).
All values come straight from the existing weather snapshot — no new data, no input.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from PyQt6.QtCore import Qt, QRectF, QPointF
from PyQt6.QtGui import (QPainter, QColor, QFont, QPen, QBrush, QPainterPath,
                         QFontMetricsF)
from PyQt6.QtWidgets import QWidget, QHBoxLayout

from .. import config
from ..data.weather import wind_dir
from . import theme

# Tile corner radius (px).
_TILE_RADIUS = 14


# ── Base tile ─────────────────────────────────────────────────────────────────

class _Tile(QWidget):
    """Rounded mode-themed card with light text; subclasses paint the content."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumSize(72, 150)
        self._pal = theme.DARK

    def set_palette(self, pal):
        self._pal = pal
        self.update()

    def _accent(self) -> QColor:
        """Identity stripe colour; subclasses override (sun / humidity / wind)."""
        return self._pal.tile_text

    def _paint_card(self, p: QPainter):
        pal = self._pal
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        path = QPainterPath()
        path.addRoundedRect(rect, _TILE_RADIUS, _TILE_RADIUS)
        p.fillPath(path, QColor(pal.tile_bg))
        # Accent identity stripe across the rounded top edge.
        p.save()
        p.setClipPath(path)
        stripe = QColor(self._accent()); stripe.setAlpha(225)
        p.fillRect(QRectF(0, 0, self.width(), 3.0), stripe)
        p.restore()
        pen = QPen(QColor(pal.tile_border))
        pen.setWidthF(1.0)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def _font(self, size: float, bold: bool = False) -> QFont:
        f = QFont(config.FONT_FAMILY)
        f.setPointSizeF(size)
        f.setBold(bold)
        return f

    @staticmethod
    def _text(p: QPainter, cx: float, top: float, text: str):
        """Draw horizontally-centred text with `cx` as the centre x, `top` the y."""
        p.drawText(QRectF(cx - 200, top, 400, 40),
                   int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                   text)


# ── Tile A — sunrise / sunset arc ─────────────────────────────────────────────

class SunArcTile(_Tile):
    """A small day-arc across the top, then a labelled sunrise / sunset /
    daylight-length block, all left-aligned."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sunrise = self._sunset = None
        self._next_kind = self._next_dt = None
        self._is_day = True

    def _accent(self) -> QColor:
        return QColor(self._pal.sun_arc)

    def set_sun(self, sunrise, sunset, next_kind, next_dt, is_day=True):
        self._sunrise, self._sunset = sunrise, sunset
        self._next_kind, self._next_dt = next_kind, next_dt
        self._is_day = is_day
        self.update()

    @staticmethod
    def _fmt(dt) -> str:
        if dt is None:
            return "--"
        return dt.strftime("%I:%M %p").lstrip("0")     # e.g. "6:26 AM"

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            self._paint_card(p)
            pal = self._pal
            W, H = self.width(), self.height()
            sub = QColor(pal.tile_sub)
            amber = QColor(pal.sun_arc)
            text = QColor(pal.tile_text)
            padx = 13

            now = datetime.now().astimezone()
            # Day vs night is driven by the NEXT upcoming sun event (authoritative);
            # fall back to the parser's is_day flag if it's unavailable.
            #   next == "Sunrise"  →  the sun is down  →  NIGHT (moon tracker)
            #   next == "Sunset"   →  the sun is up    →  DAY  (sun tracker)
            night = ((self._next_kind == "Sunrise") if self._next_kind
                     else (not self._is_day))
            moon = QColor(190, 214, 245)        # cool moonlight (vs the amber sun)
            body = moon if night else amber

            # ── Circular half-dome arc ──────────────────────────────────────
            cx = W / 2.0
            base_y = 36.0
            arc_r = min((W - 2 * padx) / 2.0, 26.0)   # cap so arc stays near-circular
            rx, ry = arc_r, arc_r
            rect = QRectF(cx - rx, base_y - ry, 2 * rx, 2 * ry)
            track = QPen(sub); track.setWidthF(1.4)
            track.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(track); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(rect, 0, 180 * 16)

            # Progress f along the arc, left (0) → right (1):
            #   day   — sunrise → sunset
            #   night — last sunset → next sunrise (the moon's transit)
            f = None
            if night:
                rise = self._next_dt
                if rise is not None and self._sunset is not None:
                    # "Last" sunset: today's if it has already passed, else
                    # yesterday's (sunset times drift only seconds/day).
                    last_set = (self._sunset if now >= self._sunset
                                else self._sunset - timedelta(days=1))
                    span = (rise - last_set).total_seconds()
                    if span > 0:
                        f = (now - last_set).total_seconds() / span
            elif (self._sunrise is not None and self._sunset is not None
                  and self._sunset > self._sunrise):
                span = (self._sunset - self._sunrise).total_seconds()
                f = (now - self._sunrise).total_seconds() / span

            if f is not None:
                f = max(0.0, min(1.0, f))
                arc = QPen(body); arc.setWidthF(2.2)
                arc.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(arc)
                p.drawArc(rect, 180 * 16, -int(180 * f) * 16)
                ang = math.radians(180 - f * 180)
                dx = cx + rx * math.cos(ang)
                dy = base_y - ry * math.sin(ang)
                halo = QColor(body); halo.setAlpha(70)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(halo))
                p.drawEllipse(QPointF(dx, dy), 5.4, 5.4)
                p.setBrush(QBrush(body))
                p.drawEllipse(QPointF(dx, dy), 3.6, 3.6)

            # ── Clocks: the NEXT event is emboldened; the following is muted ──
            # We only ever show future events — during the day the next event is
            # sunset (dominant) with the following sunrise beneath; at night it
            # flips, so whatever is coming next always stands out.
            def line(y, s, font, color):
                p.setFont(font)
                p.setPen(color)
                p.drawText(QRectF(padx, y, W - 2 * padx, 20),
                           int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                           s)

            if night:
                next_lbl, next_t = "Sunrise", self._fmt(self._sunrise)
                foll_lbl, foll_t = "Sunset",  self._fmt(self._sunset)
            else:
                next_lbl, next_t = "Sunset",  self._fmt(self._sunset)
                foll_lbl, foll_t = "Sunrise", self._fmt(self._sunrise)

            line(base_y + 8,  next_lbl, self._font(9.5), sub)
            line(base_y + 20, next_t,   self._font(14.0, bold=True), text)
            line(base_y + 40, f"{foll_lbl}  {foll_t}", self._font(10.5), sub)

            dl = ""
            if self._sunrise and self._sunset and self._sunset > self._sunrise:
                secs = (self._sunset - self._sunrise).total_seconds()
                dl = f"{int(secs // 3600)}h {int((secs % 3600) // 60):02d}m"
            line(H - 36, dl, self._font(13.0, bold=True), amber)
            if dl:
                line(H - 20, "Daylight", self._font(10.0), sub)
        finally:
            p.end()


# ── Tile B — humidity arc gauge ───────────────────────────────────────────────

class HumidityTile(_Tile):

    _START = 225      # degrees (lower-left); sweeps -270° clockwise to lower-right
    _SWEEP = 270

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rh = None

    def _accent(self) -> QColor:
        return QColor(self._pal.hum_arc)

    def set_humidity(self, rh):
        self._rh = rh
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            self._paint_card(p)
            pal = self._pal
            W, H = self.width(), self.height()

            cx, cy = W / 2, H * 0.46
            R = min(W, H) * 0.32
            rect = QRectF(cx - R, cy - R, 2 * R, 2 * R)
            lw = max(4.0, R * 0.24)

            track = QColor(pal.tile_sub); track.setAlpha(70)
            tp = QPen(track); tp.setWidthF(lw); tp.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(tp)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(rect, self._START * 16, -self._SWEEP * 16)

            if self._rh is not None:
                frac = max(0.0, min(1.0, self._rh / 100.0))
                fp = QPen(QColor(pal.hum_arc))
                fp.setWidthF(lw); fp.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(fp)
                p.drawArc(rect, self._START * 16, -int(self._SWEEP * frac) * 16)

            # Centre number (>= 20px) + label
            p.setFont(self._font(max(20.0, R * 0.52), bold=True))
            p.setPen(QColor(pal.tile_text))
            num = f"{self._rh:.0f}%" if self._rh is not None else "--"
            fm = QFontMetricsF(p.font())
            p.drawText(QRectF(cx - R, cy - fm.height() / 2 - 2, 2 * R, fm.height()),
                       Qt.AlignmentFlag.AlignCenter, num)

            p.setFont(self._font(13.0))
            p.setPen(QColor(pal.tile_sub))
            self._text(p, cx, H - 22, "Humidity")
        finally:
            p.end()


# ── Tile C — wind compass rose ────────────────────────────────────────────────

class WindCompassTile(_Tile):

    def __init__(self, parent=None):
        super().__init__(parent)
        self._spd = self._dir = None

    def _accent(self) -> QColor:
        return QColor(self._pal.wind_arrow)

    def set_wind(self, spd, deg):
        self._spd, self._dir = spd, deg
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            self._paint_card(p)
            pal = self._pal
            W, H = self.width(), self.height()
            cx, cy = W / 2, H * 0.47
            R = min(W, H) * 0.33
            sub = QColor(pal.tile_sub)

            # Ring
            ring = QColor(pal.tile_sub); ring.setAlpha(110)
            pen = QPen(ring); pen.setWidthF(1.4)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(cx, cy), R, R)

            # Cardinal ticks + labels
            p.setFont(self._font(10.0, bold=True))
            for ang, lbl in ((0, "N"), (90, "E"), (180, "S"), (270, "W")):
                a = math.radians(ang)
                ox, oy = math.sin(a), -math.cos(a)
                p.setPen(QPen(ring, 1.2))
                p.drawLine(QPointF(cx + ox * R * 0.88, cy + oy * R * 0.88),
                           QPointF(cx + ox * R * 1.0, cy + oy * R * 1.0))
                p.setPen(sub)
                p.drawText(QRectF(cx + ox * R * 0.74 - 8, cy + oy * R * 0.74 - 8, 16, 16),
                           Qt.AlignmentFlag.AlignCenter, lbl)

            # Rim indicator pointing inward from the wind SOURCE direction
            if self._dir is not None:
                a = math.radians(self._dir)
                u = (math.sin(a), -math.cos(a))          # outward (toward source)
                t = (math.cos(a), math.sin(a))           # tangent
                px, py = cx + u[0] * R, cy + u[1] * R
                tip = QPointF(px - u[0] * R * 0.34, py - u[1] * R * 0.34)
                b1 = QPointF(px + t[0] * R * 0.16, py + t[1] * R * 0.16)
                b2 = QPointF(px - t[0] * R * 0.16, py - t[1] * R * 0.16)
                tri = QPainterPath()
                tri.moveTo(tip); tri.lineTo(b1); tri.lineTo(b2); tri.closeSubpath()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(QColor(pal.wind_arrow)))
                p.drawPath(tri)

            # Centre: direction (>= 18px) + speed
            if self._spd is not None:
                d_txt = wind_dir(self._dir) if self._dir is not None else ""
                p.setFont(self._font(max(18.0, R * 0.40), bold=True))
                p.setPen(QColor(pal.tile_text))
                p.drawText(QRectF(cx - R, cy - R * 0.50, 2 * R, R * 0.5),
                           Qt.AlignmentFlag.AlignCenter, d_txt)
                p.setFont(self._font(max(13.0, R * 0.26)))
                p.setPen(sub)
                p.drawText(QRectF(cx - R, cy + R * 0.06, 2 * R, R * 0.5),
                           Qt.AlignmentFlag.AlignCenter, f"{self._spd:.0f} mph")
            else:
                p.setFont(self._font(max(18.0, R * 0.40), bold=True))
                p.setPen(QColor(pal.tile_text))
                p.drawText(QRectF(cx - R, cy - R * 0.25, 2 * R, R * 0.5),
                           Qt.AlignmentFlag.AlignCenter, "--")
        finally:
            p.end()


# ── Row container ─────────────────────────────────────────────────────────────

class InfoTilesRow(QWidget):
    """Equal-width row of the three tiles with small gaps."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.sun = SunArcTile()
        self.hum = HumidityTile()
        self.wind = WindCompassTile()
        for t in (self.sun, self.hum, self.wind):
            lay.addWidget(t, 1)
        self.setMinimumHeight(152)
        self.setMaximumHeight(182)

    def set_mode(self, mode: str):
        pal = theme.palette(mode)
        for t in (self.sun, self.hum, self.wind):
            t.set_palette(pal)

    def set_data(self, wx):
        if not wx:
            self.sun.set_sun(None, None, None, None)
            self.hum.set_humidity(None)
            self.wind.set_wind(None, None)
            return
        self.sun.set_sun(wx.get("sunrise"), wx.get("sunset"),
                         wx.get("sun_next_kind"), wx.get("sun_next_dt"),
                         bool(wx.get("curr_is_day", 1)))
        self.hum.set_humidity(wx.get("curr_humidity"))
        self.wind.set_wind(wx.get("curr_wind_spd"), wx.get("curr_wind_dir"))
