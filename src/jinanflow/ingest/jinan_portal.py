"""Jinan open-data portal (data.jinan.gov.cn): file listing/download and the signed API client.

Unconditionally open (无条件开放) datasets publish their files without login:
  GET /jinan/catalog/getResourceWithFormat?cataId=..&pageNum=..&pageSize=..  -> file list (JSON)
  GET /jinan/catalog/download?cataId=..&idInRc=..  -> 302 to /rcservice/docouter?docid=.. -> file

    python -m jinanflow.ingest.jinan_portal list jinan_taxi_gps_cruise
    python -m jinanflow.ingest.jinan_portal download jinan_taxi_gps_cruise --match "GPS_46"

Downloads land in data/raw/<source_id>/ and are registered in provenance/files.yaml.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import fnmatch
import hashlib
import hmac
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

from jinanflow.config import DEFAULT_CONFIG, Config, load_config
from jinanflow.provenance import load_sources, register

BASE = "http://data.jinan.gov.cn"
GATEWAY = BASE + "/gateway/api/1/"
RIDE_HAILING_ORDERS_ENDPOINT = GATEWAY + "wycfycx"  # GET, params PAGE / PAGENUM
USER_AGENT = "Mozilla/5.0 (research data pipeline)"
SHANGHAI = ZoneInfo("Asia/Shanghai")


class PortalError(RuntimeError):
    pass


def signed_headers(
    client_id: str,
    secret: str,
    *,
    timestamp_ms: int | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    """Headers for gateway API calls.

    X-Signature = Base64(HmacSHA256(key=secret, message=X-Client-Id + X-Timestamp + X-Nonce)).
    The timestamp is in milliseconds and stays valid for 10 minutes.
    """
    timestamp = str(int(time.time() * 1000) if timestamp_ms is None else timestamp_ms)
    nonce = nonce or uuid.uuid4().hex
    message = f"{client_id}{timestamp}{nonce}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).digest()
    return {
        "X-Client-Id": client_id,
        "X-Timestamp": timestamp,
        "X-Nonce": nonce,
        "X-Signature": base64.b64encode(digest).decode("ascii"),
    }


def catalog_id(source: dict[str, Any]) -> str:
    match = re.search(r"/catalog/([0-9a-f]{32})", source.get("url") or "")
    if not match:
        raise PortalError(f"source has no data.jinan.gov.cn catalog URL: {source.get('url')}")
    return match.group(1)


def _session() -> requests.Session:
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    return session


def list_resources(cata_id: str, *, session: requests.Session | None = None, page_size: int = 100) -> list[dict]:
    """All files published under a catalog entry."""
    session = session or _session()
    records: list[dict] = []
    page = 1
    while True:
        resp = session.get(
            f"{BASE}/jinan/catalog/getResourceWithFormat",
            params={"cataId": cata_id, "pageNum": page, "pageSize": page_size, "fileFormat": ""},
            timeout=30,
        )
        resp.raise_for_status()
        body = resp.json()
        if str(body.get("code")) != "0":
            raise PortalError(f"resource list failed for {cata_id}: {body}")
        batch = body["object"].get("records") or []
        records.extend(batch)
        if len(records) >= int(body["object"].get("total", 0)) or not batch:
            return records
        page += 1


def file_label(record: dict) -> str:
    return f"{record['fileName']}.{record['fileFormat']}"


def published_at(record: dict) -> str:
    return dt.datetime.fromtimestamp(record["updateTime"] / 1000, SHANGHAI).isoformat(timespec="seconds")


def download_resource(
    cata_id: str,
    record: dict,
    dest_dir: Path,
    *,
    session: requests.Session | None = None,
    retries: int = 3,
) -> tuple[Path, str]:
    """Download one published file; returns (path, final URL). Skips files already complete."""
    session = session or _session()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / file_label(record)
    if dest.is_file() and dest.stat().st_size == record.get("fileSize"):
        return dest, f"{BASE}/rcservice/docouter?docid={record['idInRc']}"

    url = f"{BASE}/jinan/catalog/download"
    params = {"cataId": cata_id, "idInRc": record["idInRc"]}
    partial = dest.with_name(dest.name + ".part")
    for attempt in range(1, retries + 1):
        try:
            with session.get(url, params=params, stream=True, timeout=(30, 300)) as resp:
                resp.raise_for_status()
                if "text/html" in resp.headers.get("Content-Type", ""):
                    raise PortalError(f"got an HTML page instead of a file for {file_label(record)}")
                with open(partial, "wb") as fh:
                    for chunk in resp.iter_content(chunk_size=1 << 20):
                        fh.write(chunk)
                final_url = resp.url
            expected = record.get("fileSize")
            if expected and partial.stat().st_size != expected:
                raise PortalError(f"size mismatch for {file_label(record)}: {partial.stat().st_size} != {expected}")
            partial.replace(dest)
            return dest, final_url
        except (requests.RequestException, PortalError):
            if attempt == retries:
                raise
            time.sleep(5 * attempt)
    raise AssertionError("unreachable")


def download_source(
    cfg: Config,
    source_id: str,
    patterns: list[str] | None = None,
    formats: list[str] | None = None,
) -> list[Path]:
    """Download matching files of a source into data/raw/<source_id>/ and register them."""
    source = load_sources(cfg)[source_id]
    cata_id = catalog_id(source)
    session = _session()
    records = list_resources(cata_id, session=session)
    if formats:
        records = [r for r in records if r["fileFormat"] in formats]
    if patterns:
        records = [r for r in records if any(fnmatch.fnmatch(file_label(r), f"*{p}*") for p in patterns)]
    paths = []
    for record in sorted(records, key=file_label):
        path, url = download_resource(cata_id, record, cfg.path_for("raw") / source_id, session=session)
        register(
            cfg, path, source_id,
            url=url,
            version=f"{file_label(record)} (published {published_at(record)})",
            retrieved_at=dt.datetime.now(SHANGHAI).isoformat(timespec="seconds"),
        )
        print(f"downloaded {path.name} ({path.stat().st_size / 1e6:.1f} MB)")
        paths.append(path)
    return paths


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jinanflow.ingest.jinan_portal")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "download"):
        p = sub.add_parser(name)
        p.add_argument("source", help="source id from provenance/sources.yaml")
        p.add_argument("--match", nargs="*", help="substring patterns on the file name")
        p.add_argument("--format", nargs="*", dest="formats", help="file formats, e.g. csv rar")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)

    if args.command == "download":
        download_source(cfg, args.source, args.match, args.formats)
        return 0
    cata_id = catalog_id(load_sources(cfg)[args.source])
    for record in sorted(list_resources(cata_id), key=file_label):
        print(f"{file_label(record):60s} {record['fileSize'] / 1e6:8.1f} MB  published {published_at(record)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
