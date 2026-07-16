"""The signal-model layer: combines technical + options-derived indicators
into one weighted composite score, with weights tuned against realized
forward returns rather than hand-picked.

See `research.indicators` (extensible indicator registry),
`research.signal_model` (serving/inference), and `research.tuning`
(periodic batch retraining from live/backfilled data).
"""
