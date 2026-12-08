"""S8 report: render tables, figures, field dictionary and alignment matrix for the reports."""

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name='report',
    summary='Render tables/figures and auto-generated parts of the data description',
    tasks=('T18', 'T24'),
    inputs=('reports/tables/*', 'provenance/*', 'configs/*'),
    outputs=('reports/*.md', 'reports/figures/*'),
)


def run(ctx: RunContext) -> None:
    raise NotImplementedError('T18/T24: report rendering')
