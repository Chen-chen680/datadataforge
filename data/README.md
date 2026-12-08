# data/

Everything in this directory except this file is git-ignored. The GitHub repo is public.

| Directory | Contents | Shareable? |
|---|---|---|
| `raw/` | Downloads exactly as received, one subfolder per source id from `provenance/sources.yaml`. Register each file with `python -m jinanflow.provenance register`. | **No**: trip rows contain device IDs and exact coordinates |
| `interim/` | Cleaned per-source tables (`pickup_events`, `aq_station_hour`, `wx_point_hour`, `facilities`, …) | **No** for anything with device IDs or point coordinates |
| `processed/` | `cells.parquet` and the fused panel `jinanflow_panel_v<version>.parquet` (deliverable 1) | Cell × hour aggregates only. Publish via a GitHub Release, and only when the trip source is unconditionally open (Tier A). |
| `features/` | Feature tables keyed by config hash | Aggregates |
| `runs/` | Models and predictions per experiment and seed | Aggregates |

Never use the conditionally open (有条件开放) sources outside this machine and the platform submission. Their license forbids public dissemination.
