import numpy as np

from jinanflow.clean.coords import (
    detect_crs,
    gcj02_to_wgs84,
    haversine_m,
    to_wgs84,
    wgs84_to_gcj02,
)

JINAN = (117.0009, 36.6758)  # 泉城广场 area, WGS-84


def test_gcj02_offset_in_jinan_is_hundreds_of_metres():
    glon, glat = wgs84_to_gcj02(*JINAN)
    offset = haversine_m(*JINAN, glon, glat)
    assert 200 < offset < 800


def test_gcj02_round_trip_below_one_metre():
    rng = np.random.default_rng(0)
    lon = rng.uniform(116.7, 117.4, 1000)
    lat = rng.uniform(36.4, 36.9, 1000)
    back_lon, back_lat = gcj02_to_wgs84(*wgs84_to_gcj02(lon, lat))
    assert haversine_m(lon, lat, back_lon, back_lat).max() < 1.0


def test_to_wgs84_identity_and_unknown():
    lon, lat = to_wgs84(*JINAN, "wgs84")
    assert (float(lon), float(lat)) == JINAN
    try:
        to_wgs84(*JINAN, "utm")
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("unknown CRS accepted")


def test_detect_crs_identifies_gcj02_points():
    rng = np.random.default_rng(1)
    ref_lon = rng.uniform(116.9, 117.2, 400)
    ref_lat = rng.uniform(36.6, 36.75, 400)
    # same features published in GCJ-02 with small positional noise
    glon, glat = wgs84_to_gcj02(ref_lon, ref_lat)
    glon = glon + rng.normal(0, 0.00005, glon.size)
    glat = glat + rng.normal(0, 0.00005, glat.size)
    result = detect_crs(glon, glat, ref_lon, ref_lat)
    assert result["best"] == "gcj02"
    assert result["median_m"]["gcj02"] < result["median_m"]["wgs84"]
