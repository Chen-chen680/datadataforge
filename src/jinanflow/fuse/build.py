"""Assemble the fused panel from interim tables (Jinan main study; NYC kept as a legacy branch)."""

from __future__ import annotations

import pandas as pd

from jinanflow.config import Config
from jinanflow.fuse import load_cells
from jinanflow.fuse.panel import (
    add_calendar,
    complete_grid,
    hourly_index_utc,
    nearest_point_to_cells,
    source_status,
    station_to_cells,
)
from jinanflow.ingest import openmeteo

WFC_RENAME = {
    "fc_precipitation": "fc_precip_mm",
    "fc_temperature_2m": "fc_temp_c",
    "fc_apparent_temperature": "fc_apparent_temp_c",
    "fc_relative_humidity_2m": "fc_rh",
    "fc_wind_speed_10m": "fc_wind_ms",
}
ORACLE_RENAME = {k.replace("fc_", "oracle_"): v.replace("fc_", "oracle_") for k, v in WFC_RENAME.items()}
STATIC_PREFIXES = ("n_",)


def mask_unpublished(aq: pd.DataFrame, variables: list[str], lag_h: int) -> tuple[pd.DataFrame, pd.Series]:
    """A record enters only if it had been published by the time it is used: the feature for
    target hour h reads observation hour h - lag, decided at the start of h, so the record needs
    created_utc <= hour_utc + lag. Records without a created time are treated as unpublished."""
    late = aq["created_utc"].isna() | (aq["created_utc"] > aq["hour_utc"] + pd.Timedelta(hours=lag_h))
    aq = aq.copy()
    aq.loc[late, variables] = float("nan")
    return aq, late


def _utc_ns(df: pd.DataFrame) -> pd.DataFrame:
    """One timestamp resolution for every join key (sources arrive in ns or us)."""
    df = df.copy()
    df["hour_utc"] = df["hour_utc"].astype("datetime64[ns, UTC]")
    return df


