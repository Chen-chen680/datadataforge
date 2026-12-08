"""Generated parts of the data description (deliverable 2): field dictionary with real dtypes,
source/provenance table with SHA-256, and the released dataset file with its own checksum."""

from __future__ import annotations

import pandas as pd
import yaml

from jinanflow.config import Config
from jinanflow.provenance import load_files, load_sources, sha256_file


def field_dictionary(cfg: Config, panel: pd.DataFrame) -> pd.DataFrame:
    spec = yaml.safe_load((cfg.root / "configs" / "field_dictionary.yaml").read_text(encoding="utf-8"))
    missing = [c for c in panel.columns if c not in spec]
    if missing:
        raise KeyError(f"field_dictionary.yaml lacks entries for {missing}")
    rows = []
    for col in panel.columns:
        unit, source, meaning, rule = spec[col]
        rows.append({
            "字段": col, "类型": str(panel[col].dtype), "单位": unit, "含义": meaning, "来源": source,
            "缺失规则": rule, "缺失率(研究期)": f"{panel.loc[panel['in_period'], col].isna().mean():.2%}",
        })
    return pd.DataFrame(rows)


def source_table(cfg: Config) -> tuple[pd.DataFrame, pd.DataFrame]:
    sources = load_sources(cfg)
    files = load_files(cfg)
    used = {k: v for k, v in sources.items() if v.get("use") in ("main", "reference")}
    src = pd.DataFrame([
        {"source_id": k, "名称": v["name"], "发布方": v["publisher"], "用途": v.get("use"), "角色": v.get("role"),
         "许可": v.get("license"), "引用格式": v.get("citation"), "获取地址": v.get("url")}
        for k, v in used.items()
    ])
    fl = pd.DataFrame([
        {"source_id": f["source"], "文件": f["path"], "版本": f.get("version", ""), "获取时间": f.get("retrieved_at", ""),
         "字节": f.get("bytes", ""), "SHA-256": f["sha256"]}
        for f in files if f["source"] in used
    ])
    return src, fl


RELEASE_STEM = {"jinan": "jinan_ridehailing", "nyc": "nyc_taxi"}
LICENSE = {
    "jinan": "仅限本赛事评审与非商业研究复核，不得再分发（目标派生自有条件开放数据）；OSM 派生字段遵守 ODbL 1.0。见 docs/数据说明.md §3",
    "nyc": "ODbL 1.0 (see docs/数据说明.md §3)",
}


def release_dir(cfg: Config, version: str):
    return cfg.path_for("release") / f"v{version}"


def release_dataset(cfg: Config, panel: pd.DataFrame, version: str) -> dict:
    """Write the deliverable: the panel (study period + flagged 8-day feature warm-up, whose
    pickups are source_missing) and the zone table with neighbour lists, so that
    `--from-panel` reproduces every feature and metric without raw data."""
    import geopandas as gpd

    out_dir = release_dir(cfg, version)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = RELEASE_STEM.get(cfg["study"]["city"], cfg["study"]["city"])
    out = out_dir / f"{stem}_fused_panel_v{version}.parquet"
    panel.reset_index(drop=True).to_parquet(out, index=False, compression="zstd", compression_level=19)
    cells = gpd.read_file(cfg.path_for("processed") / "cells.geojson")
    cells_out = out_dir / f"{stem}_cells_v{version}.geojson"
    cells.to_file(cells_out, driver="GeoJSON")
    study = panel[panel["in_period"]]
    manifest = {
        "file": out.name, "version": version, "license": LICENSE.get(cfg["study"]["city"], "see docs/数据说明.md §3"),
        "rows_study_period": len(study), "rows_total_including_warmup": len(panel), "columns": panel.shape[1],
        "cells": int(study["cell_id"].nunique()), "hours_study_period": int(study["hour_utc"].nunique()),
        "time_range_local": [str(study["hour_start"].min()), str(study["hour_start"].max())],
        "time_range_utc": [str(study["hour_utc"].min()), str(study["hour_utc"].max())],
        "warmup_utc": [str(panel["hour_utc"].min()), str(study["hour_utc"].min())],
        "sha256": sha256_file(out), "bytes": out.stat().st_size,
        "cells_file": cells_out.name, "cells_sha256": sha256_file(cells_out),
    }
    import json

    (out_dir / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest
