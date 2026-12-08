"""Stream Tier A GPS archives into compact, de-identified Parquet (T11, step 1).

The published archives include identifying columns not listed in the catalog (sim,
vehicle_no, driver_name, driver_card). They are never read: only SAFE_COLUMNS are parsed,
deviceno is replaced by a salted hash, and nothing is decompressed to disk.

Output: data/interim/gps_fixes/<archive stem>.parquet with columns
    device (salted hash), ts (naive Asia/Shanghai wall clock), lon, lat, speed_kmh,
    mileage, direction, state
"""

from __future__ import annotations

import hashlib
import os
import secrets
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from jinanflow.clean.archive_csv import find_7zip, stream_columns, to_number
from jinanflow.config import Config

SOURCE_ID = "jinan_taxi_gps_cruise"
SAFE_COLUMNS = ["deviceno", "datetime", "lon", "lat", "speed", "mileage", "direction", "state"]
SCHEMA = pa.schema(
    [
        ("device", pa.string()),
        ("ts", pa.timestamp("s")),
        ("lon", pa.float64()),
        ("lat", pa.float64()),
        ("speed_kmh", pa.float32()),
        ("mileage", pa.float64()),
        ("direction", pa.float32()),
        ("state", pa.int64()),
    ]
)


def device_salt(cfg: Config) -> str:
    """Per-installation salt for device hashes; kept in data/interim (git-ignored)."""
    env = os.environ.get("JINANFLOW_DEVICE_SALT")
    if env:
        return env
    path = cfg.path_for("interim") / ".device_salt"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(16), encoding="ascii")
    return path.read_text(encoding="ascii").strip()


def hash_devices(column: pa.Array, salt: str) -> pa.Array:
    encoded = pc.dictionary_encode(column)
    if isinstance(encoded, pa.ChunkedArray):
        encoded = encoded.combine_chunks()
    hashed = pa.array(
        [hashlib.sha256(f"{salt}:{v}".encode()).hexdigest()[:16] for v in encoded.dictionary.to_pylist()],
        type=pa.string(),
    )
    return pc.take(hashed, encoded.indices)


def clean_columns(cols: dict[str, pa.Array], salt: str) -> pa.Table:
    return pa.table(
        {
            "device": hash_devices(cols["deviceno"], salt),
            "ts": pc.strptime(cols["datetime"], format="%Y%m%d%H%M%S", unit="s", error_is_null=True),
            "lon": to_number(cols["lon"], pa.float64()),
            "lat": to_number(cols["lat"], pa.float64()),
            "speed_kmh": to_number(cols["speed"], pa.float32()),
            "mileage": to_number(cols["mileage"], pa.float64()),
            "direction": to_number(cols["direction"], pa.float32()),
            "state": to_number(cols["state"], pa.int64()),
        },
        schema=SCHEMA,
    )


def extract_archive(archive: Path, out_path: Path, salt: str, seven_zip: str | None = None) -> dict:
    """Stream one archive into Parquet; returns row count and time range."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".part")
    rows = 0
    with pq.ParquetWriter(tmp, SCHEMA, compression="zstd") as writer:
        for cols in stream_columns(archive, SAFE_COLUMNS, seven_zip=seven_zip):
            table = clean_columns(cols, salt)
            writer.write_table(table)
            rows += table.num_rows
    if rows == 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"no rows read from {archive}")
    tmp.replace(out_path)
    ts = pq.read_table(out_path, columns=["ts"])["ts"]
    return {"archive": archive.name, "rows": rows, "ts_min": str(pc.min(ts)), "ts_max": str(pc.max(ts))}


def _extract_job(args: tuple[str, str, str, str]) -> dict:
    archive, out_path, salt, seven_zip = args
    return extract_archive(Path(archive), Path(out_path), salt, seven_zip)


def extract_all(cfg: Config, workers: int = 6, force: bool = False) -> list[dict]:
    raw_dir = cfg.path_for("raw") / SOURCE_ID
    out_dir = cfg.path_for("interim") / "gps_fixes"
    salt = device_salt(cfg)
    seven_zip = find_7zip()
    jobs = []
    for archive in sorted(raw_dir.glob("*.rar")):
        out_path = out_dir / f"{archive.stem}.parquet"
        if force or not out_path.exists() or out_path.stat().st_mtime < archive.stat().st_mtime:
            jobs.append((str(archive), str(out_path), salt, seven_zip))
    if not jobs:
        return []
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
        return list(pool.map(_extract_job, jobs))
