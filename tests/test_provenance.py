import pytest
import yaml

from jinanflow.config import Config
from jinanflow.context import RunContext
from jinanflow.provenance import ProvenanceError, register, run, verify


@pytest.fixture
def cfg(tmp_path):
    (tmp_path / "provenance").mkdir()
    (tmp_path / "data" / "raw" / "src_a").mkdir(parents=True)
    sources = {"sources": {"src_a": {"name": "Source A", "url": "http://example.org/a"}}}
    (tmp_path / "provenance" / "sources.yaml").write_text(yaml.safe_dump(sources), encoding="utf-8")
    paths = {"raw": "data/raw", "sources": "provenance/sources.yaml", "files": "provenance/files.yaml"}
    return Config(data={"paths": paths}, path=tmp_path / "cfg.yaml", root=tmp_path)


def _raw_file(cfg, name="a.csv", content="x,y\n1,2\n"):
    path = cfg.path_for("raw") / "src_a" / name
    path.write_text(content, encoding="utf-8")
    return path


def test_register_then_verify_is_clean(cfg):
    entry = register(cfg, _raw_file(cfg), "src_a", version="v1")
    assert entry["path"] == "data/raw/src_a/a.csv"
    assert entry["url"] == "http://example.org/a"
    assert len(entry["sha256"]) == 64
    assert verify(cfg) == []


def test_verify_detects_changed_missing_and_unregistered(cfg):
    path = _raw_file(cfg)
    register(cfg, path, "src_a")
    path.write_text("tampered\n", encoding="utf-8")
    _raw_file(cfg, "b.csv")
    problems = verify(cfg)
    assert "checksum mismatch: data/raw/src_a/a.csv" in problems
    assert "unregistered: data/raw/src_a/b.csv" in problems
    path.unlink()
    assert "missing: data/raw/src_a/a.csv" in verify(cfg)


def test_reregistering_replaces_entry(cfg):
    path = _raw_file(cfg)
    register(cfg, path, "src_a")
    register(cfg, path, "src_a", version="v2")
    files = yaml.safe_load(cfg.path_for("files").read_text(encoding="utf-8"))["files"]
    assert [f["version"] for f in files] == ["v2"]


def test_rejects_unknown_source_and_files_outside_raw(cfg, tmp_path):
    with pytest.raises(ProvenanceError, match="unknown source"):
        register(cfg, _raw_file(cfg), "nope")
    outside = tmp_path / "elsewhere.csv"
    outside.write_text("x\n", encoding="utf-8")
    with pytest.raises(ProvenanceError, match="must live under"):
        register(cfg, outside, "src_a")


def test_repo_sources_registry_is_complete():
    from jinanflow.config import load_config
    from jinanflow.provenance import load_sources

    sources = load_sources(load_config())
    assert "jinan_taxi_gps_cruise" in sources
    for source_id, meta in sources.items():
        for field in ("name", "publisher", "role", "use", "license", "citation"):
            assert meta.get(field), f"{source_id} lacks {field}"
        assert meta["use"] in {"main", "reference", "fallback", "optional"}, source_id


def test_stage_tolerates_registered_files_absent_here(cfg):
    """A fresh clone has the record but not the raw data; that alone is not a failure."""
    path = _raw_file(cfg)
    register(cfg, path, "src_a")
    path.unlink()
    run(RunContext(cfg=cfg, git_sha="test"))


def test_stage_rejects_checksum_mismatch_and_unregistered_files(cfg):
    path = _raw_file(cfg)
    register(cfg, path, "src_a")
    path.write_text("tampered\n", encoding="utf-8")
    with pytest.raises(ProvenanceError, match="checksum mismatch"):
        run(RunContext(cfg=cfg, git_sha="test"))
    _raw_file(cfg, "b.csv")
    with pytest.raises(ProvenanceError, match="unregistered"):
        run(RunContext(cfg=cfg, git_sha="test"))
