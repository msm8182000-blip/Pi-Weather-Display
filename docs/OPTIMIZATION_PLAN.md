# Weather Kiosk v2 — Optimization Plan

**Status (2026-06-29): Tiers 1, 2, 3, and 4 DONE. Tier 5 pending (needs a Pi profile).**
Repo footprint went from ~440 MB to ~33 MB; secrets are out of source; the dead
light-basemap path, matplotlib, and assorted dead constants/functions/signals are
gone; README + .gitignore now match the real architecture; and the duplicated
tile-fetch / icon-load / drop-shadow helpers are now shared modules
(`data/tiles.py`, `ui/icons.py`, `ui/effects.py`).

Findings from a full review of the code and assets (2026-06-29). Every item below
is backed by a concrete observation in the tree, not a stylistic preference.
Items are ordered by **impact ÷ risk**: the top tier is large, safe wins.

Measured baseline:
- Code: ~4,960 lines of Python across 24 modules.
- On-disk: `assets/` **398 MB**, `reference/` **36 MB**, `cache/` 5.3 MB,
  `debug_reports/` 2.2 MB. Total repo ≈ **440 MB**.
- The runtime actually loads: 26 PNG icons (112 KB), 7 NHC symbols (11 KB), and
  one font family. Everything else in `assets/` is dead weight.

---

## Tier 1 — Asset & dependency bloat (huge size win, near-zero risk)

### 1. Drop matplotlib entirely (dead dependency)
- **Evidence:** `grep` for `FigureCanvas`/`pyplot`/figure creation returns nothing.
  Every chart (`hourly_chart.py`, `forecast.py`, `info_tiles.py`, `map_panel.py`)
  is hand-drawn with `QPainter`. `map_panel.py:14` even states "No matplotlib."
  matplotlib survives only as `import matplotlib; matplotlib.use("QtAgg")` in
  `__main__.py:26` and font registration in `fonts.py:_install_matplotlib`.
- **Action:** remove the matplotlib import + backend call, delete
  `_install_matplotlib()`, drop `matplotlib` from `requirements.txt`.
- **Payoff:** removes a heavy import from startup (noticeably slow on a Pi) and a
  large transitive dependency. No behavior change.

### 2. Prune the font assets (308 MB → ~25 MB)
- **Evidence:** `assets/fonts/` is **308 MB** of 47 faces. Two are variable TTFs
  of **21 MB** and **20 MB** (`SF-Pro.ttf`, `SF-Pro-Italic.ttf`); the SF Pro
  Rounded weights are ~6.5 MB each. The app only ever uses
  `FONT_FAMILY = "SF Pro Display"` (`config.py:20`), and only Regular/Medium/
  Semibold/Bold weights are selected in code (`QFont(...).setBold(...)`).
  `fonts.py` registers **all 47** at every launch.
- **Action:** keep only the SF Pro Display weights actually rendered (~4–6 `.otf`
  files); delete the rest, including both giant variable TTFs and the entire
  Rounded/Text families. Register only the shipped files.
- **Payoff:** ~280 MB off disk and a much faster, lighter font-registration step
  at startup (this is real CPU on a Pi — registering 41 MB of variable fonts).

### 3. Prune the icon set (91 MB → ~120 KB)
- **Evidence:** `WX_ICON_DIR` points at `sets/set-2` only (112 KB, 26 PNGs).
  The rest of `google-weather-icons-main/` is unused: `sets/lottie` **68 MB**,
  `set-1/3/4/5/6`, `frame_cache/*.npz` (leftovers from the removed animated
  background), and the upstream README.
- **Action:** keep `sets/set-2/` + the icon license/attribution; delete the other
  sets, all lottie, and `frame_cache/`.

### 4. Remove `reference/` from the shipped tree (36 MB)
- **Evidence:** `README.md:52` says `reference/` is "Pure reference, not loaded at
  runtime" — `breezy-weather-main` (32 MB) and `pyqt-liquidglass-main`. Nothing
  imports it.
- **Action:** drop it from the repo (palette values already copied into
  `config.py`); if wanted, keep a one-line note pointing at the upstream URLs.

> Tiers 1 alone take the project from ~440 MB to roughly **1–2 MB** plus the
> generated `cache/`.

---

## Tier 2 — Security & correctness

### 5. Hardcoded API secrets in `config.py`
- **Evidence:** `GOOGLE_WEATHER_API_KEY` (`config.py:165`) is a committed literal
  with **no env fallback**. `MAPBOX_TOKEN` (`config.py:114`) embeds a default
  public token though it does read `MAPBOX_TOKEN` env first.
- **Risk:** anyone with the tree gets working keys → billing abuse / quota theft.
- **Action:** read both from env (`os.environ`) or a `.gitignored` `secrets.py` /
  `.env`; keep a clear "set this" placeholder in `config.py`. Rotate the exposed
  Google key. Add the secrets file to `.gitignore`.

### 6. The "light" (day) basemap path is dead but still fetched
- **Evidence:** all three palettes set `map_variant="dark"` (`theme.py` DAY/NIGHT/
  RAIN), so `MapPanel._variant` is never `"light"`. Yet `basemap_loop` still loads
  **both** variants (`basemap.py:222`), so on first run it fetches + recolours the
  Carto Voyager light stitch (`_style_day`) that is never displayed, and the
  day-mode lightning branch (`map_panel.py:501 day = _variant=="light"`) is
  unreachable.
