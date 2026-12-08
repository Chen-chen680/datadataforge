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
        "data/interim/{tlc_zone_hour,asos_station_hour,airnow_site_hour,facilities}.parquet",
        "data/interim/qc/*.json",
    ),
)


def run(ctx: RunContext) -> None:
    cfg = ctx.cfg
    city = cfg["study"]["city"]
    if city != "nyc":
        raise NotImplementedError(f"clean stage for city {city!r}")
    from jinanflow.clean import nyc

    semantic = yaml.safe_load(cfg.path_for("semantic_map").read_text(encoding="utf-8"))
    processed = cfg.path_for("processed")
    processed.mkdir(parents=True, exist_ok=True)

    zones = nyc.zones(cfg)
    fac = nyc.osm_facilities(cfg, semantic)
    fac_counts = nyc.facilities_by_zone(fac, zones, semantic["functional_classes"])
    cells = zones.merge(fac_counts, on="cell_id", how="left")
    cells["dist_center_km"] = nyc.distance_to_center_km(cells.centroid_lon, cells.centroid_lat)
    cells.to_file(processed / "cells.geojson", driver="GeoJSON")
    table = cells.drop(columns="geometry").copy()
    table["neighbors"] = table["neighbors"].apply(json.dumps)
    table.to_parquet(processed / "cells.parquet", index=False)

    nyc.tlc_counts(cfg)
    nyc.asos(cfg)
    nyc.airnow(cfg)
