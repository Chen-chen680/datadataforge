# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

DataForge team entry for the 数智竞技·开发者挑战赛 track **跨域数据集融合（城市治理行业）**. Working name: **JinanFlow**. The goal is to fuse Jinan taxi and ride-hailing trip data with weather, air-quality and geographic-facility data into a grid × hour panel, predict next-hour pickup demand per cell, and measure each external source's contribution by ablating it against a baseline that uses only trip history.

Development window: **2026-12-07 18:00 → 2026-12-10 17:59** (Asia/Shanghai). The dev machine's clock is Pacific Time (Beijing = machine time + 16 h).

**Main study: Jinan (decision 2026-12-08, user: Chinese city only; the NYC prototype is archived in `configs/nyc_legacy.yaml`).** Target is 网约车交易订单信息 (有条件开放; needs `JN_CLIENT_ID`/`JN_SECRET` in `.env`, fetched by `python -m jinanflow.ingest.jinan_orders probe|fetch|extract`), aggregated to H3 res-7 cells × hours, 2025-01-03..06-21. External sources: Open-Meteo Previous Runs (`wfc`), Meteostat station 54823 (`wobs`, t−1), portal air quality (`aq`, 49 h lag from measured publication latency, late records masked), OSM Shandong 2025-01-01 + portal bus stops (`geo`), 2025 holidays with 调休 workdays (`hol`). Anything derived from the orders (incl. `release/`) must never reach the public repo. Pipeline changes can be smoke-tested on synthetic orders with a scratch config whose `paths` (incl. `release`, `generated_docs`) point outside the repo.

Reference documents in the repo root:
- `PLAN.md` is the current execution plan: data-source tiers and catalog IDs, design, schedule with go/no-go gates, and the deliverables checklist. Where it differs from `项目预案.md`, `PLAN.md` wins. Note that every Jinan trip dataset with pickup locations is 有条件开放 except 出租车定位巡航历史数据GPS.
- `DEV_PLAN.md` describes how the code is built:
  - architecture, data contracts, pipeline stages S0–S8, required tests and the task breakdown
  - conventions: group-prefixed feature columns define ablations; the join key is `cell_id` + `hour_start`
- `PLAN_REVIEW.md` checks the plan against every competition requirement.
- **The GitHub repo (Chen-chen680/datadataforge) is public.** Never commit raw data, conditional-source derivatives, secrets, or the `.exe`/`.docx` files in the root.
- `参赛说明.md` is the official task statement, with the deliverables and evaluation rules. It is authoritative. The text breaks off after "建议至少包含下列四组"; with weather + geo fused, the four groups are presumably baseline / +weather / +geo / +both.
- `项目预案.md` is the team's technical plan: features, models, ablation groups and metrics.
- `国数立方・数据资源开发利用共创平台方案.docx` is the registration-stage proposal template. Most of it is still unfilled.
- `SDP使用手册.docx` and `Setup_1.2.109.exe` are the manual and installer for the eTrust/SDP client. That client gives access to the platform's remote 开发环境 (after SDP login, through RDP or HTML5).

## Commands

The venv is `.venv` (Python 3.11, created with uv). Prefix commands with `.venv/Scripts/python.exe -m`, or activate the venv first.

```bash
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"   # install / refresh deps
pytest                                                          # all tests
pytest tests/test_experiments.py::test_baseline_is_trip_history_only   # single test
python -m jinanflow.pipeline --stage all --dry-run              # list stages, owning tasks, inputs/outputs
python -m jinanflow.pipeline --stage <name>                     # run one stage
python -m jinanflow.pipeline --stage all --from-panel <panel>   # reviewer path (features -> report)
python -m jinanflow.provenance register <files...> --source <id>   # after every download
python -m jinanflow.provenance verify
```

## Code architecture

- **Stage packages.** `pipeline.py` runs nine stages in order. Each stage package's `__init__.py` exposes `STAGE` (a `StageInfo`) and `run(ctx: RunContext)`. The stage-to-package mapping is: provenance→`provenance.py`, ingest, clean, align→`fuse`, qc, features, train→`models`, evaluate→`evaluation`, report.
- **Unimplemented work.** A stage that isn't built yet raises `NotImplementedError` naming its DEV_PLAN task; the pipeline exits with code 2. Placeholder tests in `tests/test_planned.py` name the task that replaces them.
- **Configuration.** All tunables live in `configs/default.yaml`. `Config.hash` and `git_sha()` must be stamped on every output.
- **Ablation.** Feature columns are named `<group>__<feature>`. Experiments in `configs/experiments.yaml` are prefix lists. `experiments.py` validates the rules:
  - G0 is `[g0]` only.
  - Every experiment includes g0.
  - `ref_*` groups (data not available at forecast time) appear only in the `reference` section.
- **Provenance.** `provenance/sources.yaml` is hand-maintained per-source metadata. `provenance/files.yaml` is written by `provenance register`; don't edit it by hand.
- **Time conventions.**
  - Panel keys are `cell_id` + `hour_utc`, built on a UTC index so DST is safe. `hour_start` is the local label.
  - Hours are labelled by their start, [h, h+1).
  - Open-Meteo accumulated variables are labelled at the hour's end and are shifted by −1 h on load.
