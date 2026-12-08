"""S3 align: the complete cell x hour fused panel (deliverable 1)."""

from __future__ import annotations

import json

import pandas as pd

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="align",
    summary="Join every source onto the complete cell x UTC-hour grid",
    tasks=("T13",),
    inputs=("data/processed/cells.parquet", "data/interim/*.parquet", "data/raw/openmeteo_*"),
    outputs=("data/processed/panel.parquet", "data/processed/nyc_taxi_fused_panel_v<version>.parquet",
             "data/processed/panel_meta.json"),
)

PANEL_VERSION = "1.0"


def run(ctx: RunContext) -> None:
    cfg = ctx.cfg
    if cfg["study"]["city"] != "nyc":
        raise NotImplementedError(f"align stage for city {cfg['study']['city']!r}")
    from jinanflow.fuse.build import build_panel

    panel, meta = build_panel(cfg)
    out = cfg.path_for("processed") / "panel.parquet"
    panel.to_parquet(out, index=False)
    meta.update({"config_hash": cfg.hash, "git_sha": ctx.git_sha, "panel_version": PANEL_VERSION})
    from jinanflow.qc.checks import validate_panel
    from jinanflow.report.datadoc import release_dataset

    validate_panel(panel)
    meta["release"] = release_dataset(cfg, panel, PANEL_VERSION)
    (cfg.path_for("processed") / "panel_meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    print(f"panel: {len(panel):,} rows, {panel.cell_id.nunique()} cells, {meta['hours']} hours")


def load_cells(cfg) -> pd.DataFrame:
    cells = pd.read_parquet(cfg.path_for("processed") / "cells.parquet")
    cells["neighbors"] = cells["neighbors"].apply(json.loads)
    return cells
