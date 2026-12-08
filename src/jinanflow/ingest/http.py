"""Small HTTP helpers shared by the ingest adapters: streamed, resumable-by-skip downloads."""

from __future__ import annotations

import time
from pathlib import Path

import requests

USER_AGENT = "jinanflow-research-pipeline/0.1 (non-commercial competition research)"


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


def download(
    url: str,
    dest: Path,
    *,
    sess: requests.Session | None = None,
    params: dict | None = None,
    retries: int = 4,
    skip_existing: bool = True,
    timeout: tuple[int, int] = (30, 600),
) -> Path:
    """Stream url to dest atomically. Existing non-empty files are kept unless skip_existing=False."""
    if skip_existing and dest.is_file() and dest.stat().st_size > 0:
        return dest
    sess = sess or session()
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")
    for attempt in range(1, retries + 1):
        try:
            with sess.get(url, params=params, stream=True, timeout=timeout) as resp:
                resp.raise_for_status()
                with open(partial, "wb") as fh:
                    for chunk in resp.iter_content(chunk_size=1 << 20):
                        fh.write(chunk)
            partial.replace(dest)
            return dest
        except requests.RequestException:
            if attempt == retries:
                raise
            time.sleep(3 * attempt)
    raise AssertionError("unreachable")


def fetch_bytes(url: str, *, sess: requests.Session | None = None, retries: int = 4, timeout: int = 60) -> bytes | None:
    """GET url into memory; returns None on 404 (missing hourly files are expected occasionally)."""
    sess = sess or session()
    for attempt in range(1, retries + 1):
        try:
            resp = sess.get(url, timeout=timeout)
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            return resp.content
        except requests.RequestException:
            if attempt == retries:
                raise
            time.sleep(2 * attempt)
    raise AssertionError("unreachable")
