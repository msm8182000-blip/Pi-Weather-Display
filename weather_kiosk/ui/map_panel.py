"""
ui/map_panel.py — Atlantic basin map, composited as stacked Qt layers.

This is the host-website model (RainViewer / MapLibre) done natively in Qt:

  • Everything is Web Mercator, so layers align pixel-for-pixel with no
    per-frame reprojection (see geo.py).
  • The basemap is a static image drawn once per paint.
  • Radar is a per-frame image drawn on top.
  • NHC overlays and lightning are vector/point layers drawn with one shared
    lon/lat -> pixel transform.

A single QPainter paintEvent composites all layers; Qt scales the images to the
panel size on the GPU/raster fast path.  No matplotlib, no cartopy, no blitting.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone

import numpy as np

from PyQt6.QtCore import Qt, QTimer, QRectF, QPointF
from PyQt6.QtGui import (QPainter, QImage, QColor, QPen, QBrush, QFont,
                         QFontMetricsF, QPainterPath, QPolygonF)
from PyQt6.QtWidgets import QWidget

try:
    from PIL import Image as _PILImage
    _HAS_PIL = True
except ImportError:
    _HAS_PIL = False

from .. import config
from .. import geo
from ..state import BoardState
from ..data import nhc as nhc_mod
from .rounded import max_radius
from . import glass
from . import theme


# ── NHC symbol images (loaded once as RGBA ndarrays -> QImage) ─────────────────

def _load_nhc_symbols() -> dict:
    out = {}
    if not _HAS_PIL:
        print("[symbols] Pillow not installed -- NHC symbol images unavailable")
        return out
    for key, fname in config.NHC_SYMBOL_FILES.items():
        path = os.path.join(config.NHC_SYMBOL_DIR, fname)
        if not os.path.exists(path):
            print(f"[symbols] not found: {fname}")
            continue
        try:
            arr = np.array(_PILImage.open(path).convert("RGBA"), dtype=np.uint8)
            white = (arr[:, :, 0] > 235) & (arr[:, :, 1] > 235) & (arr[:, :, 2] > 235)
            arr[white, 3] = 0
            arr = np.ascontiguousarray(arr)
            h, w = arr.shape[:2]
            qimg = QImage(arr.data, w, h, 4 * w, QImage.Format.Format_RGBA8888)
            out[key] = (qimg, arr)   # keep arr alive (QImage does not copy)
            print(f"[symbols] loaded {fname}")
        except Exception as exc:
            print(f"[symbols] load failed {fname}: {exc}")
    return out


_NHC_SYMBOLS: dict = _load_nhc_symbols()


def _qimage_from_rgba(arr):
    """Build a QImage that views an RGBA uint8 ndarray (no copy).  Returns
    (qimage, arr) — keep arr referenced for the QImage's lifetime."""
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, 4 * w, QImage.Format.Format_RGBA8888), arr


# ── MapPanel widget ───────────────────────────────────────────────────────────

