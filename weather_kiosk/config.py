"""
config.py — Central configuration for Weather Kiosk v2.
All constants live here. UI and data modules import from this file only.
"""

import os
import ssl

# ── Paths ─────────────────────────────────────────────────────────────────────
# Runtime assets live under assets/; pure reference material under reference/.
_HERE = os.path.dirname(os.path.abspath(__file__))
ASSET_DIR       = os.path.join(_HERE, "..", "assets")
WX_ICON_DIR     = os.path.join(ASSET_DIR, "google-weather-icons-main", "sets", "set-2")
NHC_SYMBOL_DIR  = os.path.join(ASSET_DIR, "nhc_symbols")
FONT_DIR        = os.path.join(ASSET_DIR, "fonts")
DEBUG_DIR       = os.path.join(_HERE, "..", "debug_reports")

# ── UI font (Inter Display — SIL Open Font License, bundled in assets/fonts) ──
# Registered with Qt at startup; see weather_kiosk/fonts.py.  Inter Display is the
# display-optimized cut of Inter (the open analogue of SF Pro Display).
FONT_FAMILY = "Inter Display"

# ── SSL ───────────────────────────────────────────────────────────────────────
SSL_CTX = ssl.create_default_context()

# ── Identity ──────────────────────────────────────────────────────────────────
USER_AGENT = "WeatherKiosk/2.0 (personal dashboard)"

# ── Secrets (API keys / tokens) ───────────────────────────────────────────────
# Keys are NEVER hard-coded here.  _secret() resolves them in priority order:
#   1. an environment variable of the same name, then
#   2. weather_kiosk/secrets_local.py — a git-ignored module holding your real
#      keys (copy secrets_local.example.py to secrets_local.py and fill it in).
# With neither set, the value is "" and the dependent feature degrades gracefully
# (no Mapbox token → ESRI dark fallback basemap; no Google key → weather errors).
try:
    from . import secrets_local as _secrets   # git-ignored; may not exist
except Exception:
    _secrets = None


def _secret(name: str, default: str = "") -> str:
    env = os.environ.get(name)
    if env:
        return env
    if _secrets is not None:
        return str(getattr(_secrets, name, default) or default)
    return default

# ── Location (Cape Canaveral, FL) ─────────────────────────────────────────────
WX_LAT  = 28.356
WX_LON  = -80.733
WX_CITY = "Cape Canaveral, FL"

# ── Units ─────────────────────────────────────────────────────────────────────
TEMP_UNIT = "fahrenheit"
TEMP_SFX  = "°F"

# ── Window (desktop) ──────────────────────────────────────────────────────────
# The display is designed for 16:9.  In windowed mode the window can be dragged
# to resize with the mouse; LOCK_ASPECT keeps it pinned to ASPECT_W:ASPECT_H so
# the layout never distorts.  Toggle the lock at runtime with the 'L' key.
WINDOW_W, WINDOW_H = 1600, 900     # default windowed size
LOCK_ASPECT        = True
ASPECT_W, ASPECT_H = 16, 9
WINDOW_MIN_W       = 768           # smallest width (height follows the ratio)

# ── Full-bleed stage (map fills the window; card + ticker float on top) ────────
# The map spans the whole window and the left card + alert ticker are
# fixed-position overlays drawn on top of it (positioned by _Stage in
# ui/main_window.py) — no splitters, no gaps.
FULLBLEED_MAP   = True    # map spans the whole window (no rounded corners / glass rim)
SPLIT_LEFT_FRAC = 0.29    # left-card width as a fraction of the window width
STAGE_MARGIN    = 14      # px inset of the floating panels from the window edges
TICKER_H_FRAC   = 0.12    # alert-ticker strip height as a fraction of window height

# ── Map extent (Atlantic basin) ───────────────────────────────────────────────
# Framed like the NWS national radar (CONUS-centered) while keeping the full
# Atlantic basin for tropical tracking: east edge trimmed in from -48.2 to drop
# the dead mid-Atlantic strip, west edge nudged out so the map doesn't stretch,
# south edge raised slightly (Caribbean / Main Development Region still shown).
LON_W, LON_E = -116.0, -55.0
LAT_S, LAT_N =   14.0,  44.8

# ── Recenter span (used only when the user searches a new location) ────────────
# The default extent above is the fixed Atlantic basin shown at startup.  When a
# city is searched, geo.extent_for() recenters the map on it with this many
# degrees of longitude across the (16:9) map; the latitude span follows from the
# aspect ratio.  Smaller = more zoomed-in (regional); larger = wider area.
#   ~12  = metro / a couple of counties      ~24 = regional (state + neighbours)
#   ~48  = multi-state                       ~61 = the full Atlantic default
MAP_SPAN_DEG = 24.0

