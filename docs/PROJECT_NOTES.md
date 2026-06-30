# Project Notes — Weather Kiosk v2

A development log: where this build started, the problems we hit, and the steps
that got it to its current state. Newest context at the bottom.

---

## Where we started

This is **v2**, a clean packaged rewrite of an earlier single-file prototype
(`Weather_Display_Qt.py`, ~3100 lines). v2 split the monolith into a proper
package (`weather_kiosk/`) with separate data feeds, UI widgets, and a
thread-safe shared state.

The first working v2 map was built on **matplotlib + cartopy**:

- The basemap was drawn with cartopy in the **PlateCarree** (equirectangular)
  projection.
- RainViewer radar tiles (which are **Web Mercator**) had to be **reprojected**
  every frame onto the PlateCarree grid with a big NumPy warp.
- The map animated by **blitting**: render the static basemap once, cache the
  pixels, then every 400 ms restore the cache and draw the radar + lightning on
  top.

It worked, and alignment was correct, but it had problems.

---

## Problems we found

1. **The map broke on resize / fullscreen.** The blit cache was captured once at
   startup size and only rebuilt when NHC/radar data changed (every 5–30 min).
   Going fullscreen left a tiny map in the corner with misaligned radar until the
   next data update. (Verified: a stale-size cache silently corrupts — no error.)

2. **The whole UI stuttered whenever radar appeared.** Measured:
   **each radar frame took 134–161 ms to draw** via matplotlib `imshow`, on the
   GUI thread, every 400 ms. That froze the 30 fps animated background. Pre-sizing
   the image didn't help — matplotlib is a charting library, not a map compositor.

3. **Lightning never showed on Windows.** The Blitzortung data was always
   arriving (verified: ~150 in-extent strikes in 25 s), but the feed thread was
   dying instantly: it printed a `→` character and the Windows cp1252 console
   can't encode it → `UnicodeEncodeError` killed the thread before it received
   anything. The markers were also `s=6` — invisible at panel scale.

4. **The 4-day outlook duplicated "today."** Today's weather is already in the
   left panel, but the daily strip started at `forecast_days[0]` (today), and a
   date rollover could even surface "yesterday."

---

## Steps we took

### 1. First-pass map fixes (still on matplotlib)
- Added a `resizeEvent` to rebuild the blit cache at the new size.
- Clipped radar + lightning to the rounded card corners.
- Stopped rebuilding the basemap on every radar frame.

These fixed correctness but **not** the 134–161 ms freeze — that needed a new
engine.

### 2. The map rewrite — native Qt, Web Mercator (the big one)
Modeled on how RainViewer / MapLibre actually work: **everything in one
projection (Web Mercator), layers composited by the GPU/raster path, no
reprojection.**

- **`geo.py`** — new. The single source of truth for alignment. `lonlat_to_frac`
  maps lat/lon to a fraction `(fx, fy)` of the extent box; `tile_range` / `crop_box`
  compute which tiles to fetch and how to crop them to exactly the extent.
- **`data/basemap.py`** — new. Fetches ESRI dark tiles for the extent, stitches,
  crops to the extent box, and **caches a PNG to disk** (`cache/`, filename keyed
  to extent+zoom so it self-invalidates). Loaded once at startup.
- **`data/radar.py`** — **deleted the entire reprojection warp.** RainViewer tiles
  are already Web Mercator, so we stitch and crop to the *same* extent box as the
  basemap. Radar frame and basemap end up the identical pixel size → they overlay
  1:1.
- **`ui/map_panel.py`** — rewritten from a matplotlib `FigureCanvas` to a plain
  **`QWidget`**. One `paintEvent` composites the layers in order
  (basemap → radar → NHC → lightning → status text), scaling each to the widget.
  NHC overlays (outlook polygons, storm tracks, symbols, labels) were ported from
  matplotlib drawing to `QPainter`, reusing the parsing helpers in `data/nhc.py`.

**Result: full map paint dropped from 161 ms to ~7 ms (~23× faster).** No blit
cache means the resize/fullscreen corruption bug is now structurally impossible.
Verified against real basemap + radar + NHC data: radar sits on land, Cape
Canaveral lands on Florida's coast, a real East-Pacific outlook area clips
correctly at the SW corner.

### 3. Lightning fixes
- Forced **UTF-8 stdout/stderr** at startup (`__main__.py`) so non-ASCII log
  prints can't kill the data threads on the Windows console.
- Made strikes visible (glow dots).
- Removed the 1-in-3 **subsampling** — we now keep and display **every** in-extent
  strike in real time.
- Reworked the fade: a strike holds at **full brightness for `LIGHTNING_HOLD_SECS`**
  then **fades linearly over `LIGHTNING_FADE_SECS`** (currently 10 s hold + 3 s fade).
- **Note on intensity:** the free Blitzortung feed has **no calibrated intensity**
  (peak current / kA). Per-strike fields are `time, lat, lon, alt, pol, mds, mcg,
  status, region, sig, delay`. The only usable strength proxy is `sig` (the list of
  detecting stations — more stations ≈ stronger). Not currently used; available as
  a future enhancement (size/brightness by station count).

### 4. Forecast fix
- The daily strip now **excludes today** and shows the upcoming days. The Google
  Weather tier returns today + 3 days, so this is normally **3 rows** (the strip
  lays rows out dynamically — it will show up to 4 if the API ever returns more).

### 5. Directory cleanup (developer folder)
- Moved runtime assets under `assets/` (`nhc_symbols/`, `google-weather-icons-main/`)
  and pure reference under `reference/` (`breezy-weather-main/`); updated the paths
  in `config.py`.
- Added `README.md`, `requirements.txt`, `.gitignore`, and this file.
- Confirmed **cartopy is no longer imported** anywhere — it can be uninstalled.

---

## Architecture today

