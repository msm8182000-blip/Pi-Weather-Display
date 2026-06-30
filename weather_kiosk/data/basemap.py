"""
data/basemap.py — satellite basemap, stitched once and cached to disk.

We fetch the tiles covering the current extent (CARTO Dark Matter by default;
Mapbox satellite or ESRI dark via config.BASEMAP_SOURCE), stitch them into one
Web Mercator canvas, crop to exactly [LON_W,LON_E]×[LAT_S,LAT_N] (via
geo.crop_box), and write a PNG keyed by source+zoom+extent.  Revisiting an extent
reads its cached PNG — no network.  Source + zoom + tile size come from _source().

The cropped image represents the same geographic rectangle as the radar frames,
so the map panel overlays them with zero reprojection.
"""

import hashlib
import os
import traceback
import urllib.request

import numpy as np

from .. import config
from .. import geo
from . import tiles
from ..state import BoardState


def _cache_path(url_tmpl: str, zoom: int) -> str:
    # Cache the RAW stitched tiles, keyed by a hash of the tile URL (+ zoom +
    # extent), so it auto-invalidates when the tile SOURCE changes (ESRI dark →
    # Mapbox satellite, a different Mapbox style, or a new token).  The dark
    # satellite post-process is applied fresh at load, so re-tuning the look never
    # needs a re-fetch.  The URL (which for Mapbox embeds the token) is hashed, so
    # no secret reaches the filename.
    tag = hashlib.md5(url_tmpl.encode("utf-8")).hexdigest()[:6]
    name = (f"basemap_dark_raw_{tag}_z{zoom}"
            f"_{config.LON_W}_{config.LON_E}_{config.LAT_S}_{config.LAT_N}.png")
    return os.path.join(config.BASEMAP_CACHE_DIR, name)


def _style_satellite_dark(arr):
    """Darken + desaturate bright true-colour satellite imagery into the dark
    'night satellite' look the design calls for, deepening the ocean further so
    radar echoes (green/yellow/red) read clearly over it.  Returns a new RGBA
    ndarray; at neutral config (1.0 / 1.0 / 0.0) it is effectively a no-op.
    """
    a = arr.copy()
    rgb = a[:, :, :3].astype(np.float32)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]   # views = original colour
    lum = (0.299 * r + 0.587 * g + 0.114 * b)[..., None]
    water = (b > r + 5)[..., None]                        # blue-led = water (true colour)
    rgb = lum + (rgb - lum) * config.SAT_DARK_SATURATION  # desaturate
    rgb *= config.SAT_DARK_BRIGHTNESS                      # darken
    boost = config.SAT_DARK_OCEAN_BOOST
    if boost > 0:
        rgb = np.where(water, rgb * (1.0 - boost), rgb)   # deepen the sea
    a[:, :, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    return a


def _stitch_and_crop(url_tmpl: str, zoom: int, tile_px: int):
    """Fetch tiles for the extent, stitch, crop to the extent box. -> ndarray."""
    img = tiles.stitch_extent(
        lambda tx, ty: url_tmpl.format(z=zoom, x=tx, y=ty), zoom, tile_px)
    if img is None:
        # Total failure — surface the first tile's error (e.g. HTTP 401 from a
        # bad/missing Mapbox token) instead of a silent "unavailable".  The
        # exception text carries no URL, so the token never reaches the log.
        tx0, _, ty0, _ = geo.tile_range(zoom)
        try:
            req = urllib.request.Request(
                url_tmpl.format(z=zoom, x=tx0, y=ty0),
                headers={"User-Agent": config.USER_AGENT})
            urllib.request.urlopen(req, timeout=15, context=config.SSL_CTX)
        except Exception as exc:
            print(f"[basemap] tile fetch failed: {exc}")
        return None
    return img.copy()


def _source():
    """Resolve the basemap tile source from config.BASEMAP_SOURCE.

    Returns (url_tmpl, zoom, tile_px, post): url_tmpl has {z}/{x}/{y} slots for
    str.format; post is an optional ndarray->ndarray colour pass applied at LOAD
    (None = raw tiles, used for the already-dark vector basemaps).  zoom scales
    with the extent (geo.zoom_for_width) so zooming in fetches sharper tiles.
    Every theme (day / night / rain) shares this one dark basemap.
    """
    src = getattr(config, "BASEMAP_SOURCE", "carto_dark")

    if src == "mapbox_sat" and config.MAPBOX_TOKEN:
        url = (f"https://api.mapbox.com/styles/v1/{config.MAPBOX_STYLE}"
               f"/tiles/{config.MAPBOX_TILE_PX}/{{z}}/{{x}}/{{y}}"
               f"?access_token={config.MAPBOX_TOKEN}")
        zoom = geo.zoom_for_width(config.MAPBOX_ZOOM)
        return url, zoom, config.MAPBOX_TILE_PX, _style_satellite_dark

    if src == "esri_dark":
        zoom = geo.zoom_for_width(config.BASEMAP_ZOOM)
        return config.ESRI_DARK_URL, zoom, config.BASEMAP_TILE_PX, None

    # Default: CARTO Dark Matter (keyless, already dark -> no post-process).
    # Also the safe fallback when mapbox_sat is selected but no token is set.
    zoom = geo.zoom_for_width(config.CARTO_ZOOM)
    return config.CARTO_DARK_URL, zoom, config.CARTO_TILE_PX, None


def load_basemap():
    """Return the extent basemap as an RGBA ndarray.

    The RAW stitched tiles are read from (or written to) the disk cache; the dark
    satellite post-process is then applied fresh, so the look can be re-tuned
    without re-fetching.  Returns None only if cache+network both fail.
    """
    try:
        from PIL import Image as _PILImage
    except ImportError:
        return None

    url_tmpl, zoom, tile_px, post = _source()
    path = _cache_path(url_tmpl, zoom)
    raw = None
    if os.path.exists(path):
        try:
            raw = np.array(_PILImage.open(path).convert("RGBA"), dtype=np.uint8)
        except Exception:
            raw = None   # corrupt cache -> refetch

    if raw is None:
        raw = _stitch_and_crop(url_tmpl, zoom, tile_px)
        if raw is None:
            return None
        try:
            os.makedirs(config.BASEMAP_CACHE_DIR, exist_ok=True)
            _PILImage.fromarray(raw).save(path)
            print(f"[basemap] cached raw {raw.shape[1]}x{raw.shape[0]} -> {path}")
        except Exception as exc:
            print(f"[basemap] cache write failed: {exc}")

    return post(raw) if post is not None else raw


def basemap_loop(state: BoardState):
    """Load the basemap for the active extent and publish it.

    Loads once at startup, then re-stitches whenever the user recenters the map
    (each extent is cached to its own PNG, keyed by bounds, so revisiting a
    location is instant).  Sleeps between events; never exits.
    """
    last_epoch = -1
    while True:
        try:
            epoch = state.snapshot_location()[3]
            if epoch != last_epoch:
                last_epoch = epoch
                img = load_basemap()
                if img is not None:
                    state.set_basemap(img)
                    print(f"[basemap] ready {img.shape[1]}x{img.shape[0]}")
                else:
                    print("[basemap] unavailable (no cache, fetch failed)")
        except Exception:
            print("[basemap] crash:\n" + traceback.format_exc())
        state.wait_location_change(last_epoch, 3600)
