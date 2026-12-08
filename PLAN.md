# JinanFlow: competition plan

Track: 跨域数据集融合（城市治理行业）. Team: DataForge (2 people).
Development window: **2026-12-07 18:00 → 2026-12-10 17:59** (72 h).
Plan written 2026-12-07, before the window opens. The data-portal facts below were checked against data.jinan.gov.cn that morning.

> **Clock note.** The dev machine runs on Pacific Time. All times in this plan are Beijing time (Asia/Shanghai).

## 0. Decision log

| When (Beijing) | Gate | Decision | Evidence |
|---|---|---|---|
| 12-08 10:30 | **Gate 1: Tier A fails.** | Main study switches to **Tier C (NYC TLC)**, which the rules allow ("参赛者可自主选择城市或区域"). Jinan becomes a pilot chapter showing the same pipeline on the reference sources. | All 24 Tier A archives were downloaded anonymously and extracted, de-identified (46.2 M fixes, 6,995 devices). Full-fleet coverage exists only from 2025-06-24 19:00 to 06-26 22:00 (≈36 usable hours, with gaps), plus scattered fixes back to 2024-09. That is far too short for a chronological split with 24 h/168 h lags, and it contains no weekend. |
| 12-08 10:30 | Gate 2 (pre-empted) | Tier B is not used. Its approval status is unknown and it can't be accelerated; if approval arrives, the pipeline's source adapters allow adding it. | — |
| 12-08 22:00 | **User decision: Chinese city only** | Main study returns to **Jinan** on 网约车交易订单信息 (Tier B, needs the approved token). Period 2025-01-03..06-21: Open-Meteo day-ahead forecasts start 2024-01-19, portal AQ was bulk-loaded weeks to months late before 2024-10 (p50 36 h after), OSM Shandong snapshot 2025-01-02 05:21 local, AQ archive ends 06-22. NYC archived. | Jinan catalog export (3,896 entries): the GPS dataset is the only unconditional trip source; Shenzhen bike orders are offline ("该开放数据已经下架"). |

Data findings that matter for the reports:
- **Undocumented identifying columns.** The Tier A archives contain `sim`, `vehicle_no`, `driver_name` and `driver_card`, which the catalog doesn't list. The extractor never reads them and replaces `deviceno` with a salted hash.
- **Fixed-width padding.** Fields are padded to 255 characters (78:1 compression); `add_time` always equals the GPS time.
- **Air-quality coverage.** The AQ archives carry `s_createtime`, so publication latency can be measured rather than assumed.

### Tier C sources (verified reachable 12-08)

| Role | Source | Notes |
|---|---|---|
| Target | NYC TLC yellow + green trip records, 2025-03 → 2025-06 | Pickup time + zone |
| Spatial unit | TLC taxi zones (263) | |
| Weather forecast (`wfc`) | Open-Meteo Previous Runs (`*_previous_day1`) | |
| Station meteorology (`wobs`) + observed rain labels | IEM ASOS METARs for Central Park, LGA and JFK | Near-real-time, t−1 |
| Air quality (`aq`) | EPA AirNow hourly files | Near-real-time, t−1 |
| Geo | OSM dated extract `new-york-250101.osm.pbf` | Predates the period |
| Holidays | US federal holidays 2025 | Memorial Day in validation, Juneteenth in test, so the holiday group is testable |
| Oracle weather (R1 only) | ERA5 via Open-Meteo | Reference experiment |

---

## 1. What changed since 项目预案.md

