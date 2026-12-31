"""Persist derived history only. No raw broker messages or recorded execution data."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from research.historical_dataset import FEATURES, INDEX, VERSION
from research.ml_dataset import HORIZONS
from research.ml_parquet import STAMP, table


def write(packets, output):
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fields = dict(day=pa.string(), at=STAMP, bars=pa.int64())
    fields.update({k:pa.float64() for k in FEATURES})
    for h in HORIZONS:
        fields.update({f"return_{h}":pa.float64(), f"direction_{h}":pa.int8(),
                       f"matures_{h}":STAMP, f"exclude_{h}":pa.string(), f"eligible_{h}":pa.bool_()})
    schema = pa.schema(fields)
    manifest = dict(version=VERSION, source="indmoney", kind="historical_candles",
                    clock="bar close UTC", features=FEATURES, horizons=list(HORIZONS), sessions=[])
    with TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp)/"dataset"
        root.mkdir()
        seen = set()
        for item in packets:
            instrument, day = item["instrument"], item["day"]
            key = instrument,day
            if item["version"] != VERSION or key in seen:
                raise ValueError("Duplicate or incompatible session")
            seen.add(key)
            rows = item["rows"]
            if not rows or len(rows) != item["audit"]["count"]:
                raise ValueError("Unexpected session length")
            data = table(rows,schema,day)
            path = root/f"session-{len(seen):04}.parquet"
            pq.write_table(data,path,compression="zstd")
            counts = {str(h):sum(row[f"eligible_{h}"] for row in rows) for h in HORIZONS}
            if any(counts.values()) and (instrument != INDEX or not item["audit"]["eligible"]):
                raise ValueError("Invalid technical training eligibility")
            info = {k:item[k] for k in ("instrument","day","fetched_at","audit","digest")}
            info.update(file=path.name,sha256=sha256(path.read_bytes()).hexdigest(),training_windows=counts)
            manifest["sessions"].append(info)
        if not seen:
            raise ValueError("No archive sessions")
        manifest["dataset_id"] = sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
        (root/"manifest.json").write_text(json.dumps(manifest,indent=2,allow_nan=False),encoding="utf8")
        root.rename(output)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    print(write((json.loads(line) for line in sys.stdin),args.output)["dataset_id"])
