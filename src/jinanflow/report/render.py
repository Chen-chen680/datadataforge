"""Static report figures (T18). Palette: the validated reference instance (dataviz skill):
categorical slots blue/orange/aqua (the three that pass all-pairs CVD checks), a single-hue
blue sequential ramp, and a blue<->red diverging pair with a gray midpoint. Text uses text
inks, never series colours; one y-axis per panel."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm  # noqa: E402

TEXT, TEXT2, GRID, SURFACE = "#191919", "#666666", "#e5e5e5", "#ffffff"
SERIES = ["#257de0", "#f47230", "#00b894"]
SEQ = LinearSegmentedColormap.from_list("seq_blue", ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"])
DIV = LinearSegmentedColormap.from_list("div_blue_red", ["#1b64be", "#84b9f3", "#efefef", "#f5a3a3", "#c62f30"])

plt.rcParams.update({
    "font.family": ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"],
    "axes.unicode_minus": False,
    "font.size": 9,
    "axes.edgecolor": GRID,
    "axes.labelcolor": TEXT2,
    "axes.titlecolor": TEXT,
    "axes.titlesize": 10,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "xtick.color": TEXT2,
    "ytick.color": TEXT2,
    "axes.grid": True,
    "grid.color": GRID,
    "grid.linewidth": 0.6,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "legend.frameon": False,
    "figure.dpi": 150,
    "savefig.bbox": "tight",
    "savefig.facecolor": SURFACE,
})


def _save(fig, path):
    fig.savefig(path)
    plt.close(fig)
    return path


def gain_ci(boot: pd.DataFrame, experiments: list[str], path, slice_name: str = "overall"):
    """Dot-and-whisker: % MAE change vs G0 with 95 % day-bootstrap CI (negative = better)."""
    d = boot[(boot["slice"] == slice_name) & boot["experiment"].isin(experiments)].set_index("experiment")
    d = d.reindex([e for e in experiments if e in d.index])
    scale = 100 / d["mae_g0"]
    mid, lo, hi = d["delta_pct"], d["ci_low"] * scale, d["ci_high"] * scale
    fig, ax = plt.subplots(figsize=(6.2, 0.42 * len(d) + 0.9))
    y = np.arange(len(d))[::-1]
    ax.axvline(0, color=TEXT2, lw=1)
    ax.hlines(y, lo, hi, color=SERIES[0], lw=2)
    ax.plot(mid, y, "o", ms=7, color=SERIES[0], mec=SURFACE, mew=2)
    for yi, m, h in zip(y, mid, hi):
        ax.text(max(h, m) + 0.15, yi, f"{m:+.2f}%", va="center", color=TEXT, fontsize=8)
    ax.set_yticks(y, d.index)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("MAE change vs G0 (%), 95% CI from paired day bootstrap; left of 0 = better")
    ax.set_title(f"Fusion gain on the test period ({slice_name})")
    return _save(fig, path)


def slice_heatmap(boot: pd.DataFrame, experiments: list[str], slices: list[str], labels: dict, path):
    d = boot.pivot(index="experiment", columns="slice", values="delta_pct")
    d = d.reindex(index=[e for e in experiments if e in d.index], columns=[s for s in slices if s in d.columns])
    lim = max(1.0, float(np.nanmax(np.abs(d.to_numpy()))))
    fig, ax = plt.subplots(figsize=(1.0 * d.shape[1] + 1.6, 0.42 * d.shape[0] + 1.2))
    im = ax.imshow(d.to_numpy(), cmap=DIV, norm=TwoSlopeNorm(0, -lim, lim), aspect="auto")
    for i in range(d.shape[0]):
        for j in range(d.shape[1]):
            v = d.iat[i, j]
            if np.isfinite(v):
                ax.text(j, i, f"{v:+.1f}", ha="center", va="center", fontsize=8,
                        color=SURFACE if abs(v) > 0.6 * lim else TEXT)
    ax.set_xticks(range(d.shape[1]), [labels.get(s, s) for s in d.columns], rotation=30, ha="right")
    ax.set_yticks(range(d.shape[0]), d.index)
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cb.set_label("MAE change vs G0 (%)", color=TEXT2)
    cb.outline.set_visible(False)
    ax.set_title("MAE change vs G0 by condition (blue = better)")
    return _save(fig, path)


def zone_map(cells_geo, values: pd.Series, path, title: str, label: str, diverging: bool = True):
    g = cells_geo.merge(values.rename("v"), left_on="cell_id", right_index=True, how="left")
    fig, ax = plt.subplots(figsize=(6.0, 6.2))
    g.plot(ax=ax, color="#f3f3f3", edgecolor=SURFACE, linewidth=0.3)
    have = g[g["v"].notna()]
    if diverging:
        lim = float(np.nanpercentile(np.abs(have["v"]), 95)) or 1.0
        have.plot(ax=ax, column="v", cmap=DIV, norm=TwoSlopeNorm(0, -lim, lim), edgecolor=SURFACE, linewidth=0.3)
        sm = plt.cm.ScalarMappable(cmap=DIV, norm=TwoSlopeNorm(0, -lim, lim))
    else:
        have.plot(ax=ax, column="v", cmap=SEQ, edgecolor=SURFACE, linewidth=0.3)
        sm = plt.cm.ScalarMappable(cmap=SEQ, norm=plt.Normalize(have["v"].min(), have["v"].max()))
    cb = fig.colorbar(sm, ax=ax, fraction=0.035, pad=0.01)
    cb.set_label(label, color=TEXT2)
    cb.outline.set_visible(False)
    ax.set_axis_off()
    ax.set_title(title)
    ax.text(0.0, -0.02, "Gray: not an evaluation cell (train-period mean < 1 pickup/h)", transform=ax.transAxes,
            color=TEXT2, fontsize=7.5)
    return _save(fig, path)


def group_bars(values: pd.Series, path, title: str, xlabel: str, fmt: str = "{:.1%}"):
    v = values.sort_values()
    fig, ax = plt.subplots(figsize=(5.6, 0.36 * len(v) + 0.9))
    ax.barh(v.index, v.to_numpy(), color=SERIES[0], height=0.6)
    for i, x in enumerate(v.to_numpy()):
        ax.text(x, i, " " + fmt.format(x), va="center", color=TEXT, fontsize=8)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel(xlabel)
    ax.set_title(title)
    ax.set_xlim(0, v.max() * 1.18)
    return _save(fig, path)


def case_traces(traces: dict[str, pd.DataFrame], path, tz: str):
    """One column per case: city-total pickups (actual, G0, ALL) above observed rain."""
    n = len(traces)
    fig, axes = plt.subplots(2, n, figsize=(3.3 * n, 4.4), sharex="col",
                             gridspec_kw={"height_ratios": [3, 1]}, squeeze=False)
    for j, (title, t) in enumerate(traces.items()):
        ax, axr = axes[0, j], axes[1, j]
        hours = t["hour_start"].dt.tz_convert(tz).dt.hour
        ax.plot(hours, t["y"], color=TEXT, lw=2, label="actual")
        ax.plot(hours, t["pred_G0"], color=SERIES[0], lw=2, label="G0 (trip history)")
        ax.plot(hours, t["pred_ALL"], color=SERIES[1], lw=2, label="ALL (fused)")
        ax.set_title(title, fontsize=9)
        if j == 0:
            ax.set_ylabel("pickups / h (evaluation cells)")
        axr.bar(hours, t["slice_obs_precip_mm"], color=SERIES[0], width=0.8)
        axr.set_ylim(0, max(1.0, float(t["slice_obs_precip_mm"].max()) * 1.15))
        axr.set_ylabel("rain mm/h" if j == 0 else "")
        axr.set_xlabel("local hour")
        axr.set_xticks([0, 6, 12, 18, 23])
    axes[0, 0].legend(loc="upper left", fontsize=7.5)
    fig.tight_layout()
    return _save(fig, path)


def demand_profiles(df: pd.DataFrame, path, tz: str, rain_mm: float):
    """Mean pickups per cell-hour by local hour: weekday vs weekend, and dry vs rain (weekdays)."""
    local = df["hour_start"].dt.tz_convert(tz)
    d = df.assign(hour=local.dt.hour, weekend=local.dt.day_of_week >= 5)
    fig, axes = plt.subplots(1, 2, figsize=(8.4, 3.0), sharey=True)
    a = d.groupby(["weekend", "hour"])["y"].mean().unstack(0)
    axes[0].plot(a.index, a[False], color=SERIES[0], lw=2)
    axes[0].plot(a.index, a[True], color=SERIES[1], lw=2)
    axes[0].text(a.index[-1], a[False].iloc[-1], " weekday", color=TEXT, va="center", fontsize=8)
    axes[0].text(a.index[-1], a[True].iloc[-1], " weekend", color=TEXT, va="center", fontsize=8)
    axes[0].set_title("Weekday vs weekend")
    w = d[~d["weekend"]]
    rain = w["slice_obs_precip_mm"] >= rain_mm
    b = w.groupby([rain.rename("rain"), "hour"])["y"].mean().unstack(0)
    axes[1].plot(b.index, b[False], color=SERIES[0], lw=2)
    axes[1].plot(b.index, b[True], color=SERIES[1], lw=2)
    axes[1].text(b.index[-1], b[False].iloc[-1], " dry", color=TEXT, va="center", fontsize=8)
    axes[1].text(b.index[-1], b[True].iloc[-1], " rain", color=TEXT, va="center", fontsize=8)
    axes[1].set_title("Weekdays: dry vs rain hours")
    for ax in axes:
        ax.set_xlabel("local hour")
        ax.set_xticks([0, 6, 12, 18, 23])
        ax.set_xlim(0, 26)
    axes[0].set_ylabel("mean pickups per cell-hour")
    fig.tight_layout()
    return _save(fig, path)


def coverage_heatmap(cov: pd.DataFrame, path):
    fig, ax = plt.subplots(figsize=(8.4, 0.35 * cov.shape[1] + 1.0))
    im = ax.imshow(cov.T.to_numpy(), cmap=SEQ, vmin=0, vmax=1, aspect="auto", interpolation="nearest")
    ax.set_yticks(range(cov.shape[1]), cov.columns)
    ticks = list(range(0, len(cov), 14))
    ax.set_xticks(ticks, [str(cov.index[i]) for i in ticks], rotation=0)
    ax.grid(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.01)
    cb.set_label("non-missing share", color=TEXT2)
    cb.outline.set_visible(False)
    ax.set_title("Daily coverage per fused field (cell-hours with a value)")
    return _save(fig, path)


def naive_vs_gated(boot: pd.DataFrame, experiments: list[str], path):
    """Overall % MAE change vs the matching G0, naive single-stage vs gated residual fusion."""
    ov = boot[boot["slice"] == "overall"].set_index("experiment")
    names = [e for e in experiments if e in ov.index and f"naive_{e}" in ov.index]
    gated = ov.loc[names, "delta_pct"].to_numpy()
    naive = ov.loc[[f"naive_{e}" for e in names], "delta_pct"].to_numpy()
    fig, ax = plt.subplots(figsize=(6.2, 0.45 * len(names) + 1.0))
    y = np.arange(len(names))[::-1]
    ax.axvline(0, color=TEXT2, lw=1)
    ax.hlines(y, np.minimum(gated, naive), np.maximum(gated, naive), color=GRID, lw=2)
    ax.plot(naive, y, "o", ms=8, color=SERIES[1], mec=SURFACE, mew=2, label="naive single-stage model")
    ax.plot(gated, y, "o", ms=8, color=SERIES[0], mec=SURFACE, mew=2, label="gated residual fusion")
    for yi, g, n in zip(y, gated, naive):
        ax.text(max(g, n) + 0.3, yi, f"{n:+.1f}% → {g:+.1f}%", va="center", color=TEXT, fontsize=8)
    ax.set_yticks(y, names)
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("overall MAE change vs G0 of the same design (%), test period; left of 0 = better")
    ax.set_title("Naive fusion degrades the forecast; the gated design does not")
    ax.legend(loc="lower right", fontsize=8)
    ax.set_xlim(right=ax.get_xlim()[1] + 2.5)
    return _save(fig, path)
