"""S5 features: group-prefixed feature table; decision at the end of hour h-1, target pickups[h]."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="features",
    summary="Build g0/wfc/wobs/aq/geo/hol/ref_* features with availability lags",
    tasks=("T15",),
    inputs=("data/processed/panel.parquet (or --from-panel)", "data/processed/cells.parquet"),
    outputs=("data/features/features.parquet",),
)


def features_path(cfg) -> Path:
    return cfg.path_for("features") / "features.parquet"


def run(ctx: RunContext) -> None:
    from jinanflow.features.build import build_features

    cfg = ctx.cfg
    panel_path = Path(ctx.from_panel) if ctx.from_panel else cfg.path_for("processed") / "panel.parquet"
    panel = pd.read_parquet(panel_path)
    cells_path = cfg.path_for("processed") / "cells.parquet"
    neighbours = None
    if cells_path.exists():
        cells = pd.read_parquet(cells_path, columns=["cell_id", "neighbors"])
        neighbours = {int(c): json.loads(n) for c, n in zip(cells.cell_id, cells.neighbors)}
    feats = build_features(panel, cfg, neighbours)
    out = features_path(cfg)
    out.parent.mkdir(parents=True, exist_ok=True)
    feats.to_parquet(out, index=False)
    meta = {"config_hash": cfg.hash, "git_sha": ctx.git_sha, "panel": str(panel_path), "rows": len(feats),
            "feature_columns": [c for c in feats.columns if "__" in c]}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"features: {len(feats):,} rows, {len(meta['feature_columns'])} feature columns")
