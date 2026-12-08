"""Types shared by all pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from jinanflow.config import Config


@dataclass(frozen=True)
class StageInfo:
    """What a stage does, which DEV_PLAN tasks implement it, and what it reads and writes."""

    name: str
    summary: str
    tasks: tuple[str, ...]
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]


@dataclass(frozen=True)
class RunContext:
    """Passed to every stage's run(); outputs are stamped with cfg.hash and git_sha."""

    cfg: Config
    git_sha: str
    from_panel: Path | None = None
