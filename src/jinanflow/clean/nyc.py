"""NYC cleaning (Tier C): zones, TLC pickups, ASOS observations, AirNow monitors, OSM facilities.

Every output is keyed in UTC (`hour_utc`); local time (America/New_York, with DST) is only
derived in the panel. Cleaning counters are returned so the QC report shows actual numbers.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from jinanflow.config import Config

TLC_COLUMNS = {
    "yellow": ("tpep_pickup_datetime", "tpep_dropoff_datetime"),
    "green": ("lpep_pickup_datetime", "lpep_dropoff_datetime"),
}
KNOT_TO_MS = 0.514444
INCH_TO_MM = 25.4
MIDTOWN = (-73.9855, 40.7580)  # Times Square


def _interim(cfg: Config, name: str) -> Path:
    path = cfg.path_for("interim") / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


# ---------------------------------------------------------------- zones
def zones(cfg: Config) -> gpd.GeoDataFrame:
    """Taxi zones in WGS-84, dissolved by LocationID, with centroid, area and queen neighbours."""
    raw = cfg.path_for("raw") / "nyc_taxi_zones"
    gdf = gpd.read_file(f"zip://{raw / 'taxi_zones.zip'}!taxi_zones/taxi_zones.shp")
    if gdf.crs is None:
        gdf = gdf.set_crs(2263)
    gdf = gdf.dissolve(by="LocationID", as_index=False, aggfunc="first")
    excluded = set(cfg["grid"]["excluded_zones"])
    gdf = gdf[~gdf["LocationID"].isin(excluded)].copy()
    metric = gdf.to_crs(32618)  # UTM 18N for areas and centroids
    gdf["area_km2"] = metric.area / 1e6
    centroids = metric.centroid.to_crs(4326)
    gdf = gdf.to_crs(4326)
    gdf["centroid_lon"], gdf["centroid_lat"] = centroids.x.values, centroids.y.values
    # queen contiguity with a 30 m tolerance: zone boundaries follow streets/shorelines and
    # adjacent polygons often leave sliver gaps
    buffered = gpd.GeoDataFrame({"LocationID": metric["LocationID"].values}, geometry=metric.buffer(30).values, crs=metric.crs)
    touches = gpd.sjoin(buffered, buffered, predicate="intersects")
    touches = touches[touches["LocationID_left"] != touches["LocationID_right"]]
    neighbors = touches.groupby("LocationID_left")["LocationID_right"].apply(lambda s: sorted(set(int(x) for x in s)))
    gdf["neighbors"] = gdf["LocationID"].map(neighbors).apply(lambda v: v if isinstance(v, list) else [])
    gdf = gdf.rename(columns={"LocationID": "cell_id", "zone": "cell_name", "borough": "group"})
    return gdf[["cell_id", "cell_name", "group", "area_km2", "centroid_lon", "centroid_lat", "neighbors", "geometry"]]


# ---------------------------------------------------------------- TLC pickups
def tlc_counts(cfg: Config) -> tuple[pd.DataFrame, dict]:
    """Pickups per (zone, UTC hour) for all services; returns counts and cleaning counters."""
    raw = cfg.path_for("raw") / "nyc_tlc_trips"
    tz = cfg["study"]["tz"]
    max_h = cfg["tlc"]["max_trip_hours"]
    excluded = set(cfg["grid"]["excluded_zones"])
    stats: dict[str, int] = {}
    parts = []
    for service, (pu, do) in TLC_COLUMNS.items():
        if service not in cfg["tlc"]["services"]:
            continue
        for month in cfg["tlc"]["months"]:
            path = raw / f"{service}_tripdata_{month}.parquet"
            df = pq.read_table(path, columns=[pu, do, "PULocationID"]).to_pandas()
            n0 = len(df)
            month_start = pd.Timestamp(f"{month}-01")
            month_end = month_start + pd.offsets.MonthBegin(1)
            in_month = df[pu].between(month_start, month_end, inclusive="left")
            duration_h = (df[do] - df[pu]).dt.total_seconds() / 3600
            ok_duration = duration_h.between(0, max_h)
            ok_zone = df["PULocationID"].between(1, 263) & ~df["PULocationID"].isin(excluded)
            keep = in_month & ok_duration & ok_zone
            for name, mask in (("outside_file_month", ~in_month), ("bad_duration", ~ok_duration), ("unknown_zone", ~ok_zone)):
                stats[f"{service}_{name}"] = stats.get(f"{service}_{name}", 0) + int(mask.sum())
            df = df.loc[keep, [pu, "PULocationID"]]
            local = df[pu].dt.tz_localize(tz, nonexistent="NaT", ambiguous="NaT")
            stats[f"{service}_dst_nonexistent"] = stats.get(f"{service}_dst_nonexistent", 0) + int(local.isna().sum())
            df = pd.DataFrame({"cell_id": df["PULocationID"].astype(int), "hour_utc": local.dt.tz_convert("UTC").dt.floor("h")})
            df = df.dropna(subset=["hour_utc"])
            stats[f"{service}_rows_read"] = stats.get(f"{service}_rows_read", 0) + n0
            stats[f"{service}_rows_kept"] = stats.get(f"{service}_rows_kept", 0) + len(df)
            parts.append(df.groupby(["cell_id", "hour_utc"]).size().rename("n").reset_index().assign(service=service))
    counts = pd.concat(parts).pivot_table(
        index=["cell_id", "hour_utc"], columns="service", values="n", aggfunc="sum", fill_value=0
    )
    counts.columns.name = None
    counts["pickups"] = counts.sum(axis=1)
    counts = counts.reset_index()
    counts.to_parquet(_interim(cfg, "tlc_zone_hour.parquet"), index=False)
    _interim(cfg, "qc/tlc_cleaning.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    return counts, stats


# ---------------------------------------------------------------- ASOS
def asos(cfg: Config) -> pd.DataFrame:
    """Hourly station observations in SI units; routine METAR at HH:51 -> hour HH:00 UTC."""
    path = next((cfg.path_for("raw") / "iem_asos_nyc").glob("asos_*.csv"))
    df = pd.read_csv(path, na_values=["", "M"])
    df["valid"] = pd.to_datetime(df["valid"], utc=True)
    out = pd.DataFrame(
        {
            "station": df["station"],
            "lon": df["lon"],
            "lat": df["lat"],
            "hour_utc": df["valid"].dt.floor("h"),
            "obs_temp_c": (df["tmpf"] - 32) * 5 / 9,
            "obs_rh": df["relh"],
            "obs_wind_ms": df["sknt"] * KNOT_TO_MS,
            "obs_pressure_hpa": df["mslp"],
            # p01i: precipitation in the hour ending at the observation; trace (0.0001) -> 0
            "obs_precip_mm": np.where(df["p01i"] <= 0.0001, 0.0, df["p01i"] * INCH_TO_MM),
        }
    )
    out.loc[df["p01i"].isna(), "obs_precip_mm"] = np.nan
    out = out.sort_values(["station", "hour_utc"]).drop_duplicates(["station", "hour_utc"], keep="last")
    out.to_parquet(_interim(cfg, "asos_station_hour.parquet"), index=False)
    return out


# ---------------------------------------------------------------- AirNow
def _read_sites(zf: zipfile.ZipFile) -> pd.DataFrame:
    names = sorted(n for n in zf.namelist() if n.startswith("Monitoring_Site_Locations"))
    sites = pd.concat(
        [pd.read_csv(io.BytesIO(zf.read(n)), sep="|", dtype=str, encoding="latin-1") for n in names]
    )
    sites = sites.drop_duplicates("AQSID", keep="last")
    return pd.DataFrame(
        {"aqsid": sites["AQSID"], "lat": pd.to_numeric(sites["Latitude"]), "lon": pd.to_numeric(sites["Longitude"])}
    )


def airnow(cfg: Config) -> pd.DataFrame:
    """Monitor-hour values (UTC) for configured parameters, monitors within bbox + 0.3 deg."""
    lon_min, lat_min, lon_max, lat_max = cfg["study"]["bbox"]
    margin = 0.3
    params = {"PM2.5": "pm25", "OZONE": "o3", "NO2": "no2"}
    wanted = {p for p in cfg["airnow"]["parameters"]}
    frames, sites = [], []
    for path in sorted((cfg.path_for("raw") / "airnow_hourly").glob("*.zip")):
        with zipfile.ZipFile(path) as zf:
            s = _read_sites(zf)
            s = s[s.lon.between(lon_min - margin, lon_max + margin) & s.lat.between(lat_min - margin, lat_max + margin)]
            sites.append(s)
            keep_ids = set(s.aqsid)
            for name in zf.namelist():
                if not name.startswith("HourlyData_"):
                    continue
                df = pd.read_csv(
                    io.BytesIO(zf.read(name)), sep="|", header=None, dtype=str, encoding="latin-1",
                    names=["date", "time", "aqsid", "site", "gmt_offset", "parameter", "units", "value", "agency"],
                    on_bad_lines="skip",
                )
                df = df[df["aqsid"].isin(keep_ids) & df["parameter"].isin(wanted)]
                frames.append(df[["date", "time", "aqsid", "parameter", "value"]])
    obs = pd.concat(frames, ignore_index=True)
    obs["hour_utc"] = pd.to_datetime(obs["date"] + " " + obs["time"], format="%m/%d/%y %H:%M", utc=True)
    obs["value"] = pd.to_numeric(obs["value"], errors="coerce")
    obs.loc[obs["value"] < 0, "value"] = np.nan  # -999 and negative artefacts
    wide = obs.pivot_table(index=["aqsid", "hour_utc"], columns="parameter", values="value", aggfunc="mean")
    wide = wide.rename(columns=params).reset_index()
    site_table = pd.concat(sites).drop_duplicates("aqsid", keep="last")
    wide = wide.merge(site_table, on="aqsid", how="left")
    wide.to_parquet(_interim(cfg, "airnow_site_hour.parquet"), index=False)
    return wide


# ---------------------------------------------------------------- OSM facilities
def _osm_class(tags: dict[str, str], rules: list[tuple[str, str, str]]) -> str | None:
    for key, value, cls in rules:
        if key in tags and (value == "*" or tags[key] == value):
            return cls
    return None


def _ascii_path(path: Path) -> str:
    """libosmium opens narrow-char paths on Windows; give it an ASCII path (relative or a temp link)."""
    import os
    import tempfile

    rel = os.path.relpath(path)
    if rel.isascii():
        return rel
    link = Path(tempfile.gettempdir()) / f"jinanflow_{path.name}"
    if not link.exists():
        try:
            os.link(path, link)
        except OSError:
            import shutil

            shutil.copyfile(path, link)
    return str(link)


def osm_facilities(cfg: Config, semantic_map: dict) -> pd.DataFrame:
    """Classified POIs (nodes + way centroids) inside the bbox from the dated OSM extract."""
    import osmium

    path = next((cfg.path_for("raw") / "osm_newyork_20250101").glob("*.osm.pbf"))
    rules = []
    for rule, cls in semantic_map["osm_tags"].items():
        key, value = rule.split("=", 1)
        rules.append((key, value, cls))
    keys = sorted({k for k, _, _ in rules if k != "building"})
    lon_min, lat_min, lon_max, lat_max = cfg["study"]["bbox"]
    rows = []
    processor = osmium.FileProcessor(_ascii_path(path)).with_locations().with_filter(osmium.filter.KeyFilter(*keys))
    for obj in processor:
        if obj.is_relation():
            continue
        tags = {t.k: t.v for t in obj.tags}
        cls = _osm_class(tags, rules)
        if cls is None:
            continue
        if obj.is_node():
            lon, lat = obj.location.lon, obj.location.lat
        else:
            coords = [(n.lon, n.lat) for n in obj.nodes if n.location.valid()]
            if not coords:
                continue
            lon, lat = np.mean(coords, axis=0)
        if lon_min <= lon <= lon_max and lat_min <= lat <= lat_max:
            subway = tags.get("station") == "subway" or tags.get("subway") == "yes"
            rows.append((obj.id, "n" if obj.is_node() else "w", cls, lon, lat, subway))
    fac = pd.DataFrame(rows, columns=["osm_id", "osm_type", "class_l1", "lon", "lat", "is_subway_station"])
    fac["source"] = "osm_newyork_20250101"
    fac["snapshot_date"] = "2025-01-01"
    fac.to_parquet(_interim(cfg, "facilities.parquet"), index=False)
    return fac


def facilities_by_zone(fac: pd.DataFrame, zone_gdf: gpd.GeoDataFrame, classes: list[str]) -> pd.DataFrame:
    """Counts per functional class and subway stations per zone (point-in-polygon)."""
    pts = gpd.GeoDataFrame(fac, geometry=gpd.points_from_xy(fac.lon, fac.lat), crs=4326)
    joined = gpd.sjoin(pts, zone_gdf[["cell_id", "geometry"]], predicate="within")
    counts = joined.pivot_table(index="cell_id", columns="class_l1", values="osm_id", aggfunc="count", fill_value=0)
    counts = counts.reindex(columns=classes, fill_value=0).add_prefix("n_")
    counts["n_subway_stations"] = joined[joined.is_subway_station].groupby("cell_id").size()
    counts = counts.reindex(zone_gdf["cell_id"]).fillna(0).astype(int)
    counts.index.name = "cell_id"
    return counts.reset_index()


def distance_to_center_km(lon, lat) -> np.ndarray:
    from jinanflow.clean.coords import haversine_m

    return haversine_m(lon, lat, *MIDTOWN) / 1000.0
