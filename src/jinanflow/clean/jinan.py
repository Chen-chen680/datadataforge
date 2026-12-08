"""Jinan main study, clean stage: orders -> H3 cell x hour counts, cells, facilities, station
weather and air quality, each converted to WGS-84 / UTC with cleaning counters.

Interim outputs (all git-ignored):
  orders_cell_hour.parquet   cell_id, hour_utc, pickups
  wobs_station_hour.parquet  station, lon, lat, hour_utc, obs_*                    (Meteostat 54823)
  aq_site_hour.parquet       site, lon, lat, hour_utc, created_utc, <pollutants>   (portal AQ)
  facilities.parquet         OSM POIs (Shandong 2025-01-01) + portal bus stops
  qc/*.json                  cleaning counters and CRS evidence
"""

from __future__ import annotations

import gzip
import io
import json
from pathlib import Path

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
from shapely.geometry import Polygon

from jinanflow.clean.coords import detect_crs, haversine_m, to_wgs84
from jinanflow.clean.nyc import _ascii_path, _osm_class
from jinanflow.config import Config

TZ = "Asia/Shanghai"
OSM_SOURCE = "osm_shandong_20250101"
QUANCHENG_SQUARE = (117.0185, 36.6612)  # 泉城广场 (WGS-84), city centre for dist_center_km
DISTRICTS = {  # GB/T 2260 codes, Jinan
    "370102": "历下区", "370103": "市中区", "370104": "槐荫区", "370105": "天桥区", "370112": "历城区",
    "370113": "长清区", "370114": "章丘区", "370115": "济阳区", "370116": "莱芜区", "370117": "钢城区",
    "370124": "平阴县", "370126": "商河县",
}


def _interim(cfg: Config, name: str) -> Path:
    path = cfg.path_for("interim") / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _qc(cfg: Config, name: str, payload: dict) -> None:
    _interim(cfg, f"qc/{name}.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str),
                                                encoding="utf-8")


def _in_bbox(lon, lat, bbox) -> np.ndarray:
    lon0, lat0, lon1, lat1 = bbox
    return (lon >= lon0) & (lon <= lon1) & (lat >= lat0) & (lat <= lat1)


def _local_to_utc_hour(ts: pd.Series) -> pd.Series:
    return ts.dt.floor("h").dt.tz_localize(TZ).dt.tz_convert("UTC")


# --------------------------------------------------------------------------- OSM
def _osm_path(cfg: Config) -> Path:
    return next((cfg.path_for("raw") / OSM_SOURCE).glob("*.osm.pbf"))


def osm_reference_points(cfg: Config, key: str = "highway", value: str = "bus_stop") -> pd.DataFrame:
    """WGS-84 reference nodes (e.g. OSM bus stops) for CRS detection."""
    import osmium

    rows = []
    for o in osmium.FileProcessor(_ascii_path(_osm_path(cfg)), osmium.osm.NODE).with_filter(osmium.filter.KeyFilter(key)):
        if o.tags.get(key) == value:
            rows.append((o.location.lon, o.location.lat))
    df = pd.DataFrame(rows, columns=["lon", "lat"])
    return df[_in_bbox(df.lon, df.lat, cfg["study"]["bbox"])]


DRIVABLE = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "service",
            "living_street", "motorway_link", "trunk_link", "primary_link", "secondary_link", "tertiary_link"}


def osm_roads(cfg: Config) -> gpd.GeoDataFrame:
    """Drivable OSM road centre lines inside the bbox (reference for order pickup points)."""
    import osmium
    from shapely import wkb

    fab = osmium.geom.WKBFactory()
    lines = []
    fp = osmium.FileProcessor(_ascii_path(_osm_path(cfg))).with_locations().with_filter(osmium.filter.KeyFilter("highway"))
    for o in fp:
        if o.is_way() and o.tags.get("highway") in DRIVABLE:
            try:
                lines.append(wkb.loads(fab.create_linestring(o), hex=True))
            except Exception:  # noqa: BLE001 - ways with missing nodes
                continue
    gdf = gpd.GeoDataFrame(geometry=lines, crs=4326)
    lon0, lat0, lon1, lat1 = cfg["study"]["bbox"]
    return gdf.cx[lon0:lon1, lat0:lat1].reset_index(drop=True)


