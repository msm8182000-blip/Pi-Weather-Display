"""
data/alerts.py — weather alert ticker feed.

Pulls two public sources and flattens them into short ticker strings:

  • NWS active alerts for our point (api.weather.gov) — severe-weather watches,
    warnings and advisories issued by the local Weather Forecast Office.
  • NHC Atlantic public RSS (index-at.xml) — the Tropical Weather Outlook plus
    the raw advisory text for any active tropical systems.

Runs in a daemon thread (alerts_loop) and pushes a list of items to state:
each item is {"text": str, "severe": bool, "source": "NWS"|"NHC"}.
"""

import html
import json
import re
import time
import traceback
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .. import config
from ..state import BoardState


# ── HTTP helper ────────────────────────────────────────────────────────────────

def _get(url: str, accept: str) -> bytes:
    req = urllib.request.Request(
        url, headers={"User-Agent": config.USER_AGENT, "Accept": accept})
    with urllib.request.urlopen(req, timeout=config.HTTP_TIMEOUT,
                                context=config.SSL_CTX) as resp:
        return resp.read()


_TAG_RE   = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def _clean(text: str, limit: int = 320) -> str:
    """Strip HTML tags / entities and collapse whitespace to one line."""
    if not text:
        return ""
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = _SPACE_RE.sub(" ", text).strip()
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return text


# ── NWS active alerts (local point) ─────────────────────────────────────────────

_SEVERE = {"Severe", "Extreme"}


def fetch_nws(lat: float = None, lon: float = None) -> list:
    """Active NWS alerts for the active point, filtered to SEVERE WARNINGS only.

    `point=` returns alerts whose zones cover the target location — i.e. the
    surrounding area actually under the warning.  We then keep only true
    warnings (Tornado / Severe Thunderstorm / Flash Flood / Hurricane …) or
    Severe/Extreme-severity alerts; watches, advisories and statements are
    dropped so the ticker shows only what matters.
    """
    if lat is None: lat = config.WX_LAT
    if lon is None: lon = config.WX_LON
    params = {"point": f"{lat},{lon}", "status": "actual"}
    url = f"{config.NWS_ALERTS_URL}?" + urllib.parse.urlencode(params)
    raw = _get(url, "application/geo+json")
    data = json.loads(raw.decode("utf-8", errors="replace"))

    items = []
    for feat in data.get("features", []) or []:
        p = feat.get("properties", {}) or {}
        event    = (p.get("event") or "").strip()
        headline = (p.get("headline") or "").strip()
        severity = (p.get("severity") or "").strip()
        if not event and not headline:
            continue
        is_warning = event.lower().endswith("warning")
        if not (is_warning or severity in _SEVERE):
            continue                      # skip watches / advisories / statements
        text = headline or event
        if event and event.lower() not in text.lower():
            text = f"{event} — {text}"
        items.append({"text": _clean(text), "severe": True, "source": "NWS"})
    return items


# ── NHC Atlantic tropical text (RSS) ────────────────────────────────────────────

_SKIP_TITLE = ("there are no tropical cyclones", "no tropical cyclones")


def fetch_nhc() -> list:
    """Tropical text from every NHC basin feed (Atlantic + E/Central Pacific).

    A single basin being unreachable doesn't sink the others — each feed is
    fetched independently and failures are skipped.
    """
    items = []
    for feed in config.NHC_RSS_FEEDS:
        try:
            raw  = _get(feed, "application/rss+xml")
            root = ET.fromstring(raw)
        except Exception as exc:
            print(f"  [alerts] NHC feed {feed} failed: {exc}")
            continue
        for item in root.iter("item"):
            title = _clean((item.findtext("title") or ""), limit=120)
            desc  = _clean((item.findtext("description") or ""))
            if not title:
                continue
            low = title.lower()
            if any(s in low for s in _SKIP_TITLE) and not desc:
                continue
            body = f"{title}: {desc}" if desc and desc.lower() not in title.lower() else title
            severe = any(k in low for k in
                         ("hurricane", "tropical storm", "warning", "watch",
                          "potential tropical cyclone"))
            items.append({"text": _clean(body), "severe": severe, "source": "NHC"})
    return items


# ── Combine ─────────────────────────────────────────────────────────────────────

def build_items(lat: float = None, lon: float = None) -> list:
    # Severe NWS warnings for the local area, plus the NHC tropical text feeds
    # for all NHC basins (Atlantic + E/Central Pacific).
    items, errors = [], []
    try:
        items += fetch_nws(lat, lon)
    except Exception as exc:
        errors.append(f"NWS: {exc}")
        print(f"  [alerts] NWS fetch failed: {exc}")

    try:
        items += fetch_nhc()
    except Exception as exc:
        errors.append(f"NHC: {exc}")
        print(f"  [alerts] NHC fetch failed: {exc}")

    # De-dupe by text, then cap.
    seen, deduped = set(), []
    for it in items:
        key = it["text"].lower()
        if key and key not in seen:
            seen.add(key)
            deduped.append(it)
    deduped = deduped[:config.ALERTS_MAX_ITEMS]

    if not deduped and not errors:
        deduped = [{"text": "No active severe weather warnings for the area",
                    "severe": False, "source": "NWS"}]
    return deduped


# ── Fetch loop (daemon thread) ──────────────────────────────────────────────────

def alerts_loop(state: BoardState):
    last_epoch = -1
    while True:
        try:
            lat, lon, _city, epoch = state.snapshot_location()
            last_epoch = epoch
            if config.ENABLE_ALERTS:
                items = build_items(lat, lon)
                n_sev = sum(1 for i in items if i["severe"])
                print(f"[alerts] {len(items)} item(s), {n_sev} severe")
                state.update_alerts(items)
            state.wait_location_change(last_epoch, config.ALERTS_REFRESH)
        except Exception as exc:
            print(f"[alerts] unexpected crash — retry in 60 s: {exc}\n"
                  + traceback.format_exc())
            try:
                state.fail_alerts(str(exc))
            except Exception:
                pass
            time.sleep(60)
