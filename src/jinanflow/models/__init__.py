"""S6 train: baselines; objective selection on G0 validation; a frozen trip-history backbone
shared by all experiments; each experiment adds residual boosting on its own columns (gated
residual fusion, see models/lgbm.py); naive single-stage fusion for comparison; outage test
and rolling-origin backtest."""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="train",
    summary="Baselines, frozen G0 backbone + per-experiment residual boosting (val for early stopping only)",
    tasks=("T16", "T17", "T20", "T22"),
    inputs=("data/features/features.parquet", "configs/experiments.yaml"),
    outputs=("data/runs/<config_hash>/{predictions,rolling,outage}.parquet", "data/runs/<config_hash>/train_log.json"),
)

OBJECTIVES = ("tweedie", "huber")


def run_dir(cfg) -> Path:
    d = cfg.path_for("runs") / cfg.hash
    d.mkdir(parents=True, exist_ok=True)
    return d


def eval_cells(df: pd.DataFrame, cfg) -> set[int]:
    means = df.groupby("cell_id")["cell_train_mean"].first()
    return set(means[means >= cfg["grid"]["eval_min_mean_pickups"]].index.astype(int))


def _mae(y, p, mask) -> float:
    m = mask & y.notna()
    return float(np.abs(y[m] - p[m]).mean())


