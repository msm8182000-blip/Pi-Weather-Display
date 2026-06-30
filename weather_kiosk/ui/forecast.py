"""
ui/forecast.py — upcoming-days outlook (bottom-left card), native Qt.

Native translucent QLabels over the STATIC themed left card (no animation).
Day labels and temperatures are white; precip uses the mode palette's precip
accent; a faint per-mode separator sits between rows.  Shares the conditions
panel's fixed drop shadow.

Each row reads:  Day · icon · precip% · Low° [range bar] High°
The range bar places every day's low→high on ONE shared scale (the week's
coldest low to warmest high) so the days can be compared at a glance.  Today is
excluded — it's already in the current-conditions panel.
"""

from __future__ import annotations

from typing import List

from PyQt6.QtCore import Qt, QRectF
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QBrush, QLinearGradient
from PyQt6.QtWidgets import (QWidget, QLabel, QVBoxLayout, QGridLayout,
                             QGraphicsDropShadowEffect)

from .. import config
from ..state import BoardState
from ..data.weather import parse_weather
from .icons import icon_pix
from .effects import make_shadow
from . import theme

_MAX_ROWS = 6


# ── Temperature range bar ─────────────────────────────────────────────────────

class _RangeBar(QWidget):
    """A short rounded bar: this day's low→high mapped onto the week's range, with
    a warm-to-cool gradient keyed to the absolute temperature so a given degree is
    the same colour on every row."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedHeight(8)
        self.setMinimumWidth(46)
        self._wlo = self._whi = self._dlo = self._dhi = None
        self._ink = QColor(255, 255, 255)

    def set_range(self, wlo, whi, dlo, dhi):
        self._wlo, self._whi, self._dlo, self._dhi = wlo, whi, dlo, dhi
        self.update()

    def set_ink(self, c: QColor):
        self._ink = c
        self.update()

    def paintEvent(self, event):
        if None in (self._wlo, self._whi, self._dlo, self._dhi):
            return
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            W, H = self.width(), self.height()
            r = H / 2.0

            # Track
            track = QColor(self._ink); track.setAlpha(46)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(track))
            p.drawRoundedRect(QRectF(0, 0, W, H), r, r)

            span = (self._whi - self._wlo) or 1.0
            x0 = (self._dlo - self._wlo) / span * W
            x1 = (self._dhi - self._wlo) / span * W
            x0 = max(0.0, min(W, x0))
            x1 = max(x0 + H, min(W, x1))   # keep at least a rounded nub visible

            # Gradient spans the full track (cold→warm), so the visible segment
            # shows the right absolute-temperature colours.
            grad = QLinearGradient(0, 0, W, 0)
            grad.setColorAt(0.00, QColor(config.TB_COLD))
            grad.setColorAt(0.35, QColor(config.TB_COOL))
            grad.setColorAt(0.70, QColor(config.TB_WARM))
            grad.setColorAt(1.00, QColor(config.TB_HOT))
            p.setBrush(QBrush(grad))
            p.drawRoundedRect(QRectF(x0, 0, x1 - x0, H), r, r)
        finally:
            p.end()


# ── ForecastPanel ─────────────────────────────────────────────────────────────

class ForecastPanel(QWidget):
    """Bottom-left card: upcoming-days outlook as translucent rows."""

    def __init__(self, state: BoardState, parent=None):
        super().__init__(parent)
        self._state = state
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self._text_labels: List[QLabel] = []
        self._pal = theme.DARK

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(2)

        self._status = self._label("", 10, align=Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self._status)
        self._status.hide()

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(0)
        grid.setColumnStretch(0, 3)   # day label
        grid.setColumnStretch(1, 0)   # icon (fixed width)
        grid.setColumnStretch(2, 2)   # precip
        grid.setColumnStretch(3, 0)   # low temp
        grid.setColumnStretch(4, 0)   # range bar
        grid.setColumnStretch(5, 0)   # high temp
        grid.setColumnMinimumWidth(1, 42)
        grid.setColumnMinimumWidth(4, 56)
        vL = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        vR = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
        vC = Qt.AlignmentFlag.AlignCenter
        self._r_day, self._r_icon, self._r_prec = [], [], []
        self._r_lo, self._r_bar, self._r_hi = [], [], []
        for r in range(_MAX_ROWS):
            day = self._label("", 12, bold=True, align=vL)
            ic  = QLabel()
            ic.setFixedSize(44, 44)
            ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ic.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            ic.setGraphicsEffect(make_shadow(4))
            pr  = self._label("", 10, align=vC)
            lo  = self._label("", 11, align=vR)
            bar = _RangeBar()
            hi  = self._label("", 12, bold=True, align=vL)
            grid.addWidget(day, r, 0, vL)
            grid.addWidget(ic,  r, 1, vC)
            grid.addWidget(pr,  r, 2, vC)
            grid.addWidget(lo,  r, 3, vR)
            grid.addWidget(bar, r, 4, vC)
            grid.addWidget(hi,  r, 5, vL)
            self._r_day.append(day);  self._r_icon.append(ic)
            self._r_prec.append(pr);  self._r_lo.append(lo)
            self._r_bar.append(bar);  self._r_hi.append(hi)
        root.addLayout(grid, stretch=1)

        state.weather_updated.connect(self._on_weather)
        self._on_weather()

    # ── Label factory ─────────────────────────────────────────────────────────

    def _label(self, text, size, bold=False,
               align=Qt.AlignmentFlag.AlignCenter) -> QLabel:
        lbl = QLabel(text)
        f = QFont(config.FONT_FAMILY)
        f.setPointSizeF(size)
        f.setBold(bold)
        lbl.setFont(f)
        lbl.setAlignment(align)
        lbl.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        lbl.setGraphicsEffect(make_shadow(min(5.0, max(2.5, size * 0.28))))
        self._text_labels.append(lbl)
        return lbl

    def _set_row_visible(self, r: int, visible: bool):
        for w in (self._r_day[r], self._r_icon[r], self._r_prec[r],
                  self._r_lo[r], self._r_bar[r], self._r_hi[r]):
            w.setVisible(visible)

    # ── Data ──────────────────────────────────────────────────────────────────

    def _on_weather(self):
        weather, location, wx_error = self._state.snapshot_weather()

        if weather is None or wx_error:
            for r in range(_MAX_ROWS):
                self._set_row_visible(r, False)
            self._status.setText(wx_error[:40] if wx_error else "Loading forecast…")
            self._status.show()
            self._apply_mode_colors()
            return

        wx   = parse_weather(weather)
        days = wx.get("days", [])
        self._status.hide()

        vis = days[:_MAX_ROWS]
        los = [d["lo"] for d in vis if d.get("lo") is not None]
        his = [d["hi"] for d in vis if d.get("hi") is not None]
        week_lo = min(los) if los else None
        week_hi = max(his) if his else None

        for r in range(_MAX_ROWS):
            if r < len(vis):
                d = vis[r]
                self._r_day[r].setText(d["label"])
                pm = icon_pix(d["code"], 1, 40)
                self._r_icon[r].setPixmap(pm)
                pp = d.get("precip_prob")
                self._r_prec[r].setText(f"{pp}%" if pp else "")
                hi, lo = d.get("hi"), d.get("lo")
                self._r_hi[r].setText(f"{hi:.0f}°" if hi is not None else "–")
                self._r_lo[r].setText(f"{lo:.0f}°" if lo is not None else "–")
                if (week_lo is not None and week_hi is not None
                        and hi is not None and lo is not None):
                    self._r_bar[r].set_range(week_lo, week_hi, lo, hi)
                    self._r_bar[r].show()
                else:
                    self._r_bar[r].hide()
                self._set_row_visible(r, True)
            else:
                self._set_row_visible(r, False)

        self._apply_mode_colors()

    # ── Mode (day / dark) ───────────────────────────────────────────────────────

    def set_mode(self, mode: str):
        self._pal = theme.palette(mode)
        self._apply_mode_colors()

    def _apply_mode_colors(self):
        # Day/temp labels are white; precip uses the palette accent; the range-bar
        # track borrows the white ink so it blends.  Then repaint the separators.
        pal = self._pal
        day = (pal is theme.DAY)
        text_fg = pal.text
        precip_fg = pal.precip
        for lbl in self._text_labels:
            fg = precip_fg if lbl in self._r_prec else text_fg
            lbl.setStyleSheet(
                f"color: rgba({fg.red()},{fg.green()},{fg.blue()},{fg.alpha()});"
                f"background: transparent;")
        for bar in self._r_bar:
            bar.set_ink(text_fg)
        # Mode-aware shadow: the cyan precip blends into the bright blue day card,
        # so its drop shadow is deepened in day mode to lift it back out; the dark
        # modes keep the light, subtle shadow.
        for lbl in self._r_prec:
            eff = lbl.graphicsEffect()
            if isinstance(eff, QGraphicsDropShadowEffect):
                if day:
                    eff.setBlurRadius(6.0)
                    eff.setOffset(1.3, 1.3)
                    eff.setColor(QColor(0, 0, 0, 230))
                else:
                    eff.setBlurRadius(3.5)
                    eff.setOffset(1.0, 1.0)
                    eff.setColor(QColor(0, 0, 0, 90))
        self.update()

    # ── Row separators (faint per-mode hairlines between days) ────────────────

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(QColor(self._pal.row_sep))
            pen.setWidthF(1.0)
            p.setPen(pen)
            x0, x1 = 16, self.width() - 16
            prev_vis = False
            for r in range(_MAX_ROWS):
                ic = self._r_icon[r]
                if ic.isVisible():
                    if prev_vis:
                        y = ic.geometry().top() - 1
                        p.drawLine(x0, y, x1, y)
                    prev_vis = True
        finally:
            p.end()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_mode_colors()
