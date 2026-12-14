"""Read-only consistency audit for published Order client diagnostic data."""
from collections import Counter
import csv
import gzip
from hashlib import sha256
import json
from pathlib import Path

from .client_report import contacts, results, routes, timeline
from .five_validate import control_quality
from .live import require_actions

ROOT=Path("results/order-clients")


def verify_rows(name,expected):
    with (ROOT/name).open(newline="") as stream:
        observed=list(csv.DictReader(stream))
    converted=[{k:"" if v is None else str(v) for k,v in row.items()} for row in expected]
    if converted!=observed:
        raise ValueError(f"Mismatch in {name}")


def main():
    require_actions()
    for line in (ROOT/"SHA256SUMS").read_text().splitlines():
        digest,name=line.split("  ")
        if sha256((ROOT/name).read_bytes()).hexdigest()!=digest:
            raise ValueError(name)
    verify_rows("healthy-routes.csv",routes())
    tables={"operations.csv":results,"clients.csv":contacts,"seconds.csv":timeline}
    data={key:[] for key in tables}
    for path in sorted(ROOT.glob("clients-*.json.gz")):
        d=json.loads(gzip.decompress(path.read_bytes()))
        if d["control_quality"]!=control_quality("train-ticket",d["control"]["rows"]):
            raise ValueError("Inconsistent control")
        for name,fn in tables.items():
            data[name].extend(dict(seat=d["seat"],booking=d["booking"],slot=d["slot"],**r) for r in fn(d))
        for label in ("control","fault"):
            rows=d[label]["rows"]
            if Counter(r["op"] for r in rows)!={"search":460,"reserve":115}:
                raise ValueError("Missing arrivals")
            if sum(d[label]["timeout_sql"].values())!=sum(r["op"]=="reserve" and r["late"] for r in rows):
                raise ValueError("Missing reservation audits")
        cutoffs=[item["first_exclusion_ms"] for item in d["clients"].values()]
        if None not in cutoffs:
            cutoff=max(cutoffs)
            for op in ("search","reserve"):
                tail=[r for r in d["fault"]["rows"] if r["op"]==op and cutoff<=r["ms"]<29000]
                print(d["seat"],d["booking"],op,cutoff,"ms: starts",len(tail),
                      "losses",sum(not r["ok"] for r in tail),"timeouts",sum(r["late"] for r in tail))
    for name,rows in data.items():
        verify_rows(name,rows)
    print("Verified",len(data["operations.csv"]),"rows at both time horizons")


if __name__=="__main__":
    main()
