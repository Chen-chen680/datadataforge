"""Group-prefixed feature table (T15).

Row = (cell, target hour h). The decision is made at the end of hour h-1, so a feature may use:
  * pickups up to h-1 (g0);
  * timestamp-derived fields of h (g0);
  * day-ahead forecasts valid at h, issued >= 24 h earlier (wfc);
  * station meteorology and air quality observed at h-lag, lag from config (wobs, aq);
  * static pre-period facilities (geo); the holiday calendar (hol, published in advance).
`ref_*` columns deliberately violate availability and are used only by reference experiments.

`AVAILABILITY` records, for every non-static group, the latest observation offset relative
to h that the group may use; tests/test_features.py enforces it on synthetic panels.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from jinanflow.config import Config

TARGET = "y"
KEYS = ["cell_id", "hour_utc"]
G0_LAGS = (1, 2, 3, 24, 48, 168)

# group -> (source columns in the panel, minimum lag in hours; None = static/calendar)
WFC_COLS = ["fc_precip_mm", "fc_temp_c", "fc_apparent_temp_c", "fc_rh", "fc_wind_ms"]
WOBS_COLS = ["obs_temp_c", "obs_rh", "obs_wind_ms", "obs_pressure_hpa", "obs_precip_mm"]
AQ_COLS = ["aq_pm25", "aq_pm10", "aq_o3", "aq_no2", "aq_so2", "aq_co"]
ORACLE_COLS = [c.replace("fc_", "oracle_") for c in WFC_COLS]


def availability(cfg: Config) -> dict[str, int]:
    """Minimum lag (hours before the target hour) of the observations each group reads."""
    lag = cfg["availability_lag_h"]
    return {"g0": 1, "wobs": int(lag["wobs"]), "aq": int(lag["aq"])}


def _shift(panel: pd.DataFrame, col: str, k: int) -> pd.Series:
    """Value of `col` k hours earlier in the same cell (panel sorted by cell, hour, complete)."""
    return panel.groupby("cell_id", sort=False)[col].shift(k)


def _rolling(panel: pd.DataFrame, col: str, window: int, lag: int, how: str) -> pd.Series:
    shifted = _shift(panel, col, lag)
    roll = shifted.groupby(panel["cell_id"], sort=False).rolling(window, min_periods=max(1, window // 2))
    return getattr(roll, how)().reset_index(level=0, drop=True)


def _check_complete(panel: pd.DataFrame) -> None:
    per_cell = panel.groupby("cell_id")["hour_utc"].agg(["count", "min", "max"])
    if per_cell["count"].nunique() != 1 or per_cell["min"].nunique() != 1:
        raise ValueError("panel is not a complete cell x hour grid")
    diffs = panel.groupby("cell_id")["hour_utc"].diff().dropna().unique()
    if len(diffs) != 1 or diffs[0] != pd.Timedelta(hours=1):
        raise ValueError("panel hours are not contiguous and sorted within each cell")


def g0_features(panel: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    f = pd.DataFrame(index=panel.index)
    tz = cfg["study"]["tz"]
    local = panel["hour_utc"].dt.tz_convert(tz)
    for k in G0_LAGS:
        f[f"g0__lag_{k}h"] = _shift(panel, "pickups", k)
    f["g0__mean_24h"] = _rolling(panel, "pickups", 24, 1, "mean")
    f["g0__std_24h"] = _rolling(panel, "pickups", 24, 1, "std")
    f["g0__mean_168h"] = _rolling(panel, "pickups", 168, 1, "mean")
    # same hour of the previous 7 days (h-24, h-48, ..., h-168)
    same_hour = np.nanmean(np.column_stack([_shift(panel, "pickups", 24 * d).to_numpy() for d in range(1, 8)]), axis=1)
    f["g0__same_hour_mean_7d"] = same_hour
    f["g0__lag1_missing"] = _shift(panel, "pickups_status", 1).ne("observed").astype("int8")
    # city-wide and neighbourhood history (still trip history only)
    city = panel.groupby("hour_utc")["pickups"].transform("sum")
    city = city.where(panel["pickups_status"] == "observed")
    panel = panel.assign(_city=city)
    f["g0__city_lag_1h"] = _shift(panel, "_city", 1)
    f["g0__city_lag_24h"] = _shift(panel, "_city", 24)
    f["g0__cell_id"] = panel["cell_id"].astype("int32")
    # timestamp-derived (local time of the target hour)
    f["g0__hour"] = local.dt.hour.astype("int8")
    f["g0__dow"] = local.dt.day_of_week.astype("int8")
    f["g0__is_weekend"] = (local.dt.day_of_week >= 5).astype("int8")
    f["g0__hour_sin"] = np.sin(2 * np.pi * local.dt.hour / 24)
    f["g0__hour_cos"] = np.cos(2 * np.pi * local.dt.hour / 24)
    return f


def neighbour_lag(panel: pd.DataFrame, neighbours: dict[int, list[int]], k: int = 1) -> pd.Series:
    """Mean pickups of queen neighbours at h-k (trip history; part of g0)."""
    wide = panel.pivot(index="hour_utc", columns="cell_id", values="pickups").shift(k)
    cols = list(wide.columns)
    pos = {c: i for i, c in enumerate(cols)}
    adj = np.zeros((len(cols), len(cols)))
    for c, nb in neighbours.items():
        if c in pos:
            for n in nb:
                if n in pos:
                    adj[pos[c], pos[n]] = 1.0
    vals = wide.to_numpy(dtype=float)
    valid = ~np.isnan(vals)
    num = np.where(valid, vals, 0.0) @ adj.T  # [hours, cells]: sum over reporting neighbours
    den = valid.astype(float) @ adj.T
    with np.errstate(invalid="ignore", divide="ignore"):
        est = np.where(den > 0, num / den, np.nan)
    out = pd.DataFrame(est, index=wide.index, columns=cols).stack(future_stack=True)
    out = out.rename("v").rename_axis(["hour_utc", "cell_id"]).reset_index()
    merged = panel[["hour_utc", "cell_id"]].merge(out, on=["hour_utc", "cell_id"], how="left")
    return pd.Series(merged["v"].to_numpy(), index=panel.index)


def external_features(panel: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    av = availability(cfg)
    f = pd.DataFrame(index=panel.index)
    # wfc: forecast valid at h (issued >= 24 h before h)
    for c in WFC_COLS:
        f[f"wfc__{c.removeprefix('fc_')}"] = panel[c]
    # centred window h-1..h+1 absorbs forecast timing errors; every value in it was issued
    # >= 24 h before its own valid hour, so all of it is known at decision time h
    fc = panel.groupby("cell_id", sort=False)["fc_precip_mm"]
    f["wfc__precip_3h_sum"] = fc.shift(1).fillna(0) + panel["fc_precip_mm"] + fc.shift(-1).fillna(0)
    f["wfc__precip_next_h"] = fc.shift(-1)
    f["wfc__is_rain"] = (panel["fc_precip_mm"] >= cfg["evaluation"]["rain_mm"]).astype("int8")
    # wobs: station observations at h-lag
    lag = av["wobs"]
    for c in WOBS_COLS:
        f[f"wobs__{c.removeprefix('obs_')}_lag{lag}"] = _shift(panel, c, lag)
    f[f"wobs__precip_3h_sum_lag{lag}"] = _rolling(panel, "obs_precip_mm", 3, lag, "sum")
    f[f"wobs__n_stations_lag{lag}"] = _shift(panel, "obs_n_stations", lag).astype("float32")
    # aq: monitor values at h-lag
    lag = av["aq"]
    for c in AQ_COLS:
        if c in panel:
            f[f"aq__{c.removeprefix('aq_')}_lag{lag}"] = _shift(panel, c, lag)
            f[f"aq__{c.removeprefix('aq_')}_mean24_lag{lag}"] = _rolling(panel, c, 24, lag, "mean")
    f[f"aq__n_stations_lag{lag}"] = _shift(panel, "aq_n_stations", lag).astype("float32")
    # geo: static, from the 2025-01-01 OSM snapshot (before the period)
    n_cols = [c for c in panel.columns if c.startswith("n_")]
    area = panel["area_km2"].clip(lower=0.05)
    for c in n_cols:
        f[f"geo__{c}"] = panel[c]
        f[f"geo__{c.replace('n_', 'density_', 1)}"] = panel[c] / area
    f["geo__dist_center_km"] = panel["dist_center_km"]
    f["geo__area_km2"] = panel["area_km2"]
    # hol: published calendar
    if "is_holiday" in panel:
        tz = cfg["study"]["tz"]
        local_date = panel["hour_utc"].dt.tz_convert(tz).dt.normalize()
        hol_dates = local_date[panel["is_holiday"].astype(bool)].unique()
        f["hol__is_holiday"] = panel["is_holiday"].astype("int8")
        f["hol__day_before"] = (local_date + pd.Timedelta(days=1)).isin(hol_dates).astype("int8")
        f["hol__day_after"] = (local_date - pd.Timedelta(days=1)).isin(hol_dates).astype("int8")
        # position inside a multi-day holiday block (春节 runs 8 days): 1, 2, ... ; 0 outside
        days = pd.Series(sorted(pd.DatetimeIndex(hol_dates)))
        block = (days.diff() != pd.Timedelta(days=1)).cumsum()
        pos = days.groupby(block).cumcount() + 1
        f["hol__block_day"] = local_date.map(dict(zip(days, pos))).fillna(0).astype("int8")
    if "is_shift_workday" in panel:  # 调休 make-up working day (a Saturday/Sunday that is a workday)
        f["hol__is_shift_workday"] = panel["is_shift_workday"].astype("int8")
    # reference-only: not available at forecast time
    for c in ORACLE_COLS:
        f[f"ref_wx_oracle__{c.removeprefix('oracle_')}"] = panel[c]
    for c in WOBS_COLS:
        f[f"ref_wobs_now__{c.removeprefix('obs_')}"] = panel[c]
    return f


def build_features(panel: pd.DataFrame, cfg: Config, neighbours: dict[int, list[int]] | None = None) -> pd.DataFrame:
    panel = panel.sort_values(KEYS).reset_index(drop=True)
    _check_complete(panel)
    tz = cfg["study"]["tz"]
    train_end = pd.Timestamp(str(cfg["split"]["train"][1])) + pd.Timedelta(days=1)
    train_end_utc = train_end.tz_localize(tz).tz_convert("UTC") - pd.Timedelta(hours=1)
    out = panel[KEYS].copy()
    out[TARGET] = panel["pickups"]
    out["status"] = panel["pickups_status"]
    feats = [g0_features(panel, cfg), external_features(panel, cfg)]
    if neighbours:
        feats[0]["g0__nbr_lag_1h"] = neighbour_lag(panel, neighbours, 1).to_numpy()
    out = pd.concat([out, *feats], axis=1)
    # slice labels (evaluation only, never model inputs: no `__` in the name)
    local = panel["hour_utc"].dt.tz_convert(tz)
    out["hour_start"] = local
    out["slice_obs_precip_mm"] = panel["obs_precip_mm"]
    out["slice_pm25"] = panel.get("aq_pm25")
    out["slice_o3"] = panel.get("aq_o3")
    out["in_period"] = panel["in_period"]
    # training-period mean per cell: defines evaluation cells and the high-activity slice; it is
    # not a model input (it would contain each training row's own target)
    train = panel["in_period"] & (panel["hour_utc"] <= train_end_utc)
    out["cell_train_mean"] = panel["cell_id"].map(panel.loc[train].groupby("cell_id")["pickups"].mean())
    return out


def assign_split(df: pd.DataFrame, cfg: Config, split: dict | None = None) -> pd.Series:
    split = split or cfg["split"]
    local_date = df["hour_start"].dt.date
    label = pd.Series("none", index=df.index)
    for name in ("train", "val", "test"):
        if name in split:
            a, b = (pd.Timestamp(str(x)).date() for x in split[name])
            label[(local_date >= a) & (local_date <= b)] = name
    if "train" not in split:  # rolling folds: train = everything before val
        first_val = pd.Timestamp(str(split["val"][0])).date()
        label[(local_date < first_val) & df["in_period"]] = "train"
    return label
