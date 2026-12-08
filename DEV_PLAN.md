# JinanFlow: development plan

> **Update 2026-12-08 (Beijing).** Gate 1 failed for Jinan, so the main study now runs on NYC (see `PLAN.md` §0). The design, rules and stage structure below still apply; Jinan-specific sources and H3 cells are replaced by NYC sources and TLC taxi zones. The final requirement-to-evidence checklist is the appendix of `docs/技术报告.md`.

`PLAN.md` covers what is built and why. This file covers how: architecture, conventions, data contracts, pipeline stages, tests, work breakdown and milestones. `PLAN_REVIEW.md` explains which requirement each design choice serves.

---

## 1. Architecture

```
 RAW (git-ignored)              CLEAN (git-ignored, private)        ALIGNED (shareable)          MODEL / EVAL
 ─────────────────              ────────────────────────────        ───────────────────          ────────────
 Jinan GPS (Tier A/B) ─S1─▶ gps_fixes ──S2─▶ pickup_events ───┐
                                       └──▶ gps_hourly_status ─┤
 Jinan AQ + station met ─S1─▶ aq_raw ─S2─▶ aq_station_hour ────┤
 Open-Meteo (fc_d1, oracle) ─S1─▶ wx_raw ─S2─▶ wx_point_hour ──┼─S3─▶ cells + PANEL ─S5─▶ features ─S6─▶ predictions ─S7─▶ tables / figures / cases
 OSM 2025-01-01 + bus stops ─S1─▶ fac_raw ─S2─▶ facilities ────┤         │
 State Council holiday notice ─S1─▶ holidays ──────────────────┘         └─S4─▶ QC report

 S0 provenance: every raw file → provenance/sources.yaml (URL, version, retrieval time, license, SHA-256)
```

**Privacy boundary:** everything to the left of `PANEL` that holds device IDs, plates or point coordinates stays in `data/raw` or `data/interim`. Only cell × hour aggregates cross the boundary.

### Conventions (each one enforces a competition rule)

| Convention | Rule it enforces |
|---|---|
| Join key everywhere: `cell_id` (H3 string) + `hour_start` (tz-aware Asia/Shanghai, labeled at hour start) | Unified spatial unit and time granularity |
| Every source declares its timezone and CRS in `sources.yaml`. Parse explicitly and convert in S2; WGS-84 internally. | Timezone conversion; spatial matching |
| Feature columns are prefixed by group: `g0__`, `wfc__`, `wobs__`, `aq__`, `geo__`, `hol__`, `ref_wx_oracle__`, `ref_fac_post__`. An experiment is a list of prefixes. | Ablations differ **only** in sources, under one frozen model config |
| Decision time is t (end of hour t); target = pickups in hour t+1. Every feature declares its availability lag. | No look-ahead (一)3 |
| Every output carries `config_hash` + `git_sha` (parquet metadata or JSON sidecar) | Reproducibility; traceability |
| Determinism: seeds in config; LightGBM `deterministic=true, force_row_wise=true`, fixed `num_threads` | Reproducible metrics |
| Secrets come only from env vars (`JN_CLIENT_ID`, `JN_SECRET`) read from a git-ignored `.env` | — |

---

## 2. Tech stack

**Python 3.11** (conda env `jinanflow`). Python 3.14 is installed on this machine, but wheels for the geo and ML packages trail new Python releases.

| Need | Package |
|---|---|
| 43 M-row GPS processing (per-device window functions) | `duckdb` |
| Tables | `pandas`, `pyarrow` |
| Spatial | `h3` (v4), `shapely`, `geopandas` |
| OSM `.pbf` clipping and tag extraction | `pyosmium` (or `osmium-tool` from conda-forge) |
| HTTP | `requests` (+ retry/backoff) |
| Model | `lightgbm` |
| Plots and maps | `matplotlib` (+ geopandas plotting) |
| Config | `pyyaml` |
| Tests | `pytest` |
| Holiday cross-check (optional) | `chinese_calendar` |

---

## 3. Configuration

`configs/default.yaml` holds every tunable; nothing is hard-coded in `src/`. Values marked ★ are set at Gate 1.