def run(ctx: RunContext) -> None:
    from jinanflow.experiments import load_experiments, select_feature_columns
    from jinanflow.features import features_path
    from jinanflow.features.build import assign_split
    from jinanflow.models import baselines, lgbm

    cfg = ctx.cfg
    out = run_dir(cfg)
    df = pd.read_parquet(features_path(cfg))
    df = df[df["in_period"]].reset_index(drop=True)
    df["split"] = assign_split(df, cfg)
    cells = eval_cells(df, cfg)
    df["eval_cell"] = df["cell_id"].isin(cells)
    feature_cols = [c for c in df.columns if "__" in c]
    model_cfg = dict(cfg["model"])
    exps = load_experiments(cfg.path_for("experiments"))

    tr = (df["split"] == "train") & df["y"].notna()
    va = (df["split"] == "val") & df["y"].notna()
    te = df["split"] == "test"
    log: dict = {"config_hash": cfg.hash, "git_sha": ctx.git_sha, "eval_cells": len(cells),
                 "rows": {"train": int(tr.sum()), "val": int(va.sum()), "test": int(te.sum())}}

    preds = df.loc[va | te, ["cell_id", "hour_utc", "hour_start", "split", "y", "status", "eval_cell",
                             "slice_obs_precip_mm", "slice_pm25", "slice_o3", "cell_train_mean"]].copy()
    for name, fn in baselines.BASELINES.items():
        preds[f"pred_{name}"] = fn(df, df["split"] == "train").loc[preds.index].to_numpy()

    def fit(cols, objective=None, seeds=None, train_mask=tr, val_mask=va, test_mask=None):
        test_mask = (va | te) if test_mask is None else test_mask
        return lgbm.fit_predict(
            df.loc[train_mask, cols], df.loc[train_mask, "y"], df.loc[val_mask, cols], df.loc[val_mask, "y"],
            df.loc[test_mask, cols], model_cfg, objective=objective, seeds=seeds,
        )

    # 1) objective selection on G0 validation (first seed only), then frozen
    g0_cols = select_feature_columns(feature_cols, exps["G0"].prefixes)
    va_eval = va & df["eval_cell"]
    selection = {}
    for objective in OBJECTIVES:
        r = fit(g0_cols, objective=objective, seeds=model_cfg["seeds"][:1])
        p = pd.Series(r.pred_val, index=df.index[va])
        selection[objective] = {"val_mae": _mae(df.loc[va, "y"], p, va_eval[va]), "iterations": r.best_iterations}
        print(f"[train] objective {objective}: val MAE {selection[objective]['val_mae']:.4f}", flush=True)
    model_cfg["objective"] = min(selection, key=lambda k: selection[k]["val_mae"])
    log["objective_selection"] = selection
    log["frozen_model"] = model_cfg

    # 2) frozen trip-history backbone (G0), one per seed, shared by every experiment
    seeds = list(model_cfg["seeds"])
    vt = va | te
    backbones = []
    for seed in seeds:
        bb = lgbm.fit_backbone(df.loc[tr, g0_cols], df.loc[tr, "y"], df.loc[va, g0_cols], df.loc[va, "y"],
                               {"tr": df.loc[tr, g0_cols], "va": df.loc[va, g0_cols], "vt": df.loc[vt, g0_cols]},
                               model_cfg, seed)
        backbones.append(bb)
    inv = lgbm.inverse_link(model_cfg["objective"])
    preds["pred_backbone"] = np.mean([inv(bb.raw["vt"]) for bb in backbones], axis=0)
    log["backbone_iterations"] = [bb.iterations for bb in backbones]
    (out / "model_backbone.txt").write_text(backbones[0].booster.model_to_string(), encoding="utf-8")
    print(f"[train] backbone iterations {log['backbone_iterations']}", flush=True)

    # 3) every experiment = backbone + residual boosting on its own columns (identical config)
    log["experiments"] = {}
    residuals = {}
    for name, exp in exps.items():
        cols = select_feature_columns(feature_cols, exp.prefixes)
        t0 = time.time()
        outs, iters = [], []
        for bb, seed in zip(backbones, seeds):
            res = lgbm.fit_residual(df.loc[tr, cols], df.loc[tr, "y"], bb.raw["tr"],
                                    df.loc[va, cols], df.loc[va, "y"], bb.raw["va"], model_cfg, seed)
            outs.append(inv(bb.raw["vt"] + lgbm.residual_raw(res, df.loc[vt, cols])))
            iters.append(int(res.best_iteration or res.current_iteration()))
            if seed == seeds[0]:
                residuals[name] = res
        preds[f"pred_{name}"] = np.mean(outs, axis=0)
        p_all = pd.Series(preds[f"pred_{name}"].to_numpy(), index=df.index[vt])
        val_mae = _mae(df.loc[va, "y"], p_all[df.index[va]], va_eval[va])
        log["experiments"][name] = {"section": exp.section, "prefixes": list(exp.prefixes), "n_features": len(cols),
                                    "residual_iterations": iters, "seconds": round(time.time() - t0, 1),
                                    "val_mae": val_mae}
        print(f"[train] {name:<28} {len(cols):>3} features  residual trees {iters}  val MAE {val_mae:.4f}", flush=True)
        if name in ("G0", "ALL"):
            # via Python I/O: LightGBM's C++ file API cannot open non-ASCII Windows paths
            (out / f"model_residual_{name}.txt").write_text(residuals[name].model_to_string(), encoding="utf-8")

    # 4) naive single-stage fusion (main section): one model over all columns. Kept as a
    #    documented comparison: city-level features let it memorise training events.
    log["naive_single_stage"] = {}
    for name, exp in exps.items():
        if exp.section != "main":
            continue
        cols = select_feature_columns(feature_cols, exp.prefixes)
        r = fit(cols)
        preds[f"pred_naive_{name}"] = r.pred_test
        p_all = pd.Series(r.pred_test, index=df.index[vt])
        log["naive_single_stage"][name] = {"val_mae": _mae(df.loc[va, "y"], p_all[df.index[va]], va_eval[va]),
                                           "best_iterations": r.best_iterations}
        print(f"[train] naive {name:<22} val MAE {log['naive_single_stage'][name]['val_mae']:.4f}", flush=True)
    preds.to_parquet(out / "predictions.parquet", index=False)

    # 5) source-outage test: ALL (first seed), one external feed blanked at inference
    all_cols = select_feature_columns(feature_cols, exps["ALL"].prefixes)
    X = df.loc[vt, all_cols]
    outage = preds[["cell_id", "hour_utc", "split", "y", "eval_cell"]].copy()
    res_all, bb0 = residuals["ALL"], backbones[0]
    outage["pred_ALL_seed1"] = inv(bb0.raw["vt"] + lgbm.residual_raw(res_all, X))
    outage["pred_G0_seed1"] = inv(bb0.raw["vt"] + lgbm.residual_raw(residuals["G0"], df.loc[vt, g0_cols]))
    for group in sorted({c.split("__")[0] for c in all_cols} - {"g0"}):
        Xg = X.copy()
        Xg[[c for c in all_cols if c.startswith(group + "__")]] = np.nan
        outage[f"pred_ALL_without_{group}"] = inv(bb0.raw["vt"] + lgbm.residual_raw(res_all, Xg))
    outage.to_parquet(out / "outage.parquet", index=False)

    # 6) rolling-origin backtest (same frozen config, first seed): own backbone per fold
    rows = []
    for i, fold in enumerate(cfg["split"].get("rolling_origin", [])):
        split = assign_split(df, cfg, fold)
        ftr, fva, fte = (split == "train") & df["y"].notna(), (split == "val") & df["y"].notna(), split == "test"
        bb = lgbm.fit_backbone(df.loc[ftr, g0_cols], df.loc[ftr, "y"], df.loc[fva, g0_cols], df.loc[fva, "y"],
                               {"tr": df.loc[ftr, g0_cols], "va": df.loc[fva, g0_cols], "te": df.loc[fte, g0_cols]},
                               model_cfg, seeds[0])
        m = (fte & df["eval_cell"] & df["y"].notna())[fte].to_numpy()
        y_te = df.loc[fte, "y"].to_numpy()[m]
        for name in ("G0", "G0+W", "G0+G", "G0+W+G", "G0+H", "ALL"):
            cols = select_feature_columns(feature_cols, exps[name].prefixes)
            res = lgbm.fit_residual(df.loc[ftr, cols], df.loc[ftr, "y"], bb.raw["tr"],
                                    df.loc[fva, cols], df.loc[fva, "y"], bb.raw["va"], model_cfg, seeds[0])
            p = inv(bb.raw["te"] + lgbm.residual_raw(res, df.loc[fte, cols]))[m]
            rows.append({"fold": i + 1, "test": f"{fold['test'][0]}..{fold['test'][1]}", "experiment": name,
                         "mae": float(np.abs(y_te - p).mean())})
        print(f"[train] rolling fold {i + 1} done", flush=True)
    pd.DataFrame(rows).to_parquet(out / "rolling.parquet", index=False)
    (out / "train_log.json").write_text(json.dumps(log, indent=2, default=str), encoding="utf-8")