class MapPanel(QWidget):

    def __init__(self, state: BoardState, parent=None):
        super().__init__(parent)
        self._state = state
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(200, 150)

        # Basemap as (QImage, kept-alive ndarray) — one dark satellite base shared
        # by every theme.  `_fig_bg` is the mode's window surround, shown in the
        # rounded corners / behind the full-bleed map before it paints.
        self._basemap = None
        self._fig_bg  = QColor(config.FIG_BG)
        # Full-bleed: the map fills the whole window (no rounded corners, no glass
        # rim, no bottom-left alert badge — the floating card covers that corner).
        self._fullbleed = getattr(config, "FULLBLEED_MAP", False)
        # Radar playback: a list of (ts, QImage, arr) plus a continuous float
        # position.  Consecutive frames are cross-faded for fluid motion.
        self._radar_imgs: list = []
        self._radar_error = None
        self._radar_pos   = 0.0
        self._radar_last  = time.monotonic()

        # Pick up any basemaps already loaded from the disk cache
        self._on_basemap()
        # Pick up any radar frames already loaded
        self._on_radar()

        # Signals: basemap ready, NHC data changed, radar frames changed -> repaint
        state.basemap_updated.connect(self._on_basemap)
        state.nhc_updated.connect(self.update)
        state.radar_updated.connect(self._on_radar)
        # Recenter: the extent (basemap/radar/overlays) has moved — repaint.
        state.location_updated.connect(self.update)
        state.alerts_updated.connect(self.update)

        # Paint timer drives playback + repaint at RADAR_RENDER_FPS.
        fps = max(5, int(getattr(config, "RADAR_RENDER_FPS", 20)))
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(max(10, 1000 // fps))
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ── Layer updates ────────────────────────────────────────────────────────

    def _on_basemap(self):
        # Always swap to the latest basemap: this fires both at startup (cached
        # base) AND whenever the user recenters and basemap_loop re-stitches a new
        # extent.  (The old `is None` guard ignored every basemap after the first,
        # which left the map frozen on the startup extent after a search.)
        bm = self._state.snapshot_basemap()
        if bm is not None:
            self._basemap = _qimage_from_rgba(bm)   # (QImage, arr) kept alive
            self.update()

    def set_mode(self, mode: str):
        """Follow the active theme's window-surround colour (shown in the rounded
        corners / behind the full-bleed map before it paints).  The basemap itself
        is the same dark satellite in every mode."""
        self._fig_bg = QColor(theme.palette(mode).fig_bg)
        self.update()

    def _on_radar(self):
        """Rebuild the QImage list whenever the frame buffer changes."""
        frames, err = self._state.snapshot_radar_frames()
        self._radar_error = err
        imgs = []
        for ts, arr in frames:
            qimg, a = _qimage_from_rgba(arr)
            imgs.append((ts, qimg, a))
        self._radar_imgs = imgs
        n = len(imgs)
        if n == 0:
            self._radar_pos = 0.0
        elif self._radar_pos >= n:
            self._radar_pos = float(n - 1)
        self.update()

    def _tick(self):
        # Advance the continuous playback position by real elapsed time.
        now = time.monotonic()
        dt_ms = (now - self._radar_last) * 1000.0
        self._radar_last = now
        n = len(self._radar_imgs)
        if n > 0:
            dwell = max(50.0, float(config.RADAR_FRAME_DWELL))
            self._radar_pos = (self._radar_pos + dt_ms / dwell) % n
        self.update()

    # ── Projection helper ──────────────────────────────────────────────────────

    def _pt(self, lon, lat, w, h) -> QPointF:
        fx, fy = geo.lonlat_to_frac(lon, lat)
        return QPointF(fx * w, fy * h)

    def _in_view(self, lon, lat) -> bool:
        """True if lon/lat falls inside the visible map extent (0..1 fraction).

        Used to suppress NHC symbols/labels whose system location is off the map
        — an outlook polygon may clip into our area while its centre is out of
        view, and that case should not draw a (mis)placed label."""
        fx, fy = geo.lonlat_to_frac(lon, lat)
        return 0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0

    # ── Paint ──────────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            w, h = self.width(), self.height()
            rect = QRectF(0, 0, w, h)

            # Paint the whole widget first, UNCLIPPED, so the rounded-off corners
            # show the window background instead of an un-cleared (black) buffer.
            # (WA_OpaquePaintEvent means Qt won't clear them for us.)  This is the
            # map's equivalent of the setMask() cut used on the other panels.  The
            # fill is the active mode's window surround so the corners blend in.
            p.fillRect(rect, self._fig_bg)

            # Rounded-card clip — radius is "as round as geometry allows"
            # (min(w,h)/2 * CARD_RADIUS_FRAC), matching the other panels. The
            # antialiased path gives a smoother curve than the 1-bit mask.
            # Full-bleed mode skips it: the map reaches the window edges square.
            if not self._fullbleed:
                r = max_radius(w, h)
                clip = QPainterPath()
                clip.addRoundedRect(rect, r, r)
                p.setClipPath(clip)

            # Basemap layer (the one dark satellite base, shared by every theme).
            if self._basemap is not None:
                p.drawImage(rect, self._basemap[0])
            else:
                self._draw_centered_text(p, w / 2, h / 2, "Loading map…",
                                         QColor(config.COL_TEXT_DK), 12)

            # Radar layer (cross-faded between frames for fluid motion)
            if config.ENABLE_RADAR and self._radar_imgs:
                self._draw_radar(p, rect)

            # NHC overlays
            if config.ENABLE_NHC_TRACKER:
                try:
                    self._draw_nhc(p, w, h)
                except Exception as exc:
                    print(f"[map] NHC draw error: {exc}")

            # Lightning
            if config.ENABLE_LIGHTNING:
                self._draw_lightning(p, w, h)

            # Home location marker
            if config.ENABLE_HOME_MARKER:
                self._draw_home_marker(p, w, h)

            # Glass material on top (tint + rim), matching the left card.
            # Drawn last and still inside the rounded clip so the rim follows the
            # card corners exactly (same max_radius the clip uses).  Full-bleed map
            # is the background, so it gets no glass — the glass lives on the
            # floating left card instead (Phase 3).
            if getattr(config, "GLASS_PANELS", False) and not self._fullbleed:
                glass.paint_overlay(p, w, h)

            # Active-alert count badge (bottom-left).  Suppressed in full-bleed,
            # where the left card occupies that corner and the ticker shows alerts.
            if not self._fullbleed:
                self._draw_alert_overlay(p, w, h)
        finally:
            p.end()

    # ── Radar layer (smooth cross-faded playback) ───────────────────────────────

    def _draw_radar(self, p, rect):
        n = len(self._radar_imgs)
        i = int(self._radar_pos) % n
        smooth = getattr(config, "RADAR_SMOOTH", True)
        # Cross-fade into the next frame, except while sitting on the newest
        # frame (i == n-1): holding it briefly before the loop restarts reads
        # like the short pause NWS loops take at the end.
        if smooth and n > 1 and i < n - 1:
            t = self._radar_pos - int(self._radar_pos)
            p.setOpacity(1.0 - t)
            p.drawImage(rect, self._radar_imgs[i][1])
            p.setOpacity(t)
            p.drawImage(rect, self._radar_imgs[i + 1][1])
            p.setOpacity(1.0)
        else:
            p.drawImage(rect, self._radar_imgs[i][1])

    # ── Text helper (with dark drop shadow for legibility / raised look) ───────

    def _draw_text(self, p, x, y, text, color, px,
                   bold=False, ha="center", va="center", shadow=2):
        font = QFont()
        font.setPixelSize(int(px))
        font.setBold(bold)
        p.setFont(font)
        fm = QFontMetricsF(font)
        tw = fm.horizontalAdvance(text)
        asc, desc = fm.ascent(), fm.descent()
        if   ha == "center": tx = x - tw / 2
        elif ha == "right":  tx = x - tw
        else:                tx = x
        if   va == "center": ty = y + (asc - desc) / 2
        elif va == "top":    ty = y + asc
        else:                ty = y          # bottom / baseline
        if shadow:
            # Single offset drop shadow (down-right) -> text reads as raised.
            off = max(1.0, shadow)
            p.setPen(QColor(0, 0, 0, 150))
            p.drawText(QPointF(tx + off, ty + off), text)
        p.setPen(color)
        p.drawText(QPointF(tx, ty), text)

    def _draw_centered_text(self, p, x, y, text, color, px, bold=False):
        self._draw_text(p, x, y, text, color, px, bold=bold,
                        ha="center", va="center")

    # ── NHC overlay layer ──────────────────────────────────────────────────────

    def _draw_nhc(self, p, w, h):
        data, status, updated, err = self._state.snapshot_nhc()
        if err:
            return
        areas  = data.get("areas",  [])
        points = data.get("points", [])
        tracks = data.get("tracks", [])

        sym_px = max(22, int(h * 0.055))

        systems  = nhc_mod.associate_systems(areas, points)
        dist_num = 0

        for sysrec in systems:
            pt_feat   = sysrec["point"]
            area_feat = sysrec["area"]
            ar_props  = (area_feat or {}).get("properties", {})
            pt_props  = (pt_feat or {}).get("properties", {})

            # Outlook area polygon + outline, tinted by 7-day formation chance
            if area_feat:
                pct7  = nhc_mod.prob_value(ar_props)
                pct2  = nhc_mod.prob_value_2day(ar_props)
                color = QColor(nhc_mod.prob_color(pct7 if pct7 is not None else pct2))
                geom  = area_feat.get("geometry", {})
                for ring in nhc_mod.polygon_rings(geom):
                    poly = QPolygonF([self._pt(c[0], c[1], w, h) for c in ring])
                    fillc = QColor(color); fillc.setAlpha(56)
                    p.setBrush(QBrush(fillc))
                    edge = QColor(color); edge.setAlpha(190)
                    pen = QPen(edge); pen.setWidthF(1.6)
                    p.setPen(pen)
                    p.drawPolygon(poly)

            # Classify the system.  NHC layer 2 ("Seven-Day: Current Location")
            # carries GTWO *disturbance* markers — formation-chance points, NOT
            # named cyclones — so they have no storm name / type / wind.  Only a
            # genuine named storm gets the storm symbol + name; everything else is
            # a disturbance "X" coloured by its 7-day formation chance.
            stype, wind_kt, name = (nhc_mod.classify_storm(pt_props)
                                    if pt_feat else ("", None, ""))
            is_storm = bool(name) or (stype not in ("", "UNK"))

            # Named-storm point: storm symbol + name (only if the point is in view)
            if pt_feat and is_storm:
                xy = nhc_mod.point_xy(pt_feat.get("geometry"))
                if xy and self._in_view(xy[0], xy[1]):
                    pos = self._pt(xy[0], xy[1], w, h)
                    sym = nhc_mod.storm_sym_key(stype, wind_kt)
                    if not self._draw_symbol(p, pos, sym, sym_px):
                        sc = QColor(nhc_mod.storm_color(stype, wind_kt))
                        p.setBrush(QBrush(sc)); p.setPen(Qt.PenStyle.NoPen)
                        p.drawEllipse(pos, sym_px * 0.3, sym_px * 0.3)
                    lbl = name or nhc_mod.stype_label(stype, wind_kt)
                    self._draw_text(p, pos.x(), pos.y() - sym_px * 0.7, lbl,
                                    QColor(config.COL_TEXT_LT), max(13, h * 0.024),
                                    bold=True, ha="center", va="bottom")
                continue

            # Disturbance: an "X" formation marker coloured by 7-day chance, drawn
            # at the point location when available (more accurate than the polygon
            # centroid), labelled "Disturbance N" with the chance %.
            loc = nhc_mod.point_xy(pt_feat.get("geometry")) if pt_feat else None
            if loc is None and area_feat:
                loc = nhc_mod.polygon_centroid(area_feat.get("geometry"))
            if not (loc and self._in_view(loc[0], loc[1])):
                continue

            dist_num += 1
            pct7 = nhc_mod.prob_value(pt_props)
            if pct7 is None: pct7 = nhc_mod.prob_value(ar_props)
            pct2 = nhc_mod.prob_value_2day(pt_props)
            if pct2 is None: pct2 = nhc_mod.prob_value_2day(ar_props)
            pct   = pct7 if pct7 is not None else pct2
            color = QColor(nhc_mod.prob_color(pct))
            pos   = self._pt(loc[0], loc[1], w, h)
            self._draw_symbol(p, pos, nhc_mod.dist_sym_key(pct), sym_px)
            self._draw_text(p, pos.x(), pos.y() - sym_px * 0.65,
                            f"Disturbance {dist_num}", QColor(config.COL_TEXT_LT),
                            max(13, h * 0.024), bold=True, ha="center", va="bottom")
            if pct is not None:
                self._draw_text(p, pos.x(), pos.y() + sym_px * 0.65,
                                f"{pct}%", color, max(12, h * 0.022),
                                bold=True, ha="center", va="top")

        # Storm track lines
        for feat in tracks:
            geom = feat.get("geometry", {})
            props = feat.get("properties", {})
            stype, wind_kt, _ = nhc_mod.classify_storm(props)
            color = QColor(nhc_mod.storm_color(stype, wind_kt))
            for path in nhc_mod.line_paths(geom):
                poly = QPolygonF([self._pt(c[0], c[1], w, h) for c in path])
                under = QPen(QColor(0, 0, 0, 110)); under.setWidthF(3.5)
                under.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(under); p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPolyline(poly)
                line = QPen(color); line.setWidthF(1.8)
                line.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(line)
                p.drawPolyline(poly)

    # ── Home location marker ────────────────────────────────────────────────────

    def _draw_home_marker(self, p, w, h):
        """A small 'you are here' dot + label at the active weather location."""
        lat, lon, city, _epoch = self._state.snapshot_location()
        pos = self._pt(lon, lat, w, h)
        r = max(4.0, h * 0.006)
        p.setPen(Qt.PenStyle.NoPen)
        # Soft halo so the dot reads on both dark land and bright radar.
        p.setBrush(QBrush(QColor(255, 255, 255, 55)))
        p.drawEllipse(pos, r * 2.3, r * 2.3)
        # Dark ring + bright core = a clean location pin dot.
        p.setBrush(QBrush(QColor(18, 26, 38, 235)))
        p.drawEllipse(pos, r * 1.55, r * 1.55)
        p.setBrush(QBrush(QColor(255, 255, 255, 255)))
        p.drawEllipse(pos, r, r)
        # Label above the dot.
        self._draw_text(p, pos.x(), pos.y() - r * 2.4, city,
                        QColor(config.COL_TEXT_LT), max(12, h * 0.022),
                        bold=True, ha="center", va="bottom")

    def _draw_symbol(self, p, pos: QPointF, sym_key, px) -> bool:
        entry = _NHC_SYMBOLS.get(sym_key)
        if entry is None:
            return False
        qimg = entry[0]
        target = QRectF(pos.x() - px / 2, pos.y() - px / 2, px, px)
        p.drawImage(target, qimg)
        return True

    # ── Alert-count badge (bottom-left corner of map) ──────────────────────────

    def _draw_alert_overlay(self, p: QPainter, w: int, h: int):
        items, _ = self._state.snapshot_alerts()
        real = [it for it in items
                if not (it.get("text", "").lower().startswith("no active")
                        or it.get("text", "").lower().startswith("no current"))]
        if not real:
            return

        n = len(real)
        count_txt = str(n)
        label_txt = "Active Alert" if n == 1 else "Active Alerts"

        f_num = QFont(config.FONT_FAMILY)
        f_num.setPointSizeF(22.0)
        f_num.setBold(True)
        f_lbl = QFont(config.FONT_FAMILY)
        f_lbl.setPointSizeF(10.0)

        fm_num = QFontMetricsF(f_num)
        fm_lbl = QFontMetricsF(f_lbl)

        pad_x, pad_y, gap = 12.0, 8.0, 3.0
        content_w = max(fm_num.horizontalAdvance(count_txt),
                        fm_lbl.horizontalAdvance(label_txt))
        pill_w = content_w + pad_x * 2
        pill_h = fm_num.height() + fm_lbl.height() + pad_y * 2 + gap

        margin = 16.0
        pill = QPainterPath()
        pill.addRoundedRect(QRectF(margin, h - margin - pill_h, pill_w, pill_h), 10, 10)

        p.fillPath(pill, QColor(8, 12, 24, 210))
        border = QPen(QColor(255, 255, 255, 55)); border.setWidthF(1.0)
        p.setPen(border); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(pill)

        row_x = QRectF(margin, h - margin - pill_h + pad_y, pill_w, fm_num.height())
        p.setFont(f_num)
        p.setPen(QColor(255, 75, 75, 255))
        p.drawText(row_x,
                   int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                   count_txt)

        lbl_x = QRectF(margin,
                        h - margin - pill_h + pad_y + fm_num.height() + gap,
                        pill_w, fm_lbl.height())
        p.setFont(f_lbl)
        p.setPen(QColor(255, 255, 255, 200))
        p.drawText(lbl_x,
                   int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                   label_txt)

    # ── Lightning layer ────────────────────────────────────────────────────────

    def _draw_lightning(self, p, w, h):
        strikes = self._state.snapshot_strikes()
        if not strikes:
            return
        now    = time.time()
        hold   = config.LIGHTNING_HOLD_SECS
        fade   = config.LIGHTNING_FADE_SECS
        core_r = max(1.5, h * 0.004)
        glow_r = core_r * 2.6
        p.setPen(Qt.PenStyle.NoPen)
        for ts, lat, lon in strikes:
            age = now - ts
            # Full brightness for `hold` s, then linear fade to 0 over `fade` s.
            a = 1.0 if age <= hold else 1.0 - (age - hold) / fade
            if a <= 0.03:
                continue
            pos = self._pt(lon, lat, w, h)
            # Bright amber glow + white-hot core, reads on the dark satellite base.
            p.setBrush(QBrush(QColor(255, 230, 120, int(110 * a))))
            p.drawEllipse(pos, glow_r, glow_r)
            p.setBrush(QBrush(QColor(255, 255, 235, int(255 * a))))
            p.drawEllipse(pos, core_r, core_r)
