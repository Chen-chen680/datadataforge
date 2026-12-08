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
    used = {k: v for k, v in sources.items() if v.get("use") in ("main", "reference")
            and (k.startswith(("nyc", "iem", "airnow", "osm_newyork", "us_federal")) or k.startswith("openmeteo"))}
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


def release_dataset(cfg: Config, panel: pd.DataFrame, version: str) -> dict:
    """Write the deliverable copy (study period only) and return its manifest."""
    out = cfg.path_for("processed") / f"nyc_taxi_fused_panel_v{version}.parquet"
    rel = panel[panel["in_period"]].drop(columns=["in_period"]).reset_index(drop=True)
    rel.to_parquet(out, index=False, compression="zstd")
    return {
        "file": out.name, "version": version, "rows": len(rel), "columns": rel.shape[1],
        "cells": int(rel["cell_id"].nunique()), "hours": int(rel["hour_utc"].nunique()),
        "time_range_local": [str(rel["hour_start"].min()), str(rel["hour_start"].max())],
        "time_range_utc": [str(rel["hour_utc"].min()), str(rel["hour_utc"].max())],
        "sha256": sha256_file(out), "bytes": out.stat().st_size,
    }