| Topic | 项目预案 said | This plan | Why |
|---|---|---|---|
| Trip data | Taxi GPS + ride-hailing orders | Lead with the **unconditional** taxi GPS dataset; apply for the conditional ones in parallel; keep a gated fallback | Every Jinan trip dataset that has pickup locations is now 有条件开放 (catalog updated 2026-12-04). Approval within 72 h is unlikely. |
| Weather | Generic weather features | **Day-ahead forecasts** (Open-Meteo Previous Runs API, `*_previous_day1`) for the main results. Observed/reanalysis weather is used only as a labeled reference experiment and for slicing labels. | Rule (一)3: only use information available at forecast time. Reanalysis fails that rule. |
| Holidays | Listed under calendar features | Treated as its own **external source**, kept out of the baseline | The rules name the holiday calendar as an external source |
| Main model | LightGBM + STGNN | **LightGBM** is the main model. STGNN becomes a stretch goal, attempted only if everything else is frozen by Day 3 noon. | 72 h with 2 people. The rules say complex models are not required. Spatial structure is captured cheaply with H3 neighbor-lag features. |
| Report length | ≤ 9 pages | ≤ 10 pages (the official limit); aim for 9 | — |

---

## 2. Data sources

Every catalog page is `http://data.jinan.gov.cn/jinan/catalog/<id>`.

### 2.1 Target: trip demand (three tiers)

| Tier | Dataset (id) | Open | Rows | Period | Fields / access |
|---|---|---|---|---|---|
| **A: primary** | 出租车定位巡航历史数据GPS (`abf6a9865d77474cbb46828f1c30a88d`), 济南市交通运输局 | **无条件** | 42,870,833 | declared 2025-06 → 2026-05 | `deviceno, datetime, lon, lat, speed, mileage, direction, state, add_time`. Access is 库表 or 文件. A page download contains only the first 1,000 rows. The `state` dictionary is on the download page. |
| **B: apply now** | 网约车交易订单信息 (`eb6022516f5f4fca8b4f9846cf543bd6`) | 有条件 | 85,461,225 | 2023-08 → 2025-07 | `dep_time, dep_longitude, dep_latitude, on_area, …`. API `http://data.jinan.gov.cn/gateway/api/1/wycfycx` (GET, `PAGE`/`PAGENUM`; headers X-Client-Id / X-Timestamp / X-Nonce / X-Signature = Base64(HmacSHA256(id+ts+nonce))). |
| B (alt) | 出租车计价器信息 (`d1b97b0fd63c4de48bcc1528096f12b7`) | 有条件 | 13,390,867 | 2024-09 only | `on_time, on_lon, on_lat, …`. Coordinates may be gridded or reduced precision. |
| **C: fallback** | NYC TLC Trip Record Data (yellow + green) | open | — | choose a 2–3 month window | Already aggregated to 263 taxi zones (no coordinates, no privacy issue). Parquet download confirmed reachable from this network. The rules allow any city ("参赛者可自主选择城市或区域"). |

How Tier A is used:
- Derive pickups from `state` transitions (empty → occupied) per `deviceno`. The pickup is located at the first occupied fix.
- `add_time` is the ingestion time. Use `add_time − datetime` to show that lagged demand was actually available at forecast time.

Tier A risk:
- If spread evenly, 42.9 M points over 12 months is about 117 k points/day. That is far too sparse to detect pickups city-wide.
- The data may instead be dense over a short window, which would be too short for a temporal split.
- **Verify before the window opens** (§5, step P3).

Not usable: 出租车运营数据 has times and mileage but no locations. 出租车GPS数据 (1.2 B rows) is conditional and is served by API only.

### 2.2 External sources