# Runtime zoom (Ctrl+↑ / Ctrl+↓) clamps the live span to this range, in degrees.
MAP_SPAN_MIN = 1.5     # most zoomed-in (neighbourhood)
MAP_SPAN_MAX = 90.0    # most zoomed-out (continental)

# Reference extent width (captured at import, before set_extent ever mutates the
# bounds).  The fixed per-layer tile zooms (MAPBOX_ZOOM / BASEMAP_ZOOM /
# RADAR_ZOOM) were tuned for this width; geo.zoom_for_width() scales the tile
# zoom up as the extent narrows, so zooming in fetches sharper tiles instead of
# upscaling blurry ones.
MAP_REF_WIDTH_DEG = LON_E - LON_W   # = 61.0 at the default Atlantic extent

# Persisted user settings (last searched location + zoom).  Saved here whenever
# the area changes and restored at startup, so the kiosk reopens where you left
# it.  Plain JSON next to the package; missing/corrupt -> fall back to the
# Cape Canaveral default above.
SETTINGS_PATH = os.path.join(_HERE, "..", "user_settings.json")

# ── Basemap source selector ───────────────────────────────────────────────────
# Which basemap the map uses.  All are Web Mercator XYZ tiles run through the same
# stitch/cache pipeline (data/basemap.py:_source), so switching is just this line:
#   "carto_dark" — CARTO Dark Matter, keyless dark vector (default; radar pops,
#                  no token, no in-app darkening needed)
#   "mapbox_sat" — Mapbox satellite imagery, darkened in-app (needs MAPBOX_TOKEN;
#                  falls back to carto_dark if no token is set)
#   "esri_dark"  — Esri Dark Gray canvas, keyless (the previous fallback)
BASEMAP_SOURCE = "carto_dark"

# ── CARTO Dark Matter (keyless dark basemap, Web Mercator) ─────────────────────
# Free, no API key.  CARTO's basemap ToS permits caching + compositing overlays
# (attribution: © OpenStreetMap contributors, © CARTO).  Subdomains a–d exist; we
# pin one (the stitcher already fetches tiles in parallel).  "@2x" serves 512px
# retina tiles for crisper detail.  Use "dark_nolabels" for a label-free base.
CARTO_DARK_URL  = "https://a.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}@2x.png"
CARTO_ZOOM      = 5      # 512px @ z5 ≈ 256px @ z6 detail for the default extent
CARTO_TILE_PX   = 512

# ── Basemap fallback (ESRI dark-canvas tiles, Web Mercator) ───────────────────
# Selected via BASEMAP_SOURCE = "esri_dark".  Stitched for the extent and cached
# to disk; no per-run network.
ESRI_DARK_URL   = ("https://server.arcgisonline.com/arcgis/rest/services/"
                   "Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}")
BASEMAP_ZOOM    = 6      # ~3000x1700 px stitched for this extent (crisp, static)
BASEMAP_TILE_PX = 256    # ESRI native tile size
BASEMAP_CACHE_DIR = os.path.join(_HERE, "..", "cache")

# ── Mapbox satellite basemap (Web Mercator, primary) ──────────────────────────
# The satellite basemap comes from Mapbox (replaces the ESRI dark-canvas vector).
# Mapbox's free tier is 50k tile requests/month and its license permits both
# compositing our own radar/NHC/lightning over the imagery AND caching the stitch
# — unlike Google, whose ToS forbids exactly this pipeline.  This one-extent kiosk
# fetches ~28 tiles once, then reads the cached PNG forever.
#
# SETUP: create a free token at https://account.mapbox.com/access-tokens/ and put
# the default public token (starts "pk.") in secrets_local.py as MAPBOX_TOKEN, or
# set the MAPBOX_TOKEN env var (env wins).  With no token we fall back to the ESRI
# dark base so the app still runs.
MAPBOX_TOKEN = _secret("MAPBOX_TOKEN")
# Style serving the basemap tiles.  "mapbox/satellite-v9" = pure satellite imagery
# (no roads, no labels) — the clean look we want.  "mapbox/satellite-streets-v12"
# adds road + place labels; for satellite + labels but NO roads, build a custom
# style in Mapbox Studio (hide the road layers) and put its "user/styleid" here.
MAPBOX_STYLE   = "mapbox/satellite-v9"
MAPBOX_TILE_PX = 512    # Mapbox styles serve 512px tiles (same x/y/z grid as 256)
MAPBOX_ZOOM    = 5      # 512px @ z5 == 256px @ z6 in detail; ~28 tiles for our extent

