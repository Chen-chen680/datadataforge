"""Descriptive demand response by condition (analysis report): city-wide pickups in an hour
relative to the median of dry, non-holiday hours with the same local hour-of-week."""

from __future__ import annotations

import pandas as pd


def city_hourly(panel: pd.DataFrame) -> pd.DataFrame:
    p = panel[panel["in_period"]]
    city = p.groupby("hour_utc").agg(
        y=("pickups", "sum"), rain=("obs_precip_mm", "mean"), temp=("obs_temp_c", "mean"),
        pm25=("aq_pm25", "mean"), o3=("aq_o3", "mean"), hs=("hour_start", "first"), hol=("is_holiday", "first"),
        shift=("is_shift_workday", "first") if "is_shift_workday" in p else ("is_holiday", lambda x: False),
    )
    city["hour"], city["dow"] = city["hs"].dt.hour, city["hs"].dt.day_of_week
    city["weekend"] = (city["dow"] >= 5) & ~city["shift"].astype(bool) & ~city["hol"].astype(bool)
    city["how"] = city["dow"] * 24 + city["hour"]
    return city


def demand_response(panel: pd.DataFrame, cfg) -> pd.DataFrame:
    ev = cfg["evaluation"]
    city = city_hourly(panel)
    ref = city[(city["rain"] < ev["rain_mm"]) & ~city["hol"]].groupby("how")["y"].median()
    city["ratio"] = city["y"] / city["how"].map(ref)
    peak = city["hour"].isin(ev["peak_hours"])
    workday = ~city["weekend"] & ~city["hol"]
    o3_limit = ev.get("pollution_o3_ugm3", ev.get("pollution_o3_ppb"))
    rain = (city["rain"] >= ev["rain_mm"]) & ~city["hol"]
    dry = (city["rain"] < ev["rain_mm"]) & ~city["hol"]
    conds = {
        "weekday (all hours)": workday,
        "weekend (all hours)": city["weekend"] & ~city["hol"],
        "weekday peak 7-9,17-19": workday & peak,
        "weekday off-peak": workday & ~peak,
        "rain 0.1-1 mm/h": rain & (city["rain"] < 1.0),
        "rain 1-2.5 mm/h": rain & (city["rain"] >= 1.0) & (city["rain"] < ev["heavy_rain_mm"]),
        "rain >=2.5 mm/h": rain & (city["rain"] >= ev["heavy_rain_mm"]),
        "rain, weekday peak": rain & workday & peak,
        "rain, weekday off-peak": rain & workday & ~peak,
        "rain, weekend": rain & city["weekend"],
        "dry, temp <= 0 C": dry & (city["temp"] <= 0),
        "dry, temp 0-10 C": dry & (city["temp"] > 0) & (city["temp"] <= 10),
        "dry, temp 10-20 C": dry & (city["temp"] > 10) & (city["temp"] <= 20),
        "dry, temp 20-27 C": dry & (city["temp"] > 20) & (city["temp"] <= 27),
        "dry, temp > 27 C": dry & (city["temp"] > 27),
        f"PM2.5 >= {ev['pollution_aqi_pm25']} (city mean)": city["pm25"] >= ev["pollution_aqi_pm25"],
        f"O3 >= {o3_limit} (city mean)": city["o3"] >= o3_limit,
        "holiday (all)": city["hol"],
        "make-up workday (调休)": city["shift"].astype(bool),
    }
    rows = [{"condition": k, "hours": int(m.sum()), "mean_city_pickups_per_h": float(city.loc[m, "y"].mean()),
             "median_ratio_vs_dry_same_hour_of_week": float(city.loc[m, "ratio"].median())} for k, m in conds.items()]
    return pd.DataFrame(rows)
