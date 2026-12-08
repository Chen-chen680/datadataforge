"""Jinan-specific rules: AQ publication-time masking, 调休 calendar features, datum detection."""

import numpy as np
import pandas as pd
import pytest

from jinanflow.fuse.build import mask_unpublished


def test_aq_records_published_after_use_are_masked():
    h = pd.Timestamp("2025-03-01 00:00", tz="UTC")
    aq = pd.DataFrame({
        "site": ["a", "b", "c"], "hour_utc": [h, h, h], "pm25": [10.0, 20.0, 30.0],
        "created_utc": [h + pd.Timedelta(hours=36), h + pd.Timedelta(hours=50), pd.NaT],
    })
    out, late = mask_unpublished(aq, ["pm25"], lag_h=49)
    assert out["pm25"].tolist()[0] == 10.0
    assert np.isnan(out["pm25"].tolist()[1]) and np.isnan(out["pm25"].tolist()[2])
    assert late.tolist() == [False, True, True]


def test_shift_workday_and_holiday_block_features():
    from jinanflow.config import load_config
    from jinanflow.features.build import external_features
    from jinanflow.fuse.panel import add_calendar

    cfg = load_config()
    hours = pd.date_range("2025-01-25", "2025-02-10", freq="h", tz="UTC")
    panel = pd.DataFrame({"cell_id": 1, "hour_utc": hours})
    panel = add_calendar(panel, cfg["study"]["tz"], pd.read_csv(cfg.root / cfg["holidays_file"]))
    for c in ["fc_precip_mm", "fc_temp_c", "fc_apparent_temp_c", "fc_rh", "fc_wind_ms", "obs_temp_c", "obs_rh",
              "obs_wind_ms", "obs_pressure_hpa", "obs_precip_mm", "obs_n_stations", "aq_n_stations",
              "oracle_precip_mm", "oracle_temp_c", "oracle_apparent_temp_c", "oracle_rh", "oracle_wind_ms"]:
        panel[c] = 0.0
    panel["area_km2"], panel["dist_center_km"] = 5.0, 1.0
    f = external_features(panel, cfg)
    day = panel["hour_start"].dt.strftime("%Y-%m-%d")
    assert f.loc[day == "2025-01-26", "hol__is_shift_workday"].eq(1).all()      # Sunday made a workday
    assert f.loc[day == "2025-02-08", "hol__is_shift_workday"].eq(1).all()      # Saturday made a workday
    assert f.loc[day == "2025-01-28", "hol__block_day"].eq(1).all()             # 除夕, first day of 春节
    assert f.loc[day == "2025-02-04", "hol__block_day"].eq(8).all()             # 8th day
    assert f.loc[day == "2025-02-05", "hol__block_day"].eq(0).all()
    assert f.loc[day == "2025-01-27", "hol__day_before"].eq(1).all()


def test_gcj02_points_are_detected_against_road_lines():
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import LineString

    from jinanflow.clean.coords import wgs84_to_gcj02
    from jinanflow.clean.jinan import detect_crs_roads

    # a 4 km street grid with 400 m spacing; pickups lie on the streets (WGS-84)
    xs = np.arange(117.00, 117.045, 0.0045)
    ys = np.arange(36.64, 36.676, 0.0036)
    lines = [LineString([(x, ys[0]), (x, ys[-1])]) for x in xs] + [LineString([(xs[0], y), (xs[-1], y)]) for y in ys]
    roads = gpd.GeoDataFrame(geometry=lines, crs=4326)
    rng = np.random.default_rng(0)
    on_x = rng.random(500) < 0.5
    lon = np.where(on_x, rng.choice(xs, 500), rng.uniform(xs[0], xs[-1], 500))
    lat = np.where(on_x, rng.uniform(ys[0], ys[-1], 500), rng.choice(ys, 500))
    glon, glat = wgs84_to_gcj02(lon, lat)
    ev = detect_crs_roads(glon, glat, roads)
    assert ev["best"] == "gcj02"
    assert ev["median_m"]["gcj02"] < 5 < ev["median_m"]["wgs84"]