# Dark "night-satellite" post-process applied to the Mapbox satellite stitch at
# LOAD time (satellite-streets is bright true-colour; the design wants a dark,
# muted base — which also makes green/yellow radar pop instead of blending into
# green land).  Tuned here in-code, no Mapbox Studio needed; re-tuning never
# re-fetches (only the raw stitch is cached).  At 1.0 / 1.0 / 0.0 it is a no-op,
# so if you later build a dark style in Mapbox Studio and point MAPBOX_STYLE at
# it, set these to disable the extra darkening.
SAT_DARK_BRIGHTNESS  = 0.55   # <1 darkens the imagery
SAT_DARK_SATURATION  = 0.70   # <1 desaturates (0 = grayscale; 1 = full colour)
SAT_DARK_OCEAN_BOOST = 0.45   # 0..1 extra darkening pushed onto water (blue) pixels

# ── Feature toggles ───────────────────────────────────────────────────────────
ENABLE_NHC_TRACKER = True
ENABLE_RADAR       = True
ENABLE_LIGHTNING   = True
ENABLE_ALERTS      = True
ENABLE_HOME_MARKER = True   # dot + label on the map for our target location

# ── Weather alert ticker (NWS active alerts + NHC raw text) ────────────────────
# Scrolls along the strip under the map.  NWS alerts are pulled for our point
# (Cape Canaveral); NHC tropical text comes from the Atlantic public RSS feed,
# which carries the Tropical Weather Outlook and per-system advisory text.
NWS_ALERTS_URL     = "https://api.weather.gov/alerts/active"
# NHC public RSS, one feed per basin (Atlantic, E Pacific, Central Pacific) —
# each carries the Tropical Weather Outlook + per-system advisory text.  All
# three are pulled so the ticker covers every basin NHC reports on.
NHC_RSS_AT         = "https://www.nhc.noaa.gov/index-at.xml"
NHC_RSS_EP         = "https://www.nhc.noaa.gov/index-ep.xml"
NHC_RSS_CP         = "https://www.nhc.noaa.gov/index-cp.xml"
NHC_RSS_FEEDS      = [NHC_RSS_AT, NHC_RSS_EP, NHC_RSS_CP]
ALERTS_REFRESH     = 180     # seconds between alert re-fetches
ALERTS_MAX_ITEMS   = 12      # cap ticker items so it stays readable
ALERT_TICKER_SPEED = 70.0    # pixels/second marquee scroll speed
ALERT_TICKER_FPS   = 60      # marquee redraw rate

# ── NHC ArcGIS REST endpoint ──────────────────────────────────────────────────
NHC_BASE      = ("https://mapservices.weather.noaa.gov/tropical/rest/services/"
                 "tropical/NHC_tropical_weather/MapServer")
NHC_LAYER_AREA  = 3
NHC_LAYER_POINT = 2
NHC_STORM_BASES = [4, 30, 56, 82, 108, 134, 160, 186, 212, 238,
                   264, 290, 316, 342, 368]
NHC_TRACK_OFFSET = 3

# ── Weather source: Open-Meteo (free, no API key, no billing account) ──────────
# Open-Meteo serves the hourly + daily forecast this kiosk needs and reports
# conditions natively as WMO codes — exactly what the whole UI already speaks —
# so no provider→WMO mapping is required.  Free for non-commercial use with no
# key and no card on file (replaces the Google Weather API, which required a
# billing account).  One request returns both the hourly and daily series.
OPEN_METEO_BASE = "https://api.open-meteo.com/v1/forecast"

# ── RainViewer radar ──────────────────────────────────────────────────────────
RAINVIEWER_MANIFEST = "https://api.rainviewer.com/public/weather-maps.json"
RAINVIEWER_TILECACHE = "https://tilecache.rainviewer.com"
RADAR_ZOOM          = 5        # tile zoom level
RADAR_TILE_PX       = 512      # pixels per tile (512 for sharper detail)
RADAR_COLOR         = 6        # color scheme: 6 = NEXRAD Level-III
RADAR_OPTIONS       = "1_0"    # smooth=on, snow=off
RADAR_ALPHA         = 0.65
RADAR_ANIM_FRAMES   = 16       # ring buffer depth.  RainViewer's free manifest
                               # serves ~13 past frames (2 h @ 10 min) + ≤3
                               # nowcast; this cap keeps all of them.
