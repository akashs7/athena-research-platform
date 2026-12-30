# Captured news study

## Full-article study

The validator supports operator-approved HTTPS RSS 2.0 feeds whose
`content:encoded` field contains the complete publisher article. Collection is
off by default. Only configure sources that permit storage and analysis.
The integration never follows article links. Google News descriptions stay
with the existing headline snapshots and never qualify as full text.

To enable later, set the following in the server's `worker/.env` with approved
publisher names and URLs, then recreate the validation service. This is an
example only. Leave the variable unset to disable collection.

```dotenv
ATHENA_ARTICLE_FEEDS='{"Example":"https://example.org/full-text.rss"}'
```

Migration `0005` adds `article_versions` to the market database. The collector
also creates the table on first use. It checks feeds every ten minutes from
ten minutes before open through continuous trading. It selects NIFTY titles
published in the last 24 hours and stores the article URL, publication and
retrieval times, cleaned text, summary, hashes and inference times. Changed
versions append new rows. Headline-only and summary-only items are archived
separately from successful body scores. Publisher errors leave the existing
headline pipeline running.

Run from the deployed worker directory with completed session dates, or run
the module locally with a read-only `DATABASE_URL`. Include earlier training
dates as well as the sessions being evaluated.

```sh
docker compose exec -T validation python -m research.article_study 2026-12-30 2026-12-31
```

### Reading the report

- The latest visible version of each story is eligible only after retrieval,
  both scores and the archive observation. Exact duplicate bodies count once.
  FinBERT scores every paragraph in token windows. The body score is the
  token-weighted mean. Within a 24-hour window, stories use a 12-hour decay
  constant. The paired headline baseline uses only titles with usable bodies,
  so its universe can differ from the production Google News signal.
- Compare headline, content, their average and content minus headline at the
  same minutes. The report includes coverage, publisher counts, opposite
  signs, abstentions and directional accuracy. Paired gain is measured in
  percentage points when both scores call direction. Forecasts use complete
  60-, 90- and 120-minute windows inside one session. Adjacent forecasts
  overlap and are correlated.
- Only real Groww observations confirmed by INDmoney enter replay. The
  independent request duration and receipt skew must each be at most 1.5
  seconds. Confirmation must already exist at the replay clock. The index
  tolerance is 5 basis points. Each bid and ask must independently match
  within the larger of two ticks or 50 basis points. Missing or divergent
  prices cannot fill orders. This checks price agreement, not independent
  validation of order sizes or exchange timestamps.
- All strategies use the same paper execution policy, in-memory ledger and
  fees. Unresolved positions suppress net P&L and drawdown. No usable
  observations yield a reason instead of a fabricated performance result.
- The candidate fits ridge regression to 90-minute direction with an
  unpenalized intercept and penalty 1. It requires both directions, 30
  labels and five earlier sessions. Only features with 30 finite values and
  nonzero variation enter the fit. Missing values contribute zero after
  standardization. The report shows mean absolute contributions and the
  accuracy change when omitting each term without retraining. Check call
  counts because omissions may change abstentions. The candidate is
  research-only and never updates the production weight registry.

Before considering a model change, require positive paired improvements at
both 60 and 120 minutes on later sessions, positive incremental net P&L after
fees, and no increase in drawdown. Inspect missing coverage, publisher
concentration and individual sessions. Inconclusive evidence leaves the
headline model in place.

## Original VADER and headline FinBERT comparison

Run this outside the recorder, worker and dashboard. The study reads the
market database, keeps inference local and simulates orders in memory.
The December 30 archive had 1,324 headline observations but no original
titles. The new collector needs deployment before it can supply paired data.

## Running the study

From the repository root in PowerShell, use a separate Python 3.12 environment.
Set `DATABASE_URL` in the process environment to a read-only market connection.
Use one or more completed dates in the session calendar.

```powershell
python -m venv data/study-env
data/study-env/Scripts/python.exe -m pip install -r requirements-finbert.txt
data/study-env/Scripts/python.exe -m scripts.compare_sentiment 2026-12-30
```

The example date exercises the empty-data case. Replace it with captured dates
for measurements. Set `--threshold 0.10` for a separate exploratory run.
Keep the default 0.60 as the primary comparison. Output is a JSON report
with per-observation scores keyed by exact-text SHA-256, individual forecast
windows, session exclusions and pooled results. Use a private output location.

The first scored title loads [ProsusAI/finbert](https://huggingface.co/ProsusAI/finbert)
at the revision pinned in `research/finbert.py`. The model card lists
CC BY-NC-SA 4.0. The loader accepts an already downloaded safetensors
snapshot under `data/finbert/<revision>/` or uses the Hugging Face cache.
No title is sent to an inference API.

## How to interpret results

- The archived VADER compound score and FinBERT positive probability minus
  negative probability use identical RSS title text, including publisher
  suffixes. Missing titles are excluded from both arms. FinBERT scores each
  distinct text once per run. Repeated observations keep their actual capture
  times. Title agreement weights unique texts equally.
- Both arms use the Lab's 24-hour publication window, 12-hour decay constant,
  and 20-minute snapshot expiry. Capture time determines availability.
  This retrospective study assumes inference is ready at the decision minute.
- For each fresh snapshot take its first available decision minute. Compare
  aggregate sentiment with the index move 60 and 120 minutes later. Require
  every minute of the window to pass index checks in the same session.
  A missing first point drops that forecast. Reused snapshots add no forecasts.
  Flat moves are counted separately. Scores inside (-0.05, 0.05) abstain.
  Hit rates use each model's directional calls. Paired rates require both
  models to call direction. Overlapping windows are correlated.
- The offline study explicitly selects the technical-only Weighted v1 control
  even on days with live FinBERT. Compare it with the same baseline plus each news score
  at 1/12 before tanh. The same Lab replay supplies quotes, spreads, fees,
  stops and holding periods. Report trades, wins, fees, net and change from
  baseline in paise, with drawdown per session. Zero trades yield zero net.
  Withhold strategy totals for sessions with no eligible minutes, missing
  index prices after the opening minute, unresolved positions, or missing
  sentiment on baseline scoring minutes. Check the included session count.
- No model has established a market advantage. Compare independent sessions
  before changing weights. A diagnostic on synthetic text found that VADER
  assigns “NIFTY” alone +0.4019. Evaluate an index-name-neutralized VADER
  control separately if investigating lexical bias. Preserve the originals.
