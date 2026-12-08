"""Leakage, availability and panel-integrity tests on synthetic panels (T13/T15/T20)."""

from __future__ import annotations

import copy

import numpy as np
import pandas as pd
import pytest

from jinanflow.config import Config, load_config
from jinanflow.features.build import (
    AQ_COLS,
    ORACLE_COLS,
    WFC_COLS,
    WOBS_COLS,
    assign_split,
    availability,
    build_features,
)
from jinanflow.fuse.panel import complete_grid, hourly_index_utc, source_status, station_to_cells
from jinanflow.qc.checks import PanelError, validate_panel

TZ = "America/New_York"


@pytest.fixture(scope="module")
def cfg() -> Config:
    return load_config()


def synthetic_panel(cfg: Config, days: int = 12, cells=(1, 2, 3), seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    hours = hourly_index_utc(["2025-03-01", str(pd.Timestamp("2025-03-01") + pd.Timedelta(days=days - 1))[:10]], TZ)
    p = complete_grid(cells, hours)
    n = len(p)
    p["pickups"] = rng.poisson(5, n).astype(float)
    p["pickups_status"] = "observed"
    for c in WFC_COLS + WOBS_COLS + AQ_COLS + ORACLE_COLS:
        p[c] = rng.normal(10, 3, n)
    p["obs_n_stations"] = 3
    p["aq_n_stations"] = 4
    for c in ("n_transport", "n_food", "n_subway_stations"):
        p[c] = p["cell_id"] * 3
    p["area_km2"] = 2.0
    p["dist_center_km"] = p["cell_id"].astype(float)
    p["hour_start"] = p["hour_utc"].dt.tz_convert(TZ)
    p["is_holiday"] = p["hour_start"].dt.date == pd.Timestamp("2025-03-05").date()
    p["in_period"] = True
    return p


def _model_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if "__" in c and not c.startswith("ref_")]


def test_no_leakage_from_the_target_hour_or_later(cfg):
    panel = synthetic_panel(cfg)
    nbrs = {1: [2], 2: [1, 3], 3: [2]}
    base = build_features(panel, cfg, nbrs)
    t0 = panel["hour_utc"].sort_values().unique()[24 * 9]
    perturbed = panel.copy()
    later_obs = perturbed["hour_utc"] >= t0          # observations at or after the target hour
    # a previous_day1 forecast valid at v was issued <= v - 24 h, so at decision time t0 the
    # forecasts valid up to t0 + 24 h are known; anything valid later must not be used
    later_fc = perturbed["hour_utc"] > t0 + pd.Timedelta(hours=24)
    perturbed.loc[later_obs, "pickups"] += 1000
    perturbed.loc[later_obs, WOBS_COLS + AQ_COLS] += 1000
    perturbed.loc[later_fc, WFC_COLS] += 1000
    perturbed.loc[later_obs & (perturbed["cell_id"] == 2), "pickups_status"] = "source_missing"
    after = build_features(perturbed, cfg, nbrs)
    rows = base["hour_utc"] == t0
    cols = _model_columns(base)
    pd.testing.assert_frame_equal(base.loc[rows, cols], after.loc[rows, cols])


def test_forecast_features_stay_within_the_issued_horizon(cfg):
    """wfc features at t0 may read forecasts valid after t0 (issued a day ahead) but only within 24 h."""
    panel = synthetic_panel(cfg)
    base = build_features(panel, cfg)
    t0 = panel["hour_utc"].sort_values().unique()[24 * 9]
    perturbed = panel.copy()
    perturbed.loc[perturbed["hour_utc"] > t0, WFC_COLS] += 1000
    after = build_features(perturbed, cfg)
    rows = base["hour_utc"] == t0
    changed = [c for c in base.columns if c.startswith("wfc__") and not base.loc[rows, c].equals(after.loc[rows, c])]
    assert set(changed) <= {"wfc__precip_3h_sum", "wfc__precip_next_h"}  # the only look-forward reads (h+1)


def test_reference_columns_do_leak_and_are_prefixed(cfg):
    """Sanity check of the test itself: same-hour observations must show up under ref_*."""
    panel = synthetic_panel(cfg)
    base = build_features(panel, cfg)
    t0 = panel["hour_utc"].sort_values().unique()[24 * 9]
    perturbed = panel.copy()
    perturbed.loc[perturbed["hour_utc"] >= t0, WOBS_COLS] += 1000
    after = build_features(perturbed, cfg)
    rows = base["hour_utc"] == t0
    changed = [c for c in base.columns if "__" in c and not base.loc[rows, c].equals(after.loc[rows, c])]
    assert changed and all(c.startswith("ref_wobs_now__") for c in changed)