RADAR_FRAME_DWELL   = 275      # ms each real frame holds before the next
RADAR_SMOOTH        = True     # cross-fade consecutive frames for fluid,
                               # NWS-style motion instead of hard stepping
RADAR_RENDER_FPS    = 20       # map repaint rate (drives the cross-fade);
                               # lower on a slow Raspberry Pi (e.g. 12)

# ── Blitzortung lightning ─────────────────────────────────────────────────────
LIGHTNING_HOSTS        = ["ws1", "ws7", "ws8"]
LIGHTNING_HOLD_SECS    = 10.0  # strike sits at full brightness for this long
LIGHTNING_FADE_SECS    = 3.0   # then fades linearly to 0 over this (gone at hold+fade)
LIGHTNING_MAX_AGE      = 14    # seconds — purge strikes just after they finish fading
LIGHTNING_MAX          = 8000  # hard cap on buffered strikes (headroom for the longer window)
LIGHTNING_RECV_TIMEOUT = 90    # seconds of silence before reconnect
LIGHTNING_SSL_OPT      = {"cert_reqs": ssl.CERT_REQUIRED}

# ── Refresh intervals ─────────────────────────────────────────────────────────
HTTP_TIMEOUT      = 25    # seconds
NHC_REFRESH       = 1800  # 30 min when active systems present
WEATHER_REFRESH   = 900   # 15 min (2 API calls × 96/day × 30 = 5,760/month)
RADAR_REFRESH     = 300   # 5 min manifest re-check

# ── Map color palette (NWS dark-canvas style) ─────────────────────────────────
COL_OCEAN   = "#0d1520"
COL_LAND    = "#252d38"
COL_COAST   = "#4a5568"
COL_GRID    = "#1a2535"
FIG_BG      = "#0f1923"
COL_TEXT_DK = "#e8f0f8"
COL_TEXT_LT = "#ffffff"

# NHC probability colors
COL_LOW  = "#ffd400"
COL_MED  = "#ff8c00"
COL_HIGH = "#e5141d"

# Hurricane/tropical system colors
COL_TD   = "#5ebaff"
COL_TS   = "#00faf4"
COL_CAT1 = "#ffffcc"
COL_CAT2 = "#ffe775"
COL_CAT3 = "#ffc140"
COL_CAT4 = "#ff8f20"
COL_CAT5 = "#ff6060"

# ── Left-panel palette ────────────────────────────────────────────────────────
# The left card's day/dark colours — text, curve, info tiles, precip accent and
# alert-ticker states — now live in ui/theme.py as two Palettes chosen
# automatically from the weather.  Only the temperature range-bar gradient (used
# by the weekly outlook, identical in both modes) remains a shared constant here.

# Temperature bar gradient colors
TB_HOT  = "#ff453a"   # >= 90°F
TB_WARM = "#ff9f0a"   # >= 75°F
TB_MILD = "#ffd60a"   # >= 60°F
TB_COOL = "#63c5ff"   # >= 45°F
TB_COLD = "#0a84ff"   # <  45°F

# Card corner rounding as a fraction of the geometric maximum (min(w,h)/2).
#   1.0  = as round as possible — the short side becomes a full semicircle
#          (a "stadium"/capsule); at the extremes this also clips panel content.
#   ~0.2 = strongly rounded but still clearly a rectangle (no content clipped).
# Applied per-panel from each panel's live pixel size; see ui/rounded.py.
CARD_RADIUS_FRAC = 0.25

# ── Info tiles (sunrise/sunset · humidity · wind) ─────────────────────────────
# The compact graphical tiles under the hourly curve take their fill, border and
# accent colours from the active mode's Palette (see ui/theme.py); the tile
# corner radius is a local constant in ui/info_tiles.py.

# ── Frosted-glass panels (cross-platform, painted in Qt) ──────────────────────
# Real OS "liquid glass" (macOS NSGlassEffectView / Windows DWM acrylic) can only
# frost the desktop BEHIND a window, never a panel over our own content — and DWM
# is Windows-only / no-op in fullscreen anyway.  So the glass is composited here in
# Qt: the slice of map behind a floating card is grabbed, blurred (cheap
# downscale→upscale), then tinted with an edge highlight, with the crisp text drawn
# on top.  Works identically on Windows, the Pi and macOS.
GLASS_PANELS     = True              # master toggle — flip to A/B vs flat cards
GLASS_BLUR_SCALE = 0.30             # blur amount of the map-behind-glass backdrop
                                    # (glass.frost): smaller = blurrier