- **Action (decide one):**
  - **(a) Remove:** stop loading `"light"`, delete `CARTO_VOYAGER_URL`,
    `_style_day`, `DAY_MAP_*`, and the `day` lightning branch — removes a startup
    fetch/decode and a chunk of code; **or**
  - **(b) Wire it up:** set `DAY.map_variant="light"` if the bright day basemap is
    actually wanted. Currently it's the worst of both: cost paid, nothing shown.

---

## Tier 3 — Dead code & stale docs (clarity, no behavior change)

### 7. Unused config constants (verified 0 references outside `config.py`)
`SPLIT_TOP_FRAC`, `SPLIT_TOP_FRAC_RIGHT`, `PANEL_GAP`, `CARD_RADIUS`,
`CARD_DIVIDER`, `GLASS_FROST`. The config comments already admit the splitter
constants are "now unused." Delete them and their doc blocks.

### 8. Dead functions / signals / tables
- `wmo_emoji()` and `wmo_label()` in `weather.py` are never called → and the
  `WMO_EMOJI` / `WMO_EMOJI_NIGHT` tables in `config.py` exist only for them.
- `anim_tick` signal (`state.py:23`) is defined and never emitted (the docstring
  confirms). Remove the signal; keep the recursion note as a comment.

### 9. README and `.gitignore` describe a removed architecture
- **Evidence:** `README.md` references `wx_panel.py`, `background.py`, "drag the
  splitter handles," `layout.json`, and the `R` reset-layout key — none exist.
  The real layout is the full-bleed `_Stage` (map fills window; card + ticker
  float) in `main_window.py`, with no splitters and no `layout.json`. The README
  also still lists matplotlib panels. `.gitignore` still lists `layout.json`.
- **Action:** rewrite the README "Project layout" + "Quick start/controls"
  sections to match (`conditions_panel.py`, `forecast.py`, `map_panel.py`,
  `theme.py`, full-bleed stage; controls are `Esc/F/F11/L/M`). Drop the
  `layout.json` ignore line.

---

## Tier 4 — Duplication / structure (maintainability)

### 10. Two near-identical tile fetchers
`_fetch_tile` is duplicated in `data/radar.py` and `data/basemap.py`, and both
implement the same stitch-canvas + `geo.crop_box` crop loop. Extract a shared
`data/tiles.py` (fetch one tile, stitch+crop a tile grid). ~80 lines de-duped and
one place to fix retry/timeout behavior.

### 11. Duplicated `_icon_pix` + `_PIX` cache
Identical in `ui/hourly_chart.py` and `ui/forecast.py`. Move to one module (e.g.
`ui/icons.py`) so both share a single pixmap cache instead of two.

### 12. Duplicated `_make_shadow`
Identical drop-shadow factory in `conditions_panel.py` and `forecast.py`. Hoist to
a shared UI helper.

### 13. `config.py` mixes concerns (373 lines)
Secrets + layout tunables + large `WMO_*` / `GOOGLE_COND_TO_WMO` lookup tables all
in one file. Optional: split the code/condition lookup tables into
`weather_kiosk/data/wmo_tables.py` so `config.py` is just tunables + endpoints.

---

## Tier 5 — Runtime efficiency (measure first; these need a Pi profile)

### 14. NHC fetches 17 ArcGIS layers every cycle, even when quiet
- **Evidence:** `nhc.fetch_all()` always queries the 2 outlook/point layers **plus
  all 15** `NHC_STORM_BASES` track layers (`config.py:160`). When there are no
  active named storms (most of the year) the 15 track queries return empty.
- **Action:** fetch the outlook area + point layers first; only query the storm
  track layers when a named-storm point is present. Saves ~15 HTTP requests per
  refresh. Verify the layer semantics before changing.

### 15. Continuous full-panel repaint + map re-grab/blur (the Pi's main CPU cost)
- **Evidence:** `MapPanel._tick` runs at `RADAR_RENDER_FPS = 20` and calls
  `self.update()` every tick **unconditionally**; separately, `_Stage` re-grabs the
  map and `frost()`-blurs it at `GLASS_BACKDROP_FPS = 4` for the card + ticker.
  Together these are a steady draw even when nothing is moving (single radar frame,
  no lightning, static NHC).
- **Action (after profiling):** when there is ≤1 radar frame *and* the lightning
  buffer is empty, stop the 20 fps repaint and fall back to event-driven `update()`
  on data signals; pause the glass timer when the backdrop hasn't changed. This is
  the biggest thermal/power lever for an always-on Pi kiosk. Measure
  before/after — don't change blindly.

### 16. Smoke tests live in a git-ignored folder
`debug_reports/smoke*.py` are useful render tests but `debug_reports/` is in
`.gitignore`, so they aren't version-controlled. Move the `.py` smoke scripts to a
tracked `tests/` (keep the generated PNGs ignored).

---

## Suggested order of execution

1. **Tier 1 (1–4)** — delete dead assets + matplotlib. Biggest win, safest; do in
   one pass and verify the app still launches and renders.
2. **Tier 2 (5–6)** — secrets to env + resolve the dead light-basemap path.
3. **Tier 3 (7–9)** — sweep dead constants/functions/signals, fix README/.gitignore.
4. **Tier 4 (10–13)** — de-duplicate (tiles, icons, shadow); optional config split.
5. **Tier 5 (14–16)** — profile on the actual Pi, then tune NHC fetch + repaint
   cadence with measurements in hand.

Nothing in Tiers 1–4 changes on-screen behavior; they shrink the footprint,
startup time, and surface area. Tier 5 is where real runtime/thermal gains live,
but it should be driven by a profile on the target hardware, not by guesswork.