| Domain | Dataset | Open | Notes |
|---|---|---|---|
| **Weather (main)** | Open-Meteo Previous Runs API, variables `precipitation_previous_day1`, `temperature_2m_previous_day1`, `relative_humidity_2m_previous_day1`, `wind_speed_10m_previous_day1`, `apparent_temperature_previous_day1` | CC BY 4.0 (free API is non-commercial) | Each value is a forecast issued ≥ 24 h before the target hour, so it was unambiguously available. Data starts 2024-01. Confirmed working for Jinan (36.67 N, 117.02 E). |
| Weather (reference only) | Open-Meteo Historical Forecast API; Historical Weather API (ERA5) | CC BY 4.0 | Used in the "oracle weather" reference experiment, and as **slicing labels** for rain hours. A label is not a feature, so this does not leak. |
| Weather (optional cross-check) | 济南市逐小时预报信息数据 (`e65b0afead174d7cb1cf43a85e3ccd37`) | 无条件, 20.4 M rows, 2024-04 → 2025-07 | Has `ISSUETIME`/`PREDICTIONTIME`, but the catalog's field metadata is scrambled and no precipitation field is visible. Use only if Open-Meteo fails. |
| **Air quality** | 济南市空气质量在线监测数据 (`c98ead618cf846a7aff667311e834228`), 济南市生态环境局 | 无条件, 8,432,032 rows, **2024-04 → 2025-07** | Hourly per station: `pm25, pm10, co, o3, so2, no2, no, aqi_level`, plus wind, temperature, pressure and RH. **No station coordinates**: geocode the national and provincial stations (positions are public) or match against OSM. Use values at t−1 only. The station meteorology goes to the **weather** group as `wobs`; the AQ group holds pollutants only, so the ablation doesn't mix domains. |
| **Geo / facilities (main)** | 济南市公交站点 (`db88feae403a481cb12e73e73517d59c`, 12,864, lng/lat, snapshot 2025-04) · OSM **dated** extract `https://download.geofabrik.de/asia/china/china-250101.osm.pbf` (1.29 GB, confirmed downloadable; ODbL) for POIs and road density | 无条件 / ODbL | Both were published before a June 2025 start, so they satisfy rule (一)3. |
| Geo (reference only) | 济南市全市停车场信息 (`46ff00884617482f8335403e892d7eef`, 18,040, lng/lat + category) · 地铁站点出入口信息 (`5e95c7ebf68d48439e00cfd4a9ac1069`, 143, no coordinates) | 无条件 | Snapshots from 2025-06 to 2026-05 postdate the forecast time, so they are used only in the labeled reference experiment R2. |
| **Holiday** | 国务院办公厅 notices on 2025 (and 2026 if needed) holiday arrangements, including 调休 make-up workdays | public | Published months in advance, so no leakage. |

**Time-overlap constraint.** Air quality ends 2025-07. If Tier A really starts 2025-06, the period with every source available is **2025-06-01 → 2025-07-31** (61 days, covering summer storms and the rainy season, which suits the rain analysis). If Tier A turns out to cover a different period, drop Jinan AQ: weather alone satisfies "at least one other domain".

**Coordinate systems.** Chinese sources are often in GCJ-02, while OSM and Open-Meteo use WGS-84. The offset of 300–500 m matters on a ~1 km grid. Check by overlaying 济南市公交站点 on OSM bus stops, then convert everything to WGS-84.

---

## 3. Design

### 3.1 Units and target
- **Space:** H3 resolution 7 (~1.2 km edge) over the central urban districts (历下, 市中, 槐荫, 天桥, 历城 core). The headline metrics use the *evaluation cell set*: cells with mean ≥ 1 pickup/h in train. The all-cell results are reported too.
- **Time:** 1-hour bins in Asia/Shanghai, labeled by the hour start.
- **Target:** pickups in cell *i* during hour *t+1*, using only information available by the end of hour *t*. Horizon = 1 h.

### 3.2 Missing is not zero
- An hour is flagged **source-missing** when the city-wide count of GPS fixes or active devices falls below 30 % of its median for that hour-of-week. For those hours, target = NaN, and they are excluded from the training loss and from evaluation.
- In a normal hour, a cell with no pickups is a **true zero**.
- The fused panel carries the `pickups_status ∈ {observed, source_missing}`, `aq_imputed`, and `weather_source` columns.

### 3.3 Fused dataset (deliverable 1)
One aligned panel at `data/processed/jinanflow_panel_v1.0.parquet` (+ CSV). It stores aligned *values*; lag and rolling features are rebuilt by code.

