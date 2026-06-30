"""
ui/alert_ticker.py — conditional weather-alert strip (bottom-right, under the map).

Two visual states, driven by the same alert feed (data/alerts.py):

  • QUIET — when there are no active warnings the strip collapses to a faint,
    centred sliver (just the time + a muted "no alerts" note): present but
    visually silent, so it never competes with the map.
  • ACTIVE — when warnings exist the whole bar takes a severity colour (amber
    for watches/advisories, red for warnings/emergencies), a clock badge sits
    left, and the alert text scrolls large and bold for legibility.  All colours
    come from the active mode's Palette so the strip stays coherent with the
    current night / rain look.

Unattended — no interaction; severity is derived from the existing item data.
"""

from __future__ import annotations

from datetime import datetime
from typing import List, Tuple

from PyQt6.QtCore import Qt, QTimer, QRectF
from PyQt6.QtGui import QPainter, QColor, QFont, QFontMetricsF, QPainterPath
from PyQt6.QtWidgets import QWidget

from .. import config
from ..state import BoardState
from .rounded import apply_rounded_mask
from . import theme
from . import glass

_SEP = "      •      "


class AlertTicker(QWidget):
    """Looping marquee of NWS/NHC alert items, quiet until warnings exist."""

    def __init__(self, state: BoardState, parent=None):
        super().__init__(parent)
        self._state = state
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._pal = theme.DARK
        self._backdrop = glass.GlassBackdrop()   # blurred map behind the strip

        self._items: List[dict] = []
        self._error: str | None = None
        self._offset = 0.0
        self._tokens: List[Tuple[str, bool, float]] = []   # (text, is_sep, x)
        self._run_w = 1.0

        self._font = QFont(config.FONT_FAMILY)
        self._font.setPointSizeF(15.0)
        self._font.setBold(True)
        self._badge_font = QFont(config.FONT_FAMILY)
        self._badge_font.setPointSizeF(11.0)
        self._badge_font.setBold(True)
        self._quiet_font = QFont(config.FONT_FAMILY)
        self._quiet_font.setPointSizeF(9.0)

        state.alerts_updated.connect(self._on_alerts)
        self._on_alerts()

        self._timer = QTimer(self)
        self._timer.setInterval(int(1000 / max(1, config.ALERT_TICKER_FPS)))
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ── Data ────────────────────────────────────────────────────────────────────

    def _on_alerts(self):
        self._items, self._error = self._state.snapshot_alerts()
        self._rebuild_tokens()

    def _real_items(self) -> List[dict]:
        """Items that are genuine alerts (drop the 'no active …' placeholder)."""
        out = []
        for it in self._items:
            txt = (it.get("text") or "").lower()
            if txt.startswith("no active") or txt.startswith("no current"):
                continue
            out.append(it)
        return out

    def _severity(self) -> str:
        """One of: '' (quiet), 'advisory', 'warning', 'emergency'."""
        real = self._real_items()
        if not real and not self._error:
            return ""
        joined = " ".join((it.get("text") or "").lower() for it in real)
        if self._error:
            return "warning"
        if "emergency" in joined:
            return "emergency"
        if any(it.get("severe") for it in real) or "warning" in joined:
            return "warning"
        if any(k in joined for k in ("watch", "advisory", "statement")):
            return "advisory"
        return "warning"

    def _rebuild_tokens(self):
        fm = QFontMetricsF(self._font)
        tokens: List[Tuple[str, bool, float]] = []
        x = 0.0
        items = self._real_items()
        if not items and self._error:
            items = [{"text": self._error, "severe": True, "source": ""}]
        for it in items:
            body = it.get("text", "")
            tokens.append((body, False, x))
            x += fm.horizontalAdvance(body)
            tokens.append((_SEP, True, x))
            x += fm.horizontalAdvance(_SEP)
        self._tokens = tokens
        self._run_w = max(1.0, x)
        self._offset = 0.0
        self.update()

    # ── Animation ───────────────────────────────────────────────────────────────

    def _tick(self):
        self._offset = (self._offset
                        + config.ALERT_TICKER_SPEED / max(1, config.ALERT_TICKER_FPS))
        if self._offset >= self._run_w:
            self._offset -= self._run_w
        self.update()

    # ── Qt ──────────────────────────────────────────────────────────────────────

    def set_mode(self, mode: str):
        self._pal = theme.palette(mode)
        self.update()

    def set_glass_source(self, source):
        self._backdrop.set_source(source)

    def refresh_glass(self):
        self._backdrop.refresh(self)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        apply_rounded_mask(self)
        # Deferred backdrop re-grab (grabbing mid-resize re-enters paint + crashes).
        QTimer.singleShot(0, self.refresh_glass)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            sev = self._severity()
            if sev:
                self._paint_active(p, sev)
            else:
                self._paint_quiet(p)
        finally:
            p.end()

    # ── Quiet (no active warnings): a faint, collapsed sliver ──────────────────

    def _paint_quiet(self, p: QPainter):
        pal = self._pal
        w, h = self.width(), self.height()
        # Glass identical to the left card (shared paint_glass: blurred map + same
        # scrim + rim); a solid fill only until the backdrop is first captured.
        if not glass.paint_glass(p, w, h, pal, self._backdrop.image()):
            p.fillRect(self.rect(), QColor(pal.fig_bg))
            p.fillRect(self.rect(), QColor(pal.ticker_bg))
        clock = datetime.now().strftime("%I:%M %p").lstrip("0")
        p.setFont(self._quiet_font)
        p.setPen(QColor(pal.ticker_quiet_text))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                   f"{clock}    ·    No active weather alerts")

    # ── Active (warnings present): prominent coloured scroll ───────────────────

    def _paint_active(self, p: QPainter, sev: str):
        w, h = self.width(), self.height()
        pal = self._pal
        bar_bg = QColor(pal.ticker_watch_bg if sev == "advisory"
                        else pal.ticker_warning_bg)
        text_col = QColor(pal.ticker_active_text)
        badge_bg = bar_bg.darker(140)

        # Blurred map behind, then the (solid) warning bar over it for legibility.
        glass_on = glass.paint_backdrop(p, w, h, self._backdrop.image())
        if not glass_on:
            p.fillRect(self.rect(), QColor(pal.fig_bg))
        p.fillRect(self.rect(), bar_bg)

        fm = QFontMetricsF(self._font)

        # ── Left badge: live clock ──────────────────────────────────────────────
        p.setFont(self._badge_font)
        bfm = QFontMetricsF(self._badge_font)
        clock_txt = datetime.now().strftime("%I:%M %p").lstrip("0")
        pad = 18.0
        badge_w = bfm.horizontalAdvance("12:00 PM") + pad * 2
        p.fillRect(QRectF(0, 0, badge_w, h), badge_bg)
        p.setPen(text_col)
        p.drawText(QRectF(0, 0, badge_w, h), Qt.AlignmentFlag.AlignCenter, clock_txt)

        # ── Scrolling run (clipped to the right of the badge) ───────────────────
        track_x = badge_w
        clip = QPainterPath()
        clip.addRect(QRectF(track_x, 0, w - track_x, h))
        p.setClipPath(clip)

        p.setFont(self._font)
        sep_col = QColor(text_col); sep_col.setAlpha(150)
        start = track_x + pad - self._offset
        x = start
        guard = 0
        while x < w and guard < 1000:
            for text, is_sep, tx in self._tokens:
                p.setPen(sep_col if is_sep else text_col)
                p.drawText(QRectF(x + tx, 0, 5000, h),
                           int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                           text)
            x += self._run_w
            guard += 1

        if glass_on:                       # glass edge rim on top, matching the card
            p.setClipping(False)
            glass.paint_overlay(p, w, h)
