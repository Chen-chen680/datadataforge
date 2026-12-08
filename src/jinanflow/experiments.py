"""Ablation experiments defined as feature-group prefix lists (configs/experiments.yaml).

Feature columns are named `<prefix>__<feature>`. An experiment selects columns by prefix only,
so every experiment shares one frozen model config and differs only in its data sources
(rule 一.4).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import yaml

from jinanflow.config import ConfigError

SEP = "__"
BASELINE_PREFIX = "g0"
REFERENCE_SECTION = "reference"
REFERENCE_PREFIX = "ref_"
SECTIONS = ("main", "loo", "weather_split", REFERENCE_SECTION)
KNOWN_PREFIXES = frozenset(
    {"g0", "wfc", "wobs", "aq", "geo", "hol", "ref_wx_oracle", "ref_wobs_now", "ref_fac_post"}
)


@dataclass(frozen=True)
class Experiment:
    name: str
    section: str
    prefixes: tuple[str, ...]

    @property
    def is_reference(self) -> bool:
        return self.section == REFERENCE_SECTION


def load_experiments(path: str | Path) -> dict[str, Experiment]:
    with open(path, encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    experiments: dict[str, Experiment] = {}
    for section, groups in raw.items():
        if section not in SECTIONS:
            raise ConfigError(f"unknown experiments section {section!r}; use one of {SECTIONS}")
        for name, prefixes in (groups or {}).items():
            if name in experiments:
                raise ConfigError(f"duplicate experiment name {name!r}")
            experiments[name] = Experiment(name, section, tuple(prefixes))
    validate_experiments(experiments)
    return experiments


def validate_experiments(experiments: dict[str, Experiment]) -> None:
    baseline = experiments.get("G0")
    if baseline is None or baseline.prefixes != (BASELINE_PREFIX,):
        raise ConfigError("G0 must exist and use trip history + timestamp features only ([g0])")
    for exp in experiments.values():
        unknown = set(exp.prefixes) - KNOWN_PREFIXES
        if unknown:
            raise ConfigError(f"{exp.name}: unknown prefixes {sorted(unknown)}")
        if len(set(exp.prefixes)) != len(exp.prefixes):
            raise ConfigError(f"{exp.name}: duplicate prefixes")
        if BASELINE_PREFIX not in exp.prefixes:
            raise ConfigError(f"{exp.name}: every experiment builds on the baseline group g0")
        has_reference = any(p.startswith(REFERENCE_PREFIX) for p in exp.prefixes)
        if has_reference and not exp.is_reference:
            raise ConfigError(
                f"{exp.name}: ref_* data is not available at forecast time; "
                "it may appear only in the reference section (rule 一.3)"
            )
        if exp.is_reference and not has_reference:
            raise ConfigError(f"{exp.name}: reference experiments must use a ref_* group")


def select_feature_columns(columns: Iterable[str], prefixes: Iterable[str]) -> list[str]:
    """Columns belonging to the given groups, in their original order."""
    wanted = tuple(f"{p}{SEP}" for p in prefixes)
    return [c for c in columns if c.startswith(wanted)]
