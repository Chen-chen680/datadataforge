"""Evaluation slices (T20). Labels use observed data at the target hour; they select rows for
scoring only and are never model inputs."""

from __future__ import annotations

import pandas as pd


def slice_masks(df: pd.DataFrame, cfg) -> dict[str, pd.Series]:
    ev = cfg["evaluation"]
    local = df["hour_start"]
    hour, dow = local.dt.hour, local.dt.day_of_week
    weekend = dow >= 5
    holidays = set(pd.to_datetime(pd.read_csv(cfg.root / cfg["holidays_file"])["date"]).dt.date)
    holiday = local.dt.date.isin(holidays)
    rain = df["slice_obs_precip_mm"] >= ev["rain_mm"]
    pollution = (df["slice_pm25"] >= ev["pollution_aqi_pm25"]) | (df["slice_o3"] >= ev["pollution_o3_ppb"])
    act = df.drop_duplicates("cell_id").set_index("cell_id")["cell_train_mean"]
    act = act[act.index.isin(df.loc[df["eval_cell"], "cell_id"])]
    hi = df["cell_id"].isin(act[act >= act.quantile(ev["high_activity_quantile"])].index)
    lo = df["cell_id"].isin(act[act <= act.quantile(0.5)].index)
    workday = ~weekend & ~holiday
    return {
        "overall": pd.Series(True, index=df.index),
        "weekday_peak": workday & hour.isin(ev["peak_hours"]),
        "weekday_offpeak": workday & ~hour.isin(ev["peak_hours"]),
        "weekend": weekend,
        "night": hour.isin(ev["night_hours"]),
        "holiday": holiday,
        "rain": rain,
        "heavy_rain": df["slice_obs_precip_mm"] >= ev["heavy_rain_mm"],
        "dry": df["slice_obs_precip_mm"] < ev["rain_mm"],
        "pollution": pollution,
        "high_activity_cells": hi,
        "low_activity_cells": lo,
    }