def detect_crs_roads(lon, lat, roads: gpd.GeoDataFrame, candidates=("wgs84", "gcj02", "bd09")) -> dict:
    """Pickups happen at the kerb: under the right datum they sit on road centre lines (UTM 50N
    distance), under a wrong one they are shifted 300-700 m into blocks."""
    roads_m = roads.to_crs(32650)
    med, near = {}, {}
    for crs in candidates:
        wlon, wlat = to_wgs84(lon, lat, crs)
        pts = gpd.GeoDataFrame(geometry=gpd.points_from_xy(wlon, wlat), crs=4326).to_crs(32650)
        d = gpd.sjoin_nearest(pts, roads_m, distance_col="d", max_distance=2000).groupby(level=0)["d"].min()
        d = d.reindex(pts.index).fillna(2000.0)
        med[crs], near[crs] = float(d.median()), float((d <= 25).mean())
    return {"best": min(med, key=med.get), "median_m": med, "share_within_25m": near}


def osm_admin_areas(cfg: Config, levels=("6", "8")) -> gpd.GeoDataFrame:
    """Administrative areas (6 = district/county, 8 = 街道/乡镇) intersecting a padded bbox."""
    import osmium
    from shapely import wkb

    fab = osmium.geom.WKBFactory()
    rows = []
    fp = osmium.FileProcessor(_ascii_path(_osm_path(cfg))).with_areas().with_filter(osmium.filter.KeyFilter("boundary"))
    for o in fp:
        if not o.is_area():
            continue
        t = {x.k: x.v for x in o.tags}
        if t.get("boundary") != "administrative" or t.get("admin_level") not in levels or not t.get("name"):
            continue
        try:
            geom = wkb.loads(fab.create_multipolygon(o), hex=True)
        except Exception:  # noqa: BLE001 - broken multipolygons are skipped (counted below)
            continue
        rows.append((t["name"], t["admin_level"], geom))
    gdf = gpd.GeoDataFrame(rows, columns=["name", "admin_level", "geometry"], crs=4326)
    lon0, lat0, lon1, lat1 = cfg["study"]["bbox"]
    return gdf.cx[lon0 - 1.0: lon1 + 1.0, lat0 - 0.7: lat1 + 0.7].reset_index(drop=True)


def osm_facilities(cfg: Config, semantic_map: dict) -> pd.DataFrame:
    """Classified POIs (nodes + way centroids) inside the bbox from the dated Shandong extract."""
    import osmium

    rules = []
    for rule, cls in semantic_map["osm_tags"].items():
        key, value = rule.split("=", 1)
        rules.append((key, value, cls))
    keys = sorted({k for k, _, _ in rules})
    lon_min, lat_min, lon_max, lat_max = cfg["study"]["bbox"]
    rows = []
    fp = osmium.FileProcessor(_ascii_path(_osm_path(cfg))).with_locations().with_filter(osmium.filter.KeyFilter(*keys))
    for obj in fp:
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
    fac["source"] = OSM_SOURCE
    fac["snapshot_date"] = "2025-01-01"
    return fac


