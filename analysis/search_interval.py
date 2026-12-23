"""Descriptive cluster bootstrap for Train Ticket r=3 and k=6.

Run python search_interval.py (Python 3.11+). Input files remain unchanged.
The common resampling unit for both groups is a complete 250-window series.
Percentiles use linear interpolation between adjacent ordered values.
"""
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path
from random import Random
from statistics import quantiles

base = Path(__file__).resolve().parent
model = json.loads((base / "models.json").read_bytes())["train-ticket-r3-model"]
slots = [v for _, v in sorted(model["frame"])]
predicate = model["operations"]["search"]["predicate"]
required = {predicate["entry_service"], *predicate["mandatory_targets"]}
counts = defaultdict(lambda: [0, 0, 0, 0])
totals = defaultdict(int)
with gzip.open(base / "windows.csv.gz", "rt", encoding="ascii") as f:
    for row in csv.DictReader(f):
        if (row["system"], row["r"], row["k"]) != ("train-ticket", "3", "6"):
            continue
        seed = int(row["seed"])
        totals[seed] += 1
        mask = int(row["mask"], 16)
        present = [s for j, s in enumerate(slots) if not (mask >> j & 1)]
        # The equivalence with traversal is checked by replay_audit.py.
        if not required.issubset(present):
            continue
        stopped = 3 - present.count("ts-order-service")
        if stopped in (0, 1):
            counts[seed][2 * stopped] += 1
            counts[seed][2 * stopped + 1] += int(row["query_http_ok"])

assert len(totals) == 25 and set(totals.values()) == {250}
series = [counts[s] for s in sorted(totals)]
assert all(x[0] and x[2] for x in series)
assert sum(x[0] for x in series) == 980 and sum(x[2] for x in series) == 562

def statistics_for(rows):
    n0, ok0, n1, ok1 = map(sum, zip(*rows))
    p0 = 100 * ok0 / (460 * n0)
    p1 = 100 * ok1 / (460 * n1)
    return p0, p1, p0 - p1

rng = Random(20261222)
sample = [statistics_for([series[rng.randrange(25)] for _ in range(25)])
          for _ in range(20000)]
for name, value, draws in zip(("None (%)", "One (%)", "None minus one (pp)"),
                                statistics_for(series), zip(*sample)):
    q = quantiles(draws, n=40, method="inclusive")
    print(f"{name}: {value:.5f}, 95% percentile interval [{q[0]:.5f}, {q[-1]:.5f}]")
print("Series with higher mean when all three Order instances were present:",
      sum(statistics_for([x])[2] > 0 for x in series), "of 25")