```yaml
study:
  bbox: [116.85, 36.55, 117.30, 36.78]   # ★ central urban districts
  period: [2025-06-01, 2025-07-31]       # ★
  tz: Asia/Shanghai
grid: {h3_res: 7, eval_min_mean_pickups: 1.0, neighbor_k: 1}
split:                                    # ★ chronological, test after train
  train: [2025-06-01, 2025-07-06]
  val:   [2025-07-07, 2025-07-17]
  test:  [2025-07-18, 2025-07-31]
  rolling_origin_folds: 3
missing: {source_missing_ratio: 0.30}     # vs median for that hour-of-week
gps: {max_speed_kmh: 120, max_transition_gap_min: 5, trip_min_min: 1, trip_max_h: 3, min_trip_km: 0.2}
availability_lag_h: {aq: 1, wobs: 1}      # use t-1; wfc uses previous_day1
model:
  objective: tweedie
  tweedie_variance_power: 1.3             # tuned once on G0 val, then frozen
  learning_rate: 0.05
  num_leaves: 63
  min_data_in_leaf: 100
  feature_fraction: 0.8
  early_stopping_rounds: 100
  seeds: [1, 2, 3]
```

`configs/experiments.yaml` is the single source of truth for the ablation:

```yaml
main:              # identical model config; only the prefix list differs
  G0:      [g0]
  G0+W:    [g0, wfc, wobs]
  G0+G:    [g0, geo]
  G0+W+G:  [g0, wfc, wobs, geo]
  G0+A:    [g0, aq]
  ALL:     [g0, wfc, wobs, aq, geo]
loo:
  ALL-W: [g0, aq, geo]
  ALL-A: [g0, wfc, wobs, geo]
  ALL-G: [g0, wfc, wobs, aq]
weather_split:
  G0+wfc:  [g0, wfc]
  G0+wobs: [g0, wobs]
reference:         # labeled; never in main tables
  R1_oracle_weather: [g0, ref_wx_oracle, wobs, aq, geo]
  R2_post_period_facilities: [g0, wfc, wobs, aq, geo, ref_fac_post]
```

`configs/semantic_map.yaml` holds:
- the functional taxonomy: parking 一/二/三级目录, OSM tags and bus/metro → L1 classes
- the canonical units
- the code dictionaries: GPS `state`, `aqi_level`, GB/T 2260 district codes

---

## 4. Data contracts

| Table | Location | Key | Columns | Privacy |
|---|---|---|---|---|
| `pickup_events` | interim | — | `event_ts`, `lon`, `lat` (WGS-84), `device_hash` (salted SHA-256), `gap_s`, `flags` | **private** |
| `gps_hourly_status` | interim | `hour_start` | `n_fixes`, `n_active_devices`, `latency_p50_s`, `latency_p95_s` (from `add_time − datetime`), `status` | aggregate |
| `aq_station_hour` | interim | `station_id, hour_start` | `pm25, pm10, o3, no2, so2, co, aqi_level, temp_c, rh, wind_ms, pressure_hpa, flags` | public data |
| `stations` | interim | `station_id` | `name, lon, lat, geocode_source` | public data |
| `wx_point_hour` | interim | `point_id, target_hour, variant` | `variant ∈ {fc_d1, oracle}`, `precip_mm, temp_c, apparent_c, rh, wind_ms, issued_before_h` | public data |
| `facilities` | interim | `fac_id` | `source, snapshot_date, lon, lat, class_l1, raw_category` | public data |
| `cells` | processed | `cell_id` | `district_code, centroid_lon, centroid_lat, area_km2, neighbors_k1, is_eval_cell` | shareable |
| **`jinanflow_panel_v1.0`** | processed | `cell_id, hour_start` (unique; complete grid) | as listed in PLAN §3.3 | **deliverable** |
| `features` | features/`<config_hash>` | `cell_id, t` | `y_next`, `y_next_status`, prefixed features, `split`, `fold`, slice labels | shareable |
| `predictions` | runs/`<exp>`/`<seed>` | `cell_id, t` | `y_true, y_pred, exp, seed, fold` | shareable |

---

## 5. Pipeline stages

Single entry point:

```
python -m jinanflow.pipeline --config configs/default.yaml --stage <name|all> [--from-panel PATH] [--dry-run]
```

Stage names: `provenance, ingest, clean, align, qc, features, train, evaluate, report`.

`--from-panel` is the **reviewer path**: it skips S0–S3 and starts from the submitted fused dataset. This is how reviewers reproduce every metric without access to the raw trip data.

### S0 provenance (`provenance.py`)
- `register <file> --source <id>` writes the SHA-256, URL, version, license, citation and retrieval time.
- `verify` re-hashes everything in `data/raw`.
- **Done when:** every raw file has an entry, and `verify` passes.

### S1 ingest (`ingest/`)
- **`jinan_portal.py`:**
  - (a) imports 库表 or 文件 exports downloaded by hand.
  - (b) API client: GET with `PAGE`/`PAGENUM`; headers `X-Client-Id`, `X-Timestamp` (ms), `X-Nonce`, `X-Signature = Base64(HMAC_SHA256(secret, id+ts+nonce))`. Resumable page checkpoints and retry with backoff. Used for Tier B and for the AQ dataset if file export is capped.
- **`openmeteo.py`:**
  - Use a ~0.1° point grid over the bbox (about 15 points).
  - Main source: the Previous Runs API, variables `*_previous_day1`.
  - Reference source: the Historical Weather (ERA5) and Historical Forecast APIs.
  - Request in GMT, convert to Asia/Shanghai, and cache the raw JSON in `data/raw/openmeteo/`.
- **`osm.py`:**
  - Download `china/china-250101.osm.pbf` and clip it to the bbox.
  - Extract POIs: amenity, shop, office, public_transport, railway=station, tourism, leisure.
  - Extract `highway` lines and write GeoParquet.
- **`holidays.py`:** transcribe the 国务院办公厅 2025 notice into `configs/holidays_cn_2025.csv`, including make-up workdays and the source URL. Cross-check with `chinese_calendar`.

### S2 clean (`clean/`)
- **`coords.py`:**
  - Conversions: GCJ-02 → WGS-84 (iterative inverse) and BD-09 → GCJ-02.
  - `detect_crs(points, osm_ref)`: for each hypothesis, compute the median nearest-neighbor offset between 公交站点 and OSM `bus_stop`, and pick the smallest. **The evidence goes into the QC report.**
- **`gps_pickups.py`** (duckdb SQL):
  1. Dedupe on (`deviceno`, `datetime`); drop null and out-of-bbox fixes; drop jumps implying more than `max_speed_kmh`.
  2. Decode `state` through the dictionary into an `occupied` flag.
  3. Within each device, ordered by time: pickup = previous fix empty and current fix occupied. If the time gap exceeds `max_transition_gap_min`, the event is flagged `uncertain`.
  4. Trip sanity: the occupied run lasts 1 min to 3 h and covers ≥ 0.2 km.
  5. Write `pickup_events` and `gps_hourly_status`.
  6. **Validation stats for QC:** trips per vehicle per day, trip duration and distance distributions, share of uncertain transitions, daily profile.
- **`aq.py`:**
  - Parse times; map to canonical units.
  - Drop negative or impossible values. Flag "stuck" sensors (≥ 6 identical hourly values).
  - Join station coordinates.
  - Split the columns into pollutants (→ `aq`) and meteorology (→ `wobs`).
- **`facilities.py`:** apply `semantic_map.yaml`, record each source's `snapshot_date`, and mark pre-period vs post-period.

### S3 align (`fuse/`)
**`grid.py`:**
- Fill the bbox with H3 cells.
- Precompute `neighbors_k1`, district codes and the `is_eval_cell` flag (train-period mean ≥ 1 pickup/h).

**`panel.py`:** build the complete grid (cells × hours) and fill it:

| Column(s) | Rule |
|---|---|
| `pickups` | count of events per cell-hour |
| `pickups_status` | from `gps_hourly_status`. Source-missing hours become NaN, never 0. |
| AQ and `wobs` | IDW (power 2; up to 3 stations within 15 km) to the cell centroid, plus an `imputed` flag |
| `wfc` and oracle weather | nearest weather point to the centroid |
| facilities | counts per class |
| holidays | by date |