```
data threads (daemon)        shared state             UI (Qt main thread)
─────────────────────        ────────────             ───────────────────
basemap_loop  ─┐
radar_loop    ─┤  set_*/add_* │ BoardState │  signals  ┌─ MapPanel (QWidget, layered)
nhc_loop      ─┼────────────► │  (locked)  │ ────────► ┤  WxPanel / ForecastPanel (mpl)
weather_loop  ─┤             └────────────┘            └─ WeatherBackground (QPainter)
lightning_loop ┘
```

- All overlays project through `geo.py` → guaranteed alignment.
- The map is GPU/raster-composited by Qt; no per-frame CPU reprojection.
- Data feeds never touch Qt widgets directly — they mutate `BoardState` under a
  lock and emit signals; the UI reads snapshots.

## Known constraints / future ideas
- **Lightning intensity** via Blitzortung `sig` station count (size/brightness).
- **Snow** has no dedicated animated background clip path (falls back to cloud/gradient).
- Icon **set-4 (SVG)** upgrade possible by re-pointing `WX_ICON_DIR` after conversion.
- Google Weather daily is capped at today + 3 on the current tier.
- To verify changes without taking over the screen: run headless with
  `QT_QPA_PLATFORM=offscreen` and drive `render()` / widget `.grab()` in a loop.
  (Headless has no system fonts, so on-map text shows as boxes there only.)

---

## 2026-06-21 (evening) — UI framing & polish

Driven by an annotated screenshot review against the NWS national QCd base
reflectivity map.

1. **Rounded corners on every panel.** Added `ui/rounded.py`. Two strategies, by
   necessity: the **wx/background stack** and **forecast strip** are matplotlib
   canvases we don't control, so we `setMask()` a rounded region (cuts the corner
   pixels) from their `resizeEvent`. The **map** is our own QWidget, so it keeps an
   antialiased `QPainterPath` clip in `paintEvent` (smoother curve than a 1-bit
   mask).
   - *Black-corner bug:* the map sets `WA_OpaquePaintEvent` and its background
     `fillRect` was *inside* the clip, so the rounded-off corner triangles were
     never painted and showed the un-cleared (black) buffer. Fix: `fillRect` the
     whole widget with `FIG_BG` **unclipped** first, then clip and draw.
   - *Radius:* now computed per-panel as `min(w,h)/2 * CARD_RADIUS_FRAC`
     (`rounded.max_radius`). `FRAC=1.0` is the geometric max (capsule, clips
     content); shipped at **0.25** → ~103px map / 52px wx / 29px forecast at 1080p:
     strongly rounded, nothing clipped. One knob in config tunes all panels.

2. **Map re-framed toward the NWS look, keeping the full Atlantic basin.** Measured
   the NWS shot (true Web Mercator, ≈ LON −119→−51, LAT 17→45, CONUS-centered).
   The user chose to keep tropical coverage, so instead of cropping to CONUS we
   trimmed the dead mid-Atlantic strip and recentered:
   `LON_W,LON_E −113.3,−48.2 → −116.0,−55.0` and `LAT_S −11.9 → 14.0`
   (`LAT_N 44.8` unchanged). West edge was pushed out (into Baja/SoCal — land, and
   closer to the NWS left edge) so trimming the east edge doesn't horizontally
   stretch the ~1.8:1 panel. Cape Canaveral now sits at ~(0.58, 0.57) of the map —
   center-ish, like Florida in the NWS frame. Stale basemap cache deleted; the
   extent-keyed filename means it re-fetches automatically on next launch.

