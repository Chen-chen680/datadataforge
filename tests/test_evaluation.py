import numpy as np
import pandas as pd

from jinanflow.evaluation.bootstrap import paired_day_bootstrap
from jinanflow.models.baselines import calendar_mean


def test_bootstrap_identical_and_better_models():
    rng = np.random.default_rng(0)
    n = 24 * 20
    day = pd.Series(np.repeat(np.arange(20), 24))
    y = pd.Series(rng.poisson(10, n).astype(float))
    base = y + rng.normal(0, 3, n)
    same = paired_day_bootstrap(y, base, base, day, n=200)
    assert same["delta_mae"] == 0 and same["ci_low"] == 0 and same["ci_high"] == 0
    better = paired_day_bootstrap(y, base, y + rng.normal(0, 1, n), day, n=200)
    assert better["ci_high"] < 0 and better["p_not_better"] == 0 and better["days"] == 20


def test_calendar_mean_uses_training_rows_only():
    df = pd.DataFrame({"cell_id": [1] * 4, "g0__dow": [0] * 4, "g0__hour": [8] * 4, "y": [2.0, 4.0, 100.0, np.nan]})
    train = pd.Series([True, True, False, False])
    np.testing.assert_allclose(calendar_mean(df, train), [3.0] * 4)