The alignment-matrix table for the data description is generated automatically from `sources.yaml` + config.

### S4 qc (`qc/checks.py` → `reports/qc_report.md` + `qc_metrics.json`)
QC checks, each reported with **actual numbers**:

| Area | Checks |
|---|---|
| Missing and abnormal periods | Hour × day completeness heatmap; list of source-missing hours |
| Spatial matching | % of fixes out of bbox; % of pickups in eval cells; CRS detection offsets |
| Time alignment | Overnight trough near 04:00 local (a timezone sanity check); `issued_before_h ≥ 24` for every `wfc` row |
| Missing values | Per column, before and after imputation |
| Duplicates | — |
| Leakage | Result of the leakage test |
| Target validity | Pickup-detection validation stats |

### S5 features (`features/build.py`)
Rows are (`cell_id`, t), sorted by cell and time.

| Group | Features |
|---|---|
| Target | `y_next = pickups[t+1]`. Rows where the next hour is source-missing are dropped from training and evaluation. |
| `g0` | `y_l0` (= y_t), `y_l1`, `y_l2`, `y_l23`, `y_l167`; rolling mean and std over [t−23, t] and [t−167, t]; neighbor sums at t and t−23; `cell_id` as a categorical; hour, day of week and weekend flag **of t+1** (from the timestamp) |
| `wfc` | `*_previous_day1` for t+1; forecast rain-onset flag |
| `wobs` | Station meteorology at t−1 |
| `aq` | Pollutants at t−1; 24 h mean ending t−1 |
| `geo` | Static counts by class, k1-ring sums, road km, distance to center (pre-period sources only) |
| `ref_*` | Reference-only columns (oracle weather; post-period facilities) |
| Slice labels (**evaluation only, never features**) | `is_peak` (weekday 07–09, 17–19), `is_weekend`, `rain_obs` (oracle precip ≥ 0.1 mm/h), `heavy_rain` (≥ 2.5), `aqi_ge3`, `high_activity`, `night` |

Fit-on-train-only statistics (`high_activity` threshold, eval-cell set) are computed from the train split only.

### S6 train (`models/`)
- **`baselines.py`:** persistence, same hour yesterday, and cell × hour-of-week mean (from train).
- **`lgbm.py`:**
  - For each experiment × seed (× fold for rolling origin): fit on train, early-stop on validation.
  - Save the model, feature list and best iteration.
  - Predict on test, clipped at ≥ 0.
- **Hyperparameter tuning happens once,** on the G0 validation set (a small grid over `num_leaves`, `min_data_in_leaf` and `tweedie_variance_power`). Then config is frozen and its hash is recorded.

### S7 evaluate (`evaluation/`)
- **`metrics.py`:** MAE, RMSE, WAPE, and sMAPE on y > 0.
- **`slices.py`:** results overall and per slice, on eval cells and on all cells.
- **`bootstrap.py`:** ΔMAE against G0, paired and resampled by test day (1,000 resamples), with a 95 % CI.
- **`interpret.py`:** grouped TreeSHAP (`pred_contrib` summed by prefix), overall and per slice.
- **`robustness.py`:** outage test (blank one group at test time → NaN); forecast skill of `wfc` against `wobs`.
- **`scale.py`:** G0 and ALL at H3 resolutions 6, 7 and 8. Compare by WAPE and gain, since MAE isn't comparable across scales.
- **`cases.py`:**
  - Top-10 absolute errors and 3 clear wins, with keys and input values.
  - Error map per cell.
  - Rain-surge cells for the governance section.

### S8 report (`report/`)
Renders `reports/tables/*.csv|md` and `reports/figures/*.png`. Also generates the field dictionary and alignment matrix for `data_description.md`.

---

## 6. Tests (`pytest -q`; must pass before each milestone tag)

