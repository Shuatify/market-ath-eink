# Kindle Scribe research dashboard

Separate from the existing E1001 HTML and Pages workflow. No changes to `build.py`, `site/index.html`, `site/data.json`, or `.github/workflows/publish.yml`. Output is a native 1860 x 2480 grayscale PNG, intended for personal/LAN use. The default output directory (`scribe-output/`) is git-ignored. Do not publish live data or images without checking the relevant provider rights, especially ICE BofA data and Yahoo Finance.

## Run locally (from repo root)

```sh
python -m pip install -r requirements.txt -r requirements-scribe.txt
python -m scribe --demo
python -m scribe --demo --config scribe/profiles/breadth.json --output scribe-output/alternate.png
python -m unittest discover -s tests -v
# Live: uses existing build.get_data without writing E1001 files
python -m scribe
# Or consume a fresh, non-demo ATH data.json from the existing builder:
python -m scribe --ath-json site/data.json
```

On a Linux host install DejaVu Sans (e.g. `fonts-dejavu-core`); on macOS the renderer can fall back to Arial. You can specify font paths in the theme. The Kindle itself only needs to retrieve the PNG and display it; no Python on the Kindle is required. Actual device download, RTC schedule and LAN hosting are intentionally separate from this renderer. Serve the private output folder through your NAS's existing authenticated/LAN server, not public Pages. A live build will abort on ATH failure so it does not overwrite the previous PNG; macro failures show cached data with a warning or N/A. Source timestamps remain visible. `--refresh` bypasses the macro cache; use a single scheduled builder, not concurrent writers. Identical PNG output is not rewritten. Default VIX is the daily FRED close, not an intraday value.

## Configure, don't rewrite

`config.json` is the default profile; copy it to a new JSON file and run with `--config`. The renderer lays out weighted rows with weighted blocks. No header/footer in live mode. Supported views:

| View | Options | Example |
| --- | --- | --- |
| drawdown | symbols, columns, style (split/bar/number), bar_max, row_dividers (default true) | VOO, QQQ, SMH, QLD |
| table | metrics | BoC, CA 2Y, CA 5Y |
| chart | metrics (1–2 same-unit series), days, summary, shade_between, compact (single series), percentile_years (single-series chart) | US 10Y and Real 10Y with breakeven summary |
| number | metrics | VIX, HY spread |
| bar | percentage metrics, max | breadth above 200 DMA |

Dates appear once in each block header (a range when observations differ); ATH shows the earliest quote time if quotes differ. [C] means cached fallback, [S] means stale or other warning; missing values remain N/A. The default split ATH view puts days on the right and removes the progress bar. Metric labels can be overridden per block using `labels`, for example `{"us10":"US 10Y"}`. The default VIX and HY charts both display 365 days and use the same two-column summary: the metric label and bold current value on the left, and a right-aligned percentile label and equally sized bold percentile value on the right (5Y for VIX, 3Y for HY). Percentile summaries and `compact` are mutually exclusive; conflicting configuration fails validation. Compact charts without `percentile_years` retain their 30D change. FRED limits ICE OAS history to three years from April 2026; a ten-year rank is not available from this feed. Percentile uses the percentage of daily observations at or below the latest value (including ties and the latest observation) over the configured calendar-year window. It displays N/A if the first observation is more than 14 days after the start, there is a gap over 14 days, or fewer than 85% of expected weekdays are covered. Set `percentile_years` to a supported integer (1–30); remove it to hide the percentile. History requirements are inferred independently for each metric and its dependencies, with a 40-day buffer. Short-window refreshes preserve older cached observations. Each row and each block can have a positive `weight`; change them to change space allocation. Remove blocks or move them to change position. `change_days` sets the calendar-day comparison period. `cache_hours` defaults to six. `screen` fixes native size but allows margin and gap changes. `theme` controls fonts and common sizes. Unknown or unused view options and insufficient block geometry fail validation before fetching data. Text that cannot fit at minimum size fails rather than silently clipping. For drastic layouts you may need to rebalance weights. A profile can use only macro metrics and skip all Yahoo requests.

For example, to replace VIX with HY as a large number, set the corresponding block to `{"view":"number","title":"CREDIT STRESS","metrics":["hy"]}`. To show VIX history instead, use `{"view":"chart","title":"VIX","metrics":["vix"],"days":180}` and allocate enough height. For the full catalog see `metrics.py` (`CATALOG`); it contains 25 metric IDs, including optional IG, NFCI, CA10Y, US5Y/30Y, real5, Fed bounds, policy gaps and breadth. New derived metrics are declared by adding a catalog entry with its dependencies. The existing ATH semantics remain split-adjusted, dividend-unadjusted previous completed closing high; a positive number is a breakout relative to the previous reference, not a negative drawdown.

