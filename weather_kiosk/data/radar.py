"""
data/radar.py — RainViewer radar tiles, stitched and cropped to the extent.

RainViewer serves Web Mercator PNG tiles — the same projection as our ESRI
basemap.  So there is NO reprojection: we stitch the tiles covering our extent
and crop the canvas to exactly [LON_W,LON_E]×[LAT_S,LAT_N] (via geo.crop_box).
The result lines up pixel-for-pixel with the basemap and every overlay.
"""

import json
import time
import traceback
import urllib.request

import numpy as np

from .. import config
from .. import geo
from . import tiles
from ..state import BoardState


# ── Tile stitch + crop ─────────────────────────────────────────────────────────

def _prepare_frame(rgba: np.ndarray) -> np.ndarray:
    """Pre-apply RADAR_ALPHA to the alpha channel (uint8 in/out)."""
    out = rgba.copy()
    out[..., 3] = np.clip(
        out[..., 3].astype(np.float32) * config.RADAR_ALPHA, 0, 255
    ).astype(np.uint8)
    return out


def _stitch_frame(path: str):
    """Download + stitch + crop one radar timestamp to the extent. -> RGBA or None."""
    zoom = geo.zoom_for_width(config.RADAR_ZOOM, hi=10)   # RainViewer detail caps out
    px   = config.RADAR_TILE_PX
    base = (f"{config.RAINVIEWER_TILECACHE}{path}/{px}/{zoom}"
            f"/{{tx}}/{{ty}}/{config.RADAR_COLOR}/{config.RADAR_OPTIONS}.png")
    img = tiles.stitch_extent(lambda tx, ty: base.format(tx=tx, ty=ty), zoom, px)
    return None if img is None else _prepare_frame(img)


# ── Public API ─────────────────────────────────────────────────────────────────

def _get_manifest():
    req = urllib.request.Request(
        config.RAINVIEWER_MANIFEST, headers={"User-Agent": config.USER_AGENT})
    with urllib.request.urlopen(req, timeout=config.HTTP_TIMEOUT,
                                context=config.SSL_CTX) as resp:
        return json.loads(resp.read().decode())


def fetch_history(state: BoardState):
    """Download the full ring buffer of past radar frames on startup."""
    try:
        from PIL import Image  # noqa: F401 — guard before doing any work
    except ImportError:
        state.fail_radar("Pillow required for radar: pip install Pillow")
        return

    try:
        manifest = _get_manifest()
    except Exception as exc:
        state.fail_radar(f"Manifest unreachable: {exc}")
        return

    past = manifest.get("radar", {}).get("past", [])
    if not past:
        state.fail_radar("No radar frames in manifest")
        return

    frames = []
    for entry in past[-config.RADAR_ANIM_FRAMES:]:
        geoimg = _stitch_frame(entry["path"])
        if geoimg is not None:
            frames.append((entry["time"], geoimg))

    if frames:
        state.update_radar_frames(frames)
        print(f"[radar] history loaded: {len(frames)} frames")
    else:
        state.fail_radar("All radar frames failed to stitch")


def fetch_latest(state: BoardState):
    """Check manifest for a newer frame and append if found."""
    try:
        from PIL import Image  # noqa: F401
    except ImportError:
        return
    try:
        manifest = _get_manifest()
    except Exception as exc:
        print(f"[radar] manifest check failed: {exc}")
        return

    past = manifest.get("radar", {}).get("past", [])
    if not past:
        return
    newest = past[-1]
    if newest["time"] <= state.get_radar_last_time():
        print("[radar] no new frame")
        return

    geoimg = _stitch_frame(newest["path"])
    if geoimg is None:
        return
    state.add_radar_frame(newest["time"], geoimg)
    print(f"[radar] new frame appended  ts={newest['time']}")


# ── Fetch loop (runs in daemon thread) ────────────────────────────────────────

def radar_loop(state: BoardState):
    radar_next   = 0.0
    radar_loaded = False
    last_epoch   = -1
    while True:
        try:
            while True:
                epoch = state.snapshot_location()[3]
                if epoch != last_epoch:
                    was_running  = last_epoch >= 0   # not the first startup pass
                    last_epoch   = epoch
                    radar_loaded = False   # new extent -> re-stitch full history
                    radar_next   = 0.0
                    if was_running:
                        # Drop echoes stitched for the old extent so they don't
                        # sit mis-registered over the new basemap during refetch.
                        state.update_radar_frames([])
                now = time.time()
                if config.ENABLE_RADAR and now >= radar_next:
                    try:
                        if not radar_loaded:
                            fetch_history(state)
                            radar_loaded = True
                        else:
                            fetch_latest(state)
                        radar_next = now + config.RADAR_REFRESH
                    except Exception as exc:
                        print(f"[radar] ERROR: {exc}")
                        state.fail_radar(str(exc))
                        radar_next = now + 60
                state.wait_location_change(last_epoch, 30)
        except Exception as exc:
            print(f"[radar] unexpected crash -- restarting in 30 s: {exc}\n"
                  + traceback.format_exc())
            time.sleep(30)
