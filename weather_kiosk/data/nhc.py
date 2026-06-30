"""
data/nhc.py — NHC tropical weather data fetching and parsing.

Fetches disturbance outlook areas, named-storm point advisories, and storm
track lines from the NOAA NHC ArcGIS REST MapServer, then parses the GeoJSON
into structures the map panel can render directly.
"""

import math
import re
import time
import traceback
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from .. import config
from ..state import BoardState


# ── Fetch helpers ──────────────────────────────────────────────────────────────

def fetch_layer(layer_id: int) -> list:
    params = {
        "where": "1=1",
        "outFields": "*",
        "returnGeometry": "true",
        "outSR": "4326",
        "f": "geojson",
    }
    url = f"{config.NHC_BASE}/{layer_id}/query?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
    try:
        import json
        with urllib.request.urlopen(req, timeout=config.HTTP_TIMEOUT,
                                    context=config.SSL_CTX) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        return data.get("features", []) or []
    except Exception as exc:
        if layer_id in (config.NHC_LAYER_AREA, config.NHC_LAYER_POINT):
            print(f"  [nhc] layer {layer_id} fetch failed: {exc}")
        return []


def fetch_all() -> dict:
    """Parallel fetch of all NHC layers. Returns dict with areas/points/tracks."""
    fixed = {
        config.NHC_LAYER_AREA:  "areas",
        config.NHC_LAYER_POINT: "points",
    }
    track_ids = [b + config.NHC_TRACK_OFFSET for b in config.NHC_STORM_BASES]
    all_ids   = list(fixed) + track_ids

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = dict(zip(all_ids, pool.map(fetch_layer, all_ids)))

    out = {role: results[lid] for lid, role in fixed.items()}
    out["tracks"] = []
    for base in config.NHC_STORM_BASES:
        out["tracks"] += results.get(base + config.NHC_TRACK_OFFSET, [])
    return out


# ── Property extractors ────────────────────────────────────────────────────────

def prob_value(props: dict):
    for key in ("prob7day", "PROB7DAY", "Prob7day"):
        raw = props.get(key)
        if raw:
            m = re.search(r"\d+", str(raw))
            if m:
                return int(m.group())
    risk = str(props.get("risk7day") or props.get("RISK7DAY") or "").lower()
    return {"low": 20, "medium": 50, "high": 80}.get(risk)


def prob_value_2day(props: dict):
    for key in ("prob2day", "PROB2DAY", "Prob2day"):
        raw = props.get(key)
        if raw:
            m = re.search(r"\d+", str(raw))
            if m:
                return int(m.group())
    risk = str(props.get("risk2day") or props.get("RISK2DAY") or "").lower()
    return {"low": 20, "medium": 50, "high": 80}.get(risk)


def invest_id(props: dict):
    for key in ("stormId", "STORMID", "STORM_ID", "investId", "INVESTID",
                "systemId", "SYSTEMID", "identifier", "IDENTIFIER",
                "id", "ID", "label", "LABEL", "stormName", "STORMNAME",
                "name", "NAME"):
        val = str(props.get(key) or "").strip()
        if re.match(r"^\d{2}[A-Za-z]$", val):
            return val.upper()
    return None


def disturbance_num(props: dict):
    for key in ("num", "NUM", "number", "NUMBER", "distNum", "DISTNUM",
                "systemNumber", "SYSTEMNUMBER", "seq", "SEQ"):
        val = str(props.get(key) or "").strip()
        if val and val.isdigit():
            return val.lstrip("0") or val
    inv = invest_id(props)
    if inv:
        m = re.match(r"^(\d+)", inv)
        if m:
            return m.group(1).lstrip("0") or m.group(1)
    return None


def prob_color(pct) -> str:
    if pct is None:  return config.COL_LOW
    if pct > 60:     return config.COL_HIGH
    if pct >= 40:    return config.COL_MED
    return config.COL_LOW


# ── Geometry helpers ───────────────────────────────────────────────────────────

def polygon_rings(geom):
    if not geom:
        return
    t, coords = geom.get("type"), geom.get("coordinates", [])
    if t == "Polygon" and coords:
        yield coords[0]
    elif t == "MultiPolygon":
        for poly in coords:
            if poly:
                yield poly[0]


