"""Completed-session depth diagnostics. No event is used for a trading decision."""
import json
from decimal import InvalidOperation
from heapq import merge

from google.protobuf.message import DecodeError
from growwapi.groww.proto.proto_parser import StocksSocketResponseProtoDto
from sqlalchemy import inspect, select

from data_platform.storage.models import DepthEvent, IndependentDepth, InstrumentVersion, QuoteSample
from paper.broker import Rules, paise
from paper.cross_broker import MAX_SKEW, paise_flags
from research.quotes import contract_key
from research.replay import MINUTE, utc


def top(bids, asks):
    def best(levels, choose):
        price, quantity = choose(levels, key=lambda x: x[0])
        if price <= 0 or quantity <= 0 or int(quantity) != quantity:
            raise ValueError
        return price, int(quantity)
    bid, bs = best(bids, max)
    ask, size = best(asks, min)
    if bid > ask:
        raise ValueError
    return bid, ask, bs, size


def decode(raw, independent):
    if independent:
        data = json.loads(raw)["data"]

        def levels(side):
            for x in data[side]:
                yield paise(x["price"]), float(str(x["quantity"]).replace(",", ""))
        return top(levels("bids"), levels("asks"))
    book = StocksSocketResponseProtoDto.FromString(raw).stocksMarketDepth
    return top(((paise(x.price), x.qty) for x in book.buyBook.values()),
               ((paise(x.price), x.qty) for x in book.sellBook.values()))


def terms_for_day(session, start, end):
    c, q = InstrumentVersion, QuoteSample
    rows = session.scalars(select(c).join(q, q.instrument_id == c.id).where(
        c.source == "groww", q.simulated.is_(False), q.observed_at >= start,
        q.observed_at < end).distinct())
    terms = {}
    for c in rows:
        key = contract_key(c.expiry, c.strike, c.side, c.lot)
        ident = c.token, c.symbol
        item = key, paise(c.tick), c.lot
        terms[ident] = item if terms.get(ident, item) == item else None
    return terms


def events(session, model, start, end):
    rows = session.scalars(select(model).where(model.received_at >= start, model.received_at < end)
        .order_by(model.received_at, model.id).execution_options(yield_per=512))
    for row in rows:
        yield utc(row.received_at), row


