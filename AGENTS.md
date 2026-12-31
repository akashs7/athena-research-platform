# Working on Athena

Athena records NIFTY prices and option books, replays sessions and simulates
intraday long-option trades. The goal is to test whether a signal has value
after costs. **The paper worker has no live order path.** A successful replay
does not establish profitability or authorize trading.

## Start here

1. Check `git status --short --branch`. Preserve unrelated changes. Use a
   feature branch and a pull request into `main`, never a direct push to `main`.
2. Read [DECISIONS.md](DECISIONS.md) for constraints and their rationale.
   Check the latest dated [status report](docs/STATUS.md) for evidence and
   blockers. A checked-in revision is not proof of what is deployed.
3. Use the [delivery plan](docs/DELIVERY_PLAN.md#first-15-items) for work order
   and the [roadmap](docs/DEVELOPMENT_ROADMAP.md) for `ATH-###` scope. Planned
   capabilities are not necessarily implemented. Check the relevant code and
   tests before changing behavior.

## Where to work

| Task | Starting points |
|---|---|
| Capture, features and storage | [data_platform/](data_platform/), [migrations/](migrations/), [historical data rules](docs/HISTORICAL_DATA.md) |
| Offline model comparison | [technical_study.py](research/technical_study.py), [study protocol](docs/TECHNICAL_STUDY.md), [dataset and units](docs/ML_DATASET.md) |
| Intraday range and touch forecasts | [range_study.py](research/range_study.py), [V3 archive](docs/HISTORICAL_DATA.md#derived-parquet-export), [output fields](docs/TECHNICAL_STUDY.md#range-forecasts) |
| Paper signals and simulated fills | [signal_model.py](research/signal_model.py), [decision.py](paper/decision.py), [broker.py](paper/broker.py), [replay.py](paper/replay.py) |
| Private monitor and operations | [monitor/](monitor/), [operator guide](docs/OPERATIONS.md), [deployment guide](docs/DEPLOY.md). [Streamlit](dashboard/app.py) is for diagnostics. |

## Guardrails

- Keep credentials, `.env`, local databases and raw market exports out of
  commits, logs and handoffs. Use fixtures or a disposable database for tests.
- Do not run [retrain_model.py](scripts/retrain_model.py) for offline comparisons:
  it publishes a snapshot the worker can select. Use a fresh research output
  directory. Do not deploy, change paper controls or promote weights as a side
  effect of research.
- Preserve event and observation times. Use only inputs available at the
  decision and labels mature at the training cutoff. Test that adding future
  rows cannot change earlier decisions. Do not fill a feed gap with later data.
- Keep the final holdout out of exploratory work. Report missing coverage,
  abstentions and unresolved exits rather than silently dropping them.

## Check and hand off

From the repository root, use a Python 3.12 virtual environment with
[requirements-test.txt](requirements-test.txt). Run the smallest relevant
test first, for example `python -m pytest -q tests/test_research_technical.py`.
The [workflow](.github/workflows/deploy.yml) includes these local checks:

```sh
python -m pytest -q
node tests/session_metrics.cjs
bash -n infra/rollout.sh
```

For documentation, check changed links and `git diff --check`. In the handoff,
state the task ID if applicable, what changed, checks run or skipped, remaining
blockers and the next concrete step. Put dated operational evidence in
[STATUS.md](docs/STATUS.md) and durable changes of direction in
[DECISIONS.md](DECISIONS.md). Do not copy private chat history into either file.
