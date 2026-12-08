"""LightGBM Tweedie; fit on train, early-stop on val, predict test clipped at 0 (T16/T17).

Hyperparameters are tuned once on G0 validation, then frozen for every experiment.
"""
