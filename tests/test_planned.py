"""Tests required by DEV_PLAN.md §6 that land with their implementation task.

Replace each skip with real assertions in the named task; all must pass before the
milestone tags (dataset-v1.0, results-v1.0, submission).
"""

import pytest

PLANNED = [
    ("test_coords", "T10", "GCJ-02 <-> WGS-84 round-trip error < 1 m"),
    ("test_gps_pickups", "T11", "synthetic track -> expected pickups; dedupe; long gap uncertain; speed jump dropped"),
    ("test_grid", "T13", "points land in expected H3 cell; panel rows == n_cells x n_hours"),
    ("test_panel_integrity", "T13", "unique key; tz-aware hour_start; pickups NaN iff source_missing; no negatives"),
    ("test_no_leakage", "T15", "perturbing raw values after t leaves features at t unchanged"),
    ("test_availability", "T15", "wfc issued >= 24 h before; aq/wobs lag >= 1 h; main geo snapshots predate period"),
    ("test_rolling_folds", "T20", "every rolling-origin fold keeps train < val < test"),
    ("test_metrics", "T20", "MAE/WAPE/sMAPE match hand-computed values incl. zero handling"),
]


@pytest.mark.parametrize("name, task, asserts", PLANNED, ids=[p[0] for p in PLANNED])
def test_planned(name, task, asserts):
    pytest.skip(f"{task}: {asserts}")
