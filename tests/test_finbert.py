from copy import deepcopy
from unittest.mock import Mock
import math

import pytest

from sqlalchemy import update
from sqlalchemy.orm import Session

from data_platform.storage.models import IndexSample, InstrumentVersion, QuoteSample
from monitor import lab
from research.context import Context
from research.finbert import FinBERT, enrich, paired
from research.replay import MINUTE, session_bounds
from scripts.compare_sentiment import accuracy, forward, study, summarize

DAY = lab.DEMO
SCHEDULE = {DAY:["09:15","11:20"]}
START, END = session_bounds(DAY, SCHEDULE)


def snapshot(offset=0):
    at = (START + offset*MINUTE).isoformat()
    return dict(observed=at, markets={}, news=[dict(title="NIFTY Falls", score=-.8, published=at)])


def test_live_inference_failure_retains_vader_and_expires_prior_score():
    good, failed = snapshot(), snapshot(10)
    good["errors"], failed["errors"] = [], []
    model = FinBERT()
    model.cache["NIFTY Falls"] = .7
    enrich(good, model)
    broken = Mock()
    broken.score.side_effect = RuntimeError("private")
    enrich(failed, broken)
    assert failed["news"][0]["score"] == -.8 and "private" not in str(failed)
    assert failed["finbert"]["status"] == "error"
    ctx = Context([good, failed])
    assert ctx.finbert_at(START-MINUTE) is None
    assert ctx.finbert_at(START+20*MINUTE)["scaled"] == pytest.approx(.7)
    assert ctx.finbert_at(START+21*MINUTE) is None
    assert Context([failed]).finbert_at(START+10*MINUTE) is None
    assert Context([good, snapshot(10)]).finbert_at(START+10*MINUTE) is None


def test_vader_experiment_replaces_news_once():
    signal = dict(contributions={"ema_cross":.1, "news_sentiment":.06})
    context = dict(news_sentiment=dict(scaled=-.60))
    assert lab.rescore(signal, 0, {"news_sentiment":0}, context) == pytest.approx(math.tanh(.16))
    assert lab.rescore(signal, 0, {"news_sentiment":1}, context) == pytest.approx(math.tanh(.05))


def test_pairing_exact_text_and_no_hash_reconstruction():
    rows = [snapshot(), snapshot(10)]
    rows[0]["news"].append(dict(id="legacy", published=START.isoformat(), score=0))
    before = deepcopy(rows)
    model = FinBERT()
    model.cache["NIFTY Falls"] = .6
    v, f, pairs = paired(rows, model)
    assert rows == before and len(pairs) == 2
    assert [x["score"] for x in v[0]["news"]] == [-.8]
    assert f[0]["news"][0]["score"] == .6
    assert pairs[0]["text_sha256"] == pairs[1]["text_sha256"]
    assert Context(f).at(START-MINUTE) == {}
    assert summarize([dict(observations=pairs, outcomes=[], strategy=None)])["label_agreement"] == 0


def test_forward_once_per_snapshot_and_skip_gaps():
    timeline = [dict(at=(START+i*MINUTE).isoformat(), spot=25000+i, failed=[]) for i in range(121)]
    contexts = dict(VADER=Context([snapshot()]), FinBERT=Context([snapshot()]))
    outcomes = forward(timeline, contexts)
    assert [x["minutes"] for x in outcomes] == [60, 120]
    assert accuracy(outcomes)[60]["VADER"]["paired_hit_rate"] == 0
    outcomes[0]["scores"]["FinBERT"] = .01
    assert accuracy(outcomes)[60]["VADER"]["paired_hit_rate"] is None
    assert accuracy(outcomes)[60]["FinBERT"]["abstained"] == 1
    timeline[65]["failed"] = ["Index cadence"]
    assert len(forward(timeline, contexts)) == 1
    timeline[30]["spot"] = None
    assert not forward(timeline, contexts)


def test_empty_archive_no_inference():
    scorer = Mock()
    result = study(None, DAY, SCHEDULE, [dict(snapshot(), news=[])], scorer, .60)
    scorer.score.assert_not_called()
    assert result["strategy"] is None and summarize([result])["strategy_totals"] is None


def test_study_uses_same_books_and_suppresses_incomplete_results():
    # Isolated fixture copied to the recorded-source path, never a real market DB.
    db = lab.demo_market(START, END)
    with db.begin() as conn:
        conn.execute(update(IndexSample).values(source="groww", simulated=False))
        conn.execute(update(InstrumentVersion).values(source="groww"))
        conn.execute(update(QuoteSample).values(simulated=False))
    scorer = FinBERT()
    scorer.cache["NIFTY Falls"] = .8
    rows = [snapshot(i) for i in range(0,125,10)]
    with Session(db) as session:
        result = study(session, DAY, SCHEDULE, rows, scorer, .10)
        assert result["status"] == "evaluated"
        assert set(result["strategy"]) == {"Weighted v1","VADER","FinBERT"}
        assert result["strategy"]["VADER"] != result["strategy"]["FinBERT"]
        assert result["outcomes"] and summarize([result])["unique_titles"] == 1
        partial = study(session, DAY, SCHEDULE, rows[:1], scorer, .10)
        assert partial["strategy"] is None and partial["missing_minutes"]["FinBERT"] > 0