3. **Resolved the "two suns" on the clear-day card.** The soft glowing disc + rays
   is the animated `SunImplementor` background (`ui/background.py`); the sharper
   sun-with-cloud was the static Google forecast **icon** drawn by `wx_panel`.
   Fix (user's call): keep the animation, **remove the static icon** from the
   current-conditions card — the animated background already conveys the condition.

4. **Only the current-conditions card loses its icon.** The hourly strip and the
   3-day outlook both keep their condition icons (each slot is a *different*
   future condition the animation can't represent). The animated background only
   covers the single *current* condition, which is why just the wx card is
   icon-free. (`ui/forecast.py` left as-is.)

5. **Bundled Apple SF Pro as the UI font.** Dropped `Fonts/` moved to
   `assets/fonts/` (47 faces: SF Pro Display / Text / Rounded). New
   `weather_kiosk/fonts.py` `install_fonts(app)` registers every face with both
   Qt (`QFontDatabase` + `app.setFont`) and matplotlib
   (`font_manager.addfont` + `rcParams`), called from `__main__.main()` after the
   QApplication exists but before any widget/figure is built. `config.FONT_FAMILY
   = "SF Pro Display"`. Verified regular + bold resolve to real SF faces (no
   fallback) and every panel renders.

6. **Text outline → drop shadow.** All app-drawn text swapped from an all-around
   outline to a single down-right drop shadow (light from upper-left → text reads
   as slightly raised). matplotlib panels (`wx_panel`, `forecast`) now use
   `pe.withSimplePatchShadow(offset=(off,-off), shadow_rgbFace="black")` via their
   `shadow()`/`_shadow()` helpers; the map (`map_panel._draw_text`) replaced its
   4-way black halo with one offset shadow.

7. **Left column rebuilt in native Qt (the big one).** The matplotlib `wx_panel`
   was deleted and replaced by `ui/conditions_panel.py` — a translucent `QWidget`
   of `QLabel`s over the animated background. This was the clean way to get three
   things matplotlib fights:
   - **Real blurred drop shadow** — each label has its own
     `QGraphicsDropShadowEffect` (true Gaussian blur), not a faked/abused effect.
     (The map + daily strip stay on the crisp matplotlib shadow for now.)
   - **Automatic, hands-free text contrast** — `ui/contrast.py` picks each label's
     colour from the WCAG luminance of the weather gradient sampled *behind that
     label* (`mapTo` → gradient position): dark ink on the light clear-day card,
     light ink at night. No colour picker, no user input (a hard project rule).
   - **Condense + restack** — current conditions tightened (stats as a 2×2 grid);
     the **hourly forecast moved here as vertical rows** (was horizontal columns
     in the bottom strip). `forecast.py` now draws only the daily outlook; the
     bottom strip's left half is intentionally empty/reserved for later.
   Layout in `main_window.py` is otherwise unchanged (same grid; the stack just
   holds the new panel). Verified: contrast flips correctly per gradient, hourly
   rows populate with icons, all panels render headless.
   - Watch live: many shadow-effect labels composited over a 30 fps background,
     and hourly readability over the particle layer — add a subtle scrim if busy.

8. **Shadow de-haze + daily outlook relocated.**
   - The per-label drop shadows were fogging the animation (the big temp had a
     ~20px black blur; ~30 labels stacked a dark haze).  Capped blur to ≤5px,
     offset 1px, alpha 120–130, contrast-coloured — they lift the glyph without
     muddying the particles.  (The purple card is just the *thunderstorm*
     gradient; on it the auto-contrast correctly picks dark text — white was only
     ~2.2:1.)
   - The daily outlook moved from the bottom-right to the **bottom-left** and was
     rebuilt compact (`forecast.py`: single axis, day / icon / precip / hi-lo, no
     range bar) so it fits col 0 (≈417px) and stays left of the map's vertical
     edge (verified 424 < 433).  `main_window` grid: `ForecastPanel` now occupies
     `(1,0)` only; the cell under the map `(1,1)` is the new empty/reserved space.

9. **Panels are now drag-resizable (windowed tooling).** Replaced the fixed
   `QGridLayout` with nested `QSplitter`s: a horizontal splitter (left column |
   right column) over two vertical splitters (conditions/daily and map/empty)
   that are kept mirrored so there's one logical row boundary. Drag any handle
   with the mouse to resize panels. The window itself is aspect-locked to 16:9
   (`config.LOCK_ASPECT`, enforced in `MainWindow.resizeEvent`; toggle 'L').
   Split positions persist (debounced) to `layout.json` and reload at startup;
   'R' resets to `config.SPLIT_LEFT_FRAC/SPLIT_TOP_FRAC`. Desktop now starts
   windowed at `config.WINDOW_W×H` (mouse/decorations available); `--fullscreen`
   and the Pi auto-detect still go fullscreen/kiosk.

10. **Background must not depend on the text (un-washed) + "Now" row removed.**
    - The auto-contrast picks dark text on a pale gradient and was pairing it with
      a *light* shadow; ~30 light blurred shadows fogged the animation white. Rule
      enforced: **only the text colour depends on the background — the text layer
      never alters the animation.** Shadows are now a fixed dark whisper
      (`QColor(0,0,0,90)`, no adaptive recolour); the gradient/particles show at
      full default vibrancy. (Readability still holds: dark text on the pale rain
      gradient is ~8:1 from colour alone.)
    - Dropped the redundant **"Now"** hourly row — the current weather is already
      the prominent block above. `parse_weather` returns the current slot + 7
      (`range(8)`); the conditions panel shows `hours[1:]`.
    - **Restored emphasis on current conditions**: temp 40→52pt, city 12.5→14pt.

---

## Session 2026-06-21 (night): darker precip palette, rain across the whole left column, panel separation, and a NWS/NHC alert ticker

11. **Cloud/gradient palette tuning (user).**
    - Day **thunder** gradient darkened to a storm-gray (`#3A4654/#353F49/#2A3147`).
    - All daytime **rain** conditions (the single `"rain"` gradient key) darkened
      and desaturated to blue-gray (`#6E7B88/#6A7480/#5F6878`).
    - Cloud *particles*: added `CloudImplementor.COLORS_PRECIP_DAY` and a new
      `"precip"` branch. Rain/snow/hail now draw **darker gray** clouds; only
      partly-cloudy and cloudy still show bright white clouds. Landed a mid value
      after a "tad too dark" note: `(180,189,199)/(162,172,184)/(142,153,166)`.

12. **Rain didn't render in the lower-left zone — fixed by a continuous left-column
    animation.** The `WeatherBackground` only lived behind the conditions card,
    so the daily-outlook card (bottom-left) had no animation. The daily outlook
    was **rewritten from matplotlib to native Qt** (`ui/forecast.py`,
    translucent QLabels + the same auto-contrast/drop-shadow as the conditions
    panel) and given its **own synced `WeatherBackground`** (second instance,
    `MainWindow._bg2`, driven alongside `_bg` in `_sync_background`). Both left
    cards now animate; the 4-day rows are sized to stay readable.

13. **Panels shrunk / separated proportionally.** Splitter handles are widened to
    `config.PANEL_GAP` (14px) and painted in `config.FIG_BG`, and the central
    margin matches, so the four cards read as separated tiles. The two vertical
    splitters are **no longer mirrored** — the right column has its own row
    boundary (`config.SPLIT_TOP_FRAC_RIGHT`) so the alert ticker stays a short
    strip while the daily card keeps real height. `layout.json` now stores
    `left_frac/top_l/top_r` (legacy `top_frac` still seeds both on load).

14. **NEW FEATURE — scrolling weather-alert ticker** in the bottom-right void
    (replaces the reserved empty cell).
    - `data/alerts.py` (daemon `alerts_loop`): pulls **NWS active alerts** for our
      point (`api.weather.gov/alerts/active?point=LAT,LON`) and **NHC Atlantic
      raw text** from the public RSS (`nhc.noaa.gov/index-at.xml` — carries the
      Tropical Weather Outlook + per-system advisory text). Cleans HTML, de-dupes,
      severe-first, capped at `ALERTS_MAX_ITEMS`. Refresh `ALERTS_REFRESH` (180s).
    - `state.py`: `alerts` list + `alerts_updated` signal + `update_alerts/
      fail_alerts/snapshot_alerts`.
    - `ui/alert_ticker.py` (`AlertTicker`): looping marquee, fixed left "⚠ ALERTS"
      badge (red when any item is severe), severe items tinted `COL_HIGH`.
    - Config: `ENABLE_ALERTS`, `NWS_ALERTS_URL`, `NHC_RSS_AT`, `ALERTS_REFRESH`,
      `ALERTS_MAX_ITEMS`, `ALERT_TICKER_SPEED/FPS`; `--no-alerts` CLI flag.

    NOTE: all of the above byte-compiles cleanly but has **not yet been run live**
    (GUI/network) — needs a visual pass to confirm rain over the daily card, the
    ticker scroll/looping, and the new gaps. A full polish pass is next.

---

## Session 2026-06-21 (polish): glass cards, merged left column, radar smoothing, map cleanup

This session ran the app live and iterated.  **Some earlier-in-the-day notes are
superseded below — see the corrections.**

15. **Frosted-glass cards (cross-platform, painted in Qt).**
    - Researched native options first.  `reference/pyqt-liquidglass-main` is
      **macOS-only** (wraps `NSGlassEffectView` on macOS 26+, else
      `NSVisualEffectView`; every entry point is a no-op off macOS).  The Windows
      libraries (pywinstyles, winmica, PythonBlurBehind) all call **DWM**, which
      blurs the *desktop behind the window*, not panels over our own animation —
      useless in a fullscreen kiosk and absent on the Pi.  Conclusion: in-app
      glass must be composited ourselves.
    - `ui/glass.py`: `frost()` = cheap downscale→upscale blur (GPU-free, Pi-safe);
      `paint_overlay()` = brightening tint + top specular sheen + 1px edge
      highlight.  `WeatherBackground.render_scene()` was split out of `paintEvent`
      so the scene can be drawn to an offscreen buffer.
    - Config `GLASS_PANELS` / `GLASS_FROST` / `GLASS_BLUR_SCALE` / `GLASS_TINT` /
      `GLASS_SHEEN` / `GLASS_EDGE`.  **`GLASS_FROST` defaults OFF**: the heavy
      blur hid the animation/rain, so the default is the crisp animation under a
      clear glass sheen.

16. **CORRECTION to item 12: the left column is now ONE card with ONE background.**
    The two-`WeatherBackground` (`_bg`/`_bg2`) approach was replaced by
    `_LeftCard(WeatherBackground)` in `main_window.py`, which hosts the conditions
    panel + a faint divider + the daily outlook as **translucent children of the
    background**.  Children of the bg (not stacked siblings) means the whole card
    repaints every frame, which fixed rain rendering inconsistently behind the
    text/icons.  `set_contrast_ref()` on both panels samples the gradient against
    the shared card height.  `_bg2` no longer exists.

17. **CORRECTION to item 13: `layout.json` now stores `left_frac` + `top_r` only.**
    With the left column merged there is no inner left splitter; only the right
    column (map / ticker) has a draggable row boundary.

18. **Row alignment.** Hourly and daily rows now place every cell with explicit
    `AlignVCenter` and a fixed-width icon column, so columns no longer drift and
    items in a row share a baseline.

19. **Rain bounds + density bug.** Drops lean ~20° right as they fall, so on the
    tall merged card the bottom-left starved.  `_RainDrop.reset` now extends the
    spawn range left by the lean distance (`h·tan20°`), and `_density_count(base,h)`
    scales drop/flake/hail counts to card height so a tall card isn't sparse.

20. **Dark & dreary daytime rain.** The `"rain"` gradient went mid-gray →
    `#3B434E/#333A44/#2A2F38`.  All 13 daytime rain WMO codes route to the single
    `"rain"` gradient + `"precip"` (gray) clouds; daytime thunderstorm uses the
    already-dark `"thunder"` gradient.  (Audited `_gradient_key`/`_condition_key`:
    identical 13-code sets, so they can't diverge.)

21. **Resize colour bug FIXED.** `WeatherBackground.resizeEvent` rebuilt the
    gradient with a **hardcoded cloudy code (3)** on every resize, so the
    animation colour changed on fullscreen↔windowed (and never matched non-cloudy
    conditions after the first resize).  Removed the rebuild — gradient colours
    are size-independent and `render_scene` re-points start/finalStop each frame.

22. **Map home marker.** `_draw_home_marker` (map_panel) draws a dot (white core +
    dark ring + halo) + `WX_CITY` label at `WX_LON/WX_LAT`.  `ENABLE_HOME_MARKER`.

23. **Radar: smooth client-side playback + more frames + speed.**
    - `state.snapshot_radar_frames()` returns the whole ordered frame list; the
      map converts to QImages once and runs a **continuous float position with
      cross-fade** (`RADAR_SMOOTH`) at `RADAR_RENDER_FPS` (20 fps), holding on the
      newest frame before looping (NWS-style pause).
    - Cap 12→16 so all available frames are kept.  **VERIFIED against the live
      API: RainViewer's free `weather-maps.json` carries 13 `radar.past` frames
      at 10-min steps over 2 h, and `radar.nowcast` is currently empty.**  (This
      corrects the old config comment that claimed "~1 hour at 5-min intervals".)
      A literal 20 *distinct* scans is not available from this source.
    - `RADAR_FRAME_DWELL` tuned to 275 ms (was 400; briefly 240).

24. **Map cleanup.** Removed `_draw_status` entirely — the "outlook area(s)" text,
    the "Radar HH:MMZ" timestamp and the "NHC HH:MM UTC" clock are gone.  Storm
    overlays, lightning and the home marker remain.

25. **Clock in the ticker badge.** `ui/alert_ticker.py`'s left badge is now a live
    12-hour clock (red while a severe alert is active) instead of "⚠ ALERTS".

26. **CORRECTION to item 14: the ticker shows severe NWS warnings only.**
    `data/alerts.py` now fetches **only NWS** active alerts for our point and
    keeps only true warnings (event ends in "Warning") or Severe/Extreme
    severity; watches/advisories/statements are dropped.  The NHC RSS text is
    disabled for now (`fetch_nhc` kept for later re-enable).  The `[NWS]` prefix
    was removed from the marquee.

(The "OPEN ITEM: not run live" from the night entry is resolved — the app has
been run live and iterated on this session.)

## Session 2026-06-21 (later): NHC off-view labels, glass on all three cards, radar timeframe audit

27. **NHC labels: off-view culling + accurate "Disturbance" label.**
    - A system whose location is off the visible map no longer gets a (misplaced)
      label.  `map_panel._in_view(lon, lat)` tests the point/centroid against the
      0..1 Mercator extent; the named-storm symbol+label and the disturbance
      symbol+number+pct now only draw `if self._in_view(...)`.  The outlook
      polygon can still clip into our area at the edge, but without a stray label.
    - `data/nhc.stype_label` no longer returns the literal "Unknown" for an
      unclassified NHC outlook point (no name / type / wind) — it returns
      **"Disturbance"**, which is what an unnamed 7-day-outlook system is.
    - Verified by compile only (no live Pacific/disturbance system to render).

28. **Glass treatment applied to ALL THREE cards (was left card only).**
    - The map panel and the alert ticker now call the same
      `ui/glass.paint_overlay(p, w, h)` the left card uses (subtle white tint +
      top sheen + 1.2px rounded rim), gated by the same `config.GLASS_PANELS`
      toggle, so the three cards read as one set.
    - **Map** (`ui/map_panel.py`): overlay drawn last in `paintEvent`, still
      inside the existing rounded clip, so the rim follows the same corners the
      map already clips to.
    - **Ticker** (`ui/alert_ticker.py`): overlay drawn after the marquee; the
      track clip is dropped first (`p.setClipping(False)`) so the glass covers the
      badge too, and the widget's rounded mask trims the rim to the corners.
    - Both reuse the shared `max_radius`, so the rim radius matches each card's
      corners automatically.  Done one card at a time per request to avoid bugs;
      all three compile.  This is the **clear-glass** overlay, not frost
      (`GLASS_FROST` stays OFF; only the left card has the offscreen-buffer frost
      path).  Verified by compile only — tint/sheen are subtle (~5% white tint,
      sheen fades out by mid-card) so legibility should hold, pending eyeball.

29. **Radar timeframe — audited against the live source, no change to behaviour.**
    Confirms item 23's numbers from the code: the loop shows the **last ~2 hours
    of observed radar** (~13 RainViewer `radar.past` scans, **10 min apart**), no
    nowcast/forecast frames.  Playback: each scan holds `RADAR_FRAME_DWELL`=275 ms
    with cross-fade, so one full loop ≈ **3.5–3.6 s**.  Freshness: manifest
    re-checked every 5 min (`RADAR_REFRESH`=300), a new scan appended ~every
    10 min, oldest drops off the 16-frame ring buffer.  Window is always
    "now − ~2 h → now".

---

## Session 2026-06-22 — left-column chart/tiles (reconciliation) + full day/dark visual overhaul

First, two pieces of work that had landed in code but were **never written up** —
recorded here so the log matches the tree:

30. **Left column rebuilt around a temperature curve + info tiles** (was vertical
    hourly text rows).
    - `ui/hourly_chart.py` (`HourlyTempChart`): an axis-less 24-hour temperature
      curve — Catmull-Rom spline, gradient area fill, a dot on every labeled hour
      (now + ~every 6 h) with the icon + precip% beneath, and a larger "now" dot.
    - `ui/info_tiles.py` (`InfoTilesRow`): three compact tiles filling the band
      above the weekly outlook — **SunArcTile** (sunrise→sunset dome + countdown),
      **HumidityTile** (270° gauge), **WindCompassTile** (rose + source arrow).
    - `ui/conditions_panel.py` now stacks: header block → curve → tiles.
    - `ui/forecast.py` daily rows went back to a **range bar** (Day · icon ·
      precip% · Low [bar] High) on one shared week scale.

Then the **full visual overhaul** (this session), driven by a concept/target
screenshot.  Important framing: the spec was written in web terms (CSS classes,
SVG gradients, canvas) but the app is **PyQt6** — every concept was implemented
natively (a mode → `QColor`/`QLinearGradient` palette; "remove the canvas/
particle background" → delete the animation engine).

31. **The animated weather background was removed permanently.**
    `ui/background.py` (the `WeatherBackground` QWidget + every implementor: sun,
    meteors, clouds, rain, snow, hail, wind) and `ui/contrast.py` (WCAG
    auto-contrast) were **deleted**.  Nothing animates the panel any more; there
    is no per-condition gradient and no luminance text-picking.

32. **`ui/theme.py` — new single source of truth for the two looks.**
    `mode_for(wmo_code, is_day)` picks `"day"` or `"dark"`; two frozen `Palette`s
    hold every left-column colour (panel bg, text tiers, precip accent, curve/
    fill/dots, tiles, weekly separators, ticker states).  `palette(mode)` returns
    one.  **Mode rule:** day requires daylight AND a non-dangerous condition; dark
    otherwise (night, or any of WMO 65/67/82/95/96/99 = heavy rain / thunder).

33. **Left card is now a static themed widget.**  `main_window._LeftCard` went
    from `WeatherBackground` subclass → plain `QWidget` that fills a **solid
    `#0f1520`** (dark) or a **`#1a8fe3`→`#5bb8f5` vertical gradient** (day), masked
    to the rounded card.  No glass on the left card (the map keeps its own glass
    rim — untouched).  `MainWindow._apply_mode()` drives card + conditions +
    forecast + ticker together; `_sync_background` computes the mode from weather
    on every refresh.

34. **Every left-column widget is palette-driven** (no auto-contrast):
    conditions labels (white; H/L + stat row stepped down in opacity), the curve
    (blue line/fill on dark, white on day; white now-dot, blue labeled dots, blue
    precip; white temp labels), the tiles (faint white-tint card on dark, more
    opaque frosted card on day so the sky shows through; amber/blue/teal accents
    on dark, pale-amber/white/white on day), the weekly rows (white + precip
    accent + faint per-mode **row separators**, newly added in `forecast.paintEvent`).
    Info-tile fonts bumped to the spec minimums (values ≥18px — humidity ≥20px;
    labels ≥13px); the sun countdown auto-shrinks to never clip the narrow tile.

35. **Alert ticker is mode-aware.**  Quiet = a faint translucent strip
    (`rgba(0,0,0,0.35)` dark / `0.18` day) with low-opacity white text; active =
    warning red `#b91c1c` (day: `rgba(180,60,0,0.75)`) or watch amber `#d97706`,
    white scrolling text, darker clock badge.  Its glass overlay was dropped.

36. **`config.py` tidied.**  Removed the now-dead `BREEZY_GRADIENTS` dict (31
    lines) and the left-panel constants that moved into `ui/theme.py`
    (`WX_BG/TEXT/SUB/PRECIP`, `CARD_BG`, `TILE_*`, `SUN_ARC/HUM_ARC/WIND_ARROW`),
    leaving pointer comments.  `TB_*` range-bar colours stay shared; map/NHC
    colours and `GLASS_*` (still used by the map) untouched.

37. **Sunset/sunrise timer now reflects the FORECAST LOCATION's local time**
    (user request).  `data/weather.py` `_iso_local` (which did `.astimezone()` →
    the *kiosk machine's* zone, so Cape Canaveral's 6:26a/8:23p showed as
    3:26a/5:23p on a Pacific dev box) was replaced by `_iso_to_tz(s, tz)` +
    `_location_tz(raw)`.  The location zone is a **fixed offset read from the
    API's per-hour `displayDateTime.utcOffset`** (e.g. `-14400s`) — dependency-
    free (no `tzdata` needed on Windows/Pi), accurate for the sun arc's ~1-day
    window.  All "today" reasoning (sun events, daily-strip today-exclusion, peak
    precip) is now anchored to `now_loc = datetime.now(loc_tz)`.  Verified: sun
    times resolve to `America/New_York` (6:26a / 8:23p) regardless of host tz.

**Verification.**  `debug_reports/verify_modes.py` builds the real window, injects
live weather, forces each mode + a severe-alert ticker, and grabs
`overhaul_dark.png` / `overhaul_day.png` / `overhaul_dark_alert.png`.  All render
clean; full package byte-compiles.  **Headless only so far** — not yet run on the
live Windows/Pi GUI since the overhaul (the map shows "Loading map…" in the
offscreen grab because the basemap thread isn't started there; it loads fine in a
real run, per the pre-overhaul `app_out.txt`).  Left-panel width and the radar map
were intentionally left untouched.

---

## Session 2026-06-22 — three modes, 9-section redesign, sun/moon tracker, day theme

38. **Theme system went from 2 modes → 3 (night / rain / day).**  `ui/theme.py`
    `mode_for()` now returns `MODE_RAIN` for any non-clear WMO code (overcast, fog,
    drizzle/rain/snow/sleet/thunder) at any hour, and for clear/mostly-clear/
    partly-cloudy (`_CLEAR_CODES = {0,1,2}`) returns `MODE_DAY` in daylight /
    `MODE_NIGHT` after dark.  `NIGHT` is the base look (was `"dark"`; `DARK = NIGHT`
    kept as alias).  A distinct `RAIN` palette (slate-gray gradient `#3a4048→#4a525c`,
    surround `#22262b`) was added.  `_PALETTES = {day, night, rain}`; M-key cycle is
    `auto → day → night → rain`.

39. **9-section visual redesign of the left column** (per a Cape-Canaveral
    reference): (1) a QPainter teardrop **map-pin** before the left-aligned city;
    (2) temperature drops the "F" (`84°`) and gains a **live condition icon** to its
    right (`conditions_panel`); (3) feels-like / H·L / stat row all left-aligned;
    (4) the tall chart became a **compact 118px hourly strip** (`hourly_chart.py`
    rewrite): time labels + icons + a Catmull-Rom temp arc with dots at **3-hour**
    stops (max 8) and a single peak-temp label; (5) **larger info tiles** (min h
    150) with a new sunrise block; (6) precip everywhere is bright `#4FC3F7`;
    (9) left panel widened to `SPLIT_LEFT_FRAC = 0.29`.

40. **Alert bar + map alert overlay.**  `map_panel` gained a bottom-left
    **active-alert count pill** ("N / Active Alerts", repaints on `alerts_updated`,
    inside the rounded clip).  The alert ticker was briefly converted to a static
    one-line banner, then **reverted to the scrolling marquee** at user request —
    now fully palette-driven (`ticker_*` colours) so it matches whatever mode is
    active.

41. **Sun tile reworked into a sun/moon transit tracker** (`info_tiles.SunArcTile`).
    The flat wide ellipse became a **circular half-dome** (radius capped at 26px).
    Day = amber sun riding sunrise→sunset; **night = a cool moon dot** riding last
    sunset→next sunrise (color + behavior swap).  The **next** upcoming event's clock
    is emboldened (14pt) with the following event muted beneath — flips automatically
    as each event passes; only future events are shown.  **Bug fixed:** the night
    branch checked `next_kind == 'sunrise'` but the parser emits capitalised
    `"Sunrise"`/`"Sunset"`, so the moon never drew; day/night is now derived from
    `sun_next_kind` (falling back to `is_day`).  Edge cases handled: post-sunset
    anchors to today's sunset, pre-dawn to yesterday's (`sunset − 1 day`).

42. **New day theme (replaces the old sky-blue/light-basemap DAY).**  Forked from
    `RAIN`'s structure, re-skinned to user spec: a **deep→light sky-blue vertical
    gradient** (`#1565c0 → #4a98de`), white text, **warm gold/amber accents** (curve
    `#ffce6e`, gold dots, amber sun+humidity arcs `#ffc24d`, gold wind needle).  It
    **shares the dark basemap** (`map_variant="dark"`) and frames the map with a
    deep-sky-blue surround (`fig_bg = #103e75`).  Precip stays the global `#4FC3F7`;
    because cyan blends into the bright card, `forecast._apply_mode_colors` gives the
    precip labels a **mode-aware drop shadow** (deep — blur 6, alpha 230 — in day;
    light — blur 3.5, alpha 90 — in night/rain).  The previous light Voyager basemap
    + `_style_day` recolor pipeline is now dormant (day uses the dark map) but left
    in place.

43. **Cleanup.**  `ui/background.py` confirmed gone; `debug_reports/` pruned to its
    reusable harness scripts (`smoke_modes.py` = day/night/rain, `smoke_alert.py` =
    active alert, `smoke_sun.py` = sun/moon tile, plus the older `smoke.py` /
    `verify_modes.py`); generated PNGs, transient `app_*.txt` logs, and all
    `__pycache__` removed.  Full package byte-compiles.

**Verification.**  `python debug_reports/smoke_modes.py` renders day/night/rain
clean (both basemap variants load + cache); `smoke_alert.py` confirms the scrolling
banner + map count pill; `smoke_sun.py` confirms the sun (day) and moon (night)
tracker with the correct emboldened next-event clock.  Still **headless-verified
only** — not yet run on the live Windows/Pi GUI this session.

---

## Session 2026-06-25 — Mapbox satellite basemap (redesign Phase 1)

Driven by an AI-generated mockup of the display (a satellite/terrain map + a
glassmorphism left card).  This is **Phase 1 of three**: (1) satellite basemap,
(2) full-bleed map behind floating panels, (3) glassmorphism.

44. **Basemap moved from ESRI dark-vector to Mapbox satellite.**
    - **Why not Google** (the obvious "same as our weather feed" idea): free by
      volume — we already hold a Maps Platform key for the Weather API (Tiles
      100k/mo, Static 10k/mo free) — but the **ToS forbids our exact pipeline**:
      no caching / bulk tile download, no compositing our own radar over the
      imagery / use "with or near a non-Google map", and attribution must stay
      visible.  Ruled out on licence, not price.  Mapbox's free 50k tiles/mo
      explicitly permits the compositing + caching.
    - `config.MAPBOX_*` + `data/basemap.py` `_source()`: the "dark" variant (the
      only one the live themes use) is Mapbox when `MAPBOX_TOKEN` is set (config or
      env var, env wins), else the keyless ESRI dark canvas so the app still runs.
      512px tiles @ zoom 5 (== 256px @ z6 in detail, but ~28 tiles vs ~84); one
      fetch → 2776×1641, cached.
    - **Style `mapbox/satellite-v9`** — pure satellite, **NO roads, NO labels**.
      satellite-streets-v12 was tried first but its baked-in road network + place
      labels were unwanted: the map carries **only** the Cape Canaveral home
      marker (`map_panel._draw_home_marker`), no other labels/markers.
    - **Dark "night-satellite" post-process** (`_style_satellite_dark`, applied at
      LOAD): desaturate + darken + deepen water, so it matches the mockup's dark
      mood AND makes green/yellow radar read over land.  Knobs in config
      (`SAT_DARK_BRIGHTNESS` 0.55 / `SAT_DARK_SATURATION` 0.70 /
      `SAT_DARK_OCEAN_BOOST` 0.45).  Only the **RAW** stitch is cached; the recolour
      is applied per-load, so re-tuning the look never re-fetches.  At 1.0/1.0/0.0
      it's a no-op, so a future custom dark Studio style could replace it cleanly.

**Verification.** Token validated end-to-end (28-tile fetch → stitch → crop →
cache → darken); preview rendered to a 2776×1641 PNG and eyeballed — clean dark
satellite, roads/labels gone, alignment correct (FL, Gulf, Cuba, Bahamas, Baja,
Great Lakes).  Not yet run in the live GUI this session; Phases 2–3 (full-bleed
map + glass) are next.

45. **Full-bleed map + floating panels (Phase 2).**  The splitter/tiles layout
    (nested `QSplitter`s + `PANEL_GAP` + `layout.json` drag-persistence) was
    replaced by a `_Stage` container in `main_window.py`: the **map fills the whole
    window** and the **left card + alert ticker float on top** as fixed-position
    overlays, sized from config fractions (`SPLIT_LEFT_FRAC` 0.29 card width,
    `STAGE_MARGIN` 14 inset, `TICKER_H_FRAC` 0.12 ticker height) — no gaps, no
    drag-resize (chosen: fixed kiosk positions for an unattended display).
    - `map_panel`: `FULLBLEED_MAP` skips the rounded-corner clip, the glass rim
      AND the bottom-left alert-count badge (the card covers that corner; the
      ticker carries alerts), so the map reaches the window edges square.
    - Removed: `_apply_splits/_load/_save/_reset_layout`, the debounced save timer,
      the R "reset layout" shortcut, and the now-unused `json` / `os` / `QSplitter`
      / `QTimer` imports.  `SPLIT_TOP_FRAC*` / `PANEL_GAP` constants are now unused.
    - Verified headless (`smoke_modes.py`): day + night + rain all render the
      full-bleed dark-satellite map with the floating card + ticker and the Cape
      Canaveral marker to the right of the card.  Card is still **opaque** — the
      glassmorphism is Phase 3.

46. **Glassmorphism on the card + ticker (Phase 3).**  The floating left card and
    the alert ticker now show a **blurred snapshot of the map behind them** under a
    palette-coloured darkening scrim — true backdrop-blur glass, matching the
    concept.  Built on the existing `ui/glass.py`:
    - New `glass.GlassBackdrop` (grab the map slice behind a panel → `frost()`,
      cached).  `_LeftCard` and `AlertTicker` each own one, pointed at the map by
      `_Stage`.  The card and the ticker's quiet strip share ONE
      `glass.paint_glass()` (backdrop → palette scrim at `GLASS_SCRIM_ALPHA`=175 →
      `paint_overlay` tint + edge rim) so they read as the same material; crisp content
      draws on top.  An active warning keeps the ticker a solid colour bar
      (legibility).  (The specular sheen was then dropped at the user's request —
      being height-relative it scaled to ~half the short ticker; `paint_overlay`
      is now just tint + a 1px edge rim, and `GLASS_SHEEN` was removed.)
    - Backdrop refresh: one `_Stage` `QTimer` at `GLASS_BACKDROP_FPS`=4 re-grabs both
      panels (the map is near-static, so a few/sec is far cheaper than per-frame).
    - **Crash fixed:** grabbing the map from a panel's `resizeEvent` re-enters Qt's
      paint path mid-layout and hard-crashes (exit 9, no Python traceback).  Deferred
      the re-grab with `QTimer.singleShot(0, …)` so it runs after the resize/show
      cascade.  (Note: `smoke_modes.py` can't capture the glass because its 4 Hz timer
      never ticks under `processEvents`; a representative render must force a
      `_stage._refresh_glass()` after the basemap loads.)
    - Verified with an offscreen glass render: night-quiet shows the map blurred
      through the dark-glass card + ticker; an active Tornado Warning shows the solid
      red ticker bar.  Cape Canaveral remains the only map marker.

The full three-phase redesign (Mapbox satellite → full-bleed → glass) now matches
the concept mockup.  Still **headless-verified only** — not yet run on the live
Windows/Pi GUI.

---

## Session 2026-06-29 — Open-Meteo weather + NHC disturbance fix

Two unrelated production failures seen on a live start: a `403` killing the
weather card ("Weather unavailable / HTTP Error 403: Forbidden") and a
mislabelled tropical disturbance on the map (a **red** marker reading the generic
word **"Disturbance"** over a system the NHC actually rates **10% / Low /
yellow**).

47. **Weather source moved Google Weather API → Open-Meteo.**  The 403 was
    `PERMISSION_DENIED` from Google: Google Maps Platform requires a **billing
    account on the key** for any call to authorise — there is no card-free path,
    and the response carried no `SERVICE_DISABLED` activation link, i.e. a key
    permission/billing problem, not a code bug.  Rather than set up Google
    billing, switched to **Open-Meteo** — free, **no API key, no billing
    account**, and it reports conditions **natively as WMO codes** (the language
    the whole UI already speaks), so the old `GOOGLE_COND_TO_WMO` table is gone.
    - `data/weather.py` rewritten.  `fetch_weather` now makes **one** request to
      `config.OPEN_METEO_BASE` (`hourly` + `daily`, `timezone=auto`, imperial
      units) and returns `{"om": <json>}`; was two Google calls per refresh.
      `parse_weather` reads Open-Meteo's **columnar arrays** (one list per
      variable, index-aligned to `time`) but its **output contract is byte-for-
      byte unchanged**, so every consumer (`conditions_panel`, `hourly_chart`,
      `forecast`, `info_tiles`, `main_window`) was untouched.
    - Location zone is a fixed offset from the response's `utc_offset_seconds`
      (Google's per-hour `displayDateTime.utcOffset` path replaced by
      `_local_dt`); still no `tzdata` dependency.  Removed `_google_cond_to_wmo`,
      `_location_tz`, `_iso_to_tz` and the now-unused `re` import.
    - `config.py`: added `OPEN_METEO_BASE`.  The Google constants
      (`GOOGLE_WEATHER_API_KEY/BASE`, `GOOGLE_COND_TO_WMO`) are now **legacy /
      unused** — left in place but dead.  The Google key in `secrets_local.py` is
      now a dead key (Mapbox token there is still live for the basemap).

48. **NHC tropical disturbances now render correctly.**  Root cause: NHC
    MapServer **layer 2 ("Seven-Day: Current Location", `NHC_LAYER_POINT`) holds
    GTWO *disturbance* markers, not named cyclones** — their props are only
    `prob2day`/`risk2day`/`prob7day`/`risk7day` (no storm name/type/wind).
    `map_panel._draw_nhc` treated every layer-2 point as a named storm:
    `classify_storm` returned `UNK` → `stype_label` rendered the generic word
    **"Disturbance"** and `storm_sym_key` fell through to the **red "TD"**
    symbol.  Worse, because `associate_systems` pairs every outlook area with its
    point, the *correct* disturbance branch (`elif area_feat`) **never ran**.
    - Rewrote the loop to **classify first**: `is_storm` is true only for a point
      with a real name or a known tropical `stype`; everything else renders as a
      disturbance — the chance-coloured **"X"** symbol (`dist_sym_key` →
      LOW/MED/HIGH), a **"Disturbance N"** label, and the **%** chance, drawn at
      the point location (more accurate than the polygon centroid) with prob read
      from the point, falling back to the area.  Genuine named storms come from
      the `AT#`/`EP#`/`CP#` track sublayers, never layer 2.
    - Off-basin systems are still dropped by the existing `_in_view` extent test
      (e.g. the live eastern-Pacific 70% system at −122.9°/10° is outside the map
      and draws nothing).

**Verification.**  Live `fetch_weather` + `parse_weather` for Cape Canaveral:
84.7 °F / feels-like 93.5°, native WMO codes (0/95/51/3), sunrise 06:28 / sunset
20:24 EDT in the location's zone, 24 hourly slots with `is_day` flipping at
sunset, a 4-day outlook.  Live NHC feed now classifies the Atlantic system as a
yellow **LOW** "X" / "Disturbance 1" / "10%", matching the official NHC product;
package imports clean.  As ever, **headless/data-verified only** — not yet seen
in the live GUI this session.
