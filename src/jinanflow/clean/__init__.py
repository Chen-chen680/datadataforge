"""S2 clean: per-source cleaning, unit/code harmonisation and conversion to WGS-84 / UTC."""

from __future__ import annotations

import json

import yaml

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="clean",
    summary="Clean each source into UTC-keyed interim tables with cleaning counters",
    tasks=("T10", "T11", "T12"),
    inputs=("data/raw/**", "configs/semantic_map.yaml"),
    outputs=(
        "data/processed/cells.parquet",
        "data/interim/{orders_cell_hour,wobs_station_hour,aq_site_hour,facilities}.parquet",
        "data/interim/qc/*.json",
    ),
)


def _write_cells(cfg, cells) -> None:
    processed = cfg.path_for("processed")
    processed.mkdir(parents=True, exist_ok=True)
    cells.to_file(processed / "cells.geojson", driver="GeoJSON")
    table = cells.drop(columns="geometry").copy()
    table["neighbors"] = table["neighbors"].apply(json.dumps)
    table.to_parquet(processed / "cells.parquet", index=False)


def run(ctx: RunContext) -> None:
    cfg = ctx.cfg
    city = cfg["study"]["city"]
    semantic = yaml.safe_load(cfg.path_for("semantic_map").read_text(encoding="utf-8"))
    if city == "jinan":
        _run_jinan(cfg, semantic)
    elif city == "nyc":
        _run_nyc(cfg, semantic)
    else:
        raise NotImplementedError(f"clean stage for city {city!r}")


def _run_jinan(cfg, semantic) -> None:
    from jinanflow.clean import jinan

    admin = jinan.osm_admin_areas(cfg)
    road = jinan.osm_roads(cfg)
    counts, stats = jinan.orders_clean(cfg, road)
    cells = jinan.h3_cells(cfg, counts, admin)
    kept = counts.merge(cells[["h3", "cell_id"]], on="h3")
    stats["active_cells"] = len(cells)
    stats["pickups_in_active_cells"] = int(kept.pickups.sum())
    stats["pickups_outside_active_cells"] = int(counts.pickups.sum() - kept.pickups.sum())
    kept[["cell_id", "hour_utc", "pickups"]].to_parquet(cfg.path_for("interim") / "orders_cell_hour.parquet", index=False)
    jinan._qc(cfg, "orders_cleaning", stats)

    osm_stops = jinan.osm_reference_points(cfg)
    stops, stop_stats = jinan.bus_stops(cfg, osm_stops)
    jinan._qc(cfg, "bus_stops", stop_stats)
    fac = jinan.osm_facilities(cfg, semantic)
    stops_fac = stops.assign(osm_id=-1, osm_type="portal", class_l1="bus_stop", is_subway_station=False,
                             source="jinan_bus_stops", snapshot_date="2025-04-23")
    import pandas as pd

    pd.concat([fac, stops_fac[fac.columns]], ignore_index=True).to_parquet(
        cfg.path_for("interim") / "facilities.parquet", index=False)
    counts_fac = jinan.facilities_by_cell(fac, cells, semantic["functional_classes"], stops)
    cells = cells.merge(counts_fac, on="cell_id", how="left")
    _write_cells(cfg, cells)
    jinan._qc(cfg, "spatial_matching", {"cells": len(cells), "facilities_osm": len(fac), "bus_stops": len(stops),
                               "cells_by_district": cells.group.value_counts().to_dict()})
    jinan.meteostat(cfg)
    jinan.air_quality(cfg, admin)


def _run_nyc(cfg, semantic) -> None:
    from jinanflow.clean import nyc

    zones = nyc.zones(cfg)
    fac = nyc.osm_facilities(cfg, semantic)
    fac_counts = nyc.facilities_by_zone(fac, zones, semantic["functional_classes"])
    cells = zones.merge(fac_counts, on="cell_id", how="left")
    cells["dist_center_km"] = nyc.distance_to_center_km(cells.centroid_lon, cells.centroid_lat)
    _write_cells(cfg, cells)
    nyc.tlc_counts(cfg)
    nyc.asos(cfg)
    nyc.airnow(cfg)
