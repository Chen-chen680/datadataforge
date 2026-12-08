"""S7 evaluate: metrics, slices, bootstrap, interpretation, robustness, scale sensitivity, cases."""

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name='evaluate',
    summary='Overall + per-slice metrics, bootstrap CIs, grouped SHAP, outage test, scale, cases',
    tasks=('T20', 'T21', 'T22', 'T23'),
    inputs=('data/runs/**',),
    outputs=('reports/tables/*', 'reports/figures/*'),
)


def run(ctx: RunContext) -> None:
    raise NotImplementedError('T20-T23: evaluation')
