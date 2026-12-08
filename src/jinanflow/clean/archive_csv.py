"""Stream padded CSVs out of portal RAR archives without extracting them to disk.

Jinan portal archives hold fixed-width CSVs (every field right-padded to 255 chars). An
archive may contain several CSV members; `7z e -so` concatenates them, so later members'
header lines appear as data rows and are dropped here. Only the requested columns are
parsed (identifying columns are never read).
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv

_SEVEN_ZIP_DEFAULTS = (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe")


def find_7zip() -> str:
    found = shutil.which("7z") or shutil.which("7za")
    if found:
        return found
    for candidate in _SEVEN_ZIP_DEFAULTS:
        if Path(candidate).is_file():
            return candidate
    raise FileNotFoundError("7-Zip not found; install it or put 7z on PATH")


def read_header(archive: Path, *, seven_zip: str | None = None) -> list[str]:
    """Column names of the first CSV member."""
    proc = subprocess.Popen(
        [seven_zip or find_7zip(), "e", "-so", str(archive)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    try:
        line = proc.stdout.readline()
    finally:
        proc.kill()
        proc.wait()
    text = line.decode("utf-8-sig", errors="replace")
    return [c.strip() for c in text.strip().split(",")]


def stream_columns(
    archive: Path,
    columns: list[str],
    *,
    seven_zip: str | None = None,
    block_size: int = 64 << 20,
) -> Iterator[dict[str, pa.Array]]:
    """Yield dicts of trimmed string columns, one per CSV block, skipping header repeats."""
    proc = subprocess.Popen(
        [seven_zip or find_7zip(), "e", "-so", str(archive)],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    marker = columns[0]
    try:
        reader = pacsv.open_csv(
            proc.stdout,
            read_options=pacsv.ReadOptions(block_size=block_size),
            convert_options=pacsv.ConvertOptions(
                include_columns=columns, column_types={c: pa.string() for c in columns}
            ),
        )
        for batch in reader:
            cols = {c: pc.utf8_trim_whitespace(batch.column(c)) for c in columns}
            first = pc.utf8_trim(cols[marker], characters="\ufeff")
            keep = pc.not_equal(first, marker)
            if not pc.all(keep).as_py():
                cols = {c: pc.filter(arr, keep) for c, arr in cols.items()}
            yield cols
    finally:
        proc.stdout.close()
        proc.wait()


def to_number(arr: pa.Array, typ: pa.DataType) -> pa.Array:
    """Cast strings to numbers; empty or malformed values become null."""
    arr = pc.if_else(pc.equal(arr, ""), None, arr)
    try:
        return pc.cast(arr, typ)
    except (pa.ArrowInvalid, pa.ArrowNotImplementedError):
        values = pd.to_numeric(pd.Series(arr.to_pylist(), dtype="object"), errors="coerce")
        return pa.array(values, type=pa.float64(), from_pandas=True).cast(typ, safe=False)
