"""Coordinate systems used by Chinese and international sources (T10).

GCJ-02 is the obfuscated datum mandated for Chinese map services; WGS-84 is used by OSM,
Open-Meteo and H3. The offset between them is roughly 300-600 m in Jinan, which matters on
a ~1 km grid. Every source is converted to WGS-84 in the clean stage.

detect_crs() decides empirically which datum a point set uses by comparing it with a WGS-84
reference set of the same features (e.g. Jinan bus stops vs OSM bus stops).
"""

from __future__ import annotations

import numpy as np

_A = 6378245.0                      # Krasovsky 1940 semi-major axis used by GCJ-02
_EE = 0.00669342162296594323        # eccentricity squared
_EARTH_RADIUS_M = 6371008.8


def _transform_lat(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * np.sqrt(np.abs(x))
    ret += (20.0 * np.sin(6.0 * x * np.pi) + 20.0 * np.sin(2.0 * x * np.pi)) * 2.0 / 3.0
    ret += (20.0 * np.sin(y * np.pi) + 40.0 * np.sin(y / 3.0 * np.pi)) * 2.0 / 3.0
    ret += (160.0 * np.sin(y / 12.0 * np.pi) + 320.0 * np.sin(y * np.pi / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lon(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * np.sqrt(np.abs(x))
    ret += (20.0 * np.sin(6.0 * x * np.pi) + 20.0 * np.sin(2.0 * x * np.pi)) * 2.0 / 3.0
    ret += (20.0 * np.sin(x * np.pi) + 40.0 * np.sin(x / 3.0 * np.pi)) * 2.0 / 3.0
    ret += (150.0 * np.sin(x / 12.0 * np.pi) + 300.0 * np.sin(x / 30.0 * np.pi)) * 2.0 / 3.0
    return ret


def wgs84_to_gcj02(lon, lat):
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    dlat = _transform_lat(lon - 105.0, lat - 35.0)
    dlon = _transform_lon(lon - 105.0, lat - 35.0)
    radlat = lat / 180.0 * np.pi
    magic = 1 - _EE * np.sin(radlat) ** 2
    sqrtmagic = np.sqrt(magic)
    dlat = (dlat * 180.0) / ((_A * (1 - _EE)) / (magic * sqrtmagic) * np.pi)
    dlon = (dlon * 180.0) / (_A / sqrtmagic * np.cos(radlat) * np.pi)
    return lon + dlon, lat + dlat


def gcj02_to_wgs84(lon, lat, iterations: int = 3):
    """Inverse of wgs84_to_gcj02 by fixed-point iteration (error well below 1 m)."""
    lon = np.asarray(lon, dtype=float)
    lat = np.asarray(lat, dtype=float)
    wlon, wlat = lon.copy(), lat.copy()
    for _ in range(iterations):
        glon, glat = wgs84_to_gcj02(wlon, wlat)
        wlon -= glon - lon
        wlat -= glat - lat
    return wlon, wlat


def bd09_to_gcj02(lon, lat):
    x_pi = np.pi * 3000.0 / 180.0
    x = np.asarray(lon, dtype=float) - 0.0065
    y = np.asarray(lat, dtype=float) - 0.006
    z = np.sqrt(x * x + y * y) - 0.00002 * np.sin(y * x_pi)
    theta = np.arctan2(y, x) - 0.000003 * np.cos(x * x_pi)
    return z * np.cos(theta), z * np.sin(theta)


def to_wgs84(lon, lat, crs: str):
    """Convert from a declared CRS ('wgs84', 'gcj02', 'bd09') to WGS-84."""
    if crs == "wgs84":
        return np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)
    if crs == "gcj02":
        return gcj02_to_wgs84(lon, lat)
    if crs == "bd09":
        return gcj02_to_wgs84(*bd09_to_gcj02(lon, lat))
    raise ValueError(f"unknown CRS {crs!r}")


def haversine_m(lon1, lat1, lon2, lat2):
    lon1, lat1, lon2, lat2 = (np.radians(np.asarray(v, dtype=float)) for v in (lon1, lat1, lon2, lat2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * _EARTH_RADIUS_M * np.arcsin(np.sqrt(a))


def _nearest_distances_m(lon, lat, ref_lon, ref_lat) -> np.ndarray:
    """Distance from each point to its nearest reference point (equirectangular KD-tree)."""
    from scipy.spatial import cKDTree

    lat0 = np.radians(np.nanmean(ref_lat))
    scale = np.array([np.cos(lat0), 1.0]) * np.pi / 180.0 * _EARTH_RADIUS_M
    tree = cKDTree(np.column_stack([ref_lon, ref_lat]) * scale)
    dist, _ = tree.query(np.column_stack([lon, lat]) * scale)
    return dist


def detect_crs(lon, lat, ref_lon, ref_lat, candidates=("wgs84", "gcj02", "bd09")) -> dict:
    """Median nearest-neighbour distance to a WGS-84 reference under each CRS hypothesis.

    Returns {"best": crs, "median_m": {crs: metres}}. The hypothesis whose conversion brings
    the points closest to the reference wins; the numbers go into the QC report as evidence.
    """
    medians = {}
    for crs in candidates:
        wlon, wlat = to_wgs84(lon, lat, crs)
        medians[crs] = float(np.median(_nearest_distances_m(wlon, wlat, ref_lon, ref_lat)))
    return {"best": min(medians, key=medians.get), "median_m": medians}