def build_panel(cfg: Config) -> tuple[pd.DataFrame, dict]:
    tz = cfg["study"]["tz"]
    interim = cfg.path_for("interim")
    cells = load_cells(cfg)
    hours = hourly_index_utc(cfg["study"]["period"], tz)
    # include an 8-day warm-up before the period for lags/rolling windows (features only)
    warm = pd.date_range(hours[0] - pd.Timedelta(days=8), hours[0], freq="h", inclusive="left")
    hours_all = warm.append(hours).astype("datetime64[ns, UTC]")
    hours = hours.astype("datetime64[ns, UTC]")

    panel = _utc_ns(complete_grid(cells.cell_id, hours_all))
    city_name = cfg["study"]["city"]
    if city_name == "jinan":
        counts = _utc_ns(pd.read_parquet(interim / "orders_cell_hour.parquet"))
        target_cols = ["pickups"]
        first_month = cfg["orders"]["months"][0]
    else:
        counts = _utc_ns(pd.read_parquet(interim / "tlc_zone_hour.parquet"))
        target_cols = ["pickups", "yellow", "green"]
        first_month = cfg["tlc"]["months"][0]
    panel = panel.merge(counts[["cell_id", "hour_utc", *target_cols]], on=["cell_id", "hour_utc"], how="left")
    for col in target_cols:
        panel[col] = panel[col].fillna(0.0)

    city = panel.groupby("hour_utc")["pickups"].sum()
    # medians over the study period; warm-up hours keep real counts where the source covers them
    in_study = pd.Series(hours_all.isin(hours), index=hours_all)
    status = source_status(city, tz, cfg["missing"]["source_missing_ratio"], reference=in_study)
    src_start = pd.Timestamp(f"{first_month}-01").tz_localize(tz).tz_convert("UTC")
    status[status.index < src_start] = "source_missing"  # before the first month requested from the source
    panel["pickups_status"] = panel["hour_utc"].map(status)
    missing = panel["pickups_status"] == "source_missing"
    panel.loc[missing, target_cols] = float("nan")

    # weather forecasts (nearest grid point) and oracle (reference only)
    for variant, prefix, rename in (("fc_d1", "fc_", WFC_RENAME), ("oracle", "oracle_", ORACLE_RENAME)):
        source_id = openmeteo.VARIANTS[variant][0]
        path = next((cfg.path_for("raw") / source_id).glob(f"{cfg['study']['city']}_*.json"))
        grid = openmeteo.load(path, cfg, variant)
        wx = _utc_ns(nearest_point_to_cells(grid, cells, cfg["weather"]["variables"], prefix))
        panel = panel.merge(wx.rename(columns=rename), on=["cell_id", "hour_utc"], how="left")

    # station meteorology and air quality, IDW to cell centroids
    obs_vars = ["obs_temp_c", "obs_rh", "obs_wind_ms", "obs_pressure_hpa", "obs_precip_mm"]
    if city_name == "jinan":
        wobs_src = _utc_ns(pd.read_parquet(interim / "wobs_station_hour.parquet"))
        wobs = station_to_cells(wobs_src, cells, hours_all, obs_vars, id_col="station", k=1, power=2.0,
                                max_km=80.0, prefix="")
        aq = _utc_ns(pd.read_parquet(interim / "aq_site_hour.parquet"))
        a = cfg["aq"]
        aq_vars = list(a["pollutants"])
        aq, late = mask_unpublished(aq, aq_vars, cfg["availability_lag_h"]["aq"])
        aq_meta = {"aq_records": int(len(aq)), "aq_records_masked_late": int(late.sum())}
        aq_cells = station_to_cells(aq, cells, hours_all, aq_vars, id_col="site", k=a["idw_k"], power=a["idw_power"],
                                    max_km=a["idw_max_km"], prefix="aq_")
    else:
        asos = _utc_ns(pd.read_parquet(interim / "asos_station_hour.parquet"))
        wobs = station_to_cells(asos, cells, hours_all, obs_vars, id_col="station", k=3, power=2.0, max_km=60.0,
                                prefix="")
        aq = _utc_ns(pd.read_parquet(interim / "airnow_site_hour.parquet"))
        a = cfg["airnow"]
        aq_vars = [v for v in ("pm25", "o3", "no2") if v in aq.columns]
        aq_meta = {}
        aq_cells = station_to_cells(aq, cells, hours_all, aq_vars, id_col="aqsid", k=a["idw_k"], power=a["idw_power"],
                                    max_km=a["idw_max_km"], prefix="aq_")
    wobs = _utc_ns(wobs.rename(columns={"n_stations": "obs_n_stations", "missing": "obs_missing"}))
    panel = panel.merge(wobs, on=["cell_id", "hour_utc"], how="left")
    panel = panel.merge(_utc_ns(aq_cells), on=["cell_id", "hour_utc"], how="left")

    # static cell attributes
    static_cols = [c for c in cells.columns if c.startswith(STATIC_PREFIXES)] + ["area_km2", "dist_center_km"]
    extra = ["h3"] if "h3" in cells.columns else []
    panel = panel.merge(cells[["cell_id", *extra, "cell_name", "group", *static_cols]], on="cell_id", how="left")

    holidays = pd.read_csv(cfg.root / cfg["holidays_file"])
    panel = add_calendar(panel, tz, holidays)
    panel["in_period"] = panel["hour_utc"] >= hours[0]
    panel = panel.sort_values(["cell_id", "hour_utc"]).reset_index(drop=True)
    # float32 storage: exact for counts, finer than every source's resolution; the release
    # and the internal panel are byte-identical inputs to the feature stage
    floats = panel.select_dtypes("float64").columns
    panel[floats] = panel[floats].astype("float32")

    in_period = panel[panel.in_period]
    meta = {
        "rows": len(in_period),
        "rows_including_warmup": len(panel),
        "cells": int(panel.cell_id.nunique()),
        "hours": len(hours),
        "period_local": [str(x) for x in cfg["study"]["period"]],
        "hour_utc_range": [str(hours[0]), str(hours[-1])],
        "source_missing_hours": int((status[hours] == "source_missing").sum()),
        "pickups_total": float(in_period["pickups"].sum()),
        **aq_meta,
    }
    return panel, meta