Columns:
- `cell_id, hour_start, pickups, pickups_status, active_devices`
- `fc_precip_mm, fc_temp_c, fc_rh, fc_wind, fc_apparent_temp` (day-ahead forecasts for `hour_start`)
- `obs_temp_c, obs_rh, obs_wind_ms, obs_pressure_hpa` (station meteorology for `hour_start`, IDW to the cell; lagged at feature time)
- `aq_pm25, …, aq_level` (station-interpolated by IDW to the cell centroid), `aq_imputed`
- `n_bus_stops, n_parking, n_metro_exits, n_poi_<cat>, road_km, dist_center_km`
- `is_holiday, is_makeup_workday`
- `split`

Also record the version, row count and time range.

### 3.4 Features, grouped by source (ablation = drop a group)

| Group | Features |
|---|---|
| **G0 baseline** (trip history + timestamp only) | Lags of 1/2/3/24/168 h; 24 h and 168 h rolling mean/std (shifted); neighbor-ring (k=1) lag-1 and lag-24 sums; cell id (categorical); hour, day of week, weekend flag (from the timestamp) |
| W weather = `wfc` + `wobs` | `wfc`: day-ahead forecasts of precipitation, temperature, apparent temperature, RH and wind for hour t+1, plus a forecast rain-onset flag. `wobs`: station meteorology at t−1 (temperature, RH, wind, pressure; IDW to the cell). |
| A air quality | Pollutants only: t−1 values of PM2.5, PM10, O3, NO2 and AQI level; 24 h mean |
| G geo | Facility counts per cell by **unified functional class** (§3.10), with k=1 ring sums; road km; distance to center. Main uses only pre-period snapshots. |
| H holiday | Holiday and make-up-workday flags, day-before-holiday flag. **Left out of the main ablation** unless the test range contains a holiday: a June–July 2025 test window has none, so the group would be untestable. |

### 3.5 Models
- **Naive references:** persistence (y_t); same hour yesterday; cell × hour-of-week mean from train.
- **Main:** a global LightGBM over all cells, with Tweedie objective.
  - Hyperparameters are tuned once on the G0 validation set, then **frozen for every group**.
  - Every group uses the same early-stopping rule; report the chosen number of rounds.
  - Use 3 seeds and average them.
- **Stretch:** STGNN only if everything else is frozen by Day 3 12:00.

### 3.6 Split (chronological, no random split)
Example for June–July 2025:
- train 06-01 → 07-06
- validation 07-07 → 07-17
- test 07-18 → 07-31

Choose the final dates once coverage is known. Scalers, cell means and any other statistics are computed on train only. The test set is never used for tuning.

### 3.7 Ablation groups
Main table. The first four are the rule's recommended set for a plan that fuses weather and geo. **Confirm against the full rules text on the platform**: the local copy is truncated.

| Group | Sources |
|---|---|
| G0 | baseline |
| G0+W | + weather |
| G0+G | + geo |
| G0+W+G | + weather + geo |
| G0+A | + air quality |
| ALL | W + A + G |

Further runs:
- **Leave-one-out:** ALL−W, ALL−A, ALL−G, to show which sources complement each other.
- **Weather-source split:** G0+`wfc` vs G0+`wobs`, which feeds the reliability analysis (§3.11).

**Reference experiments (labeled, excluded from main results):**
- **R1 oracle weather:** ALL with *observed* weather (ERA5 / Historical Forecast) in place of `wfc`. It gives an upper bound on what better forecasts would add.
- **R2 post-period facilities:** ALL plus the 2025-06 → 2026-05 parking and metro snapshots.

