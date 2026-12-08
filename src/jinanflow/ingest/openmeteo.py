"""Open-Meteo pulls over a regular point grid covering the study bbox (T06).

Main (`wfc`): Previous Runs API, variables `<var>_previous_day1`: for each target hour, the
value forecast by the model run of the previous day, i.e. issued >= 24 h before the hour, so it
was available at forecast time (rule 一.3).
Reference only (`ref_wx_oracle`): Historical Weather API (ERA5 reanalysis).
All requests use timezone=GMT and wind_speed_unit=ms; raw JSON is cached in data/raw.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from jinanflow.config import Config
from jinanflow.ingest.http import download, session
from jinanflow.provenance import register

PREVIOUS_RUNS_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
ACCUMULATED = ("precipitation", "rain", "snowfall", "showers")
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
VARIANTS = {
    "fc_d1": ("openmeteo_previous_runs", PREVIOUS_RUNS_URL, "_previous_day1"),
    "oracle": ("openmeteo_historical_weather", ARCHIVE_URL, ""),
}


def grid_points(bbox: list[float], spacing: float) -> pd.DataFrame:
    lon_min, lat_min, lon_max, lat_max = bbox
    lons = np.round(np.arange(lon_min, lon_max + spacing / 2, spacing), 4)
    lats = np.round(np.arange(lat_min, lat_max + spacing / 2, spacing), 4)
    grid = [(f"p{i:03d}", lon, lat) for i, (lat, lon) in enumerate((la, lo) for la in lats for lo in lons)]
    return pd.DataFrame(grid, columns=["point_id", "lon", "lat"])


def _period_utc(cfg: Config) -> tuple[str, str]:
    start, end = (dt.date.fromisoformat(str(d)) for d in cfg["study"]["period"])
    # pad one day each side so local days fully covered after the UTC shift and lags
    return str(start - dt.timedelta(days=9)), str(end + dt.timedelta(days=1))  # 8-day warm-up + UTC offset


def fetch(cfg: Config, variant: str) -> Path:
    source_id, url, suffix = VARIANTS[variant]
    points = grid_points(cfg["study"]["bbox"], cfg["weather"]["point_spacing_deg"])
    start, end = _period_utc(cfg)
    hourly = ",".join(f"{v}{suffix}" for v in cfg["weather"]["variables"])
    dest = cfg.path_for("raw") / source_id / f"{cfg['study']['city']}_{start}_{end}.json"
    params = {
        "latitude": ",".join(map(str, points.lat)),
        "longitude": ",".join(map(str, points.lon)),
        "start_date": start,
        "end_date": end,
        "hourly": hourly,
        "timezone": "GMT",
        "wind_speed_unit": "ms",
    }
    if not dest.exists():
        download(url, dest, sess=session(), params=params)
        register(cfg, dest, source_id, url=url, version=f"{variant}; {len(points)} points; {start}..{end}")
    return dest


def load(path: Path, cfg: Config, variant: str) -> pd.DataFrame:
    """Long table: point_id, lon, lat, hour_utc, <variable> columns (suffix stripped)."""
    _, _, suffix = VARIANTS[variant]
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        payload = [payload]
    points = grid_points(cfg["study"]["bbox"], cfg["weather"]["point_spacing_deg"])
    frames = []
    for (_, pt), item in zip(points.iterrows(), payload, strict=True):
        hourly = item["hourly"]
        df = pd.DataFrame({"hour_utc": pd.to_datetime(hourly["time"], utc=True)})
        for var in cfg["weather"]["variables"]:
            df[var] = pd.to_numeric(pd.Series(hourly.get(f"{var}{suffix}")), errors="coerce")
        df["point_id"], df["lon"], df["lat"] = pt.point_id, pt.lon, pt.lat
        frames.append(df)
    out = pd.concat(frames, ignore_index=True).sort_values(["point_id", "hour_utc"])
    # Open-Meteo labels accumulated variables (precipitation) at the END of the hour they cover;
    # the panel labels hours by their start. Shift so `hour_utc` = h holds the total of [h, h+1).
    # Day-ahead forecasts stay available: the value for [h, h+1) was issued >= 24 h before h+1.
    for var in ACCUMULATED:
        if var in out:
            out[var] = out.groupby("point_id")[var].shift(-1)
    return out.reset_index(drop=True)
