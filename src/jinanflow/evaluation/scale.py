"""Spatial-scale sensitivity (T22). TLC publishes pickups only per taxi zone, so the finer H3
resolutions planned for Jinan are unavailable; instead zone-level forecasts are summed to
borough and city level and scored there, showing how the fusion gain depends on scale."""

from __future__ import annotations

import pandas as pd


def aggregate_mae(test: pd.DataFrame, borough: pd.Series, models: list[str]) -> pd.DataFrame:
    cols = ["y", *[f"pred_{m}" for m in models]]
    levels = {
        "zone": test,
        "borough": test.assign(unit=test["cell_id"].map(borough)).groupby(["unit", "hour_utc"])[cols].sum().reset_index(),
        "city": test.groupby("hour_utc")[cols].sum().reset_index(),
    }
    rows = []
    for level, d in levels.items():
        base = (d["y"] - d[f"pred_{models[0]}"]).abs().mean()
        for m in models:
            mae = (d["y"] - d[f"pred_{m}"]).abs().mean()
            rows.append({"level": level, "units": int(d.get("unit", d.get("cell_id", pd.Series([0]))).nunique()),
                         "model": m, "mae": float(mae), "mean_y": float(d["y"].mean()),
                         "wape": float((d["y"] - d[f"pred_{m}"]).abs().sum() / d["y"].sum()),
                         "delta_pct_vs_first": float(100 * (mae - base) / base)})
    return pd.DataFrame(rows)
