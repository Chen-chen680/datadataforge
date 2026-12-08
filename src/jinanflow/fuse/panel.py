"""Complete cell x hour fused panel (T13, deliverable 1).

The time index is built in UTC, so DST transitions (NYC: 2025-03-09) produce no duplicate or
missing local labels; `hour_start` is the tz-aware local label. Rules:
  * pickups: counts per cell-hour; hours whose city-wide total falls below
    `missing.source_missing_ratio` x the median of the same local hour-of-week are
    `source_missing` and their pickups are NaN, never 0 (rule 一.6);
  * station data (AQ, station meteorology): inverse-distance weighting to the cell centroid,
    per hour over the stations that reported, with `missing` where none did and a count of reporting stations;
  * gridded forecasts: nearest grid point to the cell centroid;
  * static facilities: counts per functional class; holidays by local date.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from jinanflow.clean.coords import haversine_m


def hourly_index_utc(period: list, tz: str) -> pd.DatetimeIndex:
    start_local = pd.Timestamp(str(period[0])).tz_localize(tz)
    end_local = (pd.Timestamp(str(period[1])) + pd.Timedelta(days=1)).tz_localize(tz)
    return pd.date_range(start_local.tz_convert("UTC"), end_local.tz_convert("UTC"), freq="h", inclusive="left")


def complete_grid(cell_ids, hours_utc: pd.DatetimeIndex) -> pd.DataFrame:
    idx = pd.MultiIndex.from_product([sorted(cell_ids), hours_utc], names=["cell_id", "hour_utc"])
    return idx.to_frame(index=False)


def source_status(city_hourly: pd.Series, tz: str, ratio: float, reference: pd.Series | None = None) -> pd.Series:
    """'observed' or 'source_missing' per UTC hour from the city-wide total. Medians per local
    hour-of-week come from the `reference` hours (default: all)."""
    local = city_hourly.index.tz_convert(tz)
    how = pd.Series(local.day_of_week * 24 + local.hour, index=city_hourly.index)
    ref = city_hourly if reference is None else city_hourly[reference.reindex(city_hourly.index, fill_value=False)]
    median = how.map(ref.groupby(how[ref.index]).median())
    missing = (city_hourly < ratio * median) | (city_hourly <= 0)
    return pd.Series(np.where(missing, "source_missing", "observed"), index=city_hourly.index)


def idw_weights(t_lon, t_lat, s_lon, s_lat, *, k: int, power: float, max_km: float) -> np.ndarray:
    """Weights [n_targets, n_sources]: k nearest sources within max_km, 1/d^power."""
    d = haversine_m(
        np.asarray(t_lon)[:, None], np.asarray(t_lat)[:, None], np.asarray(s_lon)[None, :], np.asarray(s_lat)[None, :]
    ) / 1000.0
    d = np.maximum(d, 0.5)  # avoid infinite weights for co-located points
    w = np.where(d <= max_km, 1.0 / d**power, 0.0)
    if k < w.shape[1]:
        kth = np.sort(d, axis=1)[:, k - 1 : k]
        w = np.where(d <= kth, w, 0.0)
    return w


def idw_hourly(weights: np.ndarray, values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """values [n_sources, n_hours] with NaN gaps -> (estimates, n_reporting) [n_targets, n_hours].

    Each hour uses only the stations that reported in that hour; where none of a target's
    stations reported the estimate is NaN (not imputed)."""
    valid = ~np.isnan(values)
    num = weights @ np.where(valid, values, 0.0)
    den = weights @ valid.astype(float)
    n_reporting = (weights > 0).astype(float) @ valid.astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        est = np.where(den > 0, num / den, np.nan)
    return est, n_reporting.astype(int)


def station_to_cells(
    stations: pd.DataFrame,
    cells: pd.DataFrame,
    hours_utc: pd.DatetimeIndex,
    variables: list[str],
    *,
    id_col: str,
    k: int,
    power: float,
    max_km: float,
    prefix: str,
) -> pd.DataFrame:
    """Long table: cell_id, hour_utc, <prefix><var>..., <prefix>n_stations (reporting the first
    variable) and <prefix>missing (some variable had no reporting station)."""
    order = np.argsort(cells.cell_id.to_numpy())
    cells = cells.iloc[order]
    out = complete_grid(cells.cell_id, hours_utc)
    any_missing = np.zeros((len(cells), len(hours_utc)), dtype=bool)
    for i, var in enumerate(variables):
        # the k nearest stations are chosen among those that measure this variable at all
        has_var = stations.loc[stations[var].notna(), id_col].unique()
        meta = stations[stations[id_col].isin(has_var)].groupby(id_col)[["lon", "lat"]].first().dropna()
        w = idw_weights(cells.centroid_lon, cells.centroid_lat, meta.lon, meta.lat, k=k, power=power, max_km=max_km)
        mat = stations.pivot_table(index=id_col, columns="hour_utc", values=var, aggfunc="mean")
        mat = mat.reindex(index=meta.index, columns=hours_utc)
        est, n_rep = idw_hourly(w, mat.to_numpy(dtype=float))
        out[f"{prefix}{var}"] = est.reshape(-1)
        any_missing |= np.isnan(est)
        if i == 0:
            out[f"{prefix}n_stations"] = n_rep.reshape(-1).astype("int16")
    out[f"{prefix}missing"] = any_missing.reshape(-1)
    return out


def nearest_point_to_cells(
    grid: pd.DataFrame, cells: pd.DataFrame, variables: list[str], prefix: str
) -> pd.DataFrame:
    """Long table cell_id, hour_utc, <prefix><var> taking the nearest grid point per cell."""
    pts = grid.groupby("point_id")[["lon", "lat"]].first()
    d = haversine_m(
        cells.centroid_lon.to_numpy()[:, None], cells.centroid_lat.to_numpy()[:, None],
        pts.lon.to_numpy()[None, :], pts.lat.to_numpy()[None, :],
    )
    nearest = pd.Series(pts.index[d.argmin(axis=1)], index=cells.cell_id.to_numpy(), name="point_id")
    mapping = nearest.rename_axis("cell_id").reset_index()
    out = mapping.merge(grid[["point_id", "hour_utc", *variables]], on="point_id").drop(columns="point_id")
    return out.rename(columns={v: f"{prefix}{v}" for v in variables})


def add_calendar(panel: pd.DataFrame, tz: str, holidays: pd.DataFrame | None) -> pd.DataFrame:
    local = panel["hour_utc"].dt.tz_convert(tz)
    panel["hour_start"] = local
    panel["local_date"] = local.dt.date
    if holidays is not None:
        kind = holidays["type"].astype(str)
        off = set(pd.to_datetime(holidays.loc[kind != "workday", "date"]).dt.date)
        shift = set(pd.to_datetime(holidays.loc[kind == "workday", "date"]).dt.date)
        panel["is_holiday"] = panel["local_date"].isin(off)
        if shift:  # 调休: a weekend day declared a working day
            panel["is_shift_workday"] = panel["local_date"].isin(shift)
    return panel
