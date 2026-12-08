"""网约车交易订单信息 (有条件开放) via the signed gateway API, and its de-identified extract.

Access needs an approved application; the token pair goes into the git-ignored .env:
    JN_CLIENT_ID=...   JN_SECRET=...      (data.jinan.gov.cn -> 用户中心 -> 我的令牌)

    python -m jinanflow.ingest.jinan_orders probe              # one page: fields, total, page size
    python -m jinanflow.ingest.jinan_orders fetch [--workers 6] [--max-pages N]
    python -m jinanflow.ingest.jinan_orders extract

fetch   saves raw pages (gzip JSON) under data/raw/jinan_ride_hailing_orders/pages/ (git-ignored,
        never submitted) and resumes where it stopped.
extract keeps only what the study needs: pickup time, pickup lon/lat, drop-off time, district code,
        settlement status and a salted vehicle hash (for duplicate detection only). Plates,
        addresses, company ids and drop-off coordinates are never written out.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import gzip
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd
import requests

from jinanflow.config import DEFAULT_CONFIG, Config, load_config
from jinanflow.ingest.jinan_portal import RIDE_HAILING_ORDERS_ENDPOINT, SHANGHAI, USER_AGENT, signed_headers

SOURCE_ID = "jinan_ride_hailing_orders"

# column -> candidate keys in the API payload (catalog Chinese labels and likely database names)
FIELDS = {
    "pickup_time": ["dep_time", "DEP_TIME", "上车时间", "deptime", "on_time", "ON_TIME"],
    "pickup_lon": ["dep_longitude", "DEP_LONGITUDE", "车辆出发经度", "deplongitude", "on_lon", "ON_LON"],
    "pickup_lat": ["dep_latitude", "DEP_LATITUDE", "车辆出发纬度", "deplatitude", "on_lat", "ON_LAT"],
    "dropoff_time": ["dest_time", "DEST_TIME", "下车时间", "desttime", "off_time", "OFF_TIME"],
    "district": ["on_area", "ON_AREA", "上车位置行政区划编号", "onarea"],
    "settlement": ["pay_state", "PAY_STATE", "结算状态", "paystate"],
    "vehicle": ["vehicle_no", "VEHICLE_NO", "网约车唯一标识", "vehicleno", "license_id"],
}
REQUIRED = ("pickup_time", "pickup_lon", "pickup_lat")


class OrdersError(RuntimeError):
    pass


class AuthError(OrdersError):
    pass


def credentials() -> tuple[str, str]:
    try:
        from dotenv import load_dotenv

        load_dotenv(Path(DEFAULT_CONFIG).resolve().parents[1] / ".env")
    except ImportError:
        pass
    cid, secret = os.environ.get("JN_CLIENT_ID", ""), os.environ.get("JN_SECRET", "")
    if not cid or not secret:
        raise OrdersError("JN_CLIENT_ID / JN_SECRET are not set (copy .env.example to .env and fill them in)")
    return cid, secret


def pages_dir(cfg: Config) -> Path:
    return cfg.path_for("raw") / SOURCE_ID / "pages"


def get_page(page: int, size: int, cid: str, secret: str, session: requests.Session, retries: int = 5) -> dict:
    for attempt in range(1, retries + 1):
        try:
            resp = session.get(
                RIDE_HAILING_ORDERS_ENDPOINT,
                params={"PAGE": page, "PAGENUM": size},
                headers=signed_headers(cid, secret),
                timeout=(30, 120),
            )
            resp.raise_for_status()
            resp.encoding = "utf-8"
            body = resp.json()
            if str(body.get("code")) == "300":  # gateway auth: retrying will not help
                raise AuthError(f"page {page}: {body.get('msg')} (code 300). 请求者标识不存在 = wrong JN_CLIENT_ID; "
                                "权限认证失败 = signature/secret wrong or this token is not yet authorised for the API "
                                "(用户中心 -> 我的申请: 网约车交易订单信息分页查询服务 must be 已通过 and bound to this token)")
            if str(body.get("code")) not in ("200", "0") or body.get("data") is None:
                raise OrdersError(f"page {page}: {str(body)[:300]}")
            return body
        except AuthError:
            raise
        except (requests.RequestException, ValueError, OrdersError):
            if attempt == retries:
                raise
            time.sleep(3 * attempt)
    raise AssertionError("unreachable")


def _rows(body: dict) -> list[dict]:
    data = body["data"]
    if isinstance(data, dict):  # some gateways wrap the list
        for key in ("list", "records", "rows", "data"):
            if isinstance(data.get(key), list):
                return data[key]
    return data


def probe(cfg: Config) -> dict:
    cid, secret = credentials()
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    body = get_page(1, cfg["orders"]["page_size"], cid, secret, s)
    rows = _rows(body)
    keys = sorted(rows[0]) if rows else []
    mapping = {col: next((k for k in cands if k in keys), None) for col, cands in FIELDS.items()}
    # never print values of identifying fields
    sample = {k: rows[0][k] for k in (mapping["pickup_time"], mapping["dropoff_time"], mapping["district"]) if k}
    info = {"total": body.get("total"), "rows_on_page": len(rows), "keys": keys, "mapping": mapping, "sample": sample}
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return info


def _save(path: Path, body: dict) -> None:
    tmp = path.with_suffix(".part")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(_rows(body), fh, ensure_ascii=False)
    tmp.replace(path)


def fetch(cfg: Config, workers: int = 6, max_pages: int | None = None) -> None:
    cid, secret = credentials()
    size = cfg["orders"]["page_size"]
    out = pages_dir(cfg)
    out.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    first = get_page(1, size, cid, secret, s)
    total = int(first.get("total") or 0)
    n_pages = -(-total // size)
    if max_pages:
        n_pages = min(n_pages, max_pages)
    _save(out / f"page_{1:07d}.json.gz", first)
    todo = [p for p in range(2, n_pages + 1) if not (out / f"page_{p:07d}.json.gz").exists()]
    print(f"[orders] total {total:,} rows, {n_pages:,} pages of {size}; {len(todo):,} to fetch", flush=True)
    (out.parent / "fetch_meta.json").write_text(json.dumps({
        "endpoint": RIDE_HAILING_ORDERS_ENDPOINT, "total": total, "page_size": size, "pages": n_pages,
        "started": dt.datetime.now(SHANGHAI).isoformat(timespec="seconds")}, indent=2), encoding="utf-8")

    def job(p: int) -> int:
        sess = requests.Session()
        sess.headers["User-Agent"] = USER_AGENT
        _save(out / f"page_{p:07d}.json.gz", get_page(p, size, cid, secret, sess))
        return p

    done, t0 = 0, time.time()
    with cf.ThreadPoolExecutor(workers) as ex:
        for fut in cf.as_completed([ex.submit(job, p) for p in todo]):
            fut.result()
            done += 1
            if done % 500 == 0:
                rate = done / (time.time() - t0)
                print(f"[orders] {done:,}/{len(todo):,} pages, {rate:.1f}/s, eta {(len(todo) - done) / rate / 60:.0f} min",
                      flush=True)


def _parse_time(s: pd.Series) -> pd.Series:
    s = s.astype("string").str.strip()
    digits = s.str.fullmatch(r"\d{14}").fillna(False)
    out = pd.to_datetime(s.where(~digits), errors="coerce", format="mixed")
    out[digits] = pd.to_datetime(s[digits], format="%Y%m%d%H%M%S", errors="coerce")
    ms = s.str.fullmatch(r"\d{13}").fillna(False)  # epoch milliseconds
    if ms.any():
        out[ms] = pd.to_datetime(s[ms].astype("int64"), unit="ms", utc=True).dt.tz_convert(SHANGHAI).dt.tz_localize(None)
    return out


def extract(cfg: Config) -> Path:
    """Pages -> data/interim/orders.parquet with de-identified, typed columns."""
    from jinanflow.clean.gps_extract import device_salt
    import hashlib

    salt = device_salt(cfg)
    files = sorted(pages_dir(cfg).glob("page_*.json.gz"))
    if not files:
        raise OrdersError("no pages fetched yet")
    frames, mapping = [], None
    for f in files:
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            rows = json.load(fh)
        if not rows:
            continue
        df = pd.DataFrame(rows)
        if mapping is None:
            mapping = {col: next((k for k in cands if k in df.columns), None) for col, cands in FIELDS.items()}
            missing = [c for c in REQUIRED if mapping[c] is None]
            if missing:
                raise OrdersError(f"cannot map {missing}; payload keys: {sorted(df.columns)}")
        keep = pd.DataFrame({col: df[key] for col, key in mapping.items() if key})
        if "vehicle" in keep:
            keep["vehicle"] = [hashlib.sha256(f"{salt}:{v}".encode()).hexdigest()[:16] for v in keep["vehicle"].astype(str)]
        frames.append(keep)
    out = pd.concat(frames, ignore_index=True)
    out["pickup_time"] = _parse_time(out["pickup_time"])
    if "dropoff_time" in out:
        out["dropoff_time"] = _parse_time(out["dropoff_time"])
    for c in ("pickup_lon", "pickup_lat"):
        out[c] = pd.to_numeric(out[c], errors="coerce")
    for c in ("district", "settlement"):
        if c in out:
            out[c] = out[c].astype("string")
    path = cfg.path_for("interim") / "orders.parquet"
    out.to_parquet(path, index=False)
    print(f"[orders] extracted {len(out):,} rows from {len(files):,} pages -> {path}")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m jinanflow.ingest.jinan_orders")
    ap.add_argument("cmd", choices=["probe", "fetch", "extract"])
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--max-pages", type=int)
    ap.add_argument("--config", default=None)
    a = ap.parse_args(argv)
    cfg = load_config(a.config or DEFAULT_CONFIG)
    if a.cmd == "probe":
        probe(cfg)
    elif a.cmd == "fetch":
        fetch(cfg, a.workers, a.max_pages)
    else:
        extract(cfg)
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
