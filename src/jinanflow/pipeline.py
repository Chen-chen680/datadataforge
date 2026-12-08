"""Single entry point for the JinanFlow pipeline.

    python -m jinanflow.pipeline --stage all --dry-run
    python -m jinanflow.pipeline --stage clean
    python -m jinanflow.pipeline --stage all --from-panel data/processed/jinanflow_panel_v1.0.parquet

`--from-panel` is the reviewer path: it starts from a submitted fused panel and runs only the
stages that need no raw trip data (features -> report).
"""

from __future__ import annotations

import argparse
import importlib
import logging
import sys
from pathlib import Path

from jinanflow.config import DEFAULT_CONFIG, ConfigError, git_sha, load_config
from jinanflow.context import RunContext, StageInfo

log = logging.getLogger("jinanflow")

# Execution order. Each module exposes STAGE (StageInfo) and run(ctx: RunContext).
STAGE_MODULES = {
    "provenance": "jinanflow.provenance",
    "ingest": "jinanflow.ingest",
    "clean": "jinanflow.clean",
    "align": "jinanflow.fuse",
    "qc": "jinanflow.qc",
    "features": "jinanflow.features",
    "train": "jinanflow.models",
    "evaluate": "jinanflow.evaluation",
    "report": "jinanflow.report",
}
STAGES = tuple(STAGE_MODULES)
PANEL_STAGES = STAGES[STAGES.index("features"):]


def select_stages(stage: str, from_panel: Path | None) -> tuple[str, ...]:
    if stage == "all":
        return PANEL_STAGES if from_panel else STAGES
    if stage not in STAGE_MODULES:
        raise ValueError(f"unknown stage {stage!r}; choose from: all, {', '.join(STAGES)}")
    if from_panel and stage not in PANEL_STAGES:
        raise ValueError(f"--from-panel only applies to: {', '.join(PANEL_STAGES)}")
    return (stage,)


def describe(info: StageInfo) -> str:
    return "\n".join(
        [
            f"[{info.name}] {info.summary}",
            f"    tasks:   {', '.join(info.tasks)}",
            f"    inputs:  {', '.join(info.inputs)}",
            f"    outputs: {', '.join(info.outputs)}",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m jinanflow.pipeline", description="Run JinanFlow pipeline stages."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--stage", default="all", help=f"one of: all, {', '.join(STAGES)}")
    parser.add_argument("--from-panel", type=Path, help="start from a fused panel file (reviewer path)")
    parser.add_argument("--dry-run", action="store_true", help="list the stages that would run, then exit")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        stages = select_stages(args.stage, args.from_panel)
        cfg = load_config(args.config)
    except (ValueError, ConfigError) as exc:
        parser.error(str(exc))
    if args.from_panel and not args.dry_run and not args.from_panel.is_file():
        parser.error(f"panel not found: {args.from_panel}")

    ctx = RunContext(cfg=cfg, git_sha=git_sha(), from_panel=args.from_panel)
    if args.dry_run:
        print(f"config hash {cfg.hash}  git {ctx.git_sha}")
        for name in stages:
            print(describe(importlib.import_module(STAGE_MODULES[name]).STAGE))
        return 0

    log.info("config hash=%s git=%s", cfg.hash, ctx.git_sha)
    for name in stages:
        module = importlib.import_module(STAGE_MODULES[name])
        log.info("stage %s: start", name)
        try:
            module.run(ctx)
        except NotImplementedError as exc:
            log.error("stage %s is not implemented yet (%s)", name, exc)
            return 2
        log.info("stage %s: done", name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