- **Availability lags.** These live in `availability_lag_h`: AQ 2 h (AirNow posts an hour's value after it closes), station weather 1 h. Day-ahead forecasts may be read up to h+1. `tests/test_features.py` enforces all of this with perturbation tests.
- **Deliverables layout.**
  - `release/v1.0/`: fused panel + zone table + MANIFEST. Committed, ODbL.
  - `docs/数据说明.md`, `docs/技术报告.md`, `docs/分析报告.md`: Chinese reports.
  - `reports/`: generated tables, figures and `results.md`.
  - `docs/generated/`: field dictionary and provenance appendix.
- **Windows quirk.** libosmium can't open non-ASCII paths (the repo lives under `组内项目`). `clean/nyc._ascii_path` works around it (also used by `clean/jinan.py`); LightGBM models are saved via `model_to_string` for the same reason.

## Competition rules (breaking them invalidates results)

- **Split by time only.** The test period must come strictly after training, with validation in between. Never use random splits. Never tune on the test set; use validation for early stopping and objective selection.
- **No look-ahead.** A feature may only use information that was published and available at forecast time. For every source, check observation time against release time and actual availability. Post-hoc observations and reanalysis may only appear in a separately labeled reference experiment, never in the main results.
  - Open-Meteo's *Historical Weather* API is reanalysis (ERA5-based), and its *Historical Forecast* API stitches together short-lead forecasts that may not have been issued in time. Both are reference-only. Main results use the *Previous Runs* API `*_previous_day1` variables (issued ≥ 24 h ahead), or observations lagged so they would have been available at forecast time.
  - Air-quality readings likewise need a lag that matches the source's real publication delay.
- **The baseline uses trip history only**, plus features derived directly from the timestamp (hour, weekday, weekend). Holiday calendars, weather, air quality and geo/POI data all count as external sources and must stay out of the baseline. Note that `项目预案.md` lists 节假日 under calendar features; it belongs in an external-source group.
- **Ablations change only the added source.** Spatial unit, time split, model config, test range and metrics must be identical across groups. Report results both overall and per condition: peak hours, weekend, rain, pollution and high-activity cells.
- **Missing data is not zero demand.** Tell a real zero count apart from a source-hour with no data, and carry explicit missing and imputation flags into the fused dataset.
- **Raw trip records never leave the pipeline.** Vehicle and driver IDs, precise trip coordinates and per-trip rows must not be committed, submitted or displayed. Only region × hour aggregates go into deliverables. Keep raw data out of version control and out of the submission package.
- **Record provenance for every source:** name, publisher, license, citation format, acquisition URL, version, retrieval time and the SHA-256 of each raw file. Derived data must honor the original license. For example, OSM data is under ODbL, which requires share-alike for derived databases.

## Original pipeline idea (from `项目预案.md`; see `PLAN.md` for changes: LightGBM is primary, STGNN is a stretch goal, weather uses day-ahead forecasts)

1. **Ingest and license check.** Sources are 济南市公共数据开放网 (data.jinan.gov.cn: ride-hailing orders, air quality, bus stops, restaurants), Open-Meteo, and the OSM China extract from Geofabrik. Conditionally-open catalogs need an access application.
2. **Spatiotemporal unit.** An H3 or roughly 1–2 km regular grid over Jinan, with 1-hour bins and every timestamp normalized to Asia/Shanghai. Facilities are matched to cells by point-in-polygon or district code.
3. **Cleaning and fusion.** Drop rows with null timestamps, out-of-bounds coordinates, or impossible speeds or trips. Build the grid × hour panel with source-status and imputation flags, plus a QC report.
4. **Features.**
   - Demand: lags of 1/2/3/24/48 h and 24/48 h rolling statistics.
   - Calendar features.
   - Weather: temperature, apparent temperature, precipitation, snow, humidity, wind.
   - Air quality: PM2.5, PM10, CO, NO2, SO2, O3, AQI.
   - Geo: bus and metro stops, parking, density, distance to center.
   - A grid adjacency matrix for the graph model.
5. **Models.**
   - Simple baselines: persistence and calendar mean.
   - Strong baseline: LightGBM, comparing Tweedie and log-Huber objectives.
   - Main model: an STGNN (graph convolution + causal TCN). External sources enter through a gated residual so they do not disrupt the demand backbone.
6. **Ablation groups.** History only; +weather; +air quality; +geo/facilities; all sources.
7. **Evaluation.**
   - Metrics: MAE (primary and required), RMSE, WAPE, sMAPE.
   - Bootstrap confidence intervals on the fusion gain, paired by date.
   - Error maps, and analysis of typical success and failure cases.

## Required deliverables

1. **Fused dataset** in CSV or Parquet, stating its version, row count and time range.
2. **Data description** covering:
   - study region, prediction target and time span
   - source records and licenses
   - the fused dataset's own terms of use
   - spatial unit and join rules
   - field dictionary: name, type, unit, meaning, source, missing-value rule
   - split method
   - QC results, covering missing and abnormal periods, spatial matching, time alignment and leakage
3. **Technical report**, no longer than 10 pages.
4. **Code and config** for cleaning, fusion, features, training and evaluation, plus a run guide giving dependencies, run order, inputs and outputs, and expected runtime. The code must reproduce the dataset and the headline metrics end to end.
5. **Ablation result tables**, overall and per condition.
6. **Analysis report** covering:
   - the role and applicable conditions of each source
   - how demand changes at peak hours, on weekends and in rain
   - typical success and failure cases
   - limitations