### 3.8 Evaluation
- **Metrics:** MAE (primary), RMSE, WAPE, and sMAPE on y>0 only (sMAPE is undefined at zero).
- **Slices:**

  | Slice | Definition |
  |---|---|
  | Weekday peak | 07–09 and 17–19 |
  | Weekend | Saturday–Sunday |
  | Rain | observed precipitation ≥ 0.1 mm/h; heavy rain ≥ 2.5 mm/h |
  | Pollution | AQI level ≥ 3 |
  | High-activity cells | top 10 % of cells |
  | Night | 00–05 |

- **Significance:** paired bootstrap of ΔMAE vs G0, resampled by test day (1,000 resamples) with a 95 % CI.
- **Cases:**
  - the 10 largest-error cell-hours, each with its cause (rain onset, events, data gaps)
  - 3 clear success cases
  - an error map by H3 cell
- **Descriptive analysis** (task 2): demand profiles for weekday vs weekend and rain vs dry, by cell type (cluster cells on facility mix).
- **Supplementary rolling-origin backtest:** 3 chronological folds, each test fold after its own training data, with the same config for every group. It gives the small rain and pollution slices more support. Report it separately from the main test.
- **Cases are checkable:** each case lists `cell_id`, `hour_start`, actual, predicted, and the input values behind it.
- **Governance use (服务配置):** the cells and hours where rain or peak demand surges beyond the baseline's prediction, translated into dispatch and taxi-stand implications.

Expectation to manage honestly: with strong lag features, external sources usually add only small gains overall. The story will be in the rain, peak and sparse-cell slices. The 项目预案 target of 5–10 % MAE is not guaranteed, and the rules reward evidence over size of gain.

### 3.9 Leakage controls (QC item)
- Every rolling or lag feature is built with an explicit shift.
- A unit test perturbs all values after time t and asserts that the features at t are unchanged.
- Weather uses `_previous_day1` only. AQ uses t−1 only.
- Tier A latency check: the distribution of `add_time − datetime` shows the lag-1 demand was available.
- Static data is used in the main results only if its snapshot date precedes the study period (see the geo rows in §2.2).

### 3.10 Alignment matrix and semantic layer (task: 时间、空间和语义)
The data description includes one row per source, giving:
- native time granularity
- native spatial support (point, station, model grid, polygon)
- timezone and CRS
- alignment operation (count, IDW, nearest grid point, point-in-cell)
- availability lag (observation → publication → use)
- join key: `cell_id`, `hour_start`

The semantic layer lives in `configs/semantic_map.yaml`:
- **Unified functional taxonomy:** parking 一/二/三级目录, OSM tags and bus/metro → transport, commercial, food, residential, education, medical, office, leisure/scenic, public service.
- **Canonical units:** mm, °C, %, m/s, µg/m³, and CO in mg/m³.
- **Code dictionaries:** GPS `state`, `aqi_level`, and district codes normalized to GB/T 2260.

### 3.11 Source reliability and interpretation
- **Reliability profile per source:** completeness, latency, and consistency. Example: forecast skill of `wfc` measured against the station observations `wobs`.
- **Outage test:** blank one group in the test set and measure how much worse MAE gets. This shows whether the model degrades gracefully when a source is missing.
- **Grouped TreeSHAP:** LightGBM `pred_contrib` summed by group, reported overall and per slice (rain vs dry, peak vs off-peak).

### 3.12 Choice of scale (rationale required by the rules)
- Run G0 and ALL at H3 resolutions 6, 7 and 8. Report the zero ratio, WAPE and the fusion gain at each scale.
- Resolution 7 is the default because it balances sparsity against usefulness for governance. These results are the evidence for that choice.

---

## 4. Repository layout (full detail in `DEV_PLAN.md`; the review is in `PLAN_REVIEW.md`)

