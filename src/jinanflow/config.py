"""Load and validate the pipeline configuration (configs/default.yaml)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "default.yaml"
REQUIRED_SECTIONS = ("study", "grid", "split", "model", "paths")


class ConfigError(ValueError):
    """A configuration file is malformed or breaks a competition rule."""


@dataclass(frozen=True)
class Config:
    data: dict[str, Any]
    path: Path
    root: Path = REPO_ROOT

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    @property
    def hash(self) -> str:
        """Short stable hash of the config contents; stamped on every output."""
        canonical = json.dumps(self.data, sort_keys=True, default=str, ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]

    def path_for(self, key: str) -> Path:
        """Absolute path for an entry of the `paths` section."""
        return (self.root / self.data["paths"][key]).resolve()


def load_config(path: str | Path | None = None) -> Config:
    path = Path(path) if path else DEFAULT_CONFIG
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    validate(data)
    return Config(data=data, path=path.resolve())


def _as_date(value: Any) -> dt.date:
    return value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value))


def _span(value: Any, label: str) -> tuple[dt.date, dt.date]:
    start, end = (_as_date(v) for v in value)
    if start > end:
        raise ConfigError(f"{label}: start {start} is after end {end}")
    return start, end


def validate(data: dict[str, Any]) -> None:
    """Check structure and the chronological-split rule (rule 一.2: test strictly after train)."""
    missing = [s for s in REQUIRED_SECTIONS if s not in (data or {})]
    if missing:
        raise ConfigError(f"missing config sections: {', '.join(missing)}")

    period = _span(data["study"]["period"], "study.period")
    train, val, test = (_span(data["split"][k], f"split.{k}") for k in ("train", "val", "test"))
    if not train[1] < val[0]:
        raise ConfigError("split.val must start after split.train ends")
    if not val[1] < test[0]:
        raise ConfigError("split.test must start after split.val ends")
    if train[0] < period[0] or test[1] > period[1]:
        raise ConfigError("split dates must lie inside study.period")


def git_sha() -> str:
    """Short commit hash of the working tree, or 'nogit' outside a repository."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "nogit"
    return result.stdout.strip()
