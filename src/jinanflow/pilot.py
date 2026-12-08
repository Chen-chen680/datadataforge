"""Jinan pilot audit (数据说明 §8): coverage of the open taxi GPS archives and the measured
publication latency of the portal's air-quality records. Reads only de-identified interim
Parquet (salted device IDs; no plate/driver/SIM columns) and writes aggregate tables.

    python -m jinanflow.pilot
"""

from __future__ import annotations

import sys

import duckdb

from jinanflow.config import DEFAULT_CONFIG, load_config


def main(config: str | None = None) -> None:
    cfg = load_config(config or DEFAULT_CONFIG)
    interim = cfg.path_for("interim").as_posix()
    tables = cfg.path_for("reports") / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()

    gps = f"read_parquet('{interim}/gps_fixes/*.parquet')"
    hourly = con.sql(f"""
        select date_trunc('hour', ts) as hour_local, count(*) as fixes, count(distinct device) as devices
        from {gps} where ts is not null group by 1 order by 1""").df()
    hourly.to_csv(tables / "jinan_gps_hourly_coverage.csv", index=False)
    full = hourly[hourly["fixes"] >= 20000]
    summary = con.sql(f"select count(*) as fixes, count(distinct device) as devices from {gps}").df()
    summary["hours_with_any_fix"] = len(hourly)
    summary["hours_full_fleet_ge_20k_fixes"] = len(full)
    summary["full_fleet_first"] = full["hour_local"].min()
    summary["full_fleet_last"] = full["hour_local"].max()
    summary.to_csv(tables / "jinan_gps_summary.csv", index=False)

    aq = f"read_parquet('{interim}/aq_raw/*.parquet', union_by_name=true)"
    latency = con.sql(f"""
        with t as (select archive, sta_code, ts, epoch(created) - epoch(ts) as lag_s from {aq}
                   where ts is not null and created is not null)
        select archive, count(*) as rows, count(distinct sta_code) as stations, min(ts) as ts_min, max(ts) as ts_max,
               round(quantile_cont(lag_s / 3600, 0.10), 1) as lag_p10_h,
               round(quantile_cont(lag_s / 3600, 0.50), 1) as lag_p50_h,
               round(quantile_cont(lag_s / 3600, 0.90), 1) as lag_p90_h,
               round(quantile_cont(lag_s / 3600, 0.99), 1) as lag_p99_h
        from t group by archive order by ts_max""").df()
    latency.to_csv(tables / "jinan_aq_publication_latency.csv", index=False)
    print(summary.to_string(index=False))
    print(latency.to_string(index=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1] if len(sys.argv) > 1 else None)
