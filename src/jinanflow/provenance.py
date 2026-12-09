"""Raw-file provenance (rule: 记录数据版本、获取时间、获取地址, with checksums).

provenance/sources.yaml  hand-maintained metadata per source (publisher, license, citation, URL)
provenance/files.yaml    machine-written: one entry per raw file with its SHA-256

    python -m jinanflow.provenance register data/raw/jinan_taxi_gps_cruise/part1.csv \
        --source jinan_taxi_gps_cruise --version "库表 export"
    python -m jinanflow.provenance verify
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from jinanflow.config import DEFAULT_CONFIG, Config, load_config
from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="provenance",
    summary="Verify every raw file against its registered SHA-256",
    tasks=("T04",),
    inputs=("data/raw/**", "provenance/files.yaml"),
    outputs=("verification result (fails on missing, changed or unregistered files)",),
)

IGNORED_NAMES = frozenset({".gitkeep", "README.md"})
# Times are recorded in the study timezone; the dev machine may run on another clock.
SHANGHAI = ZoneInfo("Asia/Shanghai")


class ProvenanceError(RuntimeError):
    pass


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _write_yaml(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        yaml.safe_dump(data, fh, allow_unicode=True, sort_keys=False)


def load_sources(cfg: Config) -> dict[str, dict[str, Any]]:
    return _read_yaml(cfg.path_for("sources")).get("sources") or {}


def load_files(cfg: Config) -> list[dict[str, Any]]:
    return _read_yaml(cfg.path_for("files")).get("files") or []


def register(
    cfg: Config,
    file: str | Path,
    source_id: str,
    *,
    url: str | None = None,
    version: str | None = None,
    note: str | None = None,
    retrieved_at: str | None = None,
) -> dict[str, Any]:
    """Hash a raw file and record it; re-registering the same path replaces its entry."""
    sources = load_sources(cfg)
    if source_id not in sources:
        raise ProvenanceError(f"unknown source {source_id!r}; add it to provenance/sources.yaml first")
    path = Path(file).resolve()
    if not path.is_file():
        raise ProvenanceError(f"not a file: {path}")
    raw_root = cfg.path_for("raw")
    if not path.is_relative_to(raw_root):
        raise ProvenanceError(f"raw files must live under {raw_root}: {path}")

    stat = path.stat()
    if retrieved_at is None:  # download time is closer to the file's mtime than to now
        retrieved_at = dt.datetime.fromtimestamp(stat.st_mtime, SHANGHAI).isoformat(timespec="seconds")
    entry = {
        "path": path.relative_to(cfg.root).as_posix(),
        "source": source_id,
        "sha256": sha256_file(path),
        "bytes": stat.st_size,
        "retrieved_at": retrieved_at,
        "url": url or sources[source_id].get("url"),
        "version": version,
        "note": note,
    }
    files = [f for f in load_files(cfg) if f["path"] != entry["path"]]
    files.append(entry)
    files.sort(key=lambda f: f["path"])
    _write_yaml(cfg.path_for("files"), {"files": files})
    return entry


def forget(cfg: Config, file: str | Path) -> bool:
    """Drop a raw file's entry (use when a download is superseded and deleted)."""
    rel = Path(file).resolve().relative_to(cfg.root).as_posix()
    files = load_files(cfg)
    kept = [f for f in files if f["path"] != rel]
    _write_yaml(cfg.path_for("files"), {"files": kept})
    return len(kept) != len(files)


def verify(cfg: Config) -> list[str]:
    """Problems found: missing or changed registered files, and unregistered raw files."""
    problems: list[str] = []
    registered: set[Path] = set()
    for entry in load_files(cfg):
        path = (cfg.root / entry["path"]).resolve()
        registered.add(path)
        if not path.is_file():
            problems.append(f"missing: {entry['path']}")
        elif sha256_file(path) != entry["sha256"]:
            problems.append(f"checksum mismatch: {entry['path']}")

    raw_root = cfg.path_for("raw")
    if raw_root.is_dir():
        for path in sorted(raw_root.rglob("*")):
            if path.is_file() and path.name not in IGNORED_NAMES and path.resolve() not in registered:
                problems.append(f"unregistered: {path.relative_to(cfg.root).as_posix()}")
    return problems


def run(ctx: RunContext) -> None:
    problems = verify(ctx.cfg)
    # A registered file that is not present (raw data on another machine, or cleaned up after the
    # run) is expected on a fresh clone; only a changed checksum or an unregistered raw file means
    # the record no longer matches what is on disk.
    missing = [p for p in problems if p.startswith("missing: ")]
    hard = [p for p in problems if not p.startswith("missing: ")]
    if missing:
        print(f"[provenance] {len(missing)} registered raw file(s) absent here; the rest were verified")
    if hard:
        raise ProvenanceError("provenance check failed:\n  " + "\n  ".join(hard))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jinanflow.provenance")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    sub = parser.add_subparsers(dest="command", required=True)
    reg = sub.add_parser("register", help="hash raw files and record where they came from")
    reg.add_argument("files", nargs="+", type=Path)
    reg.add_argument("--source", required=True, help="source id from provenance/sources.yaml")
    reg.add_argument("--url", help="exact download URL (default: the source's catalog URL)")
    reg.add_argument("--version", help="version or export label shown by the publisher")
    reg.add_argument("--note")
    reg.add_argument("--retrieved-at", help="ISO download time (default: file modification time)")
    sub.add_parser("verify", help="re-hash registered files and list unregistered ones")
    args = parser.parse_args(argv)

    cfg = load_config(args.config)
    if args.command == "register":
        for file in args.files:
            entry = register(
                cfg, file, args.source,
                url=args.url, version=args.version, note=args.note, retrieved_at=args.retrieved_at,
            )
            print(f"registered {entry['path']}  sha256={entry['sha256'][:16]}")
        return 0

    problems = verify(cfg)
    missing = [p for p in problems if p.startswith("missing: ")]
    hard = [p for p in problems if not p.startswith("missing: ")]
    for problem in hard:
        print(problem)
    if missing:  # expected on a clone without the raw data (data/ is git-ignored)
        print(f"{len(missing)} registered file(s) not present here; fetch them to re-check their checksums")
    print("ok" if not hard else f"{len(hard)} problem(s)")
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
