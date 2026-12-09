"""End-to-end smoke test of the downstream stages on synthetic data.

The raw order data cannot be committed, so the path qc -> features -> train -> evaluate ->
report is never exercised by the real study on a machine without it. This script builds a
small synthetic panel (the same columns the field dictionary declares) and runs those five
stages into a scratch directory outside the repo, asserting that every artifact the next
stage and the deliverables expect is actually produced.

    python scripts/smoke_pipeline.py [--keep]

Nothing is written inside the repository: every path of the scratch config points at a
temporary directory, and the repository's reports/, release/ and data/ are untouched.
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from jinanflow.config import Config, load_config  # noqa: E402
from jinanflow.context import RunContext  # noqa: E402

CELLS = 12
WARMUP_DAYS = 8
TRAIN_DAYS, VAL_DAYS, TEST_DAYS = 12, 4, 6
START = "2025-01-03"
TZ = "Asia/Shanghai"


def scratch_config(tmp: Path) -> Config:
    data = copy.deepcopy(load_config().data)
    paths = {k: str(tmp / k) for k in data["paths"]}
    paths["sources"] = str(REPO / "provenance" / "sources.yaml")
    paths["experiments"] = str(REPO / "configs" / "experiments.yaml")
    paths["semantic_map"] = str(REPO / "configs" / "semantic_map.yaml")
    data["paths"] = paths
    data["holidays_file"] = str(REPO / "configs" / "holidays_cn_2025.csv")

    start = pd.Timestamp(START)
    day = lambda n: str((start + pd.Timedelta(days=n)).date())  # noqa: E731
    data["study"]["period"] = [day(0), day(WARMUP_DAYS + TRAIN_DAYS + VAL_DAYS + TEST_DAYS - 1)]
    data["split"] = {
        "train": [day(WARMUP_DAYS), day(WARMUP_DAYS + TRAIN_DAYS - 1)],
        "val": [day(WARMUP_DAYS + TRAIN_DAYS), day(WARMUP_DAYS + TRAIN_DAYS + VAL_DAYS - 1)],
        "test": [day(WARMUP_DAYS + TRAIN_DAYS + VAL_DAYS),
                 day(WARMUP_DAYS + TRAIN_DAYS + VAL_DAYS + TEST_DAYS - 1)],
        # one fold so the rolling-origin path is exercised too (train is implicit)
        "rolling_origin": [{
            "val": [day(WARMUP_DAYS + 7), day(WARMUP_DAYS + 10)],
            "test": [day(WARMUP_DAYS + 11), day(WARMUP_DAYS + 13)],
        }],
    }
    data["grid"]["eval_min_mean_pickups"] = 0.5
    data["evaluation"]["bootstrap_resamples"] = 50
    data["model"].update({"num_boost_round": 60, "residual_max_rounds": 40, "early_stopping_rounds": 10,
                          "min_data_in_leaf": 20, "num_leaves": 15, "seeds": [1]})
    return Config(data=data, path=tmp / "config.yaml", root=REPO)


def synthetic_panel(cfg: Config) -> tuple[pd.DataFrame, pd.DataFrame]:
    import h3
    from shapely.geometry import Polygon

    tz = cfg["study"]["tz"]
    hours = pd.date_range(
        pd.Timestamp(cfg["study"]["period"][0]).tz_localize(tz),
        (pd.Timestamp(cfg["study"]["period"][1]) + pd.Timedelta(days=1)).tz_localize(tz),
        freq="h", inclusive="left",
    ).tz_convert("UTC")
    rng = np.random.default_rng(0)
    ids = list(range(1, CELLS + 1))
    panel = pd.DataFrame([(c, h) for c in ids for h in hours], columns=["cell_id", "hour_utc"])

    local = panel["hour_utc"].dt.tz_convert(tz)
    hour, dow = local.dt.hour.to_numpy(), local.dt.day_of_week.to_numpy()
    base = 2.0 + 1.5 * np.sin((hour - 8) / 24 * 2 * np.pi) + 0.5 * (dow >= 5) + rng.normal(0, 0.2, len(panel))
    panel["pickups"] = rng.poisson(np.clip(base, 0.05, None)).astype(float)
    panel["pickups_status"] = "observed"
    outage = (panel["hour_utc"] == hours[24 * 3 + 5]).to_numpy()  # one source-missing hour
    panel.loc[outage, "pickups"] = np.nan
    panel.loc[outage, "pickups_status"] = "source_missing"

    n = len(panel)
    for c in ["fc_precip_mm", "fc_temp_c", "fc_apparent_temp_c", "fc_rh", "fc_wind_ms",
              "oracle_precip_mm", "oracle_temp_c", "oracle_apparent_temp_c", "oracle_rh", "oracle_wind_ms",
              "obs_temp_c", "obs_rh", "obs_wind_ms", "obs_pressure_hpa", "obs_precip_mm",
              "aq_pm25", "aq_pm10", "aq_o3", "aq_no2", "aq_so2", "aq_co"]:
        panel[c] = rng.normal(10, 3, n).astype("float32")
    panel["fc_precip_mm"] = np.abs(panel["fc_precip_mm"]) / 10
    panel["obs_precip_mm"] = np.abs(panel["obs_precip_mm"]) / 10
    panel["obs_n_stations"] = 1
    panel["aq_n_stations"] = 4
    panel["obs_missing"] = False
    panel["aq_missing"] = False
    for c in ["n_transport", "n_commercial", "n_food", "n_residential", "n_education", "n_medical",
              "n_office", "n_leisure_scenic", "n_public_service", "n_subway_stations", "n_bus_stops"]:
        panel[c] = panel["cell_id"] % 4
    panel["area_km2"] = 5.2
    panel["dist_center_km"] = panel["cell_id"].astype(float)
    panel["h3"] = [h3.latlng_to_cell(36.67, 117.02, 7) for _ in range(n)]
    panel["cell_name"] = [f"街道{c}" for c in panel["cell_id"]]
    panel["group"] = "历下区"
    panel["hour_start"] = local
    panel["local_date"] = local.dt.date
    panel["in_period"] = (panel["hour_utc"] >= pd.Timestamp(cfg["study"]["period"][0]).tz_localize(tz).tz_convert("UTC")).to_numpy()

    cal = pd.read_csv(cfg["holidays_file"])
    off = set(pd.to_datetime(cal.loc[cal["type"] != "workday", "date"]).dt.date)
    shift = set(pd.to_datetime(cal.loc[cal["type"] == "workday", "date"]).dt.date)
    panel["is_holiday"] = panel["local_date"].isin(off).to_numpy()
    panel["is_shift_workday"] = panel["local_date"].isin(shift).to_numpy()

    lat, lon = 36.67, 117.02
    cells = []
    for i in ids:
        hex_id = h3.latlng_to_cell(lat + 0.01 * (i % 4), lon + 0.01 * (i // 4), 7)
        boundary = h3.cell_to_boundary(hex_id)
        geom = Polygon([(lng, la) for la, lng in boundary])
        cells.append({
            "cell_id": i, "h3": hex_id, "cell_name": f"街道{i}", "group": "历下区",
            "area_km2": 5.2, "centroid_lon": float(np.mean([b[1] for b in boundary])),
            "centroid_lat": float(np.mean([b[0] for b in boundary])), "dist_center_km": float(i),
            "neighbors": json.dumps([j for j in (i - 1, i + 1) if j in ids]),
            "geometry": geom,
        })
    import geopandas as gpd

    return panel, gpd.GeoDataFrame(cells, crs=4326)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", action="store_true", help="keep the scratch directory")
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="jinanflow-smoke-"))
    try:
        cfg = scratch_config(tmp)
        panel, cells = synthetic_panel(cfg)
        processed = cfg.path_for("processed")
        processed.mkdir(parents=True, exist_ok=True)
        cells.to_file(processed / "cells.geojson", driver="GeoJSON")
        cells.drop(columns="geometry").assign(neighbors=lambda d: d["neighbors"]).to_parquet(
            processed / "cells.parquet", index=False)
        panel.to_parquet(processed / "panel.parquet", index=False)

        from jinanflow.report.datadoc import release_dataset

        release_dataset(cfg, panel, "1.0")

        ctx = RunContext(cfg=cfg, git_sha="smoke")
        stages = ["jinanflow.qc", "jinanflow.features", "jinanflow.models",
                  "jinanflow.evaluation", "jinanflow.report"]
        import importlib

        for name in stages:
            print(f"[smoke] {name}: start", flush=True)
            importlib.import_module(name).run(ctx)
            print(f"[smoke] {name}: done", flush=True)

        reports = cfg.path_for("reports")
        expected = [
            reports / "qc_metrics.json",
            reports / "eval_summary.json",
            reports / "results.md",
            cfg.path_for("features") / "features.parquet",
            reports / "tables" / "metrics_by_slice.csv",
            reports / "tables" / "mae_by_slice.csv",
            reports / "tables" / "gain_vs_g0_bootstrap.csv",
            reports / "tables" / "shap_groups_ALL.csv",
            reports / "tables" / "outage_mae.csv",
            reports / "tables" / "scale_sensitivity.csv",
            reports / "tables" / "cases_days.csv",
            reports / "tables" / "demand_response.csv",
            cfg.path_for("generated_docs") / "field_dictionary.csv",
        ]
        missing = [str(p.relative_to(tmp)) for p in expected if not p.exists()]
        figures = list((reports / "figures").glob("*.png"))
        if missing:
            print(f"[smoke] FAILED, missing artifacts:\n  " + "\n  ".join(missing), file=sys.stderr)
            return 1
        print(f"[smoke] OK: {len(expected)} artifacts, {len(figures)} figures")
        return 0
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print(f"[smoke] scratch dir kept at {tmp}")


if __name__ == "__main__":
    raise SystemExit(main())
