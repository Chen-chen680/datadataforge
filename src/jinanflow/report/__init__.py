"""S8 report: figures and the generated results document (reports/results.md)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="report",
    summary="Render figures and reports/results.md from the evaluation tables",
    tasks=("T18", "T24"),
    inputs=("reports/tables/*.csv", "reports/*.json", "data/processed/cells.geojson"),
    outputs=("reports/figures/*.png", "reports/results.md"),
)

SLICE_LABELS = {
    "overall": "overall", "weekday_peak": "weekday peak", "weekday_offpeak": "weekday off-peak",
    "weekend": "weekend", "night": "night 0-5h", "holiday": "holiday", "rain": "rain >=0.1mm",
    "heavy_rain": "heavy rain >=2.5mm", "dry": "dry", "pollution": "pollution",
    "high_activity_cells": "top-10% cells", "low_activity_cells": "bottom-50% cells",
}
MAIN = ["G0+W", "G0+G", "G0+W+G", "G0+A", "G0+H", "ALL"]


def _md(df: pd.DataFrame, floatfmt: str = "{:.3f}") -> str:
    df = df.copy()
    for c in df.columns:
        if pd.api.types.is_float_dtype(df[c]):
            df[c] = df[c].map(lambda v: "" if pd.isna(v) else floatfmt.format(v))
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    lines += ["| " + " | ".join(str(v) for v in row) + " |" for row in df.itertuples(index=False)]
    return "\n".join(lines)


def run(ctx: RunContext) -> None:
    import geopandas as gpd

    from jinanflow.report import render

    cfg = ctx.cfg
    rep = cfg.path_for("reports")
    tables, figs = rep / "tables", rep / "figures"
    figs.mkdir(parents=True, exist_ok=True)
    tz = cfg["study"]["tz"]
    summary = json.loads((rep / "eval_summary.json").read_text(encoding="utf-8"))
    qc = json.loads((rep / "qc_metrics.json").read_text(encoding="utf-8"))
    boot = pd.read_csv(tables / "gain_vs_g0_bootstrap.csv")
    mae = pd.read_csv(tables / "mae_by_slice.csv", index_col=0)

    render.gain_ci(boot, MAIN + ["ALL-W", "ALL-A", "ALL-G", "ALL-H", "G0+wfc", "G0+wobs",
                                 "R1_oracle_weather", "R2_same_hour_obs"], figs / "fig_gain_overall.png")
    render.gain_ci(boot, MAIN + ["G0+wfc", "G0+wobs", "R1_oracle_weather", "R2_same_hour_obs"],
                   figs / "fig_gain_rain.png", slice_name="rain")
    slices = ["overall", "weekday_peak", "weekend", "night", "holiday", "rain", "heavy_rain", "pollution",
              "high_activity_cells"]
    render.slice_heatmap(boot, MAIN + ["G0+wfc", "G0+wobs", "R1_oracle_weather"], slices, SLICE_LABELS,
                         figs / "fig_gain_by_slice.png")
    render.naive_vs_gated(boot, MAIN, figs / "fig_naive_vs_gated.png")
    shap = pd.read_csv(tables / "shap_groups_ALL.csv", index_col=0)
    render.group_bars(shap["share"], figs / "fig_shap_groups.png",
                      "Share of mean |SHAP| by source group (ALL residual model)", "share of the residual's attribution")
    from jinanflow.fuse import PANEL_VERSION
    from jinanflow.report.datadoc import release_dir

    rel = release_dir(cfg, PANEL_VERSION)
    panel_path = Path(ctx.from_panel) if ctx.from_panel else cfg.path_for("processed") / "panel.parquet"
    cells_file = cfg.path_for("processed") / "cells.geojson"
    if not cells_file.exists():
        cells_file = next(iter(sorted(panel_path.parent.glob("*cells*.geojson"))), rel / f"jinan_ridehailing_cells_v{PANEL_VERSION}.geojson")
    cells_geo = gpd.read_file(cells_file)
    gains = pd.read_csv(tables / "cell_gains_ALL_vs_G0.csv").set_index("cell_id")
    render.zone_map(cells_geo, gains["delta_pct"], figs / "fig_map_gain.png",
                    "Per-cell MAE change, ALL vs G0 (test period)", "MAE change (%), blue = better")
    render.zone_map(cells_geo, gains["mae_base"], figs / "fig_map_mae_g0.png",
                    "Per-cell MAE of the G0 baseline (test period)", "MAE (pickups/h)", diverging=False)
    cases = pd.read_csv(tables / "cases_days.csv")
    traces = {}
    for _, r in cases.groupby("case").head(1).iterrows():
        t = pd.read_csv(tables / f"case_trace_{r['case']}_{r['day']}.csv", parse_dates=["hour_start"])
        t = t.rename(columns={"pred_G0": "pred_G0", "pred_ALL": "pred_ALL"})
        traces[f"{r['case']}: {r['day']} ({r['weekday'][:3]}), dMAE {r['delta']:+.2f}"] = t
    render.case_traces(traces, figs / "fig_cases.png", tz)
    cov = pd.read_csv(tables / "qc_daily_coverage.csv", index_col=0)
    render.coverage_heatmap(cov, figs / "fig_qc_coverage.png")
    preds = pd.read_parquet(cfg.path_for("runs") / cfg.hash / "predictions.parquet")
    test = preds[(preds["split"] == "test") & preds["eval_cell"] & preds["y"].notna()]
    render.demand_profiles(test, figs / "fig_demand_profiles.png", tz, cfg["evaluation"]["rain_mm"])

    # results.md: the generated numbers the reports cite
    sizes = pd.read_csv(tables / "slice_sizes.csv", index_col=0).iloc[:, 0]
    cols = [c for c in ["overall", "weekday_peak", "weekend", "night", "rain", "heavy_rain", "pollution",
                        "high_activity_cells", "holiday"] if c in mae.columns]
    t1 = mae[cols].reset_index().rename(columns={"index": "model", **SLICE_LABELS})
    b = boot[boot["slice"].isin(["overall", "rain", "weekday_peak", "weekend"])].copy()
    b["CI95 (pickups/h)"] = b.apply(lambda r: f"[{r.ci_low:+.4f}, {r.ci_high:+.4f}]", axis=1)
    t2 = b[["experiment", "section", "slice", "n", "mae_g0", "delta_mae", "delta_pct", "CI95 (pickups/h)", "p_not_better"]]
    rolling = pd.read_csv(tables / "rolling_origin_mae.csv")
    outage = pd.read_csv(tables / "outage_mae.csv")
    metrics = pd.read_csv(tables / "metrics_by_slice.csv")
    t_over = metrics[metrics["slice"] == "overall"][["model", "section", "MAE", "RMSE", "WAPE", "sMAPE+", "n"]]
    text = f"""# Generated results (do not edit by hand)

