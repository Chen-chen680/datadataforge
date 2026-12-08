"""LightGBM forecaster shared by every experiment (T16).

One parameter set (configs/default.yaml `model`) is chosen on G0 validation and then frozen;
experiments differ only in which `<group>__` columns are passed (rule 一.4). Early stopping
uses the validation split only; the test split is never seen during fitting.
"""

from __future__ import annotations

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
) -> FitResult:
    objective = objective or model_cfg["objective"]
    fwd, inv = _transform(objective)
    cats = [c for c in CATEGORICAL if c in X_train.columns]
    seeds = seeds or list(model_cfg["seeds"])
    t0 = time.time()
    pv, pt, iters, models = [], [], [], []
    for seed in seeds:
        dtrain = lgb.Dataset(X_train, fwd(y_train), categorical_feature=cats, free_raw_data=False)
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
        models.append(booster)
    return FitResult(np.mean(pv, axis=0), np.mean(pt, axis=0), iters, time.time() - t0, models)


def grouped_contributions(booster: lgb.Booster, X: pd.DataFrame, groups: dict[str, str]) -> pd.DataFrame:
    """Mean |SHAP| per feature group (TreeSHAP via pred_contrib); columns map to group prefixes."""
    contrib = booster.predict(X, pred_contrib=True)[:, :-1]  # drop the bias column
    df = pd.DataFrame(np.abs(contrib), columns=X.columns)
    return df.T.groupby(pd.Series(groups)).sum().T.mean().rename("mean_abs_shap").to_frame()
