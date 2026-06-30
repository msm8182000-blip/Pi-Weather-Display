"""
ui/main_window.py — Root window and full-bleed layout.

  +------------------------------------------------+
  | +-----------+                                  |
  | | conditions|        map_panel                 |
  | |  + hourly |       (full-bleed)               |
  | |  + tiles  |                                  |
  | |   daily   |              +----------------+  |
  | +-----------+              |  alert ticker  |  |
  +------------------------------------------------+

The MAP fills the whole window (full-bleed).  The left card (conditions + hourly
+ tiles + daily) and the alert ticker float ON TOP as fixed-position overlays,
laid out by _Stage from config fractions (SPLIT_LEFT_FRAC width, STAGE_MARGIN
inset, TICKER_H_FRAC height) — no splitters, no gaps.

The left card has a STATIC themed background (a solid near-black navy in dark
mode, a sky-blue gradient in day mode); the conditions + daily panels sit on top
as translucent children, each colouring itself from the active mode's palette
(see ui/theme.py).  The mode is chosen automatically from the weather on every
refresh.  (Glass backdrop-blur on the card is Phase 3.)  The window stays pinned
to 16:9 (config.LOCK_ASPECT).

Controls:
  Esc quit · F / F11 fullscreen · L toggle aspect lock
  M cycle theme mode (auto → day → night → rain)
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import (QShortcut, QKeySequence, QPainter, QBrush,
                         QLinearGradient)
from PyQt6.QtWidgets import (QMainWindow, QWidget, QFrame,
                             QVBoxLayout, QHBoxLayout)

from .. import config
from ..state import BoardState
from .map_panel  import MapPanel
from .conditions_panel import ConditionsPanel
from .forecast   import ForecastPanel
from .alert_ticker import AlertTicker
from .search_overlay import SearchOverlay
from .rounded    import apply_rounded_mask
from . import theme
from . import glass
from ..data.weather import parse_weather


class _LeftCard(QWidget):
    """The whole left column: a STATIC themed background (no animation) with the
    conditions and daily panels stacked on top as translucent children, masked to
    a rounded card.

    Dark mode paints a solid near-black navy; day mode paints a vertical sky-blue
    gradient.  Nothing in here moves — `set_mode()` swaps the palette and repaints.
    """

    def __init__(self, content: QWidget, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._pal = theme.DARK          # default / base look
        self._backdrop = glass.GlassBackdrop()   # blurred map behind the card
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(content)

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
        apply_rounded_mask(self)        # rounded-card corners track size
        # Defer the backdrop re-grab: grabbing the map synchronously here (mid
        # layout/resize cascade) re-enters Qt's paint path and crashes, so do it
        # once the current event finishes.
        QTimer.singleShot(0, self.refresh_glass)

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            pal = self._pal
            # Glass (blurred map + scrim + rim), shared with the ticker via
            # glass.paint_glass.  Falls back to a solid/gradient fill until the
            # backdrop is captured (or if glass is off).
            if not glass.paint_glass(p, w, h, pal, self._backdrop.image()):
                if pal.grad_top is not None:
                    grad = QLinearGradient(0, 0, 0, h)
                    grad.setColorAt(0.0, pal.grad_top)
                    grad.setColorAt(1.0, pal.grad_bottom)
                    p.fillRect(self.rect(), QBrush(grad))
                else:
                    p.fillRect(self.rect(), pal.bg)
        finally:
            p.end()


class _Stage(QWidget):
    """Full-bleed map with the left card + alert ticker floating on top as
    fixed-position overlays (no splitters, no gaps).  The map fills the whole
    stage; the card and ticker are repositioned by config fractions on resize.
    """

    def __init__(self, map_panel: QWidget, card: QWidget, ticker: QWidget,
                 parent=None):
        super().__init__(parent)
        self._map    = map_panel
        self._card   = card
        self._ticker = ticker
        for w in (map_panel, card, ticker):
            w.setParent(self)
        card.raise_()
        ticker.raise_()

        # Glassmorphism: the card + ticker blur the map behind them.  Point each
        # at the map and recapture the blurred backdrop a few times a second (the
        # map is near-static, so this is cheap — far less than blurring per frame).
        card.set_glass_source(map_panel)
        ticker.set_glass_source(map_panel)
        self._glass_timer = QTimer(self)
        fps = max(1, getattr(config, "GLASS_BACKDROP_FPS", 4))
        self._glass_timer.setInterval(max(50, 1000 // fps))
        self._glass_timer.timeout.connect(self._refresh_glass)
        if getattr(config, "GLASS_PANELS", False):
            self._glass_timer.start()

    def _refresh_glass(self):
        self._card.refresh_glass()
        self._ticker.refresh_glass()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        W, H = self.width(), self.height()
        if W <= 0 or H <= 0:
            return
        m = config.STAGE_MARGIN
        self._map.setGeometry(0, 0, W, H)                       # full-bleed base
        # Left card: left column, inset by the margin, full height.
        cw = max(1, round(W * config.SPLIT_LEFT_FRAC) - m)
        self._card.setGeometry(m, m, cw, max(1, H - 2 * m))
        # Alert ticker: bottom strip to the right of the card.
        tx = m + cw + m
        th = max(1, round(H * config.TICKER_H_FRAC))
        tw = max(1, W - tx - m)
        self._ticker.setGeometry(tx, H - m - th, tw, th)


class MainWindow(QMainWindow):

    def __init__(self, state: BoardState):
        super().__init__()
        self._state = state
        self.setWindowTitle("Weather Kiosk v2")
        self.setStyleSheet(f"background-color: {config.FIG_BG};")

        self._aspect      = (config.ASPECT_W, config.ASPECT_H)
        self._lock_aspect = config.LOCK_ASPECT
        self._adjusting   = False   # guard: re-entrant resize from aspect lock
        self._force_mode  = None    # None = auto from weather; else a forced mode

        self.setMinimumSize(
            config.WINDOW_MIN_W,
            round(config.WINDOW_MIN_W * config.ASPECT_H / config.ASPECT_W))

        # ── Left column: one card, one static themed background ──────────────
        self._wx = ConditionsPanel(state)
        self._fc = ForecastPanel(state)

        content = QWidget()
        content.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        cv = QVBoxLayout(content)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        cv.addWidget(self._wx, stretch=74)
        cv.addWidget(self._divider())
        cv.addWidget(self._fc, stretch=26)

        self._card = _LeftCard(content)

        # ── Full-bleed stage: map fills the window, card + ticker float on top ─
        self._map    = MapPanel(state)
        self._ticker = AlertTicker(state)
        self._stage  = _Stage(self._map, self._card, self._ticker)
        self._stage.setStyleSheet(f"background-color: {config.FIG_BG};")
        self.setCentralWidget(self._stage)

        # City-search overlay (floats over everything; hidden until toggled).
        self._search = SearchOverlay(state, self)

        # Keyboard shortcuts
        QShortcut(QKeySequence("Escape"), self).activated.connect(self._on_escape)
        QShortcut(QKeySequence("F"),      self).activated.connect(self._toggle_fullscreen)
        QShortcut(QKeySequence("F11"),    self).activated.connect(self._toggle_fullscreen)
        QShortcut(QKeySequence("L"),      self).activated.connect(self._toggle_lock)
        QShortcut(QKeySequence("M"),      self).activated.connect(self._cycle_mode)
        QShortcut(QKeySequence("Ctrl+K"), self).activated.connect(self._open_search)
        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(self._open_search)
        # Zoom: hold Ctrl and tap ↑ (in) / ↓ (out).  (Qt can't bind a held
        # three-key chord like Ctrl+Z+↑, so Ctrl+arrow gives the same feel.)
        QShortcut(QKeySequence("Ctrl+Up"),   self).activated.connect(lambda: self._zoom(0.8))
        QShortcut(QKeySequence("Ctrl+Down"), self).activated.connect(lambda: self._zoom(1.25))

        # Pick the day/dark theme from the weather on every refresh.
        state.weather_updated.connect(self._sync_background)
        self._apply_mode(theme.MODE_DARK)   # default until the first weather arrives

    # ── Helpers ─────────────────────────────────────────────────────────────────

    def _divider(self) -> QWidget:
        """A faint inset rule between the hourly and daily sections of the card.

        Coloured from the active mode's palette (row_sep) in _apply_mode, so the
        one section break tracks day / night / rain like the weekly separators."""
        wrap = QWidget()
        wrap.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        hl = QHBoxLayout(wrap)
        hl.setContentsMargins(20, 8, 20, 8)
        line = QFrame()
        line.setFixedHeight(1)
        self._divider_line = line
        hl.addWidget(line)
        return wrap

    # ── Aspect-ratio lock (window) ──────────────────────────────────────────────

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if (self._lock_aspect and not self._adjusting
                and not self.isFullScreen() and not self.isMaximized()):
            aw, ah = self._aspect
            w = self.width()
            target_h = max(1, round(w * ah / aw))
            if abs(self.height() - target_h) > 1:
                self._adjusting = True
                self.resize(w, target_h)
                self._adjusting = False

    def _toggle_lock(self):
        self._lock_aspect = not self._lock_aspect
        print(f"[window] aspect lock {'ON' if self._lock_aspect else 'OFF'}")
        if self._lock_aspect and not self.isFullScreen():
            aw, ah = self._aspect
            self.resize(self.width(), round(self.width() * ah / aw))

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    # ── City search ──────────────────────────────────────────────────────────────

    def _open_search(self):
        self._search.open()

    def _zoom(self, factor: float):
        self._state.adjust_zoom(factor)

    def _on_escape(self):
        """Esc closes the search overlay if it's open; otherwise quits."""
        if self._search.isVisible():
            self._search.hide()
        else:
            self.close()

    # ── Day / dark theme sync ───────────────────────────────────────────────────

    def _apply_mode(self, mode: str):
        """Drive the whole window — left column, ticker, map, and the window
        surround (background + panel gaps) — to one mode's palette."""
        pal = theme.palette(mode)
        self._card.set_mode(mode)
        self._wx.set_mode(mode)
        self._fc.set_mode(mode)
        self._ticker.set_mode(mode)
        self._map.set_mode(mode)        # light Voyager basemap in day mode
        sep = pal.row_sep
        self._divider_line.setStyleSheet(
            f"background-color: rgba({sep.red()},{sep.green()},"
            f"{sep.blue()},{sep.alpha()}); border: none;")
        # Window surround behind the full-bleed map (only briefly visible before
        # the map paints): the mode's fig_bg, so any flash blends in.
        fig = pal.fig_bg.name()
        self.setStyleSheet(f"background-color: {fig};")
        self._stage.setStyleSheet(f"background-color: {fig};")

    def _sync_background(self):
        # A forced mode (M key) suspends automatic, weather-driven switching so it
        # won't snap back on the next refresh.
        if self._force_mode is not None:
            return
        weather, _, wx_error = self._state.snapshot_weather()
        if weather and not wx_error:
            try:
                wx = parse_weather(weather)
                mode = theme.mode_for(wx["curr_code"], bool(wx["curr_is_day"]))
                self._apply_mode(mode)
            except Exception:
                pass

    def _cycle_mode(self):
        """M key: cycle auto → day → night → rain → auto (for eyeballing modes)."""
        order = [None, theme.MODE_DAY, theme.MODE_NIGHT, theme.MODE_RAIN]
        i = order.index(self._force_mode) if self._force_mode in order else 0
        self._force_mode = order[(i + 1) % len(order)]
        if self._force_mode is None:
            print("[mode] forced override OFF — auto from weather")
            self._sync_background()
        else:
            print(f"[mode] forced → {self._force_mode}")
            self._apply_mode(self._force_mode)
