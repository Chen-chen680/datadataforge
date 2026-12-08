"""Simple reference forecasters (T16): persistence, seasonal naive, calendar mean.

All of them use trip history and timestamp fields only, so they are valid G0-level baselines.
"""

from __future__ import annotations

import pandas as pd


def persistence(df: pd.DataFrame) -> pd.Series:
    """Pickups in the previous hour."""
    return df["g0__lag_1h"]


def seasonal_naive(df: pd.DataFrame) -> pd.Series:
    """Pickups in the same hour one week earlier."""
    return df["g0__lag_168h"]


def calendar_mean(df: pd.DataFrame, train_mask: pd.Series) -> pd.Series:
    """Training-period mean per (cell, local hour of week)."""
    key = [df["cell_id"], df["g0__dow"] * 24 + df["g0__hour"]]
    train = df.loc[train_mask & df["y"].notna()]
    table = train.groupby([train["cell_id"], train["g0__dow"] * 24 + train["g0__hour"]])["y"].mean()
    idx = pd.MultiIndex.from_arrays(key)
    return pd.Series(table.reindex(idx).to_numpy(), index=df.index)


BASELINES = {
    "persistence": lambda df, train_mask: persistence(df),
    "seasonal_naive": lambda df, train_mask: seasonal_naive(df),
    "calendar_mean": calendar_mean,
}
