"""S1 ingest: pull raw sources into data/raw and register them in provenance/files.yaml."""

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="ingest",
    summary="Download raw sources (TLC, taxi zones, IEM ASOS, AirNow, OSM, Open-Meteo) into data/raw",
    tasks=("T05", "T06", "T07", "T08", "T09"),
    inputs=("provenance/sources.yaml", "network"),
    outputs=("data/raw/<source_id>/**", "provenance/files.yaml"),
)


def run(ctx: RunContext) -> None:
    city = ctx.cfg["study"]["city"]
    if city != "nyc":
        raise NotImplementedError(f"ingest for city {city!r}; Jinan files: python -m jinanflow.ingest.jinan_portal")
    from jinanflow.ingest import nyc

    nyc.run(ctx.cfg)
