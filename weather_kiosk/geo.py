"""
geo.py — Web Mercator (EPSG:3857) projection, shared by every map layer.

This is the single source of truth for alignment.  The map panel, the radar
tiles, the ESRI basemap tiles, the NHC overlays and the lightning strikes all
project lon/lat through the functions here, so they stack pixel-for-pixel with
zero per-frame reprojection — exactly how RainViewer / MapLibre do it.

Two coordinate spaces are used:

  • Extent fraction (fx, fy) ∈ [0, 1] — position within the map's geographic
    extent box [LON_W, LON_E] × [LAT_S, LAT_N].  fx=0 is the west edge, fy=0 is
    the NORTH edge (screen-top).  This is what overlays use; it is independent of
    zoom and of the displayed widget size, so the panel just multiplies by its
    pixel width/height.

  • World pixels at a given (zoom, tile_px) — used only to compute which tiles to
    fetch and where to crop the stitched tile canvas down to the extent box.
"""

from __future__ import annotations

import math
from typing import Tuple

from . import config


# ── Core Web Mercator (normalised 0..1 over the whole world) ──────────────────

def merc_x(lon: float) -> float:
    """World X in [0,1].  Linear in longitude."""
    return (lon + 180.0) / 360.0


def merc_y(lat: float) -> float:
    """World Y in [0,1].  0 at the north pole, 1 at the south pole."""
    r = math.radians(lat)
    return (1.0 - math.log(math.tan(r) + 1.0 / math.cos(r)) / math.pi) / 2.0


# The extent's mercator bounds.  These are module globals (not constants): they
# are computed once at import from config's default extent, and recomputed by
# set_extent() whenever the user recenters the map on a new location.  Every
# overlay/tile function below reads them, so a single set_extent() call re-aligns
# the whole stack with zero changes at the call sites.
_MX_W = merc_x(config.LON_W)
_MX_E = merc_x(config.LON_E)
_MY_N = merc_y(config.LAT_N)   # smaller (top)
_MY_S = merc_y(config.LAT_S)   # larger (bottom)


# ── Inverse Mercator + runtime extent control ─────────────────────────────────

def merc_y_to_lat(y: float) -> float:
    """Inverse of merc_y: world Y in [0,1] back to latitude in degrees."""
    return math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y))))


def set_extent(lon_w: float, lon_e: float, lat_s: float, lat_n: float) -> None:
    """Recompute the mercator extent bounds AND write them back to config.

    Writing config.LON_W/LON_E/LAT_S/LAT_N keeps the modules that read those
    directly at runtime (lightning's strike filter, basemap's cache-path key)
    consistent with the projection used by every overlay here.
    """
    global _MX_W, _MX_E, _MY_N, _MY_S
    config.LON_W, config.LON_E = lon_w, lon_e
    config.LAT_S, config.LAT_N = lat_s, lat_n
    _MX_W = merc_x(lon_w)
    _MX_E = merc_x(lon_e)
    _MY_N = merc_y(lat_n)
    _MY_S = merc_y(lat_s)


def zoom_for_width(base_zoom: int, lo: int = 3, hi: int = 12) -> int:
    """Tile zoom for the current extent, scaled from `base_zoom`.

    `base_zoom` is the zoom that looked right at the reference extent width
    (config.MAP_REF_WIDTH_DEG).  Each halving of the visible width adds one zoom
    level, so a narrower (zoomed-in) extent fetches sharper tiles instead of
    upscaling the same low-zoom ones.  Clamped to [lo, hi]."""
    cur_w = (_MX_E - _MX_W) * 360.0          # merc_x is linear in longitude
    ref_w = getattr(config, "MAP_REF_WIDTH_DEG", 61.0) or 61.0
    if cur_w <= 0:
        return base_zoom
    z = base_zoom + math.log2(ref_w / cur_w)
    return max(lo, min(hi, int(round(z))))


