"""NYC source adapters (Tier C main study): TLC trips and zones, IEM ASOS, EPA AirNow, OSM.

    python -m jinanflow.ingest.nyc            # fetch everything for the configured period
"""

from __future__ import annotations

import datetime as dt
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from jinanflow.config import DEFAULT_CONFIG, Config, load_config
from jinanflow.ingest import openmeteo
from jinanflow.ingest.http import download, fetch_bytes, session
from jinanflow.provenance import register

TLC_BASE = "https://d37ci6vzurychx.cloudfront.net"
IEM_ASOS = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
AIRNOW_BASE = "https://files.airnowtech.org/airnow"
OSM_NY = "https://download.geofabrik.de/north-america/us/new-york-250101.osm.pbf"


def _period(cfg: Config) -> tuple[dt.date, dt.date]:
    start, end = (dt.date.fromisoformat(str(d)) for d in cfg["study"]["period"])
    return start, end


def fetch_tlc(cfg: Config) -> list[Path]:
    raw = cfg.path_for("raw") / "nyc_tlc_trips"
    sess = session()
    paths = []
    for service in cfg["tlc"]["services"]:
        for month in cfg["tlc"]["months"]:
            name = f"{service}_tripdata_{month}.parquet"
            url = f"{TLC_BASE}/trip-data/{name}"
            dest = raw / name
            if not dest.exists():
                download(url, dest, sess=sess)
                register(cfg, dest, "nyc_tlc_trips", url=url, version=f"{service} {month}")
            paths.append(dest)
    return paths


def fetch_zones(cfg: Config) -> list[Path]:
    raw = cfg.path_for("raw") / "nyc_taxi_zones"
    sess = session()
    out = []
    for name in ("taxi_zones.zip", "taxi_zone_lookup.csv"):
        url = f"{TLC_BASE}/misc/{name}"
        dest = raw / name
        if not dest.exists():
            download(url, dest, sess=sess)
            register(cfg, dest, "nyc_taxi_zones", url=url, version=name)
        out.append(dest)
    return out


def fetch_asos(cfg: Config) -> Path:
    start, end = _period(cfg)
    start -= dt.timedelta(days=8)  # lag/rolling warm-up
    end += dt.timedelta(days=1)
    dest = cfg.path_for("raw") / "iem_asos_nyc" / f"asos_{start}_{end}.csv"
    if dest.exists():
        return dest
    params = [("station", s) for s in cfg["asos"]["stations"]]
    params += [("data", d) for d in ("tmpf", "relh", "sknt", "drct", "p01i", "mslp")]
    params += [
        ("year1", start.year), ("month1", start.month), ("day1", start.day),
        ("year2", end.year), ("month2", end.month), ("day2", end.day),
        ("tz", "Etc/UTC"), ("format", "onlycomma"), ("latlon", "yes"),
        ("missing", "empty"), ("trace", "0.0001"), ("report_type", "3"),
    ]
    download(IEM_ASOS, dest, sess=session(), params=params)
    register(cfg, dest, "iem_asos_nyc", url=IEM_ASOS, version=f"routine METAR {start}..{end}")
    return dest


def _airnow_month(cfg: Config, year: int, month: int, hours: list[dt.datetime]) -> Path:
    dest = cfg.path_for("raw") / "airnow_hourly" / f"airnow_hourlydata_{year}-{month:02d}.zip"
    if dest.exists():
        return dest
    sess = session()

    def get(h: dt.datetime):
        url = f"{AIRNOW_BASE}/{h:%Y}/{h:%Y%m%d}/HourlyData_{h:%Y%m%d%H}.dat"
        return h, fetch_bytes(url, sess=sess)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(get, hours))
    days = sorted({h.date() for h in hours})
    with ThreadPoolExecutor(max_workers=4) as pool:
        sites = list(pool.map(
            lambda d: (d, fetch_bytes(f"{AIRNOW_BASE}/{d:%Y}/{d:%Y%m%d}/Monitoring_Site_Locations_V2.dat", sess=sess)),
            days[:1] + days[-1:],
        ))
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for h, content in results:
            if content is not None:
                zf.writestr(f"HourlyData_{h:%Y%m%d%H}.dat", content)
        for d, content in sites:
            if content is not None:
                zf.writestr(f"Monitoring_Site_Locations_V2_{d:%Y%m%d}.dat", content)
        missing = [f"{h:%Y%m%d%H}" for h, c in results if c is None]
        zf.writestr("MISSING_HOURS.txt", "\n".join(missing))
    tmp.replace(dest)
    register(
        cfg, dest, "airnow_hourly",
        url=f"{AIRNOW_BASE}/YYYY/YYYYMMDD/HourlyData_YYYYMMDDHH.dat",
        version=f"{year}-{month:02d}: {len(results) - len(missing)} hourly files, {len(missing)} missing",
        note="hourly files bundled byte-for-byte into a monthly zip",
    )
    return dest


def fetch_airnow(cfg: Config) -> list[Path]:
    start, end = _period(cfg)
    first = dt.datetime.combine(start - dt.timedelta(days=8), dt.time())
    last = dt.datetime.combine(end + dt.timedelta(days=1), dt.time(23))
    hours, h = [], first
    while h <= last:
        hours.append(h)
        h += dt.timedelta(hours=1)
    months = sorted({(x.year, x.month) for x in hours})
    return [_airnow_month(cfg, y, m, [x for x in hours if (x.year, x.month) == (y, m)]) for y, m in months]


def fetch_osm(cfg: Config) -> Path:
    dest = cfg.path_for("raw") / "osm_newyork_20250101" / "new-york-250101.osm.pbf"
    if not dest.exists():
        download(OSM_NY, dest, sess=session(), timeout=(30, 1800))
        register(cfg, dest, "osm_newyork_20250101", url=OSM_NY, version="Geofabrik dated extract 2025-01-01")
    return dest


def run(cfg: Config) -> None:
    for step in (fetch_zones, fetch_tlc, fetch_asos, fetch_osm, fetch_airnow):
        print(f"[nyc ingest] {step.__name__}", flush=True)
        step(cfg)
    for variant in ("fc_d1", "oracle"):
        print(f"[nyc ingest] openmeteo {variant}", flush=True)
        openmeteo.fetch(cfg, variant)


if __name__ == "__main__":
    run(load_config(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_CONFIG))
