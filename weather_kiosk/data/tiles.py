"""
data/tiles.py — shared Web Mercator tile fetch + stitch + crop.

Both the basemap (data/basemap.py) and the radar frames (data/radar.py) are built
the same way: download the XYZ tiles covering our fixed extent, stitch them into
one canvas, and crop to exactly [LON_W,LON_E]×[LAT_S,LAT_N] (via geo.crop_box) so
every layer lines up pixel-for-pixel.  That common machinery lives here; callers
supply only the per-tile URL and any colour post-process.
"""

import io
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .. import config
from .. import geo


def fetch_tile(url: str, px: int, retries: int = 2):
    """Download one tile PNG; return a uint8 RGBA ndarray (resized to px×px if
    needed) or None on failure."""
    try:
        from PIL import Image as _PILImage
    except ImportError:
        return None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
            with urllib.request.urlopen(req, timeout=15, context=config.SSL_CTX) as resp:
                data = resp.read()
            img = _PILImage.open(io.BytesIO(data)).convert("RGBA")
            if img.size != (px, px):
                from PIL.Image import Resampling
                img = img.resize((px, px), Resampling.BILINEAR)
            return np.array(img, dtype=np.uint8)
        except Exception:
            if attempt < retries:
                continue
            return None


def stitch_extent(url_for, zoom: int, tile_px: int, max_workers: int = 16):
    """Fetch the tiles covering the extent at (zoom, tile_px), stitch them, and
    crop to the extent box.

    `url_for(tx, ty)` returns the tile URL for tile column tx / row ty.  Returns
    the cropped RGBA ndarray (a view into the stitched canvas — copy it if you keep
    it), or None if every tile failed.
    """
    px = tile_px
    tx0, tx1, ty0, ty1 = geo.tile_range(zoom)
    nx, ny = tx1 - tx0, ty1 - ty0
    canvas = np.zeros((ny * px, nx * px, 4), dtype=np.uint8)

    args = [
        (url_for(tx, ty), tx - tx0, ty - ty0)
        for ty in range(ty0, ty1)
        for tx in range(tx0, tx1)
    ]

    def _dl(a):
        url, col, row = a
        return col, row, fetch_tile(url, px)

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = list(pool.map(_dl, args))

    any_ok = False
    for col, row, tile in results:
        if tile is not None:
            canvas[row * px:(row + 1) * px, col * px:(col + 1) * px] = tile
            any_ok = True
    if not any_ok:
        return None

    x0, y0, x1, y1 = geo.crop_box(zoom, px)
    x0 = max(0, x0); y0 = max(0, y0)
    x1 = min(canvas.shape[1], x1); y1 = min(canvas.shape[0], y1)
    return canvas[y0:y1, x0:x1]
