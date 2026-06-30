"""
data/weather.py — Open-Meteo fetch and normalization.

Fetches a 24-hour hourly and 7-day daily forecast from Open-Meteo (free, no API
key, no billing account) and produces a clean dict structure consumed by the UI
panels.  Open-Meteo already reports conditions as WMO codes, which the entire UI
speaks, so no provider→WMO mapping is needed.
"""

import json
import time
import traceback
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

from .. import config
from ..state import BoardState


# ── Small helpers ──────────────────────────────────────────────────────────────

def wind_dir(deg) -> str:
    dirs = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return dirs[int((deg + 11.25) / 22.5) % 16]


def temp_bar_color(avg_f) -> str:
    if avg_f >= 90: return config.TB_HOT
    if avg_f >= 75: return config.TB_WARM
    if avg_f >= 60: return config.TB_MILD
    if avg_f >= 45: return config.TB_COOL
    return config.TB_COLD


def _precip_floor(prob, code: int):
    floor = config.WMO_MIN_PRECIP.get(code, 0)
    if not floor:
        return prob
    return floor if prob is None else max(prob, floor)


def _local_dt(s, loc_tz):
    """Parse an Open-Meteo naive local timestamp (e.g. '2026-06-29T15:00' or a
    date '2026-06-29') and stamp it with the forecast location's fixed-offset
    zone `loc_tz`.  With `timezone=auto` Open-Meteo returns wall-clock times for
    the target location with no offset suffix, so we attach `loc_tz` directly —
    this keeps the sun clock anchored to the target's local time regardless of
    the kiosk machine's zone, with no `tzdata` dependency on Windows/Pi."""
    if not s:
        return None
    try:
        return datetime.fromisoformat(s).replace(tzinfo=loc_tz)
    except Exception:
        return None


# ── Fetch ──────────────────────────────────────────────────────────────────────

# Hourly / daily variables requested from Open-Meteo.  `weather_code` is the WMO
# code the UI already uses; `is_day` drives day/night icons and palette.
_OM_HOURLY = ("temperature_2m,apparent_temperature,relative_humidity_2m,"
              "precipitation_probability,weather_code,wind_speed_10m,"
              "wind_direction_10m,uv_index,is_day")
_OM_DAILY  = ("weather_code,temperature_2m_max,temperature_2m_min,"
              "precipitation_probability_max,sunrise,sunset")


def fetch_weather(lat: float, lon: float) -> dict:
    """Fetch the Open-Meteo hourly + daily forecast in a single request.  Returns
    the raw JSON wrapped as {"om": <response>} for parse_weather to normalize.
    No API key and no billing account required."""
    params = {
        "latitude":           lat,
        "longitude":          lon,
        "timezone":           "auto",
        "temperature_unit":   "fahrenheit",
        "wind_speed_unit":    "mph",
        "precipitation_unit": "inch",
        "forecast_days":      7,
        "hourly":             _OM_HOURLY,
        "daily":              _OM_DAILY,
    }
    url = f"{config.OPEN_METEO_BASE}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
    with urllib.request.urlopen(req, timeout=config.HTTP_TIMEOUT,
                                context=config.SSL_CTX) as resp:
        return {"om": json.loads(resp.read().decode())}


# ── Parse ──────────────────────────────────────────────────────────────────────

_parse_cache = [None, None]   # [raw_obj, result] — 1-slot memoization