GLASS_TINT       = (255, 255, 255, 12)   # very light brightening tint, RGBA
GLASS_EDGE       = (255, 255, 255, 72)   # 1px highlight along the card edge, RGBA
# Phase-3 glassmorphism: the floating card + ticker show a blurred snapshot of the
# map behind them (glass.GlassBackdrop) under a palette-coloured darkening scrim.
GLASS_SCRIM_ALPHA  = 175   # 0-255: opacity of the palette darkening over the blurred
                           # map on the card (higher = darker / text more legible;
                           # lower = more of the map shows through)
GLASS_BACKDROP_FPS = 4     # how often the blurred map-behind-glass is recaptured
                           # (the map is near-static, so a few per second is plenty)

# ── WMO weather code tables ───────────────────────────────────────────────────
# WMO_LABEL maps a WMO code to a human-readable condition string.  Reference data
# for a future condition-text line on the conditions card; not currently rendered.
WMO_LABEL = {
     0: "Clear",            1: "Mostly Clear",     2: "Partly Cloudy",    3: "Overcast",
    45: "Fog",             48: "Icy Fog",
    51: "Light Drizzle",   53: "Drizzle",          55: "Heavy Drizzle",
    56: "Freezing Drizzle",57: "Heavy Frz Drizzle",
    61: "Light Rain",      63: "Rain",             65: "Heavy Rain",
    66: "Freezing Rain",   67: "Heavy Frz Rain",
    71: "Light Snow",      73: "Snow",             75: "Heavy Snow",      77: "Snow Grains",
    80: "Showers",         81: "Rain Showers",     82: "Heavy Showers",
    85: "Snow Showers",    86: "Heavy Snow Showers",
    95: "Thunderstorm",    96: "Thunderstorm + Hail", 99: "Severe Thunderstorm",
}

# Google Weather icon set-2 filenames keyed by WMO code
WMO_ICON_DAY = {
     0: "sunny.png",             1: "mostly_sunny.png",         2: "partly_cloudy.png",
     3: "cloudy.png",
    45: "haze_fog_dust_smoke.png", 48: "haze_fog_dust_smoke.png",
    51: "drizzle.png",           53: "drizzle.png",             55: "drizzle.png",
    56: "sleet_hail.png",        57: "sleet_hail.png",
    61: "scattered_showers_day.png", 63: "showers_rain.png",    65: "heavy_rain.png",
    66: "wintry_mix_rain_snow.png",  67: "wintry_mix_rain_snow.png",
    71: "snow_showers_snow.png", 73: "snow_showers_snow.png",   75: "snow_showers_snow.png",
    77: "flurries.png",
    80: "scattered_showers_day.png", 81: "scattered_showers_day.png", 82: "heavy_rain.png",
    85: "snow_showers_snow.png", 86: "heavy_snow.png",
    95: "isolated_scattered_tstorms_day.png",
    96: "strong_tstorms.png",    99: "strong_tstorms.png",
}

WMO_ICON_NIGHT = {
     0: "clear_night.png",       1: "mostly_clear_night.png",
     2: "partly_cloudy_night.png",
    61: "scattered_showers_night.png",
    80: "scattered_showers_night.png", 81: "scattered_showers_night.png",
    95: "isolated_scattered_tstorms_night.png",
}

# Minimum precipitation probability implied by each WMO precipitation code
WMO_MIN_PRECIP = {
    51: 20, 53: 30, 55: 40,
    56: 30, 57: 40,
    61: 25, 63: 40, 65: 60,
    66: 35, 67: 50,
    71: 25, 73: 40, 75: 60, 77: 20,
    80: 25, 81: 40, 82: 60,
    85: 25, 86: 40,
    95: 40, 96: 50, 99: 60,
}

# NHC symbol files (relative to NHC_SYMBOL_DIR)
NHC_SYMBOL_FILES = {
    "TD":     "NHC_TD_Symbol.webp",
    "TS":     "NHC_TS_Symbol.webp",
    "HU":     "NHC_HU_Symbol.webp",
    "PTC":    "NHC_PTC_Symbol.webp",
    "LOW":    "NHC_Low_Chance_Symbol.webp",
    "MEDIUM": "NHC_Medium_Chance_Symbol.webp",
    "HIGH":   "NHC_High_Chance_Symbol.webp",
}
NHC_CYCLONE_R   = 2.5
NHC_SYMBOL_ZOOM = 0.78
