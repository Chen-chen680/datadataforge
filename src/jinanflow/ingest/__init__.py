"""S1 ingest: pull raw sources into data/raw and register them in provenance/files.yaml."""

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name="ingest",
    summary="Download raw sources (Open-Meteo, Meteostat, portal files, OSM) into data/raw",
    tasks=("T05", "T06", "T07", "T08", "T09"),
    inputs=("provenance/sources.yaml", "network"),
    outputs=("data/raw/<source_id>/**", "provenance/files.yaml"),
)


def run(ctx: RunContext) -> None:
    city = ctx.cfg["study"]["city"]
    if city == "jinan":
        from jinanflow.ingest import jinan

        jinan.run(ctx.cfg)
    elif city == "nyc":
        from jinanflow.ingest import nyc

        nyc.run(ctx.cfg)
    else:
        raise NotImplementedError(f"ingest for city {city!r}")