Config hash `{cfg.hash}`, git `{ctx.git_sha}`. Frozen LightGBM objective: **{summary['objective']}**.
Test period {cfg['split']['test'][0]} .. {cfg['split']['test'][1]} (local), {summary['test_rows']:,} cell-hours,
{summary['eval_cells']} evaluation cells. Slice sizes (cell-hours): {", ".join(f"{SLICE_LABELS.get(k, k)} {int(v):,}" for k, v in sizes.items())}.

## Table 1. Overall metrics on the test period

{_md(t_over.reset_index(drop=True), "{:.4f}")}

## Table 2. MAE by condition (pickups per cell-hour)

{_md(t1, "{:.3f}")}

## Table 3. Change vs G0 with paired day-bootstrap 95 % CI

{_md(t2.reset_index(drop=True), "{:.4f}")}

## Table 4. Rolling-origin backtest (MAE, one seed)

{_md(rolling, "{:.4f}")}

## Table 5. Source-outage test (ALL model, feed blanked at inference)

{_md(outage, "{:.4f}")}

## Table 6. Grouped SHAP (ALL model)

{_md(shap.reset_index().rename(columns={"index": "group"}), "{:.4f}")}

## Table 7. Spatial scale: cell forecasts summed to district (区县) / city (MAE, % vs G0)

{_md(pd.read_csv(tables / "scale_sensitivity.csv"), "{:.3f}")}

## Table 8. Demand response by condition (city-wide, whole study period)

{_md(pd.read_csv(tables / "demand_response.csv"), "{:.3f}")}

## QC headline

```json
{json.dumps({k: qc[k] for k in ("integrity", "source_missing_hours", "dst_days", "target", "alignment", "spatial", "station_missing_share")}, indent=1)}
```
"""
    (rep / "results.md").write_text(text, encoding="utf-8")

    # generated appendix of the data description: field dictionary, sources, files, release manifest
    from jinanflow.report.datadoc import field_dictionary, source_table

    panel = pd.read_parquet(panel_path)
    meta = {"release": json.loads((rel / "MANIFEST.json").read_text(encoding="utf-8"))}
    fd = field_dictionary(cfg, panel)
    src, files = source_table(cfg)
    gen = cfg.path_for("generated_docs")
    gen.mkdir(parents=True, exist_ok=True)
    fd.to_csv(gen / "field_dictionary.csv", index=False, encoding="utf-8-sig")
    release = json.dumps(meta["release"], indent=1, ensure_ascii=False)
    appendix = [
        "# 数据说明附录（自动生成，勿手改）",
        "## A. 融合数据集文件", f"```json\n{release}\n```",
        "## B. 字段字典", _md(fd),
        "## C. 数据源", _md(src),
        "## D. 原始文件与 SHA-256", _md(files),
    ]
    (gen / "data_appendix.md").write_text("\n\n".join(appendix) + "\n", encoding="utf-8")
    print(f"wrote {rep / 'results.md'} and {len(list(figs.glob('*.png')))} figures")
