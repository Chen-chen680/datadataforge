import pytest

from jinanflow.config import ConfigError, load_config
from jinanflow.experiments import (
    Experiment,
    load_experiments,
    select_feature_columns,
    validate_experiments,
)


@pytest.fixture
def experiments():
    return load_experiments(load_config().path_for("experiments"))


def test_baseline_is_trip_history_only(experiments):
    assert experiments["G0"].prefixes == ("g0",)


def test_main_contains_the_four_recommended_groups(experiments):
    main = {e.name: set(e.prefixes) for e in experiments.values() if e.section == "main"}
    assert main["G0"] == {"g0"}
    assert main["G0+W"] == {"g0", "wfc", "wobs"}
    assert main["G0+G"] == {"g0", "geo"}
    assert main["G0+W+G"] == {"g0", "wfc", "wobs", "geo"}


def test_reference_data_only_in_reference_section(experiments):
    for exp in experiments.values():
        uses_ref = any(p.startswith("ref_") for p in exp.prefixes)
        assert uses_ref == exp.is_reference, exp.name


def _with(extra: Experiment) -> dict[str, Experiment]:
    return {"G0": Experiment("G0", "main", ("g0",)), extra.name: extra}


@pytest.mark.parametrize(
    "bad, message",
    [
        (Experiment("X", "main", ("g0", "ref_wx_oracle")), "reference section"),
        (Experiment("X", "main", ("wfc",)), "baseline group g0"),
        (Experiment("X", "main", ("g0", "traffic")), "unknown prefixes"),
        (Experiment("X", "reference", ("g0", "wfc")), "ref_"),
        (Experiment("X", "main", ("g0", "wfc", "wfc")), "duplicate"),
    ],
)
def test_invalid_experiments_are_rejected(bad, message):
    with pytest.raises(ConfigError, match=message):
        validate_experiments(_with(bad))


def test_select_feature_columns_matches_whole_prefix():
    columns = ["g0__y_l0", "wfc__precip_mm", "wobs__temp_c", "ref_wx_oracle__precip_mm", "y_next"]
    assert select_feature_columns(columns, ["g0", "wfc"]) == ["g0__y_l0", "wfc__precip_mm"]
    assert select_feature_columns(columns, ["ref_wx_oracle"]) == ["ref_wx_oracle__precip_mm"]
    assert "y_next" not in select_feature_columns(columns, ["g0", "wfc", "wobs"])
