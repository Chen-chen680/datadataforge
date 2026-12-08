"""Paired bootstrap over test days for MAE differences (T20)."""

from __future__ import annotations

import numpy as np
import pandas as pd


def paired_day_bootstrap(
    y: pd.Series, p_base: pd.Series, p_new: pd.Series, day: pd.Series, *, n: int = 1000, seed: int = 0
) -> dict:
    """MAE(new) - MAE(base) with a 95 % CI from resampling whole days (keeps within-day correlation)."""
    err_b = (y - p_base).abs()
    err_n = (y - p_new).abs()
    g = pd.DataFrame({"b": err_b, "n": err_n, "c": 1.0, "day": day.to_numpy()}).groupby("day").sum()
    b, nn, c = g["b"].to_numpy(), g["n"].to_numpy(), g["c"].to_numpy()
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(g), size=(n, len(g)))
    diffs = (nn[idx].sum(1) - b[idx].sum(1)) / c[idx].sum(1)
    point = (nn.sum() - b.sum()) / c.sum()
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return {
        "delta_mae": float(point),
        "ci_low": float(lo),
        "ci_high": float(hi),
        "p_not_better": float((diffs >= 0).mean()),
        "days": int(len(g)),
    }