## Data sources and correctness

* BoC Valet: V39079 (target overnight), BD.CDN.2YR.DQ.YLD (2Y), BD.CDN.5YR.DQ.YLD (5Y), BD.CDN.10YR.DQ.YLD (10Y). https://www.bankofcanada.ca/valet/docs
* FRED CSV: DGS2, DGS5, DGS10, DGS30, DFII5, DFII10, DFEDTARL/DFEDTARU, VIXCLS, NFCI, BAMLH0A0HYM2, BAMLC0A0CM. https://fred.stlouisfed.org/ ; HY/IG spreads are ICE BofA OAS, converted from percentage points to basis points.
* Fed policy shown as midpoint, not effective rate; lower and upper bounds can be displayed independently. Derived spreads use observations from the same date only. The 30D change compares the last observation to the latest observation on or before that observation minus 30 calendar days, within a bounded tolerance. Missing values are not interpolated. Charts do not bridge gaps over 14 days. No rates are fabricated in live mode.
* Optional breadth profile requires externally calculated `breadth_sp500.csv` and `breadth_ndx.csv` in `--csv-dir`, each with `date,value` columns, percentage in [0,100]. Constituent retrieval and historical breadth calculation are not implemented; missing CSVs show N/A. Demo profile uses clearly marked synthetic values, not market data.
* E1001 ATH direct reuse: `build.get_data` or a supplied fresh `data.json` (rejects demo, missing/duplicate cards, invalid/future timestamps and stale quotes). Both input modes use the XNYS trading calendar: during the session accept regular-session bars up to 60 minutes old, or the prior completed close during the first 50 minutes; allow a confirmed daily close after 20 minutes. Outside the session/30-minute close grace, require the latest completed session's close or a regular-session bar within 15 minutes of that close. Correct the existing builder's fixed 16:00 daily timestamp on early-close days locally. Quote type and observation time remain displayed.

## Code organization

`metrics.py` catalog, types and calculations; `planning.py` per-metric history requirements; `sources.py` provider adapters/cache; `layout.py` profile validation and geometry; `style.py` shared grayscale and geometry tokens; `render.py` views with separate chart summary/plot methods; `ath.py` E1001 adapter and session freshness; `__main__.py` orchestration. `tests/test_scribe.py` exercises parsers, units, date alignment, cache fallback, invalid profiles, optional CSV inputs and rendering. Both example layouts can be generated offline with `--demo`.

## Shared GitHub Pages publication (opt-in)

The existing `Publish Market ATH Dashboard` workflow uses the original market gate, including early closes and the 30-minute closing window. The NAS dispatch command and cadence are unchanged. Once enabled, it builds E1001 first and reuses its live `site/data.json` for the Kindle PNG at `<Pages base URL>/scribe/dashboard.png`. There is no separate macro-only refresh. A single Pages artifact contains both outputs.

**Public-data permission:** this repository and its Pages site are public. Free access to Yahoo/FRED/ICE/Cboe data is not permission to redistribute it. Actions caches in a public repository may also be accessible to fork PR workflows. Before enabling this feature, confirm permission to publish both the PNG and cached source observations for all configured series (or use an appropriately licensed profile/private hosting). Set the repository Actions variable `SCRIBE_PUBLICATION_ENABLED=true` in Settings → Secrets and variables → Actions → Variables only after confirming this. The default is disabled. Disabling it removes the Kindle route on the next successful Pages deployment; delete any previous caches as appropriate. Never store credentials or private data in the cache. This opt-in is not a license grant.

On enabled main-branch runs, the workflow restores a rolling cache containing macro history and the last-good PNG, runs the existing six-hour TTL logic, and saves under a unique run key. It does not commit generated PNGs or source history to Git. If rendering fails, the publisher validates and stages the previous cached PNG, or retrieves the previous Pages PNG when the cache is missing/corrupt. If all recovery paths fail (including a renderer dependency installation failure), E1001 still publishes; the Kindle URL may be absent until a subsequent successful build. The device client must retain its last valid local image when a download fails. The cache is best-effort, not durable storage. The original market gate and Pages deploy job remain unchanged.

To test the publication wrapper offline: `python -m unittest discover -s tests -v`. PR CI does not run the live publication workflow. After enabling and merging, manually dispatch with `force=true` only if necessary, then check the Pages URL and workflow log. The first successful live build creates the Kindle route; no Kindle firmware or NAS changes are needed for this server-side phase.
