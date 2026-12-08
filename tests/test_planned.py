"""Tests required by DEV_PLAN.md §6 that land with their implementation task.

Replace each skip with real assertions in the named task; all must pass before the
milestone tags (dataset-v1.0, results-v1.0, submission).
"""

import pytest

PLANNED = [
    ("test_gps_pickups", "T11", "Jinan pilot: synthetic track -> expected pickups; dedupe; long gap uncertain"),
]
# Implemented in tests/test_features.py: grid/panel integrity, no leakage, availability, rolling folds.


@pytest.mark.parametrize("name, task, asserts", PLANNED, ids=[p[0] for p in PLANNED])
def test_planned(name, task, asserts):
    pytest.skip(f"{task}: {asserts}")
