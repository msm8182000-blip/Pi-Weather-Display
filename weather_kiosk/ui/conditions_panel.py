"""
ui/conditions_panel.py — current conditions + hourly outlook, native Qt.

Top of the left card.  Built from QLabels over the STATIC themed card background
(no animation).  Every label takes its colour from the active mode's palette
(ui/theme.py): white text throughout, with the H/L and stat lines stepped down in
opacity so the hierarchy reads.  A faint fixed drop shadow keeps the white text
legible on whatever the card background is.

Layout, top to bottom, ALL LEFT-ALIGNED:
  • a location header — a map-pin glyph + city
  • the big current temperature with the live condition icon on the same line
    (no unit suffix), then "Feels like", "H · L", and a slim "Wind · UV · Precip"
    stat line
  • the compact hourly strip (ui/hourly_chart.py)
  • a row of three info tiles (ui/info_tiles.py: sun · humidity · wind)
"""

from __future__ import annotations

from typing import List, Tuple

from PyQt6.QtCore import Qt, QPointF
from PyQt6.QtGui import (QColor, QFont, QPixmap, QPainter, QBrush, QPen,
                         QPainterPath)
from PyQt6.QtWidgets import QWidget, QLabel, QVBoxLayout, QHBoxLayout

from .. import config
from ..state import BoardState
from ..data.weather import parse_weather, wind_dir
from .hourly_chart import HourlyTempChart
from .icons import icon_pix
from .effects import make_shadow
from .info_tiles import InfoTilesRow
from . import theme


# ── Map-pin glyph ──────────────────────────────────────────────────────────────

