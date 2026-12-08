# JinanFlow

DataForge's entry for 数智竞技·开发者挑战赛, track **跨域数据集融合（城市治理行业）**.

We fuse Jinan taxi trip data with weather, air-quality and facility data into an H3 cell × hour panel. Then we predict next-hour pickups per cell and measure what each source adds over a baseline that uses only trip history.

- `PLAN.md`: what we build and why (sources, design, schedule)
- `DEV_PLAN.md`: how (architecture, data contracts, stages, tests, tasks)
- `PLAN_REVIEW.md`: requirement-by-requirement check against the competition rules

> Status: skeleton. Stages raise `NotImplementedError` naming the DEV_PLAN task that implements them.
> This README becomes the run guide (deliverable 4) at task T25.

## Setup

Python 3.11. Choose one:

```bash
# uv (tested)
uv venv --python 3.11 .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"   # Linux/macOS: .venv/bin/python

# conda
conda env create -f environment.yml
conda activate jinanflow
```

Copy `.env.example` to `.env` and fill in the Jinan portal token (needed only for API pulls).

## Run

```bash
pytest                                                   # all tests
python -m jinanflow.pipeline --stage all --dry-run       # stages, tasks, inputs, outputs
python -m jinanflow.pipeline --stage <name>              # provenance ingest clean align qc features train evaluate report
python -m jinanflow.pipeline --stage all                 # full run from raw data

# reviewer path: reproduce all metrics from the submitted fused panel, no raw trip data needed
python -m jinanflow.pipeline --stage all --from-panel data/processed/jinanflow_panel_v1.0.parquet

# after every download
python -m jinanflow.provenance register data/raw/<source_id>/<file> --source <source_id> --version "<label>"
python -m jinanflow.provenance verify
```

| Stage | Reads | Writes | Runtime |
|---|---|---|---|
| provenance | `data/raw`, `provenance/files.yaml` | verification | TBD (T25) |
| ingest | sources | `data/raw` | TBD |
| clean | `data/raw` | `data/interim` | TBD |
| align | `data/interim` | `data/processed` (fused panel) | TBD |
| qc | interim + processed | `reports/qc_report.md` | TBD |
| features | fused panel | `data/features` | TBD |
| train | features | `data/runs` | TBD |
| evaluate | runs | `reports/tables`, `reports/figures` | TBD |
| report | tables, provenance | `reports/*.md` | TBD |

## Data, licenses and privacy

- Every source, with its publisher, license and citation, is listed in `provenance/sources.yaml`. Per-file SHA-256 checksums are in `provenance/files.yaml`.
- Raw trip records (device IDs, exact coordinates) never leave `data/raw` and `data/interim`. Both are git-ignored. Only cell × hour aggregates are published.
- Conditionally open sources (有条件开放) are never redistributed.
- Attribution:
  - 数据来源：济南市公共数据开放网（各数据集来源部门见 `provenance/sources.yaml`）
  - Weather data by Open-Meteo.com (CC BY 4.0)
  - © OpenStreetMap contributors (ODbL 1.0)
