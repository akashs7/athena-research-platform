"""Run the V3 studies only after reproducing a previous direction study's split."""
import argparse
import json
from pathlib import Path

import pandas as pd

from research import range_study, technical_study
from research.historical_dataset import INDEX, VERSION, LEGACY_VERSION


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def inventory(manifest):
    records = {}
    for row in manifest["sessions"]:
        if row["instrument"] != INDEX:
            continue
        day = row["day"]
        if day in records:
            raise ValueError("Duplicate source date")
        records[day] = row["digest"], row["audit"], row["training_windows"]
    return records


def verify(reference, prior, candidate):
    """Check the source inventory before loading candidate development rows."""
    original = read(reference/"manifest.json")
    current = read(candidate/"manifest.json")
    if (original["version"] != LEGACY_VERSION or current["version"] != VERSION
            or original["dataset_id"] != prior["dataset_id"]):
        raise ValueError("Expected the original V1 study input and a V3 export")
    if inventory(original) != inventory(current):
        raise ValueError("Source dates, versions, audits or eligibility changed")
    old, plan = technical_study.load_history(reference)
    for key in ("development", "reserved", "excluded"):
        if plan[key] != prior[key]:
            raise ValueError(f"Original study split changed for {key}")
    new, updated = technical_study.load_history(candidate)
    for key in ("development", "reserved", "excluded"):
        if plan[key] != updated[key]:
            raise ValueError(f"Candidate split changed for {key}")
    pd.testing.assert_frame_equal(old, new[old.columns], check_exact=True)
    return updated


def run(reference, prior_report, candidate, direction, ranges):
    if direction.exists() or ranges.exists() or direction.resolve() == ranges.resolve():
        raise ValueError("Choose two distinct new output directories")
    prior = read(prior_report)
    plan = verify(reference, prior, candidate)
    print("Matched development rows and original split", plan["dataset_id"],
          len(plan["development"]), len(plan["reserved"]), len(plan["excluded"]), flush=True)
    technical_study.run(candidate, direction)
    range_study.run(candidate, ranges)
    for path in (direction/"report.json", ranges/"range-report.json"):
        result = read(path)
        for key in ("dataset_id", "development", "reserved", "excluded"):
            if result[key] != plan[key]:
                raise ValueError(f"Report mismatch for {key}")
    print("Verified both studies against original split")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "prior_report", "candidate", "direction", "ranges"):
        parser.add_argument(name, type=Path)
    run(**vars(parser.parse_args()))
