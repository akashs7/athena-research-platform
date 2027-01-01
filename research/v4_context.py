"""Package derived context alongside V3 without changing any training or holdout files."""
import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from research.historical_dataset import INDEX, VERSION
from research.ml_parquet import STAMP


def inventory(dataset, report):
    manifest = json.loads((dataset/"manifest.json").read_text(encoding="utf8"))
    digest = manifest.pop("dataset_id")
    plan = json.loads(report.read_text(encoding="utf8"))
    if (sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()!=digest
            or digest!=plan["dataset_id"] or manifest["version"]!=VERSION):
        raise ValueError("Unexpected V3 dataset")
    source = {s["day"]:s["digest"] for s in manifest["sessions"]
              if s["instrument"]==INDEX and s["audit"]["eligible"]}
    if sorted(source)!=plan["development"]+plan["reserved"] or len(plan["reserved"])!=30:
        raise ValueError("Study date split mismatch")
    return source,plan


def write(packets, dataset, report, output):
    source,plan = inventory(dataset,report)
    if output.exists():
        raise FileExistsError(output)
    fields = ["front_basis_bps","front_relative_volume_30","next_basis_bps",
              "next_relative_volume_30","vix_fraction","vix_return_10"]
    schema = pa.schema({"at":STAMP,**dict.fromkeys(fields,pa.float64())})
    result = dict(version="indmoney-context-v1",parent=plan["dataset_id"],features=fields,
                  development=plan["development"],reserved=plan["reserved"],sessions=[])
    with TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp)/"context"
        root.mkdir()
        for day,packet in zip(sorted(source),packets,strict=True):
            if packet["day"]!=day or packet["index_digest"]!=source[day]:
                raise ValueError("Unexpected context source")
            rows = packet.pop("rows")
            if len(rows)!=375:
                raise ValueError("Incorrect row count")
            start = datetime.fromisoformat(day+"T03:46:00+00:00")
            for i,row in enumerate(rows):
                stamp = datetime.fromisoformat(row["at"])
                if stamp.utcoffset() is None:
                    raise ValueError("Missing context timestamp offset")
                row["at"] = stamp.astimezone(timezone.utc)
                if (row["at"]!=start+timedelta(minutes=i) or set(row)!=set(schema.names)
                        or any(row[k] is not None and not math.isfinite(row[k]) for k in fields)):
                    raise ValueError("Invalid feature row")
            path = root/f"{day}.parquet"
            table = pa.Table.from_pylist(rows,schema=schema)
            pq.write_table(table,path,compression="zstd")
            if not pq.read_table(path).equals(table):
                raise ValueError("Parquet round trip failed")
            result["sessions"].append(dict(**packet,file=path.name,
                sha256=sha256(path.read_bytes()).hexdigest()))
        result["dataset_id"] = sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()
        (root/"manifest.json").write_text(json.dumps(result,indent=2,allow_nan=False),encoding="utf8")
        root.rename(output)
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset",type=Path)
    parser.add_argument("report",type=Path)
    parser.add_argument("--output",type=Path)
    args = parser.parse_args()
    if args.output:
        print(write((json.loads(line) for line in sys.stdin),args.dataset,args.report,args.output)["dataset_id"])
    else:
        print(json.dumps(inventory(args.dataset,args.report)[0]))