def test_station_groups_respect_configured_lags(cfg):
    av = availability(cfg)
    assert av["g0"] >= 1 and av["wobs"] >= 1 and av["aq"] >= 1
    panel = synthetic_panel(cfg).sort_values(["cell_id", "hour_utc"]).reset_index(drop=True)
    feats = build_features(panel, cfg)
    lag = av["aq"]
    expected = panel.groupby("cell_id")["aq_pm25"].shift(lag)
    np.testing.assert_allclose(feats[f"aq__pm25_lag{lag}"], expected, equal_nan=True)
    lag = av["wobs"]
    expected = panel.groupby("cell_id")["obs_temp_c"].shift(lag)
    np.testing.assert_allclose(feats[f"wobs__temp_c_lag{lag}"], expected, equal_nan=True)


def test_weather_forecasts_are_day_ahead_and_geo_predates_period(cfg):
    from jinanflow.ingest import openmeteo
    from jinanflow.provenance import load_sources

    assert cfg["weather"]["forecast_variant"] == "previous_day1"
    assert openmeteo.VARIANTS["fc_d1"][2] == "_previous_day1"
    sources = load_sources(cfg)
    osm = sources["osm_shandong_20250101"]
    assert osm["use"] == "main"
    # replication timestamp of shandong-250101.osm.pbf (osmium header): 2025-01-01T21:21Z
    snapshot = pd.Timestamp("2025-01-01T21:21Z")
    period_start = pd.Timestamp(str(cfg["study"]["period"][0])).tz_localize(cfg["study"]["tz"])
    assert snapshot < period_start
    # the portal bus-stop snapshot (2025-04-23) precedes every evaluated forecast
    bus = pd.Timestamp("2025-04-23 16:14", tz=cfg["study"]["tz"])
    assert bus < pd.Timestamp(str(cfg["split"]["val"][0])).tz_localize(cfg["study"]["tz"])
    assert sources["openmeteo_historical_weather"]["use"] == "reference"


def test_baseline_group_has_no_external_inputs(cfg):
    feats = build_features(synthetic_panel(cfg), cfg)
    g0 = [c for c in feats.columns if c.startswith("g0__")]
    external = ("precip", "temp", "pm25", "o3", "holiday", "density", "subway", "transport", "dist_center", "oracle")
    assert g0 and not [c for c in g0 if any(x in c for x in external)]


def test_rolling_folds_keep_train_before_val_before_test(cfg):
    days = pd.date_range(*[str(d) for d in cfg["study"]["period"]], freq="D", tz=TZ)
    df = pd.DataFrame({"hour_start": days, "in_period": True})
    for split in [cfg["split"], *cfg["split"]["rolling_origin"]]:
        label = assign_split(df, cfg, split)
        first = {k: df.loc[label == k, "hour_start"].min() for k in ("train", "val", "test")}
        last = {k: df.loc[label == k, "hour_start"].max() for k in ("train", "val", "test")}
        assert last["train"] < first["val"] and last["val"] < first["test"], split


def test_dst_day_has_23_local_hours():
    hours = hourly_index_utc(["2025-03-08", "2025-03-10"], TZ)
    per_day = pd.Series(hours.tz_convert(TZ).date).value_counts()
    assert per_day[pd.Timestamp("2025-03-09").date()] == 23
    assert len(hours) == 24 + 23 + 24


def test_source_status_flags_outage_hours():
    hours = pd.date_range("2025-03-03", periods=24 * 21, freq="h", tz="UTC")
    city = pd.Series(1000.0, index=hours)
    city.iloc[100] = 50.0
    status = source_status(city, TZ, 0.3)
    assert status.iloc[100] == "source_missing" and (status.drop(status.index[100]) == "observed").all()


def test_panel_integrity_rules(cfg):
    panel = synthetic_panel(cfg)
    assert validate_panel(panel)["rows"] == len(panel)
    bad = panel.copy()
    bad.loc[0, "pickups_status"] = "source_missing"
    with pytest.raises(PanelError, match="NaN exactly"):
        validate_panel(bad)
    with pytest.raises(PanelError, match="duplicate"):
        validate_panel(pd.concat([panel, panel.iloc[:1]]))


def test_station_interpolation_and_missing_flag():
    hours = pd.date_range("2025-03-01", periods=3, freq="h", tz="UTC")
    stations = pd.DataFrame({"sid": ["a", "a", "a"], "lon": -73.98, "lat": 40.75, "hour_utc": hours, "v": [1.0, np.nan, 3.0]})
    cells = pd.DataFrame({"cell_id": [1, 2], "centroid_lon": [-73.97, -72.0], "centroid_lat": [40.75, 41.5]})
    out = station_to_cells(stations, cells, hours, ["v"], id_col="sid", k=2, power=2, max_km=25, prefix="x_")
    near = out[out.cell_id == 1].reset_index(drop=True)
    far = out[out.cell_id == 2]
    np.testing.assert_allclose(near["x_v"], [1.0, np.nan, 3.0])
    assert near["x_missing"].tolist() == [False, True, False]
    assert near["x_n_stations"].tolist() == [1, 0, 1]
    assert far["x_v"].isna().all() and far["x_missing"].all()
