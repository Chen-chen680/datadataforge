# JinanFlow: cross-domain fusion for next-hour ride-hailing demand in Jinan

DataForge's entry for 数智竞技·开发者挑战赛, track **跨域数据集融合（城市治理行业）**.

The pipeline fuses **Jinan (济南) ride-hailing pickups** with day-ahead weather forecasts, station meteorology, air quality, OpenStreetMap and portal facilities, and the Chinese holiday calendar (including 调休 make-up workdays). The result is an **H3 cell × hour panel**. A model then predicts next-hour pickups per cell, and each source's contribution is measured against a baseline that uses only trip history. The fusion is evaluated under strict rules:
- the split is chronological only;
- no feature uses information that wasn't available at forecast time. For example, air quality enters with a 49 h lag because the portal publishes it 26–48 h late;
- every experiment uses the same frozen model.

| Deliverable | Where |
|---|---|
| 1. Fused dataset (Parquet, v1.0) | `release/v1.0/`: panel, cell table and `MANIFEST.json` with rows, time range and SHA-256. **Submission package only.** It is derived from 有条件开放 data, so it is git-ignored. |
| 2. Data description | `docs/数据说明.md`, plus the generated `docs/generated/data_appendix.md` and `field_dictionary.csv` |
| 3. Technical report (≤ 10 pages) | `docs/技术报告.md` |
| 4. Code, config, run guide | `src/jinanflow/`, `configs/`, this README |
| 5. Comparison tables (overall and per condition) | `reports/results.md`, `reports/tables/*.csv` |
| 6. Analysis report | `docs/分析报告.md`, figures in `reports/figures/` |

提交物与验收标准的逐项对照、每项当前状态和生成命令见 `docs/提交清单对照.md`。

## Setup

Python 3.11 (tested on Windows 11; the code has no OS-specific parts).

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python -e ".[dev]"            # Windows: .venv/Scripts/python.exe
# or: conda env create -f environment.yml && conda activate jinanflow
```

Container: `docker build -t jinanflow:1.0 .` — the image pins `requirements-lock.txt` and can run every stage; build/run examples and the volume layout are in `docs/容器镜像说明.md`.

Exact versions used for the reported results are in `requirements-lock.txt`. Main dependencies: pandas, pyarrow, geopandas, shapely, h3, duckdb, lightgbm, scipy, matplotlib, osmium, requests, pyyaml, python-dotenv. `pytest` comes with the dev extra. Extracting the portal RAR archives needs 7-Zip on PATH.

## Access to the target data

网约车交易订单信息 is **有条件开放** on data.jinan.gov.cn. After the application is approved, put the token in a git-ignored `.env`:

```bash
cp .env.example .env     # fill JN_CLIENT_ID and JN_SECRET (data.jinan.gov.cn → 用户中心 → 我的令牌)
python -m jinanflow.ingest.jinan_orders probe      # one page: payload keys, field mapping, total
python -m jinanflow.ingest.jinan_orders fetch      # raw pages -> data/raw/jinan_ride_hailing_orders/pages (resumable)
python -m jinanflow.ingest.jinan_orders extract    # de-identified -> data/interim/orders.parquet
```

Only pickup time, pickup lon/lat, drop-off time, district code, settlement status and a salted vehicle hash leave the raw pages. The vehicle hash is used for de-duplication only. Plates, addresses and company IDs are never written out.

## Run

```bash
pytest                                              # leakage, availability lags, AQ publication masking, 调休, datum detection, folds, ...
python scripts/smoke_pipeline.py                    # synthetic end-to-end (qc -> report), writes outside the repo
python -m jinanflow.pipeline --stage all --dry-run  # every stage with its inputs and outputs

# A) full reproduction (needs the approved order data above; everything else downloads without credentials)
python -m jinanflow.ingest.jinan_portal download jinan_air_quality_online && python -m jinanflow.clean.aq
python -m jinanflow.ingest.jinan_portal download jinan_bus_stops --match 202504231614.csv
python -m jinanflow.pipeline --stage all

# B) reviewer path: start from the released fused panel, no raw data needed
python -m jinanflow.pipeline --stage all --from-panel release/v1.0/jinan_ridehailing_fused_panel_v1.0.parquet

