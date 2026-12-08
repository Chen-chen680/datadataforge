"""S3 align: H3 grid and the complete cell x hour fused panel (deliverable 1)."""

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name='align',
    summary='Build H3 cells and the complete cell x hour fused panel',
    tasks=('T13',),
    inputs=('data/interim/*',),
    outputs=('data/processed/cells.parquet', 'data/processed/jinanflow_panel_v<version>.parquet'),
)


def run(ctx: RunContext) -> None:
    raise NotImplementedError('T13: grid + panel with status flags')
