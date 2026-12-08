"""S4 qc: quality checks with actual numbers (rule 一.6)."""

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name='qc',
    summary='Quality report: gaps, spatial match, time alignment, missing values, leakage, target validity',
    tasks=('T14',),
    inputs=('data/interim/*', 'data/processed/*'),
    outputs=('reports/qc_report.md', 'reports/qc_metrics.json'),
)


def run(ctx: RunContext) -> None:
    raise NotImplementedError('T14: QC report')
