"""Grouped SHAP attribution per feature group (T21), on a fixed random sample of test rows."""

from __future__ import annotations

import lightgbm as lgb
import numpy as np
import pandas as pd


def grouped_shap(model_path, X: pd.DataFrame, sample: int = 20000, seed: int = 0) -> pd.DataFrame:
    from pathlib import Path

    booster = lgb.Booster(model_str=Path(model_path).read_text(encoding="utf-8"))
    cols = booster.feature_name()
    Xs = X[cols]
    if len(Xs) > sample:
        Xs = Xs.sample(sample, random_state=seed)
    contrib = booster.predict(Xs, pred_contrib=True)[:, :-1]
    per_feature = pd.Series(np.abs(contrib).mean(axis=0), index=cols)
    groups = per_feature.groupby(per_feature.index.str.split("__").str[0]).sum()
    out = pd.DataFrame({"mean_abs_shap": groups, "share": groups / groups.sum()}).sort_values("mean_abs_shap", ascending=False)
    top = per_feature.sort_values(ascending=False).head(25).rename("mean_abs_shap").to_frame()
    return out, top
