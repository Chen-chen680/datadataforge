"""S2 clean: per-source cleaning, unit/code harmonisation and CRS conversion to WGS-84."""

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name='clean',
    summary='Clean each source; derive pickups from GPS state transitions',
    tasks=('T10', 'T11', 'T12'),
    inputs=('data/raw/**', 'configs/semantic_map.yaml'),
    outputs=('data/interim/pickup_events (private)', 'gps_hourly_status', 'aq_station_hour', 'stations', 'wx_point_hour', 'facilities'),
)


def run(ctx: RunContext) -> None:
    raise NotImplementedError('T10-T12: CRS detection, pickup extraction, AQ cleaning, facility classification')