def parse_weather(raw: dict) -> dict:
    """
    Normalize a raw Open-Meteo dict into the structure the UI consumes.

    Returns:
        curr_temp, curr_feels_like, curr_code, curr_is_day, curr_wind_spd,
        curr_wind_dir, curr_humidity, curr_uv_index, curr_precip_prob,
        today_hi, today_lo, today_precip_max, today_peak_label,
        sunrise, sunset, sun_next_kind, sun_next_dt,
        hours / hours24: [{label, hour, temp, precip_prob, code, is_day}, …]
            (8 and 24 slots, starting at "Now"),
        days: [{label, hi, lo, code, date, precip_prob}, …] (upcoming days only,
            today excluded; up to 4 — Open-Meteo's 7-day series fills all 4).
    """
    if _parse_cache[0] is raw:
        return _parse_cache[1]

    om     = raw.get("om", {}) or {}
    hourly = om.get("hourly", {}) or {}
    daily  = om.get("daily",  {}) or {}

    # Open-Meteo returns columnar arrays (one list per variable, index-aligned to
    # the `time` list).  Helper reads the i-th value of a column, or None.
    def hcol(name, i):
        arr = hourly.get(name) or []
        return arr[i] if 0 <= i < len(arr) else None

    def dcol(name, i):
        arr = daily.get(name) or []
        return arr[i] if 0 <= i < len(arr) else None

    # Anchor all "today" / sun-event reasoning to the FORECAST LOCATION's local
    # time (a fixed offset from Open-Meteo), not the kiosk machine's timezone.
    loc_tz  = timezone(timedelta(seconds=int(om.get("utc_offset_seconds") or 0)))
    now_loc = datetime.now(loc_tz)
    now_utc = datetime.now(timezone.utc)

    h_times = hourly.get("time", []) or []

    # Find the hourly slot closest to now (times are naive local → stamp loc_tz).
    curr_idx = 0
    best_d   = float("inf")
    for i, ts in enumerate(h_times):
        dt = _local_dt(ts, loc_tz)
        if dt is None:
            continue
        d = abs((dt - now_utc).total_seconds())
        if d < best_d:
            best_d, curr_idx = d, i

    curr_wmo  = int(hcol("weather_code", curr_idx) or 0)
    curr_temp = hcol("temperature_2m", curr_idx)
    curr_feels = hcol("apparent_temperature", curr_idx)
    curr_wspd = hcol("wind_speed_10m", curr_idx)
    curr_wdir = hcol("wind_direction_10m", curr_idx)
    curr_rh   = hcol("relative_humidity_2m", curr_idx)
    curr_uv   = hcol("uv_index", curr_idx)
    curr_pp   = hcol("precipitation_probability", curr_idx)
    curr_isd  = hcol("is_day", curr_idx)
    curr_isd  = 1 if (curr_isd is None or curr_isd) else 0

    # Today's daily slot: the entry whose date matches the location's local date
    # (Open-Meteo's first daily entry is normally today, but match explicitly so
    # a date rollover can't pick yesterday).
    d_times   = daily.get("time", []) or []
    today_idx = 0
    for i, ds in enumerate(d_times):
        if ds == now_loc.strftime("%Y-%m-%d"):
            today_idx = i
            break
    today_wmo = int(dcol("weather_code", today_idx) or 0)
    today_hi  = dcol("temperature_2m_max", today_idx)
    today_lo  = dcol("temperature_2m_min", today_idx)
    today_pp  = dcol("precipitation_probability_max", today_idx)

    # Current slot + next 23 hourly slots, starting at "Now" (curr_idx).  The
    # short 8-slot `hours` list is kept for back-compat; `hours24` is the full
    # series the temperature-curve chart plots across the next 24 hours.
    hours_out = []
    hours24   = []
    for j in range(24):
        idx = curr_idx + j
        if idx >= len(h_times):
            break
        dt  = _local_dt(h_times[idx], loc_tz)
        hr  = dt.hour if dt else 0
        lbl = "Now" if j == 0 else f"{hr % 12 or 12}{'AM' if hr < 12 else 'PM'}"
        wmo = int(hcol("weather_code", idx) or 0)
        pp  = hcol("precipitation_probability", idx)
        isd = hcol("is_day", idx)
        slot = {
            "label":       lbl,
            "hour":        hr,
            "temp":        hcol("temperature_2m", idx),
            "precip_prob": _precip_floor(int(pp) if pp is not None else None, wmo),
            "code":        wmo,
            "is_day":      1 if (isd is None or isd) else 0,
        }
        hours24.append(slot)
        if j < 8:
            hours_out.append(slot)

    # ── Sun events (today's sunrise / sunset + the next upcoming event) ──────────
    # Today's pair anchors the sunrise→sunset arc; the next future event (which
    # may be tomorrow's sunrise once tonight's sunset has passed) drives the
    # "Sunrise in 2h 14m" countdown.
    sunrise = _local_dt(dcol("sunrise", today_idx), loc_tz)
    sunset  = _local_dt(dcol("sunset",  today_idx), loc_tz)

    sun_events = []
    for i in range(len(d_times)):
        for kind, key in (("Sunrise", "sunrise"), ("Sunset", "sunset")):
            dt = _local_dt(dcol(key, i), loc_tz)
            if dt is not None:
                sun_events.append((kind, dt))
    sun_events.sort(key=lambda e: e[1])
    sun_next_kind = sun_next_dt = None
    for kind, dt in sun_events:
        if dt > now_loc:
            sun_next_kind, sun_next_dt = kind, dt
            break

    # Daily slots: the days AFTER today (today's conditions are already shown in
    # the current-conditions panel).  Skip any day on/before today so the strip
    # is always tomorrow → +4, regardless of a date rollover.
    now_date = now_loc.date()
    days_out = []
    for i, ds in enumerate(d_times):
        try:
            day_date = datetime.fromisoformat(ds).date()
        except Exception:
            continue
        if day_date <= now_date:
            continue
        wmo = int(dcol("weather_code", i) or 0)
        pp  = dcol("precipitation_probability_max", i)
        days_out.append({
            "label":       day_date.strftime("%a"),
            "hi":          dcol("temperature_2m_max", i),
            "lo":          dcol("temperature_2m_min", i),
            "code":        wmo,
            "date":        ds,
            "precip_prob": _precip_floor(int(pp) if pp is not None else None, wmo),
        })
        if len(days_out) == 4:
            break

    # Peak precip probability remaining today (over the hourly slots from now to
    # the end of the location's local calendar day).
    today_str        = now_loc.strftime("%Y-%m-%d")
    today_peak_prob  = None
    today_peak_label = None
    for idx in range(curr_idx, len(h_times)):
        dt = _local_dt(h_times[idx], loc_tz)
        if dt is None or dt.strftime("%Y-%m-%d") != today_str:
            break
        pp    = hcol("precipitation_probability", idx)
        wmo_s = int(hcol("weather_code", idx) or 0)
        pp_a  = _precip_floor(int(pp) if pp is not None else None, wmo_s)
        if pp_a is not None and (today_peak_prob is None or pp_a > today_peak_prob):
            today_peak_prob  = pp_a
            hr_v             = dt.hour
            today_peak_label = f"{hr_v % 12 or 12} {'AM' if hr_v < 12 else 'PM'}"

    result = {
        "curr_temp":        curr_temp,
        "curr_feels_like":  curr_feels,
        "curr_code":        curr_wmo,
        "curr_is_day":      curr_isd,
        "curr_wind_spd":    curr_wspd,
        "curr_wind_dir":    curr_wdir,
        "curr_humidity":    curr_rh,
        "curr_uv_index":    curr_uv,
        "curr_precip_prob": _precip_floor(
            int(curr_pp) if curr_pp is not None else None, curr_wmo),
        "today_hi":         today_hi,
        "today_lo":         today_lo,
        "today_precip_max": _precip_floor(
            int(today_pp) if today_pp is not None else None, today_wmo),
        "today_peak_label": today_peak_label,
        "sunrise":          sunrise,
        "sunset":           sunset,
        "sun_next_kind":    sun_next_kind,
        "sun_next_dt":      sun_next_dt,
        "hours":            hours_out,
        "hours24":          hours24,
        "days":             days_out,
    }
    _parse_cache[0] = raw
    _parse_cache[1] = result
    return result


# ── Fetch loop (runs in daemon thread) ────────────────────────────────────────

def weather_loop(state: BoardState):
    wx_next = 0.0
    last_epoch = -1
    while True:
        try:
            while True:
                lat, lon, city, epoch = state.snapshot_location()
                if epoch != last_epoch:
                    last_epoch = epoch
                    wx_next = 0.0          # location changed -> refetch now
                now = time.time()
                if now >= wx_next:
                    try:
                        raw = fetch_weather(lat, lon)
                        state.update_weather(raw, city)
                        print(f"[weather] fetched for {city}")
                        wx_next = now + config.WEATHER_REFRESH
                    except Exception as exc:
                        print(f"[weather] ERROR: {exc}")
                        state.fail_weather(str(exc))
                        wx_next = now + 60
                state.wait_location_change(last_epoch, 30)
        except Exception as exc:
            print(f"[weather] unexpected crash — restarting in 30 s: {exc}\n"
                  + traceback.format_exc())
            time.sleep(30)
