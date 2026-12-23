"""Compare reconstructed outage tables and provenance with the archived data."""

import csv
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTPUT = HERE.parent / ".run" / "recalculated"


def equal(left, right):
    if left == right:
        return True
    try:
        return math.isclose(float(left), float(right), rel_tol=1e-12, abs_tol=1e-14)
    except ValueError:
        return False


def compare_csv(name):
    with (HERE / name).open(encoding="utf8", newline="") as source, (
        OUTPUT / name
    ).open(encoding="utf8", newline="") as rebuilt:
        for index, (left, right) in enumerate(zip(csv.reader(source), csv.reader(rebuilt), strict=True), 1):
            if len(left) != len(right) or not all(equal(a, b) for a, b in zip(left, right)):
                raise ValueError(f"{name} differs at row {index}")


if __name__ == "__main__":
    for table in ("conditions.csv", "series.csv", "strata.csv", "sensitivity.csv"):
        compare_csv(table)
        print(f"PASS  {table}")
    if json.loads((HERE / "audit.json").read_bytes()) != json.loads((OUTPUT / "audit.json").read_bytes()):
        raise ValueError("Reconstructed audit differs from the archived audit")
    print("PASS  audit.json")
