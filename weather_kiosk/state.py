"""
state.py — Thread-safe shared application state with Qt signals.

All data threads write here via lock-protected methods.
The UI reads via snapshot methods and reacts to Qt signals.
"""

import time
import threading
from datetime import datetime, timezone

from PyQt6.QtCore import QObject, pyqtSignal

from . import config
from . import geo
from . import settings


class BoardState(QObject):
    """Central state store.  Data threads mutate; UI slots subscribe via signals."""

    nhc_updated       = pyqtSignal()   # NHC areas / points / tracks changed
    weather_updated   = pyqtSignal()   # current conditions / forecast changed
    radar_updated     = pyqtSignal()   # full radar history loaded OR new frame appended
    lightning_updated = pyqtSignal()   # new strike added
    basemap_updated   = pyqtSignal()   # static basemap image loaded
    alerts_updated    = pyqtSignal()   # NWS/NHC alert ticker items changed
    location_updated  = pyqtSignal()   # active location (lat/lon/city/extent) changed

    def __init__(self, parent=None):
        super().__init__(parent)
        self.lock = threading.Lock()

        # Active location.  Starts at the configured default (Cape Canaveral);
        # set_location() recenters the map and bumps location_epoch so the data
        # threads refetch.  Guarded by its own condition so a thread can block
        # until the location changes (see wait_location_change).
        self._loc_cond     = threading.Condition(threading.Lock())
        self.active_lat    = config.WX_LAT
        self.active_lon    = config.WX_LON
        self.active_city   = config.WX_CITY
        self.map_span      = config.MAP_SPAN_DEG
        self.location_epoch = 0

        # Restore the last-saved area (set_location/zoom persist it).  Applied to
        # the geo extent here, before the data threads start, so the kiosk opens
        # on the saved location instead of the Cape Canaveral default.  No file =
        # keep the default (the original fixed Atlantic extent stays untouched).
        saved = settings.load()
        if saved:
            self.active_lat  = saved["lat"]
            self.active_lon  = saved["lon"]
            self.active_city = saved["city"] or self.active_city
            self.map_span    = saved["span"]
            geo.set_extent(*geo.extent_for(self.active_lat, self.active_lon,
                                           self.map_span))
            print(f"[settings] restored area: {self.active_city} "
                  f"(span {self.map_span:.1f}°)")

        # NHC
        self.nhc_data       = {"areas": [], "points": [], "tracks": []}
        self.nhc_status     = "Loading NHC data..."
        self.nhc_updated_at = None
        self.nhc_error      = None

        # Weather
        self.weather  = None
        self.location = None
        self.wx_error = None

        # Basemap (static RGBA ndarray for the extent, set once at startup).
        # Every theme shares the one dark satellite basemap.
        self.basemap = None

        # Alert ticker — each item: {"text": str, "severe": bool, "source": str}
        self.alerts          = []
        self.alerts_error    = None
        self.alerts_updated_at = None

        # Radar ring buffer — each entry: (int unix_ts, uint8 RGBA ndarray H x W x 4)
        self.radar_frames     = []
        self._radar_last_time = 0
        self.radar_error      = None

        # Lightning strikes — each entry: (float unix_ts, float lat, float lon)
        self.lightning_strikes   = []
        self.lightning_error     = None
        self.lightning_last_recv = 0.0
        self.lightning_conn_log  = []   # last 20 connection attempts

        # Protocol diagnostics (GIL-safe ints, no lock needed for reads)
        self.lightning_msgs_total    = 0
        self.lightning_msgs_decoded  = 0
        self.lightning_msgs_accepted = 0
        self.lightning_raw_sample    = None
        self.lightning_decode_errors = []

    # ── NHC ───────────────────────────────────────────────────────────────────

    def update_nhc(self, data: dict, status: str):
        with self.lock:
            self.nhc_data       = data
            self.nhc_status     = status
            self.nhc_updated_at = datetime.now(timezone.utc)
            self.nhc_error      = None
        self.nhc_updated.emit()

    def fail_nhc(self, msg: str):
        with self.lock:
            self.nhc_error = msg
        self.nhc_updated.emit()

    def snapshot_nhc(self):
        """Return a copy safe to read outside the lock."""
        with self.lock:
            return (
                {k: list(v) for k, v in self.nhc_data.items()},
                self.nhc_status,
                self.nhc_updated_at,
                self.nhc_error,
            )

    # ── Weather ───────────────────────────────────────────────────────────────

    def update_weather(self, weather: dict, city: str):
        with self.lock:
            self.weather  = weather
            self.location = city
            self.wx_error = None
        self.weather_updated.emit()

    def fail_weather(self, msg: str):
        with self.lock:
            self.wx_error = msg
        self.weather_updated.emit()

    def snapshot_weather(self):
        with self.lock:
            return self.weather, self.location, self.wx_error

    # ── Location ──────────────────────────────────────────────────────────────

    def _apply_area(self, lat: float, lon: float, city: str, span: float):
        """Recompute the extent for (lat, lon, span), publish it, persist it.

        Shared by set_location (new place) and adjust_zoom (same place, new
        span): recomputes geo.set_extent (which also writes the bounds back to
        config), updates active state, bumps the epoch to wake the data threads,
        saves to disk, and emits location_updated for the UI repaint.
        """
        geo.set_extent(*geo.extent_for(lat, lon, span))
        with self._loc_cond:
            self.active_lat   = lat
            self.active_lon   = lon
            self.active_city  = city
            self.map_span     = span
            self.location_epoch += 1
            self._loc_cond.notify_all()
        settings.save(lat, lon, city, span)
        self.location_updated.emit()

    def set_location(self, lat: float, lon: float, city: str):
        """Recenter the map on (lat, lon) at the current zoom and refetch."""
        self._apply_area(lat, lon, city, self.map_span)

    def adjust_zoom(self, factor: float):
        """Zoom the current location in/out by `factor` on the span (clamped).

        factor < 1 zooms in (narrower span); factor > 1 zooms out.  Recenters on
        the current active location.  No-op once a clamp limit is reached.
        """
        new_span = max(config.MAP_SPAN_MIN,
                       min(config.MAP_SPAN_MAX, self.map_span * factor))
        if abs(new_span - self.map_span) < 1e-6:
            return
        self._apply_area(self.active_lat, self.active_lon,
                         self.active_city, new_span)
        print(f"[zoom] span -> {new_span:.1f}°")

    def snapshot_location(self):
        """Return (lat, lon, city, epoch) — safe to read from any thread."""
        with self._loc_cond:
            return (self.active_lat, self.active_lon,
                    self.active_city, self.location_epoch)

    def wait_location_change(self, last_epoch: int, timeout: float):
        """Block up to `timeout` s, waking early if the location epoch advanced.

        Data loops call this in place of time.sleep() so a periodic refresh still
        happens on the timeout, but a user search takes effect immediately.
        """
        with self._loc_cond:
            if self.location_epoch == last_epoch:
                self._loc_cond.wait(timeout)

    # ── Alerts ────────────────────────────────────────────────────────────────

    def update_alerts(self, items: list):
        with self.lock:
            self.alerts           = list(items)
            self.alerts_error     = None
            self.alerts_updated_at = datetime.now(timezone.utc)
        self.alerts_updated.emit()

    def fail_alerts(self, msg: str):
        with self.lock:
            self.alerts_error = msg
        self.alerts_updated.emit()

    def snapshot_alerts(self):
        with self.lock:
            return [dict(a) for a in self.alerts], self.alerts_error

    # ── Basemap ───────────────────────────────────────────────────────────────

    def set_basemap(self, img):
        with self.lock:
            self.basemap = img
        self.basemap_updated.emit()

    def snapshot_basemap(self):
        with self.lock:
            return self.basemap

    # ── Radar ─────────────────────────────────────────────────────────────────

    def update_radar_frames(self, frames: list):
        """Replace ring buffer with a freshly loaded history list."""
        with self.lock:
            self.radar_frames = list(frames[-config.RADAR_ANIM_FRAMES:])
            self.radar_error  = None
            if self.radar_frames:
                self._radar_last_time = self.radar_frames[-1][0]
        self.radar_updated.emit()

    def add_radar_frame(self, ts: int, img):
        """Append one new frame to the ring buffer."""
        with self.lock:
            self.radar_frames.append((ts, img))
            if len(self.radar_frames) > config.RADAR_ANIM_FRAMES:
                self.radar_frames.pop(0)
            self._radar_last_time = ts
            self.radar_error      = None
        self.radar_updated.emit()

    def fail_radar(self, msg: str):
        with self.lock:
            self.radar_error = msg
        self.radar_updated.emit()

    def get_radar_last_time(self) -> int:
        with self.lock:
            return self._radar_last_time

    def snapshot_radar_frames(self):
        """All radar frames (ts, RGBA ndarray) + error, for client-side playback.

        The map panel converts these to QImages once and runs its own smooth
        cross-faded playback over the whole ordered list.
        """
        with self.lock:
            return list(self.radar_frames), self.radar_error

    # ── Lightning ─────────────────────────────────────────────────────────────

    def add_strike(self, ts: float, lat: float, lon: float):
        with self.lock:
            self.lightning_strikes.append((ts, lat, lon))
            if len(self.lightning_strikes) > config.LIGHTNING_MAX:
                del self.lightning_strikes[:-config.LIGHTNING_MAX]
        self.lightning_updated.emit()

    def fail_lightning(self, msg: str):
        with self.lock:
            self.lightning_error = msg
        self.lightning_updated.emit()

    def log_lightning_conn(self, url: str, ok: bool, error=None):
        with self.lock:
            self.lightning_conn_log.append(
                {"ts": time.time(), "url": url, "ok": ok, "error": error}
            )
            if len(self.lightning_conn_log) > 20:
                del self.lightning_conn_log[:-20]

    def snapshot_strikes(self):
        with self.lock:
            return list(self._pruned_strikes())

    # ── Internals ─────────────────────────────────────────────────────────────

    def _pruned_strikes(self):
        """Remove and return strikes older than LIGHTNING_MAX_AGE. Call under lock."""
        cutoff = time.time() - config.LIGHTNING_MAX_AGE
        self.lightning_strikes = [
            (ts, la, lo) for ts, la, lo in self.lightning_strikes if ts >= cutoff
        ]
        return self.lightning_strikes