def extent_for(lat: float, lon: float, span_deg: float = None) -> Tuple[float, float, float, float]:
    """Extent box centered on (lat, lon), `span_deg` wide in longitude.

    The height is derived from the longitude span and the window aspect ratio in
    *mercator* space, so the result is an undistorted Web-Mercator rectangle that
    fills the (16:9) map area without stretching.  Returns (lon_w, lon_e, lat_s,
    lat_n) ready to pass to set_extent().
    """
    if span_deg is None:
        span_deg = getattr(config, "MAP_SPAN_DEG", 24.0)
    aspect = config.ASPECT_W / config.ASPECT_H

    cx = merc_x(lon)
    cy = merc_y(lat)
    half_w = (span_deg / 360.0) / 2.0     # merc_x is linear in longitude
    half_h = half_w / aspect              # keep mercator pixels square

    lon_w = (cx - half_w) * 360.0 - 180.0
    lon_e = (cx + half_w) * 360.0 - 180.0
    lat_n = merc_y_to_lat(cy - half_h)    # smaller y = north = top
    lat_s = merc_y_to_lat(cy + half_h)
    return lon_w, lon_e, lat_s, lat_n


# ── Extent fraction — the transform every overlay uses ────────────────────────

def lonlat_to_frac(lon: float, lat: float) -> Tuple[float, float]:
    """Return (fx, fy) in [0,1] within the extent box.  fy=0 is the top (north)."""
    fx = (merc_x(lon) - _MX_W) / (_MX_E - _MX_W)
    fy = (merc_y(lat) - _MY_N) / (_MY_S - _MY_N)
    return fx, fy


def frac_to_px(fx: float, fy: float, w: int, h: int) -> Tuple[float, float]:
    """Map an extent fraction to pixel coordinates in a w×h widget/image."""
    return fx * w, fy * h


def lonlat_to_px(lon: float, lat: float, w: int, h: int) -> Tuple[float, float]:
    fx, fy = lonlat_to_frac(lon, lat)
    return fx * w, fy * h


# ── Tile fetch + crop geometry (per zoom / tile_px) ───────────────────────────

def world_px(zoom: int, tile_px: int) -> int:
    return (2 ** zoom) * tile_px


def extent_px_box(zoom: int, tile_px: int) -> Tuple[float, float, float, float]:
    """Extent box in world-pixel coords at this zoom: (left, top, right, bottom)."""
    n = world_px(zoom, tile_px)
    return (_MX_W * n, _MY_N * n, _MX_E * n, _MY_S * n)


def tile_range(zoom: int) -> Tuple[int, int, int, int]:
    """Tile indices covering the extent: (tx0, tx1, ty0, ty1), x1/y1 exclusive."""
    n  = 2 ** zoom
    tx0 = int(math.floor(_MX_W * n))
    tx1 = int(math.floor(_MX_E * n)) + 1
    ty0 = int(math.floor(_MY_N * n))
    ty1 = int(math.floor(_MY_S * n)) + 1
    return tx0, tx1, ty0, ty1


def crop_box(zoom: int, tile_px: int) -> Tuple[int, int, int, int]:
    """Pixel crop box inside the stitched tile canvas that equals the extent box.

    Returns (x0, y0, x1, y1) as ints, relative to the top-left of the stitched
    canvas (i.e. tile tx0/ty0 at pixel 0,0).  Cropping a stitched canvas to this
    box yields an image that represents exactly [LON_W,LON_E]×[LAT_S,LAT_N].
    """
    tx0, tx1, ty0, ty1 = tile_range(zoom)
    left, top, right, bottom = extent_px_box(zoom, tile_px)
    ox = tx0 * tile_px
    oy = ty0 * tile_px
    x0 = int(round(left   - ox))
    y0 = int(round(top    - oy))
    x1 = int(round(right  - ox))
    y1 = int(round(bottom - oy))
    return x0, y0, x1, y1
