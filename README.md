# JinanFlow: cross-domain fusion for next-hour taxi demand

DataForge's entry for 数智竞技·开发者挑战赛, track **跨域数据集融合（城市治理行业）**.

The pipeline fuses NYC TLC taxi pickups with day-ahead weather forecasts, station meteorology, air quality, OpenStreetMap facilities and the holiday calendar. The result is a **taxi-zone × hour panel**. A model then predicts next-hour pickups per zone, and each source's contribution is measured against a baseline that uses only trip history. The fusion is evaluated under strict rules:
- the split is chronological only;
- no feature uses information that wasn't available at forecast time;
- every experiment uses the same frozen model.

Jinan was the original target. Its only openly available trip source covers about 36 usable hours, so it became a data-audit pilot (`docs/数据说明.md` §8, `PLAN.md` §0).

| Deliverable | Where |
|---|---|
| 1. Fused dataset (Parquet, v1.0) | `release/v1.0/` (panel + zone table + `MANIFEST.json` with rows, time range and SHA-256) |
| 2. Data description | `docs/数据说明.md` + generated `docs/generated/data_appendix.md`, `field_dictionary.csv` |
| 3. Technical report (≤ 10 pages) | `docs/技术报告.md` |
| 4. Code, config, run guide | `src/jinanflow/`, `configs/`, this README |
| 5. Comparison tables (overall and per condition) | `reports/results.md`, `reports/tables/*.csv` |
| 6. Analysis report | `docs/分析报告.md`, figures in `reports/figures/` |

## Setup

Python 3.11 (tested on Windows 11; the code has no OS-specific parts).

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"   # Linux/macOS: .venv/bin/python
# or: conda env create -f environment.yml && conda activate jinanflow
```

Exact versions used for the reported results: `requirements-lock.txt` (`uv pip install -r requirements-lock.txt`). Dependencies (from `pyproject.toml`): pandas, pyarrow, geopandas, shapely, h3, duckdb, lightgbm, scikit-learn, scipy, matplotlib, osmium, requests, pyyaml and chinesecalendar. `pytest` is installed with the dev extra.

## Run

```bash
pytest                                              # 49 tests: leakage, availability, DST, folds, panel integrity, ...
python -m jinanflow.pipeline --stage all --dry-run  # every stage with its inputs and outputs

# A) full reproduction from the internet (downloads ~1 GB, needs no credentials)
python -m jinanflow.pipeline --stage all

# B) reviewer path: start from the released fused panel, no raw data needed
python -m jinanflow.pipeline --stage all --from-panel release/v1.0/nyc_taxi_fused_panel_v1.0.parquet

python -m jinanflow.provenance verify               # re-hash every raw file against provenance/files.yaml
```

The stages run in this order. Each one can be run alone with `--stage <name>`.

| # | Stage | Reads | Writes | Runtime ⏱ |
|---|---|---|---|---|
| 0 | provenance | `data/raw/**`, `provenance/files.yaml` | checksum verification | see below |
| 1 | ingest | the internet (TLC, IEM, AirNow, Geofabrik, Open-Meteo) | `data/raw/<source_id>/`, `provenance/files.yaml` | |
| 2 | clean | `data/raw` | `data/interim/*.parquet`, `data/processed/cells.*` | |
| 3 | align | interim tables, Open-Meteo JSON | `data/processed/panel.parquet`, `release/v1.0/` | |
| 4 | qc | panel | `reports/qc_metrics.json`, `reports/tables/qc_*.csv` | |
| 5 | features | panel (or `--from-panel`) | `data/features/features.parquet` | |
| 6 | train | features, `configs/experiments.yaml` | `data/runs/<config_hash>/` (predictions, models, outage, rolling) | |
| 7 | evaluate | runs | `reports/tables/*.csv`, `reports/eval_summary.json` | |
| 8 | report | tables | `reports/figures/*.png`, `reports/results.md`, `docs/generated/*` | |

Every output is stamped with the config hash and the git commit (`Config.hash`, `git_sha()`).

## Configuration

- `configs/default.yaml`: study area, period, split, rolling folds, availability lags, model parameters, evaluation slices.
- `configs/experiments.yaml`: the ablation, as lists of feature-group prefixes.
- `configs/semantic_map.yaml`: OSM tag → functional class.
- `configs/field_dictionary.yaml`: field definitions.
- `configs/holidays_us_2025.csv`: the holiday table.

Feature columns are named `<group>__<feature>`:

| Group | Content | Available at forecast time because |
|---|---|---|
| `g0` | Pickup lags 1/2/3/24/48/168 h, rolling means, neighbour and city lags, hour, weekday, weekend | Trip history up to h−1; timestamp fields |
| `wfc` | Day-ahead forecasts (Open-Meteo `*_previous_day1`) | Each value was issued ≥ 24 h before its valid hour |
| `wobs` | ASOS station observations at h−1 | METAR at HH:51 is disseminated within minutes |
| `aq` | AirNow PM2.5, O3, NO2 at h−2 | The hourly value is posted after its hour closes |
| `geo` | OSM 2025-01-01 facility counts and densities, distance to centre | The snapshot predates the study period |
| `hol` | Federal holiday, day before, day after | Published calendar |
| `ref_*` | ERA5 reanalysis and same-hour observations | **Not available.** Used only in the labelled reference experiments R1/R2 |

**Model: gated residual fusion.** A frozen LightGBM backbone (Tweedie, G0 features only) is shared by every experiment. Each experiment continues boosting from the backbone's raw scores using its own columns. All experiments use the same parameters, with early stopping on validation. A source without transferable signal stops after a few trees and leaves the forecast at the backbone.

We use this design because, on validation, a naive single model over all columns was worse than G0 even when given oracle weather. Every weather value is shared by all 263 zones of an hour, so the trees could isolate and memorise individual training events. The naive variant is still trained and reported as a comparison (`pred_naive_*`).

`experiments.py` enforces three rules:
- G0 is trip history only.
- Every experiment contains G0.
- `ref_*` groups appear only in the reference section.

## Data, licenses and privacy

- Sources, licenses and citations: `provenance/sources.yaml`. Per-file SHA-256: `provenance/files.yaml`.
- The fused dataset is released under **ODbL 1.0**, because it contains OSM-derived columns. Attribution: © OpenStreetMap contributors; Weather data by Open-Meteo.com (CC BY 4.0); NYC TLC Trip Record Data; U.S. EPA AirNow; Iowa Environmental Mesonet.
- Only zone × hour aggregates are published. `data/` (raw, interim, features, runs) is git-ignored.
- Jinan portal files are never redistributed. The Jinan GPS extractor never reads the plate, driver or SIM columns, and it salts device IDs. 有条件开放 datasets were not downloaded.
