"""S6 train: baselines, objective selection on G0 validation, then every experiment with one
frozen LightGBM config; also the rolling-origin backtest and the source-outage test."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="train",
    summary="Baselines + one frozen LightGBM config per experiment (val for early stopping only)",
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

    # 2) every experiment, identical config
    log["experiments"] = {}
    boosters = {}
    for name, exp in exps.items():
        cols = select_feature_columns(feature_cols, exp.prefixes)
        r = fit(cols)
        preds[f"pred_{name}"] = r.pred_test
        boosters[name] = r.models[0]
        p_all = pd.Series(r.pred_test, index=df.index[va | te])
        val_mae = _mae(df.loc[va, "y"], p_all[df.index[va]], va_eval[va])
        log["experiments"][name] = {"section": exp.section, "prefixes": list(exp.prefixes), "n_features": len(cols),
                                    "best_iterations": r.best_iterations, "seconds": round(r.seconds, 1),
                                    "val_mae": val_mae}
        print(f"[train] {name:<28} {len(cols):>3} features  val MAE {val_mae:.4f}  {r.seconds:.0f}s", flush=True)
        if name in ("G0", "ALL"):
            # via Python I/O: LightGBM's C++ file API cannot open non-ASCII Windows paths
            (out / f"model_{name}.txt").write_text(r.models[0].model_to_string(), encoding="utf-8")
    preds.to_parquet(out / "predictions.parquet", index=False)

    # 3) source-outage test: ALL model, one external group blanked in val+test at a time
    all_cols = select_feature_columns(feature_cols, exps["ALL"].prefixes)
    X = df.loc[va | te, all_cols]
    outage = preds[["cell_id", "hour_utc", "split", "y", "eval_cell"]].copy()
    booster = boosters["ALL"]
    for group in sorted({c.split("__")[0] for c in all_cols} - {"g0"}):
        Xg = X.copy()
        Xg[[c for c in all_cols if c.startswith(group + "__")]] = np.nan
        outage[f"pred_ALL_without_{group}"] = np.clip(booster.predict(Xg, num_iteration=booster.best_iteration), 0, None)
    outage.to_parquet(out / "outage.parquet", index=False)

    # 4) rolling-origin backtest (same frozen config) for the four core groups
    rows = []
    for i, fold in enumerate(cfg["split"].get("rolling_origin", [])):
        split = assign_split(df, cfg, fold)
        ftr, fva, fte = (split == "train") & df["y"].notna(), (split == "val") & df["y"].notna(), split == "test"
        for name in ("G0", "G0+W", "G0+G", "G0+W+G", "ALL"):
            cols = select_feature_columns(feature_cols, exps[name].prefixes)
            r = fit(cols, seeds=model_cfg["seeds"][:1], train_mask=ftr, val_mask=fva, test_mask=fte)
            m = fte & df["eval_cell"] & df["y"].notna()
            p = pd.Series(r.pred_test, index=df.index[fte])
            rows.append({"fold": i + 1, "test": f"{fold['test'][0]}..{fold['test'][1]}", "experiment": name,
                         "mae": float(np.abs(df.loc[m, "y"] - p[m[fte]]).mean())})
        print(f"[train] rolling fold {i + 1} done", flush=True)
    pd.DataFrame(rows).to_parquet(out / "rolling.parquet", index=False)
    (out / "train_log.json").write_text(json.dumps(log, indent=2, default=str), encoding="utf-8")