| Test | Asserts |
|---|---|
| `test_coords` | A known GCJ-02 ↔ WGS-84 pair round-trips with < 1 m error |
| `test_gps_pickups` | A synthetic track gives the expected pickups; duplicates are dropped; a long gap is flagged `uncertain`; a speed jump is dropped |
| `test_grid` | Points land in the expected H3 cell; the panel row count equals n_cells × n_hours |
| `test_panel_integrity` | Key is unique; `hour_start` is tz-aware; `pickups` is NaN exactly when status is `source_missing`; no negative counts |
| `test_no_leakage` | Perturbing every raw value after t leaves all features at t unchanged (on a synthetic panel) |
| `test_availability` | Every `wfc` row has `issued_before_h ≥ 24`; AQ and `wobs` lag ≥ 1 h; main geo snapshots predate the period start |
| `test_split` | max(train) < min(val) ≤ max(val) < min(test); no overlap; the same holds in every rolling fold |
| `test_experiments` | All groups resolve to identical model params; they differ only in the prefix list; no `ref_` prefix appears in main or LOO |
| `test_metrics` | Hand-computed MAE, WAPE and sMAPE match, including the zero-handling cases |

---

## 7. Work breakdown

Owners: **D** = data (ingest, cleaning, fusion, QC, data description); **M** = model (features, models, evaluation, analysis). Estimates are working hours.

| ID | Task | Owner | h | Depends | Done when | Slot |
|---|---|---|---|---|---|---|
| T01 | Repo skeleton, conda env, `.gitignore`, config loader, pipeline CLI with `--dry-run`, empty tests | M | 2 | — | `pytest` passes; `--dry-run` lists the stages; pushed | pre-window |
| T02 | Portal real-name registration, API token, Tier B application, Tier A sample + `state` dictionary | D | 2 | — | Sample checked: dates, fix interval, device count, CRS, state codes | pre-window |
| T03 | SDP login; check the 开发环境 for internet, compute and preloaded data | M | 1 | — | Written note in `docs/env.md` | pre-window |
| T04 | S0 provenance register/verify | D | 1 | T01 | `verify` passes | D1 18–19 |
| T05 | Tier A full pull + coverage profile | D | 3 | T02 | Coverage report → **Gate 1 (22:00)** | D1 18–22 |
| T06 | Open-Meteo ingest (fc_d1 + oracle) | M | 2 | T01 | Raw JSON cached and registered | D1 18–20 |
| T07 | AQ ingest + station geocoding | M | 2 | T01 | `aq_station_hour` + `stations` written | D1 20–22 |
| T08 | OSM 2025-01-01 clip + bus stops ingest | M | 2 | T01 | Facilities GeoParquet written | D1 22–24 |
| T09 | Holiday table | M | 0.5 | — | CSV with URL | D1 |
| T10 | CRS detection + conversion | D | 2 | T05, T08 | Offset evidence in QC | D2 08–10 |
| T11 | Pickup extraction + validation stats | D | 4 | T05, T10 | `pickup_events` + `gps_hourly_status`; test green | D2 10–14 |
| T12 | `semantic_map.yaml` + facilities classification | M | 2 | T08 | Every facility has a `class_l1` | D2 08–10 |
| T13 | Grid + panel v0 with status flags | D | 3 | T11, T07, T06, T12 | Integrity test green | D2 14–17 |
| T14 | QC v0 | D | 2 | T13 | `qc_report.md` with numbers | D2 17–19 |
| T15 | Feature builder + leakage and availability tests | M | 4 | T13 (stub panel earlier) | Tests green | D2 10–16 |
| T16 | Baselines + LightGBM G0 + one-time tuning on val | M | 3 | T15 | Config frozen; hash recorded | D2 16–20 |
| T17 | Experiment runner (prefix groups × seeds × folds) | M | 2 | T16 | `test_experiments` green | D2 20–22 |
| — | **Gate 2 (D2 12:00): final source decision** | both | — | T05 | Logged in `PLAN.md` | D2 12:00 |
| T18 | **Freeze dataset v1.0**: version, row count, time range, hash; auto-generated field dictionary + alignment matrix | D | 3 | T14 | Tag `dataset-v1.0` | D3 08–11 |
| T19 | Run main + LOO + weather-split + reference experiments | M | 2 | T17, T18 | All predictions written | D3 08–10 |
| T20 | Slices, bootstrap, rolling-origin backtest | M | 3 | T19 | Tables final | D3 10–13 |
| T21 | Grouped SHAP, outage test, forecast skill | M | 3 | T19 | Tables and figures final | D3 13–16 |
| T22 | Scale sensitivity (resolutions 6/7/8) | D | 2 | T18 | Table final | D3 11–13 |
| T23 | Case mining, error maps, descriptive analysis (rain vs dry, weekday vs weekend, by functional cluster), governance hot-spots | D | 3 | T19 | Figures and case table final | D3 13–16 |
| T24 | Drafts: `data_description.md` (D) and `analysis.md` (M) | D, M | 4 + 4 | T18–T23 | Drafts complete; tag `results-v1.0` | D3 16–22 |
| T25 | Clean-room reproduction: fresh clone + env → `--stage all`, plus the `--from-panel` path; runtime table into the README | D | 3 | T24 | Metrics reproduced exactly | D4 08–11 |
| T26 | Tech report ≤ 10 pages + architecture figure | M (+D) | 4 | T24 | PDF ≤ 10 pages | D4 08–13 |
| T27 | Package, run the PLAN §6 checklist, submit | both | 2 | T25, T26 | Submitted; tag `submission` | D4 13–15 (buffer to 17:59) |
| (stretch) | STGNN | M | — | everything frozen by D3 12:00 | Separate table, not in the main results | D3 only |