def polygon_centroid(geom):
    for ring in polygon_rings(geom):
        if len(ring) < 3:
            continue
        xs = [c[0] for c in ring]
        ys = [c[1] for c in ring]
        return sum(xs) / len(xs), sum(ys) / len(ys)
    return None


def point_xy(geom):
    if geom and geom.get("type") == "Point":
        c = geom.get("coordinates", [])
        if len(c) >= 2:
            return c[0], c[1]
    return None


def line_paths(geom):
    if not geom:
        return
    t, coords = geom.get("type"), geom.get("coordinates", [])
    if t == "LineString":
        yield coords
    elif t == "MultiLineString":
        for seg in coords:
            yield seg
    else:
        for path in (geom.get("paths") or []):
            if path:
                yield path


def associate_systems(areas: list, points: list) -> list:
    """Pair each disturbance point with its nearest outlook area by centroid distance."""
    available = list(range(len(areas)))
    systems   = []

    for pt_feat in points:
        xy = point_xy(pt_feat.get("geometry"))
        if not xy:
            systems.append({"point": pt_feat, "area": None})
            continue
        best_i, best_d = None, float("inf")
        for i in available:
            ctr = polygon_centroid(areas[i].get("geometry"))
            if ctr:
                d = math.hypot(xy[0] - ctr[0], xy[1] - ctr[1])
                if d < best_d:
                    best_d, best_i = d, i
        matched = None
        if best_i is not None:
            matched = areas[best_i]
            available.remove(best_i)
        systems.append({"point": pt_feat, "area": matched})

    for i in available:
        systems.append({"point": None, "area": areas[i]})

    return systems


# ── Storm classification ───────────────────────────────────────────────────────

def classify_storm(props: dict):
    """Return (stype_str, wind_kt_or_None, name_str)."""
    stype = ""
    for key in ("stormType", "STORMTYPE", "STORM_TYPE", "type", "TYPE",
                "tcType", "TCTYPE"):
        val = str(props.get(key) or "").strip().upper()
        if val and val not in ("NONE", "NULL", "0", ""):
            stype = val
            break

    wind_kt = None
    for key in ("intensity", "INTENSITY", "maxWind", "MAXWIND", "maxwind",
                "wind", "WIND", "maxSustainedWind", "MAXSUSTAINEDWIND"):
        raw = props.get(key)
        if raw is not None:
            try:
                v = int(float(str(raw)))
                if v > 0:
                    wind_kt = v
                    break
            except (ValueError, TypeError):
                pass

    name = ""
    for key in ("stormName", "STORMNAME", "STORM_NAME", "name", "NAME", "tcName"):
        val = str(props.get(key) or "").strip()
        if val and val.upper() not in ("NONE", "NULL", ""):
            name = val.title()
            break

    if not stype:
        if wind_kt is not None:
            if   wind_kt >= 137: stype = "MH"
            elif wind_kt >= 64:  stype = "HU"
            elif wind_kt >= 34:  stype = "TS"
            else:                stype = "TD"
        else:
            stype = "UNK"

    return stype, wind_kt, name


def storm_color(stype: str, wind_kt) -> str:
    s = (stype or "").upper()
    if s in ("EX", "LO", "DB", "REMNANT"): return "#888888"
    if s in ("TD", "SD"):                   return config.COL_TD
    if s in ("TS", "SS", "PTC"):            return config.COL_TS
    if s in ("HU", "MH"):
        if wind_kt is None: return config.COL_CAT1
        if wind_kt < 83:    return config.COL_CAT1
        if wind_kt < 96:    return config.COL_CAT2
        if wind_kt < 113:   return config.COL_CAT3
        if wind_kt < 137:   return config.COL_CAT4
        return config.COL_CAT5
    if wind_kt is None: return config.COL_TS
    if wind_kt < 34:    return config.COL_TD
    if wind_kt < 64:    return config.COL_TS
    if wind_kt < 83:    return config.COL_CAT1
    if wind_kt < 96:    return config.COL_CAT2
    if wind_kt < 113:   return config.COL_CAT3
    if wind_kt < 137:   return config.COL_CAT4
    return config.COL_CAT5


