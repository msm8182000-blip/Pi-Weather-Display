"""
settings.py — persisted user preferences (last location + zoom).

A tiny JSON file (config.SETTINGS_PATH) holding the area the user last selected,
so the kiosk reopens there instead of the Cape Canaveral default.  Written
whenever the area changes (search or zoom); read once at startup.  Any
missing/corrupt file falls back to the built-in default — settings are a
convenience, never required.
"""

import json
import os

from . import config


def load() -> dict | None:
    """Return {'lat','lon','city','span'} from disk, or None if unavailable."""
    try:
        with open(config.SETTINGS_PATH, encoding="utf-8") as f:
            d = json.load(f)
        return {
            "lat":  float(d["lat"]),
            "lon":  float(d["lon"]),
            "city": str(d.get("city") or ""),
            "span": float(d.get("span") or config.MAP_SPAN_DEG),
        }
    except (FileNotFoundError, KeyError, ValueError, TypeError, json.JSONDecodeError):
        return None
    except Exception as exc:
        print(f"[settings] load failed: {exc}")
        return None


def save(lat: float, lon: float, city: str, span: float) -> None:
    """Persist the current area.  Failures are logged, never raised."""
    try:
        os.makedirs(os.path.dirname(config.SETTINGS_PATH) or ".", exist_ok=True)
        with open(config.SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump({"lat": lat, "lon": lon, "city": city, "span": span},
                      f, indent=2)
    except Exception as exc:
        print(f"[settings] save failed: {exc}")
