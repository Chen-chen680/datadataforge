"""S1 ingest: pull raw sources into data/raw and register them in provenance/files.yaml."""

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name='ingest',
    summary='Pull raw sources (Jinan portal, Open-Meteo, OSM, holidays) into data/raw',
    tasks=('T05', 'T06', 'T07', 'T08', 'T09'),
    inputs=('provenance/sources.yaml', 'portal exports / network'),
    outputs=('data/raw/<source_id>/**', 'provenance/files.yaml'),
)


def run(ctx: RunContext) -> None:
    raise NotImplementedError('T05-T09: ingest Tier A GPS, Open-Meteo, AQ, OSM + bus stops, holiday table')
