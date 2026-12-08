import copy

import pytest

from jinanflow.config import ConfigError, load_config, validate


@pytest.fixture
def cfg():
    return load_config()


def test_default_config_loads_with_stable_hash(cfg):
    assert len(cfg.hash) == 12
    assert cfg.hash == load_config().hash


def test_paths_resolve_inside_repo(cfg):
    assert cfg.path_for("raw").is_relative_to(cfg.root)
    assert cfg.path_for("experiments").is_file()


def test_split_must_be_chronological(cfg):
    data = copy.deepcopy(cfg.data)
    data["split"]["test"] = data["split"]["train"]  # test overlapping train
    with pytest.raises(ConfigError, match="after"):
        validate(data)


def test_split_must_lie_inside_study_period(cfg):
    data = copy.deepcopy(cfg.data)
    data["split"]["test"] = ["2025-07-18", "2025-08-31"]
    with pytest.raises(ConfigError, match="inside"):
        validate(data)


def test_missing_section_is_rejected(cfg):
    data = copy.deepcopy(cfg.data)
    del data["model"]
    with pytest.raises(ConfigError, match="model"):
        validate(data)