```
datadataforge/
  README.md                 run guide: env, run order, inputs/outputs, runtime (deliverable 4)
  CLAUDE.md  PLAN.md
  environment.yml           Python 3.11 (geo/LightGBM wheels lag on 3.14)
  configs/default.yaml      bbox, H3 res, period, split dates, feature groups, LGBM params
  provenance/sources.yaml   per source: URL, publisher, license, citation, version,
                            retrieval time, SHA-256 of each raw file
  data/raw/  data/interim/  git-ignored, never committed or submitted
  data/processed/           fused panel (deliverable 1)
  src/jinanflow/
    ingest/   jinan_portal.py  openmeteo.py  osm.py  holidays.py
    clean/    gps_pickups.py  aq.py  coords.py (GCJ-02 → WGS-84)
    fuse/     grid.py  panel.py
    features/ build.py         (grouped by source)
    models/   baselines.py  lgbm.py
    evaluation/ metrics.py  slices.py  bootstrap.py  cases.py
    qc/       checks.py        → reports/qc_report.md
    pipeline.py                one entry point: python -m jinanflow.pipeline --stage <name|all>
  tests/      test_no_leakage.py  test_panel_integrity.py
  reports/    data_description.md  tech_report (≤10 p)  analysis.md  figures/  tables/
```

`.gitignore` must exclude:
- `data/raw`, `data/interim`
- `Setup_1.2.109.exe`: 246 MB, above GitHub's 100 MB limit
- `SDP使用手册.docx`: it contains access-seed information
- `国数立方・数据资源开发利用共创平台方案.docx`: it contains the team lead's phone number and email

**The GitHub repo is public.** Anything committed is published.

---

## 5. Schedule

Two owners:
- **D** (data): ingest, cleaning, fusion, QC, data description
- **M** (model): features, models, evaluation, analysis

### Pre-window: now → 12-07 18:00 (admin and verification only)
- **P1 (D)** Register and complete real-name verification on data.jinan.gov.cn. Create an API token (用户中心 → 我的令牌).
- **P2 (D)** Submit 目录申请 for 网约车交易订单信息 (and 出租车计价器信息) using the security-commitment template.
  - Application scenario: non-commercial competition research.
  - Outputs: region × hour aggregates only.
  - Commitments: no re-identification; data destroyed after the project.
- **P3 (D)** Download the Tier A sample and the `state` dictionary. Check:
  - real dates covered
  - fix interval per device
  - number of devices
  - coordinate system
  - meaning of the state codes
- **P4 (M)** Test the SDP login and the 开发环境. Find out whether it has internet access, compute, or preloaded data. If it has no internet, all pulls must run locally and be uploaded.
- **P5 (M)** `git init`, `.gitignore`, environment and skeleton, then push to GitHub.

### Day 1: 12-07 18:00 → 24:00
- **D:** Pull Tier A in full (库表/file), with SHA-256 hashes in `sources.yaml`. Profile the coverage.
- **M:** Pull Open-Meteo (`previous_day1` + reference archive) for a grid of points over the bbox, the AQ dataset, facilities and OSM. Build the holiday table.
- **Gate 1 (22:00): is Tier A usable?**
  - It needs ≥ 4 weeks of continuous coverage and enough fixes to see state transitions.
  - Yes → fix the study period.
  - No → wait for Tier B until Gate 2 and prepare Tier C in parallel (M pulls the NYC TLC files).

### Day 2: 12-08
- **D:**
  - Morning: coordinate-system check; pickup extraction; H3 grid; cleaning rules.
  - Afternoon: panel v0 with status flags; first QC report.
- **M:**
  - Morning: feature builder with source groups; leakage test; naive baselines.
  - Afternoon: LightGBM G0 on panel v0; ablation runner (one config, group list).
- **Gate 2 (12:00): Jinan or Tier C?**
  - Tier B approved and pullable today → swap in ride-hailing orders as the target.
  - Otherwise stay on Tier A, or switch to Tier C if Gate 1 failed.
  - After this gate the source does not change again.
- **Evening:** freeze the split dates and LightGBM hyperparameters on G0 validation.

