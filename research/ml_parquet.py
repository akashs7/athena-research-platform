"""Package ordered JSON session packets as an immutable local Parquet dataset."""
import argparse
from collections import Counter
from datetime import date, datetime, timezone
from hashlib import file_digest, sha256
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from research.ml_dataset import HORIZONS, VERSION

STAMP = pa.timestamp("us", tz="UTC")
TEXT, FLOAT, INTEGER = pa.string(), pa.float64(), pa.int64()


def schemas(features):
    rows = dict(day=TEXT, at=STAMP, grade=TEXT, spot=FLOAT, spot_received=STAMP, spot_event=STAMP,
                bars=INTEGER, baseline_score=FLOAT, feature_exclusion=TEXT, finbert_at=STAMP,
                finbert_revision=TEXT, verified_pair_ready=pa.bool_())
    rows.update({name:FLOAT for name in features})
    for h in HORIZONS:
        rows.update({f"return_{h}":FLOAT, f"direction_{h}":pa.int8(),
                     f"matures_{h}":STAMP, f"exclude_{h}":TEXT, f"eligible_{h}":pa.bool_()})
    quotes = dict(day=TEXT, at=STAMP, symbol=TEXT, contract=TEXT, event=STAMP, groww_at=STAMP,
                  indmoney_at=STAMP, lot=INTEGER, tick_paise=INTEGER, bid_paise=INTEGER,
                  ask_paise=INTEGER, bid_size=INTEGER, ask_size=INTEGER)
    return {"rows":pa.schema(rows), "quotes":pa.schema(quotes)}


def table(records, schema, day):
    stamps = [f.name for f in schema if f.type == STAMP]
    for row in records:
        if row["day"] != day or row.keys() != set(schema.names):
            raise ValueError("Unexpected session or columns")
        for name in stamps:
            value = row[name]
            if value is None:
                continue
            if isinstance(value, str):
                value = datetime.fromisoformat(value)
            if value.utcoffset() is None:
                raise ValueError("Timestamp must include its offset")
            row[name] = value.astimezone(timezone.utc)
        if "spot_received" in row:
            event, seen, at = row["spot_event"], row["spot_received"], row["at"]
            if (event is None) != (seen is None) or (row["spot"] is not None and seen is None):
                raise ValueError("Incomplete spot timestamps")
            if seen is not None and not event <= seen <= at:
                raise ValueError("Spot unavailable at decision")
            if row["finbert_at"] is not None and row["finbert_at"] > at:
                raise ValueError("Sentiment unavailable at decision")
        if "groww_at" in row:
            if any(row[k] is None for k in ("event","groww_at","indmoney_at","at")) or not (
                    row["event"] <= row["groww_at"] <= row["at"] and row["indmoney_at"] <= row["at"]):
                raise ValueError("Verified quote unavailable at decision")
        if any(isinstance(x, float) and not math.isfinite(x) for x in row.values()):
            raise ValueError("Non-finite values")
    return pa.Table.from_pylist(records, schema=schema)


def write(packets, output):
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest = dict(version=VERSION, source="groww", simulated=False, clock="minute UTC",
                    horizons=list(HORIZONS), sessions=[], files={})
    with TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp)/"dataset"
        root.mkdir()
        previous = ""
        for packet in packets:
            day = packet["day"]
            if date.fromisoformat(day).isoformat() != day or day <= previous:
                raise ValueError("Expected unique chronological dates")
            previous = day
            for key in ("version", "feature_version", "features"):
                if manifest.setdefault(key, packet[key]) != packet[key]:
                    raise ValueError("Inconsistent dataset schema")
            info = {k:packet[k] for k in ("day","quality","gap_minutes","complete_windows")}
            info["feature_exclusions"] = dict(Counter(r["feature_exclusion"] for r in packet["rows"]
                                                       if r["feature_exclusion"]))
            info["indicator_counts"] = {name:sum(r[name] is not None for r in packet["rows"])
                                        for name in packet["features"]}
            info["review_only"] = info["quality"]["grade"] in ("C", "D")
            info["technical_windows"] = {str(h):sum(r["bars"] >= 50 and r[f"return_{h}"] is not None
                                               for r in packet["rows"]) for h in HORIZONS}
            info["training_windows"] = {str(h):sum(r[f"eligible_{h}"] for r in packet["rows"])
                                        for h in HORIZONS}
            for kind, schema in schemas(packet["features"]).items():
                records = packet[kind]
                info[kind] = len(records)
                path = root/f"{day}.{kind}.parquet"
                pq.write_table(table(records, schema, day), path, compression="zstd")
                with path.open("rb") as file:
                    manifest["files"][path.name] = file_digest(file, "sha256").hexdigest()
            manifest["sessions"].append(info)
        if not previous:
            raise ValueError("No sessions supplied")
        manifest["dataset_id"] = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        (root/"manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding="utf8")
        root.rename(output)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(write((json.loads(line) for line in sys.stdin), args.output)["dataset_id"])