def stype_label(stype: str, wind_kt) -> str:
    s = (stype or "").upper()
    if s == "EX":          return "Extratropical"
    if s in ("LO", "DB"):  return "Remnant Low"
    if s in ("TD", "SD"):  return "Trop. Depression"
    if s in ("TS", "SS"):  return "Tropical Storm"
    if s == "PTC":         return "Potential TC"
    if s in ("HU", "MH"):
        kt = wind_kt
        if kt is None:     return "Hurricane"
        if kt >= 137:      return "Cat 5"
        if kt >= 113:      return "Cat 4"
        if kt >= 96:       return "Cat 3"
        if kt >= 83:       return "Cat 2"
        return "Cat 1"
    kt = wind_kt
    if kt is None:         return "Disturbance"   # unclassified NHC outlook system
    if kt >= 137:          return "Cat 5"
    if kt >= 113:          return "Cat 4"
    if kt >= 96:           return "Cat 3"
    if kt >= 83:           return "Cat 2"
    if kt >= 64:           return "Cat 1"
    if kt >= 34:           return "Tropical Storm"
    return "Trop. Depression"


def storm_sym_key(stype: str, wind_kt) -> str:
    s = (stype or "").upper()
    if s == "PTC":                                                      return "PTC"
    if s in ("EX", "LO", "DB", "REMNANT"):                             return "PTC"
    if s in ("TD", "SD"):                                               return "TD"
    if s in ("HU", "MH") or (wind_kt is not None and wind_kt >= 64):   return "HU"
    if s in ("TS", "SS") or (wind_kt is not None and wind_kt >= 34):   return "TS"
    return "TD"


def dist_sym_key(pct) -> str:
    if pct is not None and pct > 60:  return "HIGH"
    if pct is not None and pct >= 40: return "MEDIUM"
    return "LOW"


# ── Next NHC advisory boundary ─────────────────────────────────────────────────

def next_nhc_boundary(buffer_min: int = 5) -> float:
    """Return Unix timestamp of the next 00/06/12/18 UTC advisory + buffer minutes."""
    now_utc = datetime.now(timezone.utc)
    secs    = now_utc.hour * 3600 + now_utc.minute * 60 + now_utc.second
    next_s  = ((secs // 21600) + 1) * 21600
    midnight = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    from datetime import timedelta
    return (midnight + timedelta(seconds=next_s + buffer_min * 60)).timestamp()


# ── Fetch loop (runs in daemon thread) ────────────────────────────────────────

def nhc_loop(state: BoardState):
    """Continuously fetch NHC data and push updates to state."""
    nhc_next = 0.0
    while True:
        try:
            while True:
                now = time.time()
                if config.ENABLE_NHC_TRACKER and now >= nhc_next:
                    try:
                        data = fetch_all()
                        n_a = len(data["areas"])
                        n_t = len(data["tracks"])
                        print(f"[nhc] {datetime.now(timezone.utc):%H:%M:%S}Z  "
                              f"areas={n_a} points={len(data['points'])} tracks={n_t}")
                        bits = []
                        if n_a: bits.append(f"{n_a} outlook area(s)")
                        if n_t: bits.append(f"{n_t} active-system track(s)")
                        state.update_nhc(
                            data,
                            " + ".join(bits) if bits else "No active disturbances",
                        )
                        if n_a > 0 or n_t > 0:
                            nhc_next = now + config.NHC_REFRESH
                        else:
                            nhc_next = next_nhc_boundary()
                            nxt_str  = datetime.fromtimestamp(
                                nhc_next, tz=timezone.utc).strftime("%H:%MZ")
                            print(f"[nhc] quiet — next check at {nxt_str}")
                    except Exception as exc:
                        print(f"[nhc] ERROR: {exc}")
                        state.fail_nhc(str(exc))
                        nhc_next = now + 60
                time.sleep(30)
        except Exception as exc:
            print(f"[nhc] unexpected crash — restarting in 30 s: {exc}\n"
                  + traceback.format_exc())
            time.sleep(30)
