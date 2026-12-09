"""Jinan main study, ingest stage: every unconditionally open / public source.

The target (网约车交易订单信息, 有条件开放) is fetched separately with approved credentials:
    python -m jinanflow.ingest.jinan_orders fetch && python -m jinanflow.ingest.jinan_orders extract
"""

from __future__ import annotations

import datetime as dt
import gzip
import json

from jinanflow.config import Config
from jinanflow.ingest import openmeteo
from jinanflow.ingest.http import download, fetch_bytes
from jinanflow.provenance import load_sources, register

SHANGHAI = dt.timezone(dt.timedelta(hours=8))


def _now() -> str:
    return dt.datetime.now(SHANGHAI).isoformat(timespec="seconds")


def fetch_meteostat(cfg: Config) -> None:
    sid = cfg["wobs"]["station"]
    dest_dir = cfg.path_for("raw") / f"meteostat_{sid}"
    url = f"https://bulk.meteostat.net/v2/hourly/{sid}.csv.gz"
    path = download(url, dest_dir / f"{sid}.csv.gz", skip_existing=True)
    register(cfg, path, f"meteostat_{sid}", url=url, version="bulk hourly v2", retrieved_at=_now())
    meta_url = "https://bulk.meteostat.net/v2/stations/lite.json.gz"
    stations = json.loads(gzip.decompress(fetch_bytes(meta_url)))
    st = next(s for s in stations if s["id"] == sid)
    meta = {"id": sid, "name": st["name"].get("en"), "wmo": st["identifiers"].get("wmo"),
            "lat": st["location"]["latitude"], "lon": st["location"]["longitude"],
            "elevation_m": st["location"]["elevation"], "source": meta_url}
    out = dest_dir / "station.json"
    out.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    register(cfg, out, f"meteostat_{sid}", url=meta_url, version="stations lite v2", retrieved_at=_now())
    print(f"[ingest] meteostat {sid}: {meta}")


def fetch_osm(cfg: Config) -> None:
    """Dated Shandong extract (61 MB): facilities, administrative areas and road centre lines."""
    source_id = "osm_shandong_20250101"
    url = load_sources(cfg)[source_id]["url"]
    name = url.rsplit("/", 1)[-1]
    path = download(url, cfg.path_for("raw") / source_id / name, skip_existing=True)
    register(cfg, path, source_id, url=url, version=name, retrieved_at=_now())
    print(f"[ingest] osm: {path.name} ({path.stat().st_size / 1e6:.0f} MB)")


def run(cfg: Config) -> None:
    fetch_meteostat(cfg)
    for variant in ("fc_d1", "oracle"):
        path = openmeteo.fetch(cfg, variant)
        print(f"[ingest] open-meteo {variant}: {path.name}")
    fetch_osm(cfg)
    print("[ingest] portal files (AQ, bus stops) are fetched with jinanflow.ingest.jinan_portal;"
          " the order target needs approved credentials (jinanflow.ingest.jinan_orders)")
