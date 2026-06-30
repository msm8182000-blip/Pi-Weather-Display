"""
data/geocode.py — city search via Open-Meteo's geocoding API.

Keyless and free (same provider as the weather), so no billing and no extra
secret.  search() turns a typed place name into a short list of candidate
locations the UI can show; the user picks one and we hand its lat/lon/city to
BoardState.set_location().

  https://geocoding-api.open-meteo.com/v1/search?name=<q>&count=N
  -> {"results": [{name, admin1, country, latitude, longitude, ...}, ...]}
"""

import json
import urllib.parse
import urllib.request

from .. import config

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"


def _label(r: dict) -> str:
    """A compact 'City, Region, Country' label from one geocoder result."""
    parts = [r.get("name")]
    admin1 = r.get("admin1")
    country = r.get("country")
    # Skip a region that just repeats the city name (e.g. city-states).
    if admin1 and admin1 != r.get("name"):
        parts.append(admin1)
    if country:
        parts.append(country)
    return ", ".join(p for p in parts if p)


def search(query: str, count: int = 6) -> list:
    """Return up to `count` matches for `query`.

    Each item: {"city": str, "lat": float, "lon": float}.  Returns [] for a
    blank query or when the API yields no results; raises on network/HTTP error
    so the caller can surface it.
    """
    query = (query or "").strip()
    if not query:
        return []

    params = {"name": query, "count": count, "language": "en", "format": "json"}
    url = f"{GEOCODE_URL}?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
    with urllib.request.urlopen(req, timeout=config.HTTP_TIMEOUT,
                                context=config.SSL_CTX) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))

    out = []
    for r in data.get("results", []) or []:
        lat, lon = r.get("latitude"), r.get("longitude")
        if lat is None or lon is None:
            continue
        out.append({"city": _label(r), "lat": float(lat), "lon": float(lon)})
    return out