python -m jinanflow.provenance verify               # re-hash every raw file against provenance/files.yaml
```

The `ingest` stage downloads Open-Meteo (day-ahead forecasts and ERA5), Meteostat station 54823 and the dated OSM Shandong extract (`shandong-250101.osm.pbf`, 61 MB, Geofabrik) into `data/raw/`. The portal files (air quality, bus stops) go through `python -m jinanflow.ingest.jinan_portal`; the order target needs the approved token.

The stages run in this order. Each one can be run alone with `--stage <name>`.

| # | Stage | Reads | Writes | Runtime ⏱ |
|---|---|---|---|---|
| 0 | provenance | `data/raw/**`, `provenance/files.yaml` | checksum verification | seconds |
| 1 | ingest | the internet (Open-Meteo, Meteostat, OSM) | `data/raw/<source_id>/`, `provenance/files.yaml` | 131 s for Open-Meteo + Meteostat; 114 s more with the 61 MB OSM extract |
| 2 | clean | orders extract, portal files, OSM | `data/interim/*.parquet`, `data/processed/cells.*`, `data/interim/qc/*.json` | needs the order data (not measured here) |
| 3 | align | interim tables, Open-Meteo JSON | `data/processed/panel.parquet`, `release/v1.0/` | needs the order data |
| 4 | qc | panel | `reports/qc_metrics.json`, `reports/tables/qc_*.csv` | needs the order data |
| 5 | features | panel (or `--from-panel`) | `data/features/features.parquet` | minutes |
| 6 | train | features, `configs/experiments.yaml` | `data/runs/<config_hash>/` (predictions, models, outage, rolling; checkpointed, resumable) | 30–90 min on a laptop (DEV_PLAN §10) |
| 7 | evaluate | runs | `reports/tables/*.csv`, `reports/eval_summary.json` | 10–20 min (DEV_PLAN §10) |
| 8 | report | tables | `reports/figures/*.png`, `reports/results.md`, `docs/generated/*` | minutes |

Every output is stamped with the config hash and the git commit (`Config.hash`, `git_sha()`).

## Configuration

- `configs/default.yaml`: study area, period, H3 resolution, split, rolling folds, availability lags, model parameters, evaluation slices.
- `configs/experiments.yaml`: the ablation, as lists of feature-group prefixes.
- `configs/semantic_map.yaml`: OSM tag → functional class.
- `configs/field_dictionary.yaml`: field definitions.
- `configs/holidays_cn_2025.csv`: 2025 holidays and 调休 workdays (国办发明电〔2024〕12号).

Feature columns are named `<group>__<feature>`:

| Group | Content | Available at forecast time because |
|---|---|---|
| `g0` | Pickup lags 1/2/3/24/48/168 h, rolling means, neighbour and city lags, hour, weekday, weekend | Trip history up to h−1; timestamp fields |
| `wfc` | Day-ahead forecasts (Open-Meteo `*_previous_day1`) | Each value was issued ≥ 24 h before its valid hour |
| `wobs` | Station 54823 observations at h−1 | SYNOP for HH:00 is disseminated within minutes |
| `aq` | PM2.5, PM10, O3, NO2, SO2, CO at h−49, plus their 24 h means | The portal's measured publication latency is p99 47.1 h. Records published after use are also masked. |
| `geo` | OSM 2025-01-01 facility counts/densities, portal bus stops (2025-04-23), distance to 泉城广场 | OSM predates the period; the bus-stop snapshot predates validation and test |
| `hol` | Holiday, day before/after, position in a holiday block, 调休 workday | Published calendar |
| `ref_*` | ERA5 reanalysis and same-hour observations | **Not available.** Used only in the labelled reference experiments R1/R2. |

**Model: gated residual fusion.** A frozen LightGBM backbone (G0 features only) is shared by every experiment. Each experiment continues boosting from the backbone's raw scores using its own columns. All experiments use the same parameters, with early stopping on validation. A source without transferable signal stops after a few trees and leaves the forecast at the backbone. A naive single model over all columns is also trained and reported for comparison (`pred_naive_*`).

`experiments.py` enforces three rules:
- G0 is trip history only.
- Every experiment contains G0.
- `ref_*` groups appear only in the reference section.

## Data, licenses and privacy

- Sources, licenses and citations are in `provenance/sources.yaml`. Per-file SHA-256 is in `provenance/files.yaml`.
- **Fused dataset terms:** competition review and non-commercial research verification only, with no redistribution. The target derives from 有条件开放 data. OSM-derived columns follow ODbL 1.0.
- **Required attribution:**
  - 数据来源：济南市公共数据开放网（济南市交通运输局、济南市生态环境局）
  - © OpenStreetMap contributors
  - Weather data by Open-Meteo.com (CC BY 4.0)
  - Meteostat (CC BY-NC 4.0)
- Only cell × hour aggregates leave the pipeline. `data/` (raw, interim, features, runs) and `release/` are git-ignored.
- The Jinan GPS extractor (data-source audit) never reads the plate, driver or SIM columns, and it salts device IDs.

The earlier NYC prototype is kept only as `configs/nyc_legacy.yaml` and `clean/nyc.py`. It is not part of the deliverables.
