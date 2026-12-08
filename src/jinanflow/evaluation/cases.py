"""Typical success and failure cases (T23): days and cells where fusion helps or hurts most."""

from __future__ import annotations

import pandas as pd


def day_cases(df: pd.DataFrame, base: str, new: str, k: int = 3) -> pd.DataFrame:
    d = df.assign(err_b=(df["y"] - df[base]).abs(), err_n=(df["y"] - df[new]).abs(), day=df["hour_start"].dt.date)
    hourly_rain = d.groupby(["day", "hour_utc"])["slice_obs_precip_mm"].mean()
    rain = hourly_rain.groupby(level="day").agg(rain_mm="sum", rain_hours=lambda s: int((s >= 0.1).sum()))
    g = d.groupby("day").agg(mae_base=("err_b", "mean"), mae_new=("err_n", "mean")).join(rain)
    g["delta"] = g["mae_new"] - g["mae_base"]
    g["weekday"] = pd.to_datetime(g.index).day_name()
    best, worst = g.nsmallest(k, "delta").assign(case="success"), g.nlargest(k, "delta").assign(case="failure")
    return pd.concat([best, worst]).reset_index()


def cell_gains(df: pd.DataFrame, base: str, new: str) -> pd.DataFrame:
    d = df.assign(err_b=(df["y"] - df[base]).abs(), err_n=(df["y"] - df[new]).abs())
    g = d.groupby("cell_id").agg(mae_base=("err_b", "mean"), mae_new=("err_n", "mean"), mean_y=("y", "mean"))
    g["delta"] = g["mae_new"] - g["mae_base"]
    g["delta_pct"] = 100 * g["delta"] / g["mae_base"]
    return g.reset_index()


def hourly_trace(df: pd.DataFrame, day, cols: list[str]) -> pd.DataFrame:
    d = df[df["hour_start"].dt.date == day]
    return d.groupby("hour_start")[["y", *cols, "slice_obs_precip_mm"]].agg(
        {**{c: "sum" for c in ["y", *cols]}, "slice_obs_precip_mm": "mean"}
    ).reset_index()
