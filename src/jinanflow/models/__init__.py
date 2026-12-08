"""S6 train: naive baselines and LightGBM per experiment x seed (x fold)."""

from jinanflow.context import RunContext, StageInfo

STAGE = StageInfo(
    name='train',
    summary='Train baselines and LightGBM for every experiment under one frozen config',
    tasks=('T16', 'T17', 'T19'),
    inputs=('data/features/<config_hash>.parquet', 'configs/experiments.yaml'),
    outputs=('data/runs/<experiment>/<seed>/{model.txt,pred.parquet}',),
)


def run(ctx: RunContext) -> None:
    raise NotImplementedError('T16/T17: baselines, LightGBM, experiment runner')
