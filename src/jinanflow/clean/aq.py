"""Air-quality station data (T07): stream archives, harmonise units and codes, flag outliers.

Source: 济南市空气质量在线监测数据 (national/provincial/city/sub-district stations, hourly).
Pollutant columns feed the `aq` feature group; station meteorology feeds `wobs`.
Two schemas are published under the catalog; both are mapped onto CANONICAL.
`s_createtime` (record creation time, when present) measures publication latency.
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from jinanflow.clean.archive_csv import find_7zip, read_header, stream_columns, to_number
from jinanflow.config import Config

SOURCE_ID = "jinan_air_quality_online"
POLLUTANTS = ["pm25", "pm10", "o3", "no2", "so2", "co"]
METEOROLOGY = ["air_temperature", "relative_humidity", "wind_speed_10m", "wind_direction_10m", "atmospheric_pressure"]
NUMERIC = POLLUTANTS + METEOROLOGY
CANONICAL = ["sta_name", "sta_code", "monitor_time", "aqi_level", "s_createtime", *NUMERIC]

# Alternative schema (济南市空气质量小时在线监测数据): source column -> canonical column.
ALIASES = {
    "SUBSTATION_ID": "sta_code", "SUBSTATION_NAME": "sta_name", "MONITOR_TIME": "monitor_time",
    "PM10VALUE": "pm10", "PM25VALUE": "pm25", "COVALUE": "co", "O3VALUE": "o3",
    "SO2VALUE": "so2", "NO2VALUE": "no2",
}

# Physically plausible ranges; values outside become NaN (counted in QC).
VALID_RANGE = {
    "pm25": (0, 1000), "pm10": (0, 2000), "o3": (0, 1000), "no2": (0, 1000), "so2": (0, 2000),
    "co": (0, 50), "air_temperature": (-30, 50), "relative_humidity": (0, 100),
    "wind_speed_10m": (0, 60), "wind_direction_10m": (0, 360), "atmospheric_pressure": (850, 1100),
}


TIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S")


def _parse_time(arr: pa.Array) -> pa.Array:
    """Both published layouts: '2025-06-24 19:09:14[.0]' and '2021/01/01 00:00:00.000000000'.
    Fractional seconds are dropped by slicing to 19 characters."""
    trimmed = pc.utf8_slice_codeunits(arr, 0, 19)
    attempts = [pc.strptime(trimmed, format=f, unit="s", error_is_null=True) for f in TIME_FORMATS]
    return pc.coalesce(*attempts)


def extract_archive(archive: Path, out_path: Path, seven_zip: str | None = None) -> dict:
    header = read_header(archive, seven_zip=seven_zip)
    rename = {c: ALIASES.get(c, c) for c in header}
    source_cols = [c for c in header if rename[c] in CANONICAL]
    tables = []
    for cols in stream_columns(archive, source_cols, seven_zip=seven_zip):
        cols = {rename[c]: arr for c, arr in cols.items()}
        n = len(next(iter(cols.values())))
        data = {
            "sta_name": cols["sta_name"],
            "sta_code": cols["sta_code"],
            "ts": _parse_time(cols["monitor_time"]),
            "created": _parse_time(cols["s_createtime"]) if "s_createtime" in cols else pa.nulls(n, pa.timestamp("s")),
            "aqi_level": cols.get("aqi_level", pa.nulls(n, pa.string())),
        }
        data.update(
            {c: to_number(cols[c], pa.float64()) if c in cols else pa.nulls(n, pa.float64()) for c in NUMERIC}
        )
        tables.append(pa.table(data))
    table = pa.concat_tables(tables)
    table = table.append_column("archive", pa.array([archive.stem] * table.num_rows))
    pq.write_table(table, out_path, compression="zstd")
    return {
        "archive": archive.name,
        "rows": table.num_rows,
        "ts_min": str(pc.min(table["ts"])),
        "ts_max": str(pc.max(table["ts"])),
    }


def _job(args):
    return extract_archive(Path(args[0]), Path(args[1]), args[2])


def extract_all(cfg: Config, workers: int = 8) -> list[dict]:
    raw_dir = cfg.path_for("raw") / SOURCE_ID
    out_dir = cfg.path_for("interim") / "aq_raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    seven_zip = find_7zip()
    jobs = [
        (str(a), str(out_dir / f"{a.stem}.parquet"), seven_zip)
        for a in sorted(raw_dir.glob("*.rar"))
        if not (out_dir / f"{a.stem}.parquet").exists()
    ]
    if not jobs:
        return []
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
        return list(pool.map(_job, jobs))


def normalise_level(level: pd.Series, mapping: dict[str, int]) -> pd.Series:
    """Map AQI level text (优/良/轻度污染/...) or digits to 1..6."""
    text = level.astype("string").str.strip()
    numeric = pd.to_numeric(text, errors="coerce")
    mapped = text.map(lambda v: next((n for k, n in mapping.items() if isinstance(v, str) and k in v), np.nan))
    return numeric.where(numeric.between(1, 6), mapped).astype("float")


def clean_station_hours(raw: pd.DataFrame, level_map: dict[str, int]) -> pd.DataFrame:
    """One row per (station, hour): drop duplicates, null implausible values, flag stuck sensors."""
    df = raw.dropna(subset=["ts", "sta_code"]).copy()
    df["hour_start"] = df["ts"].dt.floor("h")
    df = df.sort_values(["sta_code", "hour_start", "ts"]).drop_duplicates(["sta_code", "hour_start"], keep="last")
    for col, (lo, hi) in VALID_RANGE.items():
        df.loc[~df[col].between(lo, hi), col] = np.nan
    df["aqi_level_num"] = normalise_level(df["aqi_level"], level_map)
    # stuck sensor: >= 6 identical consecutive hourly PM2.5 values (> 0) at a station
    changed = df["pm25"].ne(df.groupby("sta_code")["pm25"].shift()) | df["sta_code"].ne(df["sta_code"].shift())
    run_len = df.groupby(changed.cumsum())["pm25"].transform("size")
    df["pm25_stuck"] = (run_len >= 6) & (df["pm25"] > 0)
    df.loc[df["pm25_stuck"], "pm25"] = np.nan
    return df.drop(columns=["ts"]).reset_index(drop=True)


if __name__ == "__main__":
    import sys

    from jinanflow.config import DEFAULT_CONFIG, load_config

    sys.stdout.reconfigure(encoding="utf-8")
    for row in extract_all(load_config(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CONFIG)):
        print(row)
