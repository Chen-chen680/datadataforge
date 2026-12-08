"""S4 qc: quality checks with actual numbers (rule 一.6)."""

from __future__ import annotations

import json

import pandas as pd

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="qc",
    summary="Quality report: gaps, spatial match, time alignment, missing values, target validity",
    tasks=("T14",),
    inputs=("data/interim/*", "data/processed/panel.parquet"),
    outputs=("reports/qc_metrics.json", "reports/tables/qc_*.csv"),
)


def run(ctx: RunContext) -> None:
    from jinanflow.qc import checks

    cfg = ctx.cfg
    panel = pd.read_parquet(cfg.path_for("processed") / "panel.parquet")
    reports = cfg.path_for("reports")
    tables = reports / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    metrics: dict = {"config_hash": cfg.hash, "git_sha": ctx.git_sha}
    metrics["integrity"] = checks.validate_panel(panel)
    p = panel[panel["in_period"]]
    hours = p.drop_duplicates("hour_utc")
    metrics["source_missing_hours"] = int((hours["pickups_status"] == "source_missing").sum())
    metrics["dst_days"] = checks.dst_check(panel, cfg["study"]["tz"])
    value_cols = [c for c in panel.columns if c.startswith(("fc_", "obs_", "aq_", "oracle_"))
                  and not c.endswith(("_missing", "_n_stations"))]
    metrics["null_share"] = {c: round(float(p[c].isna().mean()), 4) for c in ["pickups", *value_cols]}
    metrics["station_missing_share"] = {
        "obs_missing": round(float(p["obs_missing"].mean()), 4),
        "aq_missing": round(float(p["aq_missing"].mean()), 4),
        "aq_mean_n_stations": round(float(p["aq_n_stations"].mean()), 2),
    }
    zero = p["pickups"] == 0
    metrics["target"] = {
        "observed_rows": int(p["pickups"].notna().sum()),
        "true_zero_rows": int(zero.sum()),
        "true_zero_share": round(float(zero.mean()), 4),
        "mean": round(float(p["pickups"].mean()), 3),
        "max": float(p["pickups"].max()),
    }
    interim = cfg.path_for("interim")
    for name in ("tlc_cleaning", "orders_cleaning", "bus_stops", "aq_cleaning", "wobs_cleaning", "spatial_matching"):
        f = interim / "qc" / f"{name}.json"
        if f.exists():
            metrics[name] = json.loads(f.read_text(encoding="utf-8"))
    # spatial matching: facilities per zone, zones with any facility, IDW distance coverage
    n_cols = [c for c in panel.columns if c.startswith("n_")]
    cells = p.drop_duplicates("cell_id")
    metrics["spatial"] = {
        "cells": int(len(cells)),
        "cells_with_facilities": int((cells[n_cols].sum(axis=1) > 0).sum()),
        "facilities_matched": int(cells[[c for c in n_cols if c != "n_subway_stations"]].sum().sum()),
    }
    # time alignment: forecast vs observed precipitation agreement on rain hours (city mean)
    city = p.groupby("hour_utc")[["fc_precip_mm", "obs_precip_mm", "oracle_precip_mm", "fc_temp_c", "obs_temp_c"]].mean()
    metrics["alignment"] = {
        "corr_fc_obs_temp": round(float(city["fc_temp_c"].corr(city["obs_temp_c"])), 3),
        "corr_fc_obs_precip": round(float(city["fc_precip_mm"].corr(city["obs_precip_mm"])), 3),
        "corr_oracle_obs_precip": round(float(city["oracle_precip_mm"].corr(city["obs_precip_mm"])), 3),
        "lagged_temp_corr_best_shift_h": int(
            max(range(-3, 4), key=lambda s: city["fc_temp_c"].corr(city["obs_temp_c"].shift(s)))
        ),
        # after shifting accumulated Open-Meteo values to hour-start labels the reanalysis should
        # agree best with station rain at shift 0 (positive k = reanalysis k hours earlier)
        "oracle_vs_obs_precip_corr_by_shift": {
            k: round(float(city["obs_precip_mm"].corr(city["oracle_precip_mm"].shift(k))), 3) for k in range(-2, 3)
        },
    }
    checks.missing_hours(panel).to_csv(tables / "qc_source_missing_hours.csv", index=False)
    checks.abnormal_hours(panel).to_csv(tables / "qc_abnormal_hours.csv", index=False)
    cov = checks.hourly_coverage(panel, ["pickups", "fc_precip_mm", "obs_temp_c", "aq_pm25", "aq_o3", "aq_no2"])
    cov.to_csv(tables / "qc_daily_coverage.csv")
    metrics["abnormal_hours"] = int(len(checks.abnormal_hours(panel)))
    (reports / "qc_metrics.json").write_text(json.dumps(metrics, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: metrics[k] for k in ("integrity", "source_missing_hours", "target", "alignment")}, indent=1))
