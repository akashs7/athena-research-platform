# Captured news study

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