# --------------------------------------------------------------------------- bus stops (portal)
def bus_stops(cfg: Config, osm_stops: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Portal bus stops (GBK CSV, lat/lon columns both labelled 经纬度) converted to WGS-84."""
    path = next((cfg.path_for("raw") / "jinan_bus_stops").glob("*.csv"))
    raw = pd.read_csv(path, encoding="gbk", header=0, dtype=str)
    raw.columns = ["name", "address", "lat", "lon", "district"]
    df = raw.assign(lat=pd.to_numeric(raw.lat, errors="coerce"), lon=pd.to_numeric(raw.lon, errors="coerce"))
    ok = df.lat.between(35, 38) & df.lon.between(115, 119)
    df = df[ok].copy()
    evidence = detect_crs(df.lon.to_numpy(), df.lat.to_numpy(), osm_stops.lon.to_numpy(), osm_stops.lat.to_numpy())
    df["lon"], df["lat"] = to_wgs84(df.lon.to_numpy(), df.lat.to_numpy(), evidence["best"])
    df = df[_in_bbox(df.lon, df.lat, cfg["study"]["bbox"])]
    stats = {"rows": len(raw), "valid_coords": int(ok.sum()), "in_bbox": len(df), "file": path.name,
             "snapshot": "2025-04-23", "crs_detected": evidence["best"],
             "median_nn_m_to_osm_bus_stops": {k: round(v, 1) for k, v in evidence["median_m"].items()}}
    return df.reset_index(drop=True), stats


# --------------------------------------------------------------------------- orders -> cell x hour
def orders_clean(cfg: Config, roads: gpd.GeoDataFrame) -> tuple[pd.DataFrame, dict]:
    """Filter orders, convert pickup points to WGS-84, assign H3 cells, count per cell x hour."""
    o = cfg["orders"]
    df = pd.read_parquet(cfg.path_for("interim") / "orders.parquet")
    stats = {"rows_read": len(df)}
    bad_time = df.pickup_time.isna()
    stats["null_pickup_time"] = int(bad_time.sum())
    df = df[~bad_time]
    months = {pd.Period(m, "M") for m in o["months"]}
    in_months = df.pickup_time.dt.to_period("M").isin(months)
    stats["outside_requested_months"] = int((~in_months).sum())
    df = df[in_months]
    if "dropoff_time" in df:
        dur_h = (df.dropoff_time - df.pickup_time).dt.total_seconds() / 3600
        bad_dur = dur_h.notna() & ((dur_h < 0) | (dur_h > o["max_trip_hours"]))
        stats["bad_duration"] = int(bad_dur.sum())
        df = df[~bad_dur]
    if "vehicle" in df:
        dup = df.duplicated(["vehicle", "pickup_time"])
        stats["duplicates_vehicle_pickup_time"] = int(dup.sum())
        df = df[~dup]
    if df.pickup_lon.abs().median() > 1000:  # integer micro-degrees (1e-6 deg), as in the 部标 interface spec
        df = df.assign(pickup_lon=df.pickup_lon / 1e6, pickup_lat=df.pickup_lat / 1e6)
        stats["coordinates_scaled_1e-6"] = True
    bad_xy = df.pickup_lon.isna() | df.pickup_lat.isna() | ~df.pickup_lon.between(115, 119) | ~df.pickup_lat.between(35, 38)
    stats["invalid_coordinates"] = int(bad_xy.sum())
    df = df[~bad_xy]
    sample = df.sample(min(50_000, len(df)), random_state=0)
    sample = sample[_in_bbox(sample.pickup_lon, sample.pickup_lat, cfg["study"]["bbox"])]
    evidence = detect_crs_roads(sample.pickup_lon.to_numpy(), sample.pickup_lat.to_numpy(), roads)
    stats["crs_detected"] = evidence["best"]
    stats["median_m_to_osm_road"] = {k: round(v, 1) for k, v in evidence["median_m"].items()}
    stats["share_within_25m_of_osm_road"] = {k: round(v, 3) for k, v in evidence["share_within_25m"].items()}
    lon, lat = to_wgs84(df.pickup_lon.to_numpy(), df.pickup_lat.to_numpy(), evidence["best"])
    inside = _in_bbox(lon, lat, cfg["study"]["bbox"])
    stats["outside_study_bbox"] = int((~inside).sum())
    res = cfg["grid"]["h3_resolution"]
    cells = np.array([h3.latlng_to_cell(a, b, res) for a, b in zip(lat[inside], lon[inside])])
    counts = (pd.DataFrame({"h3": cells, "hour_utc": _local_to_utc_hour(df.pickup_time[inside].reset_index(drop=True))})
              .groupby(["h3", "hour_utc"]).size().rename("pickups").reset_index())
    stats["rows_kept"] = int(counts.pickups.sum())
    if "district" in df:
        top = df.district[inside].astype(str).str[:6].value_counts(normalize=True).head(12).round(4)
        stats["district_share"] = {DISTRICTS.get(k, k): float(v) for k, v in top.items()}
    return counts, stats


# --------------------------------------------------------------------------- cells
def h3_cells(cfg: Config, counts: pd.DataFrame, admin: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Active H3 cells: training-period mean >= active_min_train_pickups per day."""
    tr0, tr1 = (pd.Timestamp(str(d)).tz_localize(TZ) for d in cfg["split"]["train"])
    tr1 = tr1 + pd.Timedelta(days=1)
    train = counts[(counts.hour_utc >= tr0.tz_convert("UTC")) & (counts.hour_utc < tr1.tz_convert("UTC"))]
    days = (tr1 - tr0).days
    per_day = train.groupby("h3").pickups.sum() / days
    active = sorted(per_day[per_day >= cfg["grid"]["active_min_train_pickups"]].index)
    polys = [Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in active]
    gdf = gpd.GeoDataFrame({"h3": active, "cell_id": np.arange(1, len(active) + 1)}, geometry=polys, crs=4326)
    utm = gdf.to_crs(32650)
    gdf["area_km2"] = utm.area / 1e6
    gdf["centroid_lon"], gdf["centroid_lat"] = zip(*[h3.cell_to_latlng(c)[::-1] for c in active])
    idx = dict(zip(active, gdf.cell_id))
    gdf["neighbors"] = [[idx[n] for n in h3.grid_disk(c, 1) if n != c and n in idx] for c in active]
    pts = gpd.GeoDataFrame(gdf[["cell_id"]], geometry=gpd.points_from_xy(gdf.centroid_lon, gdf.centroid_lat), crs=4326)
    districts = admin[admin.admin_level == "6"][["name", "geometry"]]
    streets = admin[admin.admin_level == "8"][["name", "geometry"]]
    d = gpd.sjoin(pts, districts, predicate="within").drop_duplicates("cell_id").set_index("cell_id")["name"]
    s = gpd.sjoin(pts, streets, predicate="within").drop_duplicates("cell_id").set_index("cell_id")["name"]
    gdf["group"] = gdf.cell_id.map(d).fillna("其他")
    gdf["cell_name"] = gdf.cell_id.map(s).fillna(gdf["group"]) + "·" + gdf["h3"].str[-5:]
    gdf["dist_center_km"] = haversine_m(gdf.centroid_lon, gdf.centroid_lat, *QUANCHENG_SQUARE) / 1000.0
    return gdf[["cell_id", "h3", "cell_name", "group", "area_km2", "centroid_lon", "centroid_lat", "dist_center_km",
                "neighbors", "geometry"]]


def facilities_by_cell(fac: pd.DataFrame, cells: gpd.GeoDataFrame, classes: list[str], stops: pd.DataFrame) -> pd.DataFrame:
    res = h3.get_resolution(cells.h3.iloc[0])
    idx = dict(zip(cells.h3, cells.cell_id))
    fac = fac.assign(cell_id=[idx.get(h3.latlng_to_cell(a, b, res)) for a, b in zip(fac.lat, fac.lon)]).dropna(subset=["cell_id"])
    counts = fac.pivot_table(index="cell_id", columns="class_l1", values="osm_id", aggfunc="count", fill_value=0)
    counts = counts.reindex(columns=classes, fill_value=0).add_prefix("n_")
    counts["n_subway_stations"] = fac[fac.is_subway_station].groupby("cell_id").size()
    stop_cells = pd.Series([idx.get(h3.latlng_to_cell(a, b, res)) for a, b in zip(stops.lat, stops.lon)]).dropna()
    counts["n_bus_stops"] = stop_cells.value_counts()
    counts = counts.reindex(cells.cell_id).fillna(0).astype(int)
    counts.index.name = "cell_id"
    return counts.reset_index()


# --------------------------------------------------------------------------- station weather (Meteostat)
def meteostat(cfg: Config) -> pd.DataFrame:
    """Hourly SYNOP observations of station 54823 -> obs_* in SI units, labelled by UTC hour."""
    sid = cfg["wobs"]["station"]
    raw_dir = cfg.path_for("raw") / f"meteostat_{sid}"
    path = raw_dir / f"{sid}.csv.gz"
    meta = json.loads((raw_dir / "station.json").read_text(encoding="utf-8"))
    cols = "date hour temp dwpt rhum prcp snow wdir wspd wpgt pres tsun coco".split()
    df = pd.read_csv(path, header=None, names=cols)
    df["hour_utc"] = pd.to_datetime(df.date + " " + df.hour.astype(str).str.zfill(2) + ":00", utc=True)
    out = pd.DataFrame({
        "station": sid, "lon": meta["lon"], "lat": meta["lat"], "hour_utc": df.hour_utc,
        "obs_temp_c": df.temp, "obs_rh": df.rhum, "obs_wind_ms": df.wspd / 3.6,  # Meteostat wspd is km/h
        "obs_pressure_hpa": df.pres,
    })
    # SYNOP precipitation reported at HH:00 is the total of the past hour -> label it by its start
    # (HH-1). QC: ERA5 vs station precipitation correlation peaks at shift 0 only after this.
    prcp = pd.Series(df.prcp.to_numpy(), index=df.hour_utc - pd.Timedelta(hours=1))
    out["obs_precip_mm"] = out["hour_utc"].map(prcp)
    lo, hi = (pd.Timestamp(str(d)).tz_localize(TZ) for d in cfg["study"]["period"])
    out = out[(out.hour_utc >= lo - pd.Timedelta(days=10)) & (out.hour_utc < hi + pd.Timedelta(days=2))]
    out.to_parquet(_interim(cfg, "wobs_station_hour.parquet"), index=False)
    _qc(cfg, "wobs_cleaning", {"station": sid, "rows": len(out),
                                "null_share": out.filter(like="obs_").isna().mean().round(4).to_dict()})
    return out


# --------------------------------------------------------------------------- air quality (portal)
def _match_station(name: str, admin8: gpd.GeoDataFrame, places: pd.DataFrame):
    """Station names are sub-district (街道/镇) names or site names; match to OSM by name."""
    base = str(name).replace("街道办事处", "街道").replace("办事处", "").strip()
    cands = [base] + ([base + "街道"] if not base.endswith(("街道", "镇", "乡")) else [])
    for c in cands:
        hit = admin8[admin8.name == c]
        if len(hit):
            p = hit.geometry.iloc[0].representative_point()
            return p.x, p.y, "osm_admin8"
    for c in cands:
        hit = places[places.name == c]
        if len(hit):
            return hit.lon.iloc[0], hit.lat.iloc[0], "osm_place"
    return None


def osm_places(cfg: Config) -> pd.DataFrame:
    import osmium

    rows = []
    for o in osmium.FileProcessor(_ascii_path(_osm_path(cfg)), osmium.osm.NODE).with_filter(osmium.filter.KeyFilter("name")):
        rows.append((o.tags.get("name"), o.location.lon, o.location.lat))
    df = pd.DataFrame(rows, columns=["name", "lon", "lat"])
    lon0, lat0, lon1, lat1 = cfg["study"]["bbox"]
    return df[_in_bbox(df.lon, df.lat, (lon0 - 1.0, lat0 - 0.7, lon1 + 1.0, lat1 + 0.7))]


def air_quality(cfg: Config, admin: gpd.GeoDataFrame) -> pd.DataFrame:
    """Portal AQ records in the study window with geocoded station positions and created time."""
    import duckdb

    lo, hi = (pd.Timestamp(str(d)) for d in cfg["study"]["period"])
    lo, hi = lo - pd.Timedelta(days=12), hi + pd.Timedelta(days=2)
    pol = cfg["aq"]["pollutants"]
    src = (cfg.path_for("interim") / "aq_raw").as_posix()
    q = f"""select sta_code, any_value(sta_name) as sta_name, ts, min(created) as created,
                   {", ".join(f"avg({p}) as {p}" for p in pol)}
            from read_parquet('{src}/*.parquet', union_by_name=true)
            where ts >= '{lo}' and ts < '{hi}' group by sta_code, ts"""
    df = duckdb.sql(q).df()
    from jinanflow.clean.aq import VALID_RANGE

    out_of_range = {}
    for c in pol:  # physically implausible values -> NaN (counted)
        lo_, hi_ = VALID_RANGE[c]
        bad = df[c].notna() & ~df[c].between(lo_, hi_)
        out_of_range[c] = int(bad.sum())
        df.loc[bad, c] = np.nan
    names = df.groupby("sta_code").sta_name.first()
    admin8 = admin[admin.admin_level == "8"]
    places = osm_places(cfg)
    geo, how = {}, {}
    for code, name in names.items():
        m = _match_station(name, admin8, places)
        if m:
            geo[code] = m[:2]
            how[code] = m[2]
    df = df[df.sta_code.isin(geo)].copy()
    df["lon"] = df.sta_code.map(lambda c: geo[c][0])
    df["lat"] = df.sta_code.map(lambda c: geo[c][1])
    # hourly value labelled HH is the mean of (HH-1, HH]: label by the hour start
    df["hour_utc"] = _local_to_utc_hour(df.ts - pd.Timedelta(hours=1))
    df["created_utc"] = df.created.dt.tz_localize(TZ).dt.tz_convert("UTC")
    out = df.rename(columns={"sta_code": "site"})[["site", "lon", "lat", "hour_utc", "created_utc", *pol]]
    out.to_parquet(_interim(cfg, "aq_site_hour.parquet"), index=False)
    lag_h = (df.created - df.ts).dt.total_seconds() / 3600
    _qc(cfg, "aq_cleaning", {
        "stations_in_window": int(len(names)), "stations_geocoded": len(geo),
        "geocoded_by": pd.Series(how).value_counts().to_dict(),
        "unmatched_examples": [str(n) for c, n in names.items() if c not in geo][:20],
        "rows": len(out), "null_share": out[pol].isna().mean().round(4).to_dict(), "out_of_range": out_of_range,
        "publication_latency_h": {q_: round(float(lag_h.quantile(q_)), 1) for q_ in (0.1, 0.5, 0.9, 0.99)},
    })
    return out
