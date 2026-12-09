"""S7 evaluate: metrics overall and per slice, paired bootstrap, rolling origin, outage,
grouped SHAP and typical cases. Writes CSV tables under reports/tables/."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="evaluate",
    summary="Metrics overall and per slice, paired day bootstrap, rolling origin, outage, SHAP, cases",
    tasks=("T20", "T21", "T22", "T23"),
    inputs=("data/runs/<config_hash>/*",),
    outputs=("reports/tables/*.csv", "reports/eval_summary.json"),
)

BASE = "G0"
MAIN_NEW = "ALL"


def run(ctx: RunContext) -> None:
    from jinanflow.evaluation.bootstrap import paired_day_bootstrap
    from jinanflow.evaluation.cases import cell_gains, day_cases, hourly_trace
    from jinanflow.evaluation.interpret import grouped_shap
    from jinanflow.evaluation.metrics import all_metrics
    from jinanflow.evaluation.slices import slice_masks
    from jinanflow.experiments import load_experiments
    from jinanflow.models import run_dir

    cfg = ctx.cfg
    rd = run_dir(cfg)
    tables = cfg.path_for("reports") / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    preds = pd.read_parquet(rd / "predictions.parquet")
    log = json.loads((rd / "train_log.json").read_text(encoding="utf-8"))
    exps = load_experiments(cfg.path_for("experiments"))
    test = preds[(preds["split"] == "test") & preds["eval_cell"] & preds["y"].notna()].reset_index(drop=True)
    pred_cols = [c for c in test.columns if c.startswith("pred_")]
    test = test.dropna(subset=pred_cols).reset_index(drop=True)  # baselines need lag_168h
    masks = slice_masks(test, cfg)
    summary: dict = {"config_hash": cfg.hash, "git_sha": ctx.git_sha, "test_rows": len(test),
                     "eval_cells": int(test.cell_id.nunique()), "objective": log["frozen_model"]["objective"]}

    # 1) metrics per model x slice
    rows = []
    for col in pred_cols:
        name = col.removeprefix("pred_")
        if name in exps:
            section = exps[name].section
        elif name.startswith("naive_"):
            section = "naive_single_stage"
        elif name == "backbone":
            section = "backbone"
        else:
            section = "baseline"
        for sl, m in masks.items():
            if m.sum() == 0:
                continue
            rows.append({"model": name, "section": section, "slice": sl,
                         **all_metrics(test.loc[m, "y"].to_numpy(), test.loc[m, col].to_numpy())})
    metrics = pd.DataFrame(rows)
    metrics.to_csv(tables / "metrics_by_slice.csv", index=False)
    mae = metrics.pivot(index="model", columns="slice", values="MAE")
    order = ["persistence", "seasonal_naive", "calendar_mean", "backbone", *exps.keys(),
             *[f"naive_{n}" for n, e in exps.items() if e.section == "main"]]
    mae = mae.reindex([m for m in order if m in mae.index])[[s for s in masks if s in mae.columns]]
    mae.to_csv(tables / "mae_by_slice.csv")
    counts = metrics[metrics.model == BASE].set_index("slice")["n"]
    counts.to_csv(tables / "slice_sizes.csv")

    # 2) paired day bootstrap: every experiment vs G0, overall and per slice
    day = test["hour_start"].dt.date
    boot = []
    for name in exps:
        if name == BASE:
            continue
        for sl in ("overall", "weekday_peak", "weekend", "rain", "heavy_rain", "pollution", "high_activity_cells", "holiday"):
            m = masks[sl]
            if m.sum() < 50:
                continue
            r = paired_day_bootstrap(test.loc[m, "y"], test.loc[m, f"pred_{BASE}"], test.loc[m, f"pred_{name}"],
                                     day[m], n=cfg["evaluation"]["bootstrap_resamples"])
            base_mae = float((test.loc[m, "y"] - test.loc[m, f"pred_{BASE}"]).abs().mean())
            boot.append({"experiment": name, "section": exps[name].section, "slice": sl, "n": int(m.sum()),
                         "mae_g0": base_mae, **r, "delta_pct": 100 * r["delta_mae"] / base_mae})
    # naive single-stage fusion, each against the naive single-stage G0
    for name in [n for n, e in exps.items() if e.section == "main" and n != BASE]:
        col, base_col = f"pred_naive_{name}", f"pred_naive_{BASE}"
        if col not in test:
            continue
        m = masks["overall"]
        r = paired_day_bootstrap(test.loc[m, "y"], test.loc[m, base_col], test.loc[m, col], day[m],
                                 n=cfg["evaluation"]["bootstrap_resamples"])
        base_mae = float((test.loc[m, "y"] - test.loc[m, base_col]).abs().mean())
        boot.append({"experiment": f"naive_{name}", "section": "naive_single_stage", "slice": "overall",
                     "n": int(m.sum()), "mae_g0": base_mae, **r, "delta_pct": 100 * r["delta_mae"] / base_mae})
    boot = pd.DataFrame(boot)
    boot.to_csv(tables / "gain_vs_g0_bootstrap.csv", index=False)

    # 3) rolling origin and outage
    rolling = pd.read_parquet(rd / "rolling.parquet")
    if rolling.empty:  # a config without rolling_origin folds has nothing to report here
        pd.DataFrame(columns=["test", *exps]).to_csv(tables / "rolling_origin_mae.csv", index=False)
    else:
        rolling.pivot(index="test", columns="experiment", values="mae").to_csv(tables / "rolling_origin_mae.csv")
    outage = pd.read_parquet(rd / "outage.parquet")
    om = outage.merge(test[["cell_id", "hour_utc"]], on=["cell_id", "hour_utc"])  # same rows as the main tables
    out_rows = [{"variant": "G0 (no external data), seed 1", "mae": float((om.y - om["pred_G0_seed1"]).abs().mean())},
                {"variant": "ALL (all sources), seed 1", "mae": float((om.y - om["pred_ALL_seed1"]).abs().mean())}]
    for c in [c for c in om.columns if c.startswith("pred_ALL_without_")]:
        out_rows.append({"variant": f"ALL, {c.removeprefix('pred_ALL_without_')} feed lost at inference",
                         "mae": float((om.y - om[c]).abs().mean())})
    pd.DataFrame(out_rows).to_csv(tables / "outage_mae.csv", index=False)

    # 4) grouped SHAP on the ALL model
    from jinanflow.features import features_path
    from jinanflow.features.build import assign_split

    feats = pd.read_parquet(features_path(cfg))
    feats = feats[feats["in_period"]]
    feats = feats[assign_split(feats, cfg) == "test"]
    shap_groups, shap_top = grouped_shap(rd / "model_residual_ALL.txt", feats)
    shap_groups.to_csv(tables / "shap_groups_ALL.csv")
    shap_top.to_csv(tables / "shap_top_features_ALL.csv")

    # 5) cases and per-cell gains (main comparison ALL vs G0)
    cases = day_cases(test, f"pred_{BASE}", f"pred_{MAIN_NEW}")
    cases.to_csv(tables / "cases_days.csv", index=False)
    for _, r in cases.iterrows():
        hourly_trace(test, r["day"], [f"pred_{BASE}", f"pred_{MAIN_NEW}"]).to_csv(
            tables / f"case_trace_{r['case']}_{r['day']}.csv", index=False)
    gains = cell_gains(test, f"pred_{BASE}", f"pred_{MAIN_NEW}")
    gains.to_csv(tables / "cell_gains_ALL_vs_G0.csv", index=False)
    # demand response by condition (descriptive, test period, observed values)
    resp = pd.DataFrame({sl: {"mean_pickups_per_cell_hour": float(test.loc[m, "y"].mean()), "n": int(m.sum())}
                         for sl, m in masks.items() if m.sum()}).T
    resp.to_csv(tables / "demand_by_condition.csv")

    # 6) spatial scale: cell forecasts summed to district (区县) and city
    from jinanflow.evaluation.scale import aggregate_mae

    cells_tab = cfg.path_for("processed") / "cells.parquet"
    if cells_tab.exists():
        district = pd.read_parquet(cells_tab, columns=["cell_id", "group"]).set_index("cell_id")["group"]
    else:  # reviewer path: zone table shipped in the release folder
        import geopandas as gpd

        from jinanflow.fuse import PANEL_VERSION
        from jinanflow.report.datadoc import release_dir

        geo = next(release_dir(cfg, PANEL_VERSION).glob("*cells*.geojson"))
        district = gpd.read_file(geo)[["cell_id", "group"]].set_index("cell_id")["group"]
    scale_models = [m for m in ("G0", "G0+W", "G0+G", "G0+W+G", "ALL", "R1_oracle_weather") if f"pred_{m}" in test]
    aggregate_mae(test, district, scale_models).to_csv(tables / "scale_sensitivity.csv", index=False)

    # 7) descriptive demand response by condition (whole study period, observed values)
    from jinanflow.evaluation.descriptive import demand_response

    panel_path = Path(ctx.from_panel) if ctx.from_panel else cfg.path_for("processed") / "panel.parquet"
    demand_response(pd.read_parquet(panel_path), cfg).to_csv(tables / "demand_response.csv", index=False)

    summary["mae_overall"] = mae["overall"].round(4).to_dict()
    summary["gain_ALL_overall"] = boot[(boot.experiment == MAIN_NEW) & (boot.slice == "overall")].iloc[0].to_dict()
    summary["shap_groups"] = shap_groups["share"].round(4).to_dict()
    (cfg.path_for("reports") / "eval_summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    show = [c for c in ("overall", "weekday_peak", "weekend", "rain") if c in mae.columns]
    print(mae[show].round(3).to_string())
