"""
secrets_local.example.py — template for optional API tokens.

The kiosk needs NO keys by default: weather is Open-Meteo and the basemap is
CARTO Dark Matter, both keyless.  The only optional token is Mapbox, used only if
you set config.BASEMAP_SOURCE = "mapbox_sat" for satellite imagery.

To use it: copy this file to secrets_local.py (same folder) and paste your token.
secrets_local.py is git-ignored so it's never committed; this placeholder example
IS committed so the expected names are documented.  You can instead set the same
name as an environment variable (env wins).
"""

# Mapbox default public token, starts "pk." (https://account.mapbox.com/access-tokens/).
# Only needed for BASEMAP_SOURCE = "mapbox_sat"; leave as-is otherwise.
MAPBOX_TOKEN = "PASTE_YOUR_MAPBOX_pk_TOKEN"