Load: roughly 19 h for D and 20 h for M before Day 4, which fits 2.5 working days.

---

## 8. Milestones

| Milestone | When | Exit criteria |
|---|---|---|
| M0 Ready | 12-07 18:00 | Skeleton pushed; env works; Tier A sample checked; Tier B applied for |
| M1 Raw in | 12-07 24:00 | All raw data local and registered; Gate 1 decided |
| M2 Panel v0 | 12-08 19:00 | Panel + QC v0; G0 trained |
| M3 Frozen config | 12-08 22:00 | Experiment runner + all tests green; model config hash recorded |
| M4 Dataset v1.0 | 12-09 11:00 | Tagged; the panel doesn't change after this |
| M5 Results v1.0 | 12-09 22:00 | All tables and figures final; drafts written |
| M6 Reproduced | 12-10 11:00 | Clean-room run matches; README runtimes filled in |
| M7 Submitted | 12-10 ≤ 15:00 | Checklist complete (target: 3 h before the deadline) |

---

## 9. Git and publication rules

**The repo `Chen-chen680/datadataforge` is PUBLIC.**

- Trunk-based on `main`: small commits, `git pull --rebase`. D and M own separate modules, which keeps conflicts rare.
- Tags: `dataset-v1.0`, `results-v1.0`, `submission`.
- `.gitignore` must exclude:
  - `data/raw/`, `data/interim/`, `runs/`, `.env`
  - `Setup_1.2.109.exe`
  - `SDP使用手册.docx`
  - `国数立方・数据资源开发利用共创平台方案.docx` (it contains personal contact details)
- **Fused panel:**
  - **Tier A** (unconditional source): it may be published with attribution. Attach it to a GitHub Release rather than committing it (it is likely tens of MB).
  - **Tier B** (conditional source): **never push the panel or any derived aggregate to the public repo.** The license forbids 公开传播 without authorization. Submit through the platform only, and confirm with 济南市交通运输局 first.
- No notebooks in the main path. Exploration can live in `notebooks/`, but every reported number must come from `pipeline`.

---

## 10. Runtime budget

These are estimates; replace them with measured times in the README at T25.

| Stage | Estimate |
|---|---|
| Tier A ingest + pickup extraction (43 M fixes, duckdb) | 5–15 min |
| Open-Meteo pulls (~15 points × 2 APIs × 61 days) | < 5 min |
| OSM clip (1.29 GB pbf) | 5–10 min |
| Panel + QC + features (~300–600 cells × 1,464 h ≈ 0.4–0.9 M rows) | < 5 min |
| LightGBM: 13 experiments × 3 seeds + 18 rolling-fold runs + 6 scale runs | 30–90 min on a laptop |
| Evaluation (bootstrap, SHAP, figures) | 10–20 min |

If Tier B is used (85 M orders over the paginated API), ingest time depends on the page-size limit. Measure it in the first hour after approval; that measurement decides whether Gate 2 is realistic.
