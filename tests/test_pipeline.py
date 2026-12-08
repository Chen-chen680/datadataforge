from pathlib import Path

import pytest

from jinanflow.pipeline import PANEL_STAGES, STAGES, main, select_stages


def test_dry_run_lists_every_stage(capsys):
    assert main(["--stage", "all", "--dry-run"]) == 0
    out = capsys.readouterr().out
    for stage in STAGES:
        assert f"[{stage}]" in out


def test_from_panel_runs_only_panel_stages():
    assert select_stages("all", Path("panel.parquet")) == PANEL_STAGES
    with pytest.raises(ValueError, match="--from-panel"):
        select_stages("clean", Path("panel.parquet"))


def test_unknown_stage_is_a_usage_error():
    with pytest.raises(SystemExit):
        main(["--stage", "nope"])


def test_unimplemented_stage_exits_with_code_2(monkeypatch):
    import jinanflow.qc as qc

    def not_built(ctx):
        raise NotImplementedError("T14")

    monkeypatch.setattr(qc, "run", not_built)
    assert main(["--stage", "qc"]) == 2
