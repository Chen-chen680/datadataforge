"""End-to-end smoke test: the synthetic pipeline must produce every deliverable artifact.

Covers the path the unit tests cannot (qc -> features -> train -> evaluate -> report) in about
20 s. It runs in a scratch directory outside the repository, so nothing under data/, release/
or reports/ is touched.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_synthetic_pipeline_produces_every_artifact():
    proc = subprocess.run(
        [sys.executable, "scripts/smoke_pipeline.py"],
        cwd=REPO, capture_output=True, text=True, timeout=600,
    )
    assert proc.returncode == 0, (proc.stdout[-3000:] + proc.stderr[-5000:])
    assert "[smoke] OK" in proc.stdout
