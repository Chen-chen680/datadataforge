"""LightGBM forecaster shared by every experiment (T16).

One parameter set (configs/default.yaml `model`) is chosen on G0 validation and then frozen;
experiments differ only in which `<group>__` columns are passed (rule 一.4). Early stopping
uses the validation split only; the test split is never seen during fitting.
"""

from __future__ import annotations

import gc
import time
from dataclasses import dataclass

import lightgbm as lgb
import numpy as np
import pandas as pd

CATEGORICAL = ("g0__cell_id",)


@dataclass
class FitResult:
    pred_val: np.ndarray
    pred_test: np.ndarray
    best_iterations: list[int]
    seconds: float
    models: list[lgb.Booster]


def lgb_params(model_cfg: dict, seed: int, objective: str | None = None) -> dict:
    objective = objective or model_cfg["objective"]
    params = {
        "objective": objective,
        "learning_rate": model_cfg["learning_rate"],
        "num_leaves": model_cfg["num_leaves"],
        "min_data_in_leaf": model_cfg["min_data_in_leaf"],
        "feature_fraction": model_cfg["feature_fraction"],
        "bagging_fraction": model_cfg["bagging_fraction"],
        "bagging_freq": model_cfg["bagging_freq"],
        "lambda_l2": model_cfg["lambda_l2"],
        "metric": "l1",
        "seed": seed,
        "deterministic": True,
        "force_row_wise": True,
        "verbosity": -1,
    }
    if objective == "tweedie":
        params["tweedie_variance_power"] = model_cfg["tweedie_variance_power"]
    if objective == "huber":
        params["alpha"] = model_cfg.get("huber_alpha", 1.0)
    return params


def _transform(objective: str):
    """log-Huber trains on log1p(y); everything else on raw counts."""
    if objective == "huber":
        return np.log1p, np.expm1
    return (lambda y: y), (lambda p: p)


def fit_predict(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame,
    y_val: pd.Series,
    X_test: pd.DataFrame,
    model_cfg: dict,
    *,
    objective: str | None = None,
    seeds: list[int] | None = None,
    keep_models: bool = True,
) -> FitResult:
    objective = objective or model_cfg["objective"]
    fwd, inv = _transform(objective)
    cats = [c for c in CATEGORICAL if c in X_train.columns]
    seeds = seeds or list(model_cfg["seeds"])
    t0 = time.time()
    pv, pt, iters, models = [], [], [], []
    for seed in seeds:
        dtrain = lgb.Dataset(X_train, fwd(y_train), categorical_feature=cats)
        dval = lgb.Dataset(X_val, fwd(y_val), reference=dtrain, categorical_feature=cats)
        booster = lgb.train(
            lgb_params(model_cfg, seed, objective),
            dtrain,
            num_boost_round=model_cfg["num_boost_round"],
            valid_sets=[dval],
            callbacks=[lgb.early_stopping(model_cfg["early_stopping_rounds"], verbose=False)],
        )
        it = booster.best_iteration or booster.current_iteration()
        pv.append(np.clip(inv(booster.predict(X_val, num_iteration=it)), 0, None))
        pt.append(np.clip(inv(booster.predict(X_test, num_iteration=it)), 0, None))
        iters.append(int(it))
        if keep_models:
            models.append(booster)
        del dtrain, dval, booster
        gc.collect()
    return FitResult(np.mean(pv, axis=0), np.mean(pt, axis=0), iters, time.time() - t0, models)


def grouped_contributions(booster: lgb.Booster, X: pd.DataFrame, groups: dict[str, str]) -> pd.DataFrame:
    """Mean |SHAP| per feature group (TreeSHAP via pred_contrib); columns map to group prefixes."""
    contrib = booster.predict(X, pred_contrib=True)[:, :-1]  # drop the bias column
    df = pd.DataFrame(np.abs(contrib), columns=X.columns)
    return df.T.groupby(pd.Series(groups)).sum().T.mean().rename("mean_abs_shap").to_frame()


# ---------------------------------------------------------------- gated residual fusion
# A single tree model over zone-hours memorises individual training events through
# city-level external features (each weather value is shared by all 263 zones of an hour,
# so `min_data_in_leaf` covers less than one city-hour). Validation showed even oracle
# weather making it worse. The fused model therefore keeps a frozen trip-history backbone
# (G0, identical for every experiment) and lets each experiment's columns only add a
# residual: boosting continues from the backbone's raw scores, with the same parameters and
# early stopping on validation. A source without transferable signal stops after a few
# trees and the forecast stays at the backbone.


def inverse_link(objective: str):
    """Raw score -> prediction on the count scale."""
    if objective == "huber":
        return lambda raw: np.clip(np.expm1(raw), 0, None)
    return np.exp  # tweedie / poisson: log link


def _target(objective: str, y: pd.Series):
    return np.log1p(y) if objective == "huber" else y


@dataclass
class Backbone:
    booster: lgb.Booster
    raw: dict  # name -> raw scores for the row sets it was asked to score
    iterations: int


def fit_backbone(X_tr, y_tr, X_va, y_va, score_sets: dict, model_cfg: dict, seed: int) -> Backbone:
    objective = model_cfg["objective"]
    cats = [c for c in CATEGORICAL if c in X_tr.columns]
    dtr = lgb.Dataset(X_tr, _target(objective, y_tr), categorical_feature=cats)
    dva = lgb.Dataset(X_va, _target(objective, y_va), reference=dtr, categorical_feature=cats)
    booster = lgb.train(
        lgb_params(model_cfg, seed, objective), dtr, num_boost_round=model_cfg["num_boost_round"],
        valid_sets=[dva], callbacks=[lgb.early_stopping(model_cfg["early_stopping_rounds"], verbose=False)],
    )
    it = booster.best_iteration or booster.current_iteration()
    raw = {k: booster.predict(X, raw_score=True, num_iteration=it) for k, X in score_sets.items()}
    return Backbone(booster, raw, int(it))


def fit_residual(X_tr, y_tr, init_tr, X_va, y_va, init_va, model_cfg: dict, seed: int) -> lgb.Booster:
    objective = model_cfg["objective"]
    cats = [c for c in CATEGORICAL if c in X_tr.columns]
    dtr = lgb.Dataset(X_tr, _target(objective, y_tr), init_score=init_tr, categorical_feature=cats)
    dva = lgb.Dataset(X_va, _target(objective, y_va), init_score=init_va, reference=dtr, categorical_feature=cats)
    return lgb.train(
        lgb_params(model_cfg, seed, objective), dtr, num_boost_round=model_cfg["residual_max_rounds"],
        valid_sets=[dva], callbacks=[lgb.early_stopping(model_cfg["early_stopping_rounds"], verbose=False)],
    )


def residual_raw(booster: lgb.Booster, X) -> np.ndarray:
    return booster.predict(X, raw_score=True, num_iteration=booster.best_iteration or booster.current_iteration())
