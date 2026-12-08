import math

import pytest

from jinanflow.evaluation.metrics import all_metrics, mae, rmse, smape_positive, wape


def test_hand_computed_values():
    y = [0, 2, 4]
    p = [1, 2, 2]
    assert mae(y, p) == pytest.approx(1.0)               # (1 + 0 + 2) / 3
    assert rmse(y, p) == pytest.approx(math.sqrt(5 / 3))  # (1 + 0 + 4) / 3
    assert wape(y, p) == pytest.approx(3 / 6)
    # sMAPE only where y > 0: |2-2|/2 -> 0 ; 2*|4-2|/(4+2) -> 2/3 ; mean = 1/3
    assert smape_positive(y, p) == pytest.approx(1 / 3)


def test_zero_handling():
    assert math.isnan(wape([0, 0], [1, 1]))
    assert math.isnan(smape_positive([0, 0], [1, 1]))


def test_nan_truth_is_rejected():
    with pytest.raises(ValueError, match="source-missing"):
        mae([1, float("nan")], [1, 1])


def test_all_metrics_reports_n():
    assert all_metrics([1, 2], [1, 3])["n"] == 2