def _pin_pixmap(color: QColor, size: int = 18) -> QPixmap:
    """A small filled location pin (teardrop + hole), tinted `color`."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = h = size
        cx, cy, r = w / 2.0, h * 0.40, w * 0.34
        body = QPainterPath()
        body.addEllipse(QPointF(cx, cy), r, r)
        tail = QPainterPath()
        tail.moveTo(cx - r * 0.80, cy + r * 0.52)
        tail.lineTo(cx, h * 0.96)
        tail.lineTo(cx + r * 0.80, cy + r * 0.52)
        tail.closeSubpath()
        body = body.united(tail)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(color))
        p.drawPath(body)
        # Punch the hole.
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        p.setBrush(QBrush(QColor(0, 0, 0, 255)))
        p.drawEllipse(QPointF(cx, cy), r * 0.42, r * 0.42)
    finally:
        p.end()
    return pm


# ── ConditionsPanel ───────────────────────────────────────────────────────────

class ConditionsPanel(QWidget):

    def __init__(self, state: BoardState, parent=None):
        super().__init__(parent)
        self._state = state
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._pal = theme.DARK
        # (label, role) — role keys into the palette in _apply_mode_colors.
        self._roled: List[Tuple[QLabel, str]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)   # roomier left-panel padding
        root.setSpacing(2)

        AL = Qt.AlignmentFlag.AlignLeft

        # ── Location header: pin + city, left-aligned ──────────────────────
        self._pin = QLabel()
        self._pin.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._pin.setFixedSize(18, 20)
        self._city = self._label("", 15, "text", align=AL)
        city_row = QHBoxLayout()
        city_row.setContentsMargins(0, 0, 0, 2)
        city_row.setSpacing(7)
        city_row.addWidget(self._pin)
        city_row.addWidget(self._city)
        city_row.addStretch(1)
        root.addLayout(city_row)

        # ── Big temperature (no unit) + live condition icon on the same line ─
        self._temp = self._label("–", 52, "text", bold=True, align=AL)
        self._cond_icon = QLabel()
        self._cond_icon.setFixedSize(58, 58)
        self._cond_icon.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._cond_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        temp_row = QHBoxLayout()
        temp_row.setContentsMargins(0, 0, 0, 0)
        temp_row.setSpacing(8)
        temp_row.addWidget(self._temp)
        temp_row.addWidget(self._cond_icon)
        temp_row.addStretch(1)
        root.addLayout(temp_row)

        # ── Feels like · H/L · stat line — all left-aligned ─────────────────
        self._feels = self._label("", 18, "feels", align=AL)   # apparent temp
        self._hilo  = self._label("", 13, "sub", align=AL)      # H · L (tertiary)
        self._meta  = self._label("", 12, "sub", align=AL)      # Wind · UV · Precip
        root.addWidget(self._feels)
        root.addWidget(self._hilo)
        root.addSpacing(8)                  # header block → stat row
        root.addWidget(self._meta)

        # ── Compact hourly strip ────────────────────────────────────────────
        self._chart = HourlyTempChart()
        root.addSpacing(14)                 # stat row → hourly
        root.addWidget(self._chart)

        # ── Info tiles (sun · humidity · wind) ──────────────────────────────
        self._tiles = InfoTilesRow()
        root.addSpacing(16)                 # hourly → tiles
        root.addWidget(self._tiles)
        root.addStretch(1)                  # push the weekly outlook divider down

        state.weather_updated.connect(self._on_weather)
        self._on_weather()

    # ── Label factory ──────────────────────────────────────────────────────────

    def _label(self, text, size, role, bold=False,
               align=Qt.AlignmentFlag.AlignLeft) -> QLabel:
        lbl = QLabel(text)
        f = QFont(config.FONT_FAMILY)
        f.setPointSizeF(size)
        f.setBold(bold)
        lbl.setFont(f)
        lbl.setAlignment(align)
        lbl.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        lbl.setGraphicsEffect(make_shadow(min(5.0, max(2.5, size * 0.28))))
        self._roled.append((lbl, role))
        return lbl

    # ── Mode (night / rain) ─────────────────────────────────────────────────────

    def set_mode(self, mode: str):
        self._pal = theme.palette(mode)
        self._chart.set_mode(mode)
        self._tiles.set_mode(mode)
        self._apply_mode_colors()

    def _apply_mode_colors(self):
        pal = self._pal
        role_color = {"text": pal.text, "feels": pal.text_feels, "sub": pal.text_sub}
        for lbl, role in self._roled:
            c = role_color[role]
            lbl.setStyleSheet(
                f"color: rgba({c.red()},{c.green()},{c.blue()},{c.alpha()});"
                f"background: transparent;")
        self._pin.setPixmap(_pin_pixmap(QColor(pal.text), 18))
        self._chart.update()

    # ── Data ────────────────────────────────────────────────────────────────────

    def _on_weather(self):
        weather, location, wx_error = self._state.snapshot_weather()
        if wx_error or weather is None:
            self._city.setText(location or config.WX_CITY)
            self._temp.setText("–")
            self._cond_icon.clear()
            self._feels.setText("")
            self._hilo.setText("Weather unavailable" if wx_error else "Loading…")
            self._meta.setText("")
            self._chart.set_data([])
            self._tiles.set_data(None)
            self._apply_mode_colors()
            return

        wx = parse_weather(weather)
        self._city.setText(location or config.WX_CITY)
        t = wx["curr_temp"]
        self._temp.setText(f"{t:.0f}°" if t is not None else "–")   # no unit suffix
        # Live current-condition icon to the right of the temperature.
        code, isd = wx["curr_code"], wx["curr_is_day"]
        pm = icon_pix(code, isd, 58)
        if pm.isNull():
            self._cond_icon.clear()
        else:
            self._cond_icon.setPixmap(pm)
        fl = wx["curr_feels_like"]
        self._feels.setText(f"Feels like {fl:.0f}°" if fl is not None else "")
        hi, lo = wx["today_hi"], wx["today_lo"]
        hi_s = f"{hi:.0f}°" if hi is not None else "–"
        lo_s = f"{lo:.0f}°" if lo is not None else "–"
        self._hilo.setText(f"H: {hi_s}  ·  L: {lo_s}")

        bits = []
        ws, wd = wx["curr_wind_spd"], wx["curr_wind_dir"]
        if ws is not None:
            d = wind_dir(wd) if wd is not None else ""
            bits.append(f"Wind {d} {ws:.0f} mph".replace("  ", " ").strip())
        uv = wx["curr_uv_index"]
        if uv is not None:
            bits.append(f"UV {uv:.0f}")
        pp = wx["curr_precip_prob"]
        if pp is not None:
            bits.append(f"Precip {pp:.0f}%")
        self._meta.setText("   ·   ".join(bits))

        self._chart.set_data(wx.get("hours24", []))
        self._tiles.set_data(wx)
        self._apply_mode_colors()