### Day 3: 12-09
- **Morning:** **freeze dataset v1.0** (no more changes to the panel). D writes the data description and field dictionary.
- **Daytime:** M runs all ablation groups × 3 seeds, slices, bootstrap CIs, error maps and case mining.
- **Afternoon/evening:**
  - D drafts the tech-report sections on data processing and QC.
  - M drafts the analysis report: role of each source, condition analysis, cases, limitations.
- **Stretch:** STGNN only if everything above is done by 12:00.

### Day 4: 12-10 → 17:59
- **By 12:00:** clean-room reproduction (fresh clone + env → `pipeline --stage all`), recording the runtime of each stage for the README. Compare the reproduced metrics with the reported tables.
- **By 15:00:** finish the tech report (≤ 10 pages) and analysis report; package the submission.
- **15:00–17:00:** final check against the deliverables checklist (§6) and submit. Keep the last hour as a buffer.

---

## 6. Deliverables checklist (maps to 参赛说明 验收标准)

| # | Deliverable | File | Must include |
|---|---|---|---|
| 1 | Fused dataset | `data/processed/jinanflow_panel_v1.0.parquet` + CSV | version, row count, time range |
| 2 | Data description | `reports/data_description.md` | region, target and horizon; span; per-source record with license, citation, URL, version, SHA-256; the dataset's own terms of use; H3 unit and join rules; field dictionary (name, type, unit, meaning, source, missing rule); split; QC results |
| 3 | Tech report ≤ 10 pages | `reports/tech_report.pdf` | data processing, algorithms, architecture, baseline vs fusion design |
| 4 | Code + run guide | `src/`, `configs/`, `README.md` | dependencies, run order, inputs/outputs, runtime per stage |
| 5 | Comparison results | `reports/tables/` | every group under the same config, test range and metrics; overall + per-slice; bootstrap CIs |
| 6 | Analysis report | `reports/analysis.md` | role and applicable conditions of each source; changes at peak, weekend and rain; success and failure cases; limitations |

QC must show actual numbers for:
- missing and abnormal periods (heatmap of hourly completeness)
- spatial match rate (% of pickups inside the evaluation cells; % of fixes out of bbox)
- time alignment (timezone check; forecast issue time < target hour)
- missing values per column
- leakage test results

---

## 7. Compliance and privacy

- Raw GPS and order rows, `deviceno`, `car_id`, `vehicle_no` and exact coordinates stay in `data/raw` and `data/interim`. They are never committed or submitted.
- Only cell × hour counts leave the pipeline.
- Unconditional data may be redistributed with attribution: "数据来源：济南市公共数据开放网，<来源部门>".
- If conditional data is used, the license forbids redistribution without authorization. Confirm with 济南市交通运输局 before including derived aggregates in the public dataset, and keep a log showing the raw data was destroyed after the project.
- Open-Meteo: CC BY 4.0, with attribution and a license link. Note that values were resampled to cells.
- OSM: ODbL. A derived database must be shared alike; state this in the dataset's terms of use.
- The fused dataset's own terms: non-commercial research and competition review, with attribution to all upstream sources.

---

## 8. Risk register

| Risk | Likelihood | Mitigation |
|---|---|---|
| Tier A too sparse or short | **High** | P3 sample check; Gate 1; Tier B and C ready |
| Tier B not approved in time | High | Do not depend on it; Gate 2 is final |
| Sources' periods don't overlap (AQ ends 2025-07) | Medium | Choose the period from the trip data; drop AQ if needed (weather alone meets the rule) |
| GCJ-02 / WGS-84 offset | Medium | Overlay check on Day 2 morning; `coords.py` conversion |
| Portal API limits or 1,000-row page cap | Medium | 库表/file route; paginated pulls with checkpoints and retries |
| 开发环境 has no internet | Medium | Pull locally, upload; verify in P4 |
| Leakage found late | Low (tested) | Leakage unit test from Day 2 |
| Time overrun | Medium | STGNN cut to stretch; dataset freeze on Day 3 morning; Day 4 kept for reproduction and writing |
