"""
ui/theme.py — day / night / rain colour themes for the kiosk (single source of truth).

The animated background is gone; the whole left card (and the right column's
basemap + ticker) switches between THREE static looks, chosen automatically from
the weather — no user input, no animation:

  • day   — daylight + limited cloud cover (Clear / Mostly Clear / Partly Cloudy).
            A saturated sky-blue gradient (#1a8fe3 → #5bb8f5), white text, frosted
            tiles that let the sky show through.
  • night — the same limited-cloud conditions after sunset: a near-black navy
            panel (#0f1520), white text, soft-blue accents.
  • rain  — significant cloud or precipitation (Overcast, fog, drizzle, rain,
            snow, sleet, thunder) at ANY hour: a flat overcast slate gray
            (#3a4048 → #4a525c), white text.

`mode_for(wmo_code, is_day)` picks the mode:  any non-clear condition → rain;
otherwise day in daylight, night after dark.  `is_day` is already derived from
sunrise/sunset by the weather parser, so the time rule honours the real sun times.

Each child widget colours itself from the `Palette` for the current mode.  All
three modes share the one dark satellite basemap (see data/basemap.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PyQt6.QtGui import QColor

MODE_DAY   = "day"
MODE_NIGHT = "night"
MODE_RAIN  = "rain"
MODE_DARK  = MODE_NIGHT          # back-compat alias for the old name

# WMO codes that count as "limited cloud cover" (day/night eligible).  Everything
# else — 3 Overcast, 45/48 fog, every drizzle/rain/snow/sleet/thunder code —
# means the overcast "rain" look, regardless of the hour.
_CLEAR_CODES = {0, 1, 2}         # Clear, Mostly Clear, Partly Cloudy


def mode_for(wmo_code, is_day) -> str:
    """Choose 'day' | 'night' | 'rain' from the current condition.

    Any non-clear condition (overcast, fog, drizzle, rain, snow, sleet, thunder)
    uses the overcast RAIN look at any hour.  Clear / mostly-clear / partly-cloudy
    conditions use the saturated sky-blue DAY look in daylight and the near-black
    NIGHT look after dark (is_day comes from the parser's sunrise/sunset times).
    """
    if int(wmo_code or 0) not in _CLEAR_CODES:
        return MODE_RAIN
    return MODE_DAY if is_day else MODE_NIGHT


def _c(r: int, g: int, b: int, a: int = 255) -> QColor:
    col = QColor(r, g, b)
    col.setAlpha(a)
    return col


@dataclass(frozen=True)
class Palette:
    # ── Panel background ──────────────────────────────────────────────────────
    # Solid `bg` when `grad_top` is None; otherwise a vertical grad_top→grad_bottom.
    bg: QColor
    grad_top: Optional[QColor]
    grad_bottom: Optional[QColor]

    # ── Text ──────────────────────────────────────────────────────────────────
    text: QColor          # primary (location, temp, day/temp labels)
    text_feels: QColor    # "Feels like" line
    text_sub: QColor      # H/L line + stat row (clearly subordinate)
    precip: QColor        # every precipitation-% value

    # ── Temperature curve ─────────────────────────────────────────────────────
    curve: QColor         # 2px curve stroke
    curve_fill: QColor    # top-of-fill colour (alpha baked in); fades to transparent
    dot: QColor           # labeled-hour dots
    now_dot: QColor       # current-hour dot (larger / brighter)
    now_ring: QColor      # ring around the current-hour dot (alpha 0 = no ring)

    # ── Info tiles ────────────────────────────────────────────────────────────
    tile_bg: QColor
    tile_border: QColor
    tile_text: QColor     # primary value
    tile_sub: QColor      # secondary label
    sun_arc: QColor
    hum_arc: QColor
    wind_arrow: QColor

    # ── Weekly rows ───────────────────────────────────────────────────────────
    row_sep: QColor

    # ── Alert ticker ──────────────────────────────────────────────────────────
    ticker_bg: QColor            # translucent strip, composited over the window bg
    ticker_quiet_text: QColor    # "no active alerts" text
    ticker_warning_bg: QColor    # warning / emergency bar
    ticker_watch_bg: QColor      # watch / advisory bar
    ticker_active_text: QColor

    # ── Outer container ───────────────────────────────────────────────────────
    fig_bg: QColor               # window bg + panel gaps + map-panel corner fill


# ── Night (default / base look) ───────────────────────────────────────────────
NIGHT = Palette(
    bg=QColor("#0f1520"),
    grad_top=None, grad_bottom=None,
    text=_c(255, 255, 255, 255),
    text_feels=_c(255, 255, 255, 217),     # 85%
    text_sub=_c(255, 255, 255, 140),        # 55%
    precip=QColor("#4FC3F7"),               # bright precip blue (hourly + weekly)
    curve=QColor("#7eb8f7"),
    curve_fill=_c(100, 160, 255, 38),       # rgba(100,160,255,0.15) atmospheric fade
    dot=QColor("#7eb8f7"),
    now_dot=_c(255, 255, 255, 255),
    now_ring=_c(255, 255, 255, 0),          # no ring needed (white on dark)
    tile_bg=_c(255, 255, 255, 15),          # rgba(255,255,255,0.06)
    tile_border=_c(255, 255, 255, 31),      # rgba(255,255,255,0.12)
    tile_text=_c(255, 255, 255, 255),
    tile_sub=_c(255, 255, 255, 153),        # 60%
    sun_arc=QColor("#f5a623"),
    hum_arc=QColor("#7eb8f7"),
    wind_arrow=QColor("#7fd9ff"),           # teal needle
    row_sep=_c(255, 255, 255, 18),          # rgba(255,255,255,0.07)
    ticker_bg=QColor("#0a0f1a"),            # status bar matches the midnight window
    ticker_quiet_text=_c(150, 190, 255, 179),   # rgba(150,190,255,0.7)
    ticker_warning_bg=QColor("#b91c1c"),
    ticker_watch_bg=QColor("#d97706"),
    ticker_active_text=_c(255, 255, 255, 255),
    fig_bg=QColor("#0a0f1a"),               # true midnight navy window surround
)

# ── Day (saturated deep-sky-blue gradient, warm gold accents) ─────────────────
# Forked from RAIN's structure (vertical gradient card, white text), re-skinned
# as a clear-daylight look: a deep, saturated sky-blue at the top fading to a
# lighter — but still clearly blue — sky-blue at the bottom, with warm gold/amber
# accents (curve, dots, sun + humidity arcs, wind needle).  Shares night/rain's
# DARK basemap; the window surround is a deep-sky blue that frames the map.
DAY = Palette(
    bg=QColor("#1565c0"),
    grad_top=QColor("#1565c0"), grad_bottom=QColor("#4a98de"),
    text=_c(255, 255, 255, 255),
    text_feels=_c(255, 255, 255, 222),      # 87%
    text_sub=_c(235, 245, 255, 168),        # cool-white @ ~66%
    precip=QColor("#4FC3F7"),               # bright precip blue (global, all modes)
    curve=QColor("#ffce6e"),                # warm gold temperature curve
    curve_fill=_c(255, 200, 90, 72),        # amber fade under the curve
    dot=QColor("#ffce6e"),
    now_dot=_c(255, 255, 255, 255),         # white "now" dot pops on the blue
    now_ring=_c(255, 255, 255, 0),
    tile_bg=_c(255, 255, 255, 46),          # frosted day-glass over the blue
    tile_border=_c(255, 255, 255, 92),
    tile_text=_c(255, 255, 255, 255),
    tile_sub=_c(235, 245, 255, 184),        # 72%
    sun_arc=QColor("#ffc24d"),              # amber sun arc
    hum_arc=QColor("#ffc24d"),              # gold humidity arc
    wind_arrow=QColor("#ffce6e"),           # warm gold needle
    row_sep=_c(255, 255, 255, 40),
    ticker_bg=QColor("#103e75"),            # quiet strip = the deep-sky surround
    ticker_quiet_text=_c(220, 235, 255, 205),
    ticker_warning_bg=QColor("#b91c1c"),
    ticker_watch_bg=QColor("#d97706"),
    ticker_active_text=_c(255, 255, 255, 255),
    fig_bg=QColor("#103e75"),               # deep-sky window surround + map corners
)

# ── Rain (flat overcast slate gray; shares night's dark basemap) ──────────────
RAIN = Palette(
    bg=QColor("#3a4048"),
    grad_top=QColor("#3a4048"), grad_bottom=QColor("#4a525c"),
    text=_c(255, 255, 255, 255),
    text_feels=_c(255, 255, 255, 222),      # 87%
    text_sub=_c(255, 255, 255, 150),        # 59%
    precip=QColor("#4FC3F7"),               # bright precip blue (hourly + weekly)
    curve=QColor("#aac6ea"),
    curve_fill=_c(170, 198, 234, 70),       # #aac6ea @ 27%
    dot=QColor("#aac6ea"),
    now_dot=_c(255, 255, 255, 255),
    now_ring=_c(255, 255, 255, 0),          # white reads fine on gray
    tile_bg=_c(255, 255, 255, 20),          # rgba(255,255,255,0.08)
    tile_border=_c(255, 255, 255, 33),      # rgba(255,255,255,0.13)
    tile_text=_c(255, 255, 255, 255),
    tile_sub=_c(255, 255, 255, 160),        # 63%
    sun_arc=QColor("#f3b24d"),
    hum_arc=QColor("#8fb6e8"),
    wind_arrow=QColor("#9fd4e6"),
    row_sep=_c(255, 255, 255, 22),          # rgba(255,255,255,0.086)
    ticker_bg=QColor("#22262b"),            # status bar matches the overcast window
    ticker_quiet_text=_c(255, 255, 255, 140),
    ticker_warning_bg=QColor("#b91c1c"),
    ticker_watch_bg=QColor("#d97706"),
    ticker_active_text=_c(255, 255, 255, 255),
    fig_bg=QColor("#22262b"),               # moody overcast slate-gray surround
)

# Back-compat alias: callers still default to `theme.DARK` for the base look.
DARK = NIGHT

_PALETTES = {MODE_DAY: DAY, MODE_NIGHT: NIGHT, MODE_RAIN: RAIN}


def palette(mode: str) -> Palette:
    return _PALETTES.get(mode, NIGHT)
