"""Point-forecast metrics (T20). MAE is the competition's primary metric.

Rows with a missing truth value (source-missing hours) must be removed before calling these;
NaN in y_true raises instead of being silently skipped.
"""

from __future__ import annotations

import numpy as np


def _arrays(y_true, y_pred) -> tuple[np.ndarray, np.ndarray]:
    t = np.asarray(y_true, dtype=float)
    p = np.asarray(y_pred, dtype=float)
    if t.shape != p.shape:
        raise ValueError(f"shape mismatch: {t.shape} vs {p.shape}")
    if np.isnan(t).any() or np.isnan(p).any():
        raise ValueError("NaN in inputs; drop source-missing rows first")
    return t, p


def mae(y_true, y_pred) -> float:
    t, p = _arrays(y_true, y_pred)
    return float(np.mean(np.abs(t - p))) if t.size else float("nan")


def rmse(y_true, y_pred) -> float:
    t, p = _arrays(y_true, y_pred)
    return float(np.sqrt(np.mean((t - p) ** 2))) if t.size else float("nan")


def wape(y_true, y_pred) -> float:
    """Sum of absolute errors over sum of actuals; comparable across spatial scales."""
    t, p = _arrays(y_true, y_pred)
    total = np.sum(np.abs(t))
    return float(np.sum(np.abs(t - p)) / total) if total > 0 else float("nan")


def smape_positive(y_true, y_pred) -> float:
    """Symmetric MAPE in [0, 2], computed only where y_true > 0 (undefined at zero demand)."""
    t, p = _arrays(y_true, y_pred)
    mask = t > 0
    if not mask.any():
        return float("nan")
    t, p = t[mask], p[mask]
    return float(np.mean(2 * np.abs(t - p) / (np.abs(t) + np.abs(p))))


METRICS = {"MAE": mae, "RMSE": rmse, "WAPE": wape, "sMAPE+": smape_positive}


def all_metrics(y_true, y_pred) -> dict[str, float]:
    out = {name: fn(y_true, y_pred) for name, fn in METRICS.items()}
    out["n"] = int(np.asarray(y_true).size)
    return out
