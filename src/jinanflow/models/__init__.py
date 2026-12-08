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


class Checkpoint:
    """Per-step results under data/runs/<hash>/ckpt so an interrupted stage resumes where it stopped."""

    def __init__(self, out: Path):
        self.dir = out / "ckpt"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.dir / "log.json"

    def log(self) -> dict:
        return json.loads(self.log_path.read_text(encoding="utf-8")) if self.log_path.exists() else {}

    def save_log(self, log: dict) -> None:
        self.log_path.write_text(json.dumps(log, indent=2, default=str), encoding="utf-8")

    def pred(self, key: str):
        f = self.dir / f"{key}.npy"
        return np.load(f) if f.exists() else None

    def save_pred(self, key: str, arr) -> None:
        np.save(self.dir / f"{key}.npy", np.asarray(arr, dtype="float64"))

    def backbone(self, seed: int):
        f = self.dir / f"backbone_seed{seed}.npz"
        if not f.exists():
            return None
        z = np.load(f)
        return {k: z[k] for k in ("tr", "va", "vt")}, int(z["iterations"])

    def save_backbone(self, seed: int, raw: dict, iterations: int) -> None:
        np.savez(self.dir / f"backbone_seed{seed}.npz", iterations=iterations, **raw)


def run(ctx: RunContext) -> None:
    import gc

    import lightgbm as lgb

    from jinanflow.experiments import load_experiments, select_feature_columns
    from jinanflow.features import features_path
    from jinanflow.features.build import assign_split
    from jinanflow.models import baselines, lgbm

    cfg = ctx.cfg
    out = run_dir(cfg)
    ck = Checkpoint(out)
    log = ck.log()
    df = pd.read_parquet(features_path(cfg))
    df = df[df["in_period"]].reset_index(drop=True)
    floats = df.select_dtypes("float64").columns
    df[floats] = df[floats].astype("float32")  # halves memory; the panel itself is float32
    df["split"] = assign_split(df, cfg)
    cells = eval_cells(df, cfg)
    df["eval_cell"] = df["cell_id"].isin(cells)
    feature_cols = [c for c in df.columns if "__" in c]
    model_cfg = dict(cfg["model"])
    exps = load_experiments(cfg.path_for("experiments"))

    tr = (df["split"] == "train") & df["y"].notna()
    va = (df["split"] == "val") & df["y"].notna()
    te = df["split"] == "test"
    vt = va | te
    log.update({"config_hash": cfg.hash, "git_sha": ctx.git_sha, "eval_cells": len(cells),
                "rows": {"train": int(tr.sum()), "val": int(va.sum()), "test": int(te.sum())}})

    preds = df.loc[vt, ["cell_id", "hour_utc", "hour_start", "split", "y", "status", "eval_cell",
                        "slice_obs_precip_mm", "slice_pm25", "slice_o3", "cell_train_mean"]].copy()
    for name, fn in baselines.BASELINES.items():
        preds[f"pred_{name}"] = fn(df, df["split"] == "train").loc[preds.index].to_numpy()

    def fit(cols, objective=None, seeds=None, train_mask=tr, val_mask=va, test_mask=None):
        test_mask = vt if test_mask is None else test_mask
        return lgbm.fit_predict(
            df.loc[train_mask, cols], df.loc[train_mask, "y"], df.loc[val_mask, cols], df.loc[val_mask, "y"],
            df.loc[test_mask, cols], model_cfg, objective=objective, seeds=seeds, keep_models=False,
        )

    # 1) objective selection on G0 validation (first seed only), then frozen
    g0_cols = select_feature_columns(feature_cols, exps["G0"].prefixes)
    va_eval = va & df["eval_cell"]
    if "objective_selection" not in log:
        selection = {}
        for objective in OBJECTIVES:
            r = fit(g0_cols, objective=objective, seeds=model_cfg["seeds"][:1])
            p = pd.Series(r.pred_val, index=df.index[va])
            selection[objective] = {"val_mae": _mae(df.loc[va, "y"], p, va_eval[va]), "iterations": r.best_iterations}
            print(f"[train] objective {objective}: val MAE {selection[objective]['val_mae']:.4f}", flush=True)
        log["objective_selection"] = selection
        ck.save_log(log)
    model_cfg["objective"] = min(log["objective_selection"], key=lambda k: log["objective_selection"][k]["val_mae"])
    log["frozen_model"] = model_cfg

    # 2) frozen trip-history backbone (G0), one per seed, shared by every experiment
    seeds = list(model_cfg["seeds"])
    backbones = []  # (raw dict, iterations) per seed
    for seed in seeds:
        cached = ck.backbone(seed)
        if cached is None:
            bb = lgbm.fit_backbone(df.loc[tr, g0_cols], df.loc[tr, "y"], df.loc[va, g0_cols], df.loc[va, "y"],
                                   {"tr": df.loc[tr, g0_cols], "va": df.loc[va, g0_cols], "vt": df.loc[vt, g0_cols]},
                                   model_cfg, seed)
            if seed == seeds[0]:
                (out / "model_backbone.txt").write_text(bb.booster.model_to_string(), encoding="utf-8")
            ck.save_backbone(seed, bb.raw, bb.iterations)
            cached = (bb.raw, bb.iterations)
            del bb
            gc.collect()
        backbones.append(cached)
    inv = lgbm.inverse_link(model_cfg["objective"])
    preds["pred_backbone"] = np.mean([inv(raw["vt"]) for raw, _ in backbones], axis=0)
    log["backbone_iterations"] = [it for _, it in backbones]
    print(f"[train] backbone iterations {log['backbone_iterations']}", flush=True)

    # 3) every experiment = backbone + residual boosting on its own columns (identical config)
    log.setdefault("experiments", {})
    for name, exp in exps.items():
        cols = select_feature_columns(feature_cols, exp.prefixes)
        cached = ck.pred(f"residual_{name}")
        if cached is None or name not in log["experiments"]:
            t0 = time.time()
            outs, iters = [], []
            for (raw, _), seed in zip(backbones, seeds):
                res = lgbm.fit_residual(df.loc[tr, cols], df.loc[tr, "y"], raw["tr"],
                                        df.loc[va, cols], df.loc[va, "y"], raw["va"], model_cfg, seed)
                outs.append(inv(raw["vt"] + lgbm.residual_raw(res, df.loc[vt, cols])))
                iters.append(int(res.best_iteration or res.current_iteration()))
                if seed == seeds[0] and name in ("G0", "ALL"):
                    # via Python I/O: LightGBM's C++ file API cannot open non-ASCII Windows paths
                    (out / f"model_residual_{name}.txt").write_text(res.model_to_string(), encoding="utf-8")
                del res
                gc.collect()
            cached = np.mean(outs, axis=0)
            ck.save_pred(f"residual_{name}", cached)
            p_all = pd.Series(cached, index=df.index[vt])
            log["experiments"][name] = {"section": exp.section, "prefixes": list(exp.prefixes), "n_features": len(cols),
                                        "residual_iterations": iters, "seconds": round(time.time() - t0, 1),
                                        "val_mae": _mae(df.loc[va, "y"], p_all[df.index[va]], va_eval[va])}
            ck.save_log(log)
        preds[f"pred_{name}"] = cached
        e = log["experiments"][name]
        print(f"[train] {name:<28} {e['n_features']:>3} features  residual trees {e['residual_iterations']}  "
              f"val MAE {e['val_mae']:.4f}", flush=True)

    # 4) naive single-stage fusion (main section): one model over all columns. Kept as a
    #    documented comparison: city-level features let it memorise training events.
    log.setdefault("naive_single_stage", {})
    for name, exp in exps.items():
        if exp.section != "main":
            continue
        cached = ck.pred(f"naive_{name}")
        if cached is None or name not in log["naive_single_stage"]:
            r = fit(select_feature_columns(feature_cols, exp.prefixes))
            cached = r.pred_test
            ck.save_pred(f"naive_{name}", cached)
            p_all = pd.Series(cached, index=df.index[vt])
            log["naive_single_stage"][name] = {"val_mae": _mae(df.loc[va, "y"], p_all[df.index[va]], va_eval[va]),
                                               "best_iterations": r.best_iterations}
            ck.save_log(log)
            del r
            gc.collect()
        preds[f"pred_naive_{name}"] = cached
        print(f"[train] naive {name:<22} val MAE {log['naive_single_stage'][name]['val_mae']:.4f}", flush=True)
    preds.to_parquet(out / "predictions.parquet", index=False)

    # 5) source-outage test: ALL (first seed), one external feed blanked at inference
    all_cols = select_feature_columns(feature_cols, exps["ALL"].prefixes)
    X = df.loc[vt, all_cols]
    raw0 = backbones[0][0]["vt"]
    res_all = lgb.Booster(model_str=(out / "model_residual_ALL.txt").read_text(encoding="utf-8"))
    res_g0 = lgb.Booster(model_str=(out / "model_residual_G0.txt").read_text(encoding="utf-8"))
    outage = preds[["cell_id", "hour_utc", "split", "y", "eval_cell"]].copy()
    outage["pred_ALL_seed1"] = inv(raw0 + lgbm.residual_raw(res_all, X))
    outage["pred_G0_seed1"] = inv(raw0 + lgbm.residual_raw(res_g0, df.loc[vt, g0_cols]))
    for group in sorted({c.split("__")[0] for c in all_cols} - {"g0"}):
        Xg = X.copy()
        Xg[[c for c in all_cols if c.startswith(group + "__")]] = np.nan
        outage[f"pred_ALL_without_{group}"] = inv(raw0 + lgbm.residual_raw(res_all, Xg))
    outage.to_parquet(out / "outage.parquet", index=False)
    del X, res_all, res_g0
    gc.collect()

    # 6) rolling-origin backtest (same frozen config, first seed): own backbone per fold
    log.setdefault("rolling", [])
    done_folds = {r["fold"] for r in log["rolling"]}
    for i, fold in enumerate(cfg["split"].get("rolling_origin", [])):
        if i + 1 in done_folds:
            continue
        split = assign_split(df, cfg, fold)
        ftr, fva, fte = (split == "train") & df["y"].notna(), (split == "val") & df["y"].notna(), split == "test"
        bb = lgbm.fit_backbone(df.loc[ftr, g0_cols], df.loc[ftr, "y"], df.loc[fva, g0_cols], df.loc[fva, "y"],
                               {"tr": df.loc[ftr, g0_cols], "va": df.loc[fva, g0_cols], "te": df.loc[fte, g0_cols]},
                               model_cfg, seeds[0])
        m = (fte & df["eval_cell"] & df["y"].notna())[fte].to_numpy()
        y_te = df.loc[fte, "y"].to_numpy()[m]
        rows = []
        for name in ("G0", "G0+W", "G0+G", "G0+W+G", "G0+H", "ALL"):
            cols = select_feature_columns(feature_cols, exps[name].prefixes)
            res = lgbm.fit_residual(df.loc[ftr, cols], df.loc[ftr, "y"], bb.raw["tr"],
                                    df.loc[fva, cols], df.loc[fva, "y"], bb.raw["va"], model_cfg, seeds[0])
            p = inv(bb.raw["te"] + lgbm.residual_raw(res, df.loc[fte, cols]))[m]
            rows.append({"fold": i + 1, "test": f"{fold['test'][0]}..{fold['test'][1]}", "experiment": name,
                         "mae": float(np.abs(y_te - p).mean())})
            del res
            gc.collect()
        log["rolling"].extend(rows)
        ck.save_log(log)
        del bb
        gc.collect()
        print(f"[train] rolling fold {i + 1} done", flush=True)
    pd.DataFrame(log["rolling"]).to_parquet(out / "rolling.parquet", index=False)
    (out / "train_log.json").write_text(json.dumps(log, indent=2, default=str), encoding="utf-8")
