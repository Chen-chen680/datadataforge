"""S5 features: group-prefixed feature table; decision time t, target pickups[t+1]."""

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name='features',
    summary='Build g0/wfc/wobs/aq/geo/hol/ref_* features with availability lags',
    tasks=('T15',),
    inputs=('data/processed/jinanflow_panel_v<version>.parquet (or --from-panel)',),
    outputs=('data/features/<config_hash>.parquet',),
)


def run(ctx: RunContext) -> None:
    raise NotImplementedError('T15: feature builder + leakage/availability tests')