def event_report(session, start, end):
    """Merge two ordered cursors with bounded state. Equal receipt times are inclusive."""
    schema = inspect(session.connection())
    if not all(schema.has_table(t.__tablename__) for t in (DepthEvent, IndependentDepth)):
        return dict(state="unavailable")
    terms = terms_for_day(session, start, end)
    latest, minutes, paired = {}, set(), set()
    sides = {}
    summary = dict(groww=0, indmoney=0, invalid_groww=0, invalid_indmoney=0,
                   unknown_contract=0, invalid_pair=0, missing=0, stale=0, matched=0, bid_outside=0,
                   ask_outside=0, either_outside=0, bid_size_diff=0, ask_size_diff=0,
                   spread_diff=0, spread_gap_paise=0, liquid_agreement=0, examples=[])
    bands = {ms:dict(matched=0, outside=0) for ms in (100, 250, 500, 1000, 1500)}
    limit = Rules().spread
    streams = (events(session, t, start, end) for t in (IndependentDepth, DepthEvent))
    for seen, row in merge(*streams, key=lambda pair: pair[0]):
        independent = isinstance(row, IndependentDepth)
        name = "indmoney" if independent else "groww"
        summary[name] += 1
        if independent:
            # An unusable update invalidates the previous book immediately.
            latest.pop(row.contract, None)
        stamp = row.sent_at if independent else row.event_at
        try:
            if not stamp or not start <= utc(stamp) <= seen:
                raise ValueError
            if (seen-utc(stamp)).total_seconds() > (MAX_SKEW if independent else 10):
                raise ValueError
            book = decode(row.raw_payload, independent)
        except (DecodeError, ValueError, InvalidOperation, OverflowError, TypeError, KeyError):
            summary["invalid_"+name] += 1
            continue
        if independent:
            latest[row.contract] = seen, utc(stamp), book
            continue
        terms_row = terms.get((row.token, row.symbol))
        if not terms_row:
            summary["unknown_contract"] += 1
            continue
        key, tick, lot = terms_row
        if key not in latest:
            summary["missing"] += 1
            continue
        received, sent, other = latest[key]
        if (seen-sent).total_seconds() > MAX_SKEW:
            summary["stale"] += 1
            continue
        bid, ask, bs, size = book
        rb, ra, rbs, rs = other
        if tick <= 0 or lot <= 0 or any(p % tick for p in (bid, ask, rb, ra)):
            summary["invalid_pair"] += 1
            continue
        left, right, _ = paise_flags(bid, ask, rb, ra, tick)
        outside = left or right
        gap = abs((ask-bid)-(ra-rb))
        lag = (seen-received).total_seconds()*1000
        band = next(b for ms,b in bands.items() if lag <= ms)
        band["matched"] += 1
        band["outside"] += outside
        summary["matched"] += 1
        summary["bid_outside"] += left
        summary["ask_outside"] += right
        summary["either_outside"] += outside
        summary["bid_size_diff"] += bs != rbs
        summary["ask_size_diff"] += size != rs
        summary["spread_diff"] += gap != 0
        summary["spread_gap_paise"] += gap
        minute = seen.replace(second=0, microsecond=0)
        if not outside and max(ask-bid, ra-rb) <= limit and min(bs, size, rbs, rs) >= lot:
            summary["liquid_agreement"] += 1
            expiry, strike, side, _ = key.split("/")
            pair = sides.setdefault((minute, expiry, strike, lot), set())
            pair.add(side)
            if pair == {"CE", "PE"}:
                paired.add(minute)
        minutes.add(minute)
        if outside and len(summary["examples"]) < 20:
            summary["examples"].append(dict(contract=key, groww_at=seen.isoformat(),
                indmoney_at=received.isoformat(), groww=book, indmoney=other))
    n = summary["matched"]
    spread_sum = summary.pop("spread_gap_paise")
    expected = (end-start)//MINUTE
    summary.update(state="compared" if n else "unavailable", alignment="latest_received",
        max_age_seconds=MAX_SKEW, receipt_gap_ms=bands, matched_minutes=len(minutes),
        paired_minutes=len(paired), paired_coverage=len(paired)/expected,
        minute_coverage=len(minutes)/expected, coverage=n/max(1, summary["groww"]),
        mean_spread_gap_paise=spread_sum/n if n else None)
    return summary


def grade(local, cross, events, minimum=.95):
    """Data quality only. A grade never authorizes a worker or certifies a fill."""
    reasons = []
    if not local["index_samples"] or not local["paired_batches"]:
        return dict(grade="D", reasons=["missing_index_or_pairs"])
    for field in ("issues", "gaps_over_6s", "missing_index_ist", "missing_depth_ist",
                  "no_liquid_pair_ist", "depth_runtime_missing", "depth_pending_contracts"):
        if local[field]:
            reasons.append(field)
    if reasons:
        return dict(grade="C", reasons=reasons)
    if cross["state"] != "within_tolerance":
        reasons.append("poll_"+cross["state"])
    if not events.get("matched"):
        reasons.append("no_event_matches")
    else:
        if min(events["coverage"], events["minute_coverage"]) < minimum:
            reasons.append("low_event_coverage")
        if events["either_outside"]:
            reasons.append("event_price_differences")
        if any(events[k] for k in ("invalid_groww","invalid_indmoney","unknown_contract","invalid_pair")):
            reasons.append("invalid_events")
        if events["paired_coverage"] < minimum:
            reasons.append("low_liquid_pair_coverage")
    return dict(grade="B" if reasons else "A", reasons=reasons)
