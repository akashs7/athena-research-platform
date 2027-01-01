"""Prepare an immutable NIFTY 50 roster before open or from dated evidence."""
import argparse
import csv
from datetime import datetime
from hashlib import sha256
import io
import json
from pathlib import Path
import re

import requests

from research.replay import IST, UTC, session_bounds

CURRENT = "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv"
NSE_CURRENT = "https://archives.nseindia.com/content/indices/ind_nifty50list.csv"


def fetch_current(start):
    for url in (CURRENT, NSE_CURRENT):
        now = datetime.now(UTC)
        if now >= start or now.astimezone(IST).date() != start.astimezone(IST).date():
            raise ValueError("Current roster fetch requires today's pre-open window")
        try:
            response = requests.get(url, timeout=12, allow_redirects=False)
        except requests.exceptions.SSLError:
            raise
        except (requests.Timeout, requests.ConnectionError):
            if url == CURRENT:
                continue
            raise
        if url == CURRENT and 500 <= response.status_code < 600:
            continue
        if response.status_code != 200:
            raise ValueError(f"Official roster HTTP {response.status_code}")
        raw = response.content
        received = datetime.now(UTC)
        if received >= start:
            raise ValueError("Roster arrived after pre-open window")
        return url, raw, received


def read_roster(raw, start):
    roster = json.loads(raw)
    available = datetime.fromisoformat(roster["available_at"])
    day = start.astimezone(IST).date()
    if (roster["session"] != str(day) or not roster["source"].strip()
            or available.utcoffset() is None or available > min(start, datetime.now(UTC))):
        raise ValueError("Expected a sourced NIFTY 50 roster known by session open")
    members = {}
    isins = set()
    weights = []
    for item in roster["members"]:
        symbol, isin = item["symbol"], item["isin"]
        if (not re.fullmatch(r"[A-Z0-9&.-]+", symbol) or not re.fullmatch(r"IN[A-Z0-9]{9}[0-9]", isin)
                or symbol in members or isin in isins):
            raise ValueError("Invalid or repeated constituent")
        isins.add(isin)
        weight = item.get("weight_pct")
        if weight is not None:
            if type(weight) not in (int, float) or not 0 < weight <= 100:
                raise ValueError("Invalid constituent weight")
            weights.append(weight)
        members[symbol] = dict(isin=isin, weight_pct=weight)
    if len(members) != 50:
        raise ValueError("Expected exactly 50 NIFTY members")
    # Published percentages may be rounded to two decimals per member.
    weighted = len(weights) == 50
    if sum(weights) > 100.25 or (weighted and sum(weights) < 99.75):
        raise ValueError("Inconsistent weight percentages")
    meta = dict(session=str(day), source=roster["source"], available_at=available.isoformat(),
                weighted=weighted, roster_digest=sha256(raw).hexdigest())
    return meta, members


def csv_rows(raw, required):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    fields = reader.fieldnames or []
    if len(set(fields)) != len(fields) or not required.issubset(fields):
        raise ValueError("Unexpected roster or weights CSV header")
    for row in reader:
        if None in row or any(row[field] is None for field in required):
            raise ValueError("Malformed CSV row")
        yield {field: row[field].strip() for field in required}


def publication(row, day):
    stamp = datetime.fromisoformat(row["available_at"])
    if row["session"] != day or stamp.utcoffset() is None:
        raise ValueError("Expected session-specific evidence with an offset")
    return stamp.astimezone(UTC)


def prepare(start, output, *, archive=None, weights=None):
    day = start.astimezone(IST).date().isoformat()
    target = output / f"nifty50-{day}.json"
    if target.exists():
        raise FileExistsError(target)
    dates = []
    fields = {"Symbol", "Series", "ISIN Code"}
    if archive is None:
        source, raw, received = fetch_current(start)
        dates.append(received)
    else:
        raw = archive.read_bytes()
        source = archive.name
        fields.update(("session", "available_at"))
    source += " sha256:" + sha256(raw).hexdigest()
    members = {}
    for row in csv_rows(raw, fields):
        symbol = row["Symbol"]
        if symbol in members or row["Series"] != "EQ":
            raise ValueError("Duplicate or non-EQ constituent")
        if archive is not None:
            dates.append(publication(row, day))
        members[symbol] = dict(symbol=symbol, isin=row["ISIN Code"])
    if len(members) != 50:
        raise ValueError("Expected exactly 50 NIFTY members")
    if weights is not None:
        evidence = weights.read_bytes()
        source += f"; {weights.name} sha256:" + sha256(evidence).hexdigest()
        seen = set()
        for row in csv_rows(evidence, {"Symbol", "ISIN Code", "session", "available_at", "weight_pct"}):
            symbol = row["Symbol"]
            if symbol in seen or symbol not in members or members[symbol]["isin"] != row["ISIN Code"]:
                raise ValueError("Duplicate or unmatched weight")
            seen.add(symbol)
            dates.append(publication(row, day))
            if row["weight_pct"]:
                members[symbol]["weight_pct"] = float(row["weight_pct"])
        if not seen:
            raise ValueError("Empty weights file")
    roster = dict(session=day, available_at=max(dates).isoformat(), source=source,
                  members=[members[s] for s in sorted(members)])
    encoded = json.dumps(roster, sort_keys=True, allow_nan=False, indent=2).encode()
    meta, _ = read_roster(encoded, start)
    output.mkdir(parents=True, exist_ok=True)
    if archive is None:
        with target.with_suffix(".csv").open("xb") as original:
            original.write(raw)
    with target.open("xb") as file:
        file.write(encoded)
    return meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("day")
    parser.add_argument("output", type=Path)
    parser.add_argument("--calendar", type=Path, default=Path("config/sessions.json"))
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--weights", type=Path)
    args = parser.parse_args()
    calendar = json.loads(args.calendar.read_text())
    if args.day not in calendar:
        parser.error("Expected an approved trading session")
    start, _ = session_bounds(args.day, calendar)
    print(json.dumps(prepare(start, args.output, archive=args.archive, weights=args.weights)))


if __name__ == "__main__":
    main()
