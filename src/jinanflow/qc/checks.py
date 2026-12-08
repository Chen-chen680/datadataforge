"""Panel QC checks (T14). Hard checks raise; soft findings go into the QC report."""

from __future__ import annotations

import numpy as np
import pandas as pd


class PanelError(ValueError):
    pass


def validate_panel(panel: pd.DataFrame) -> dict:
    """Hard integrity rules for the fused panel; returns summary numbers when they all hold."""
    problems = []
    if panel.duplicated(["cell_id", "hour_utc"]).any():
        problems.append("duplicate (cell_id, hour_utc) keys")
    n_cells, n_hours = panel["cell_id"].nunique(), panel["hour_utc"].nunique()
    if len(panel) != n_cells * n_hours:
        problems.append(f"incomplete grid: {len(panel)} rows != {n_cells} cells x {n_hours} hours")
    if getattr(panel["hour_utc"].dt, "tz", None) is None or getattr(panel["hour_start"].dt, "tz", None) is None:
        problems.append("hour_utc / hour_start must be timezone-aware")
    missing = panel["pickups_status"] == "source_missing"
    if not panel["pickups"].isna().eq(missing).all():
        problems.append("pickups must be NaN exactly where pickups_status == source_missing")
    if (panel["pickups"] < 0).any():
        problems.append("negative pickups")
    if problems:
        raise PanelError("; ".join(problems))
    return {"rows": len(panel), "cells": n_cells, "hours": n_hours}


def hourly_coverage(panel: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """Share of non-null values per column and per local date (in-period rows)."""
    p = panel[panel["in_period"]]
    date = p["hour_start"].dt.date
    return p[columns].notna().groupby(date).mean()


def missing_hours(panel: pd.DataFrame) -> pd.DataFrame:
    """Source-missing hours with their local labels."""
    p = panel[panel["in_period"]].drop_duplicates("hour_utc")
    m = p[p["pickups_status"] == "source_missing"]
    return m[["hour_utc", "hour_start"]].reset_index(drop=True)


def abnormal_hours(panel: pd.DataFrame, z: float = 4.0) -> pd.DataFrame:
    """City-wide hours whose total deviates > z robust SDs from the same local hour-of-week."""
    p = panel[panel["in_period"] & (panel["pickups_status"] == "observed")]
    city = p.groupby("hour_utc").agg(total=("pickups", "sum"), hour_start=("hour_start", "first"))
    how = city["hour_start"].dt.day_of_week * 24 + city["hour_start"].dt.hour
    med = city.groupby(how)["total"].transform("median")
    mad = city.groupby(how)["total"].transform(lambda s: (s - s.median()).abs().median()) * 1.4826
    city["robust_z"] = (city["total"] - med) / mad.replace(0, np.nan)
    return city[city["robust_z"].abs() > z].reset_index()


def dst_check(panel: pd.DataFrame, tz: str) -> dict:
    """Local hours per local date around DST changes (23 on spring-forward day)."""
    p = panel[panel["in_period"]].drop_duplicates("hour_utc")
    per_day = p.groupby(p["hour_start"].dt.date).size()
    odd = per_day[per_day != 24]
    return {str(k): int(v) for k, v in odd.items()}
