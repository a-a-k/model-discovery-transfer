"""Human preparation and operation intervals. A blank upper bound stays unknown."""
import csv
from pathlib import Path


def human_effort(path,systems):
    fields={"subject","method","stage","min_minutes","max_minutes","evidence"}
    allowed={"common","pbs","direct","b0","routing"}
    with Path(path).open(encoding="utf-8",newline="") as stream:
        reader=csv.DictReader(stream)
        if set(reader.fieldnames or ())!=fields:
            raise ValueError("Invalid effort ledger header")
        rows=list(reader)
    seen=set()
    for r in rows:
        key=r["subject"],r["method"],r["stage"]
        if key in seen or not all(key) or not r["evidence"] or r["method"] not in allowed or r["subject"] not in ("all","fineract","train-ticket"):
            raise ValueError(f"Invalid or duplicate effort entry {key}")
        seen.add(key)
        lo=float(r["min_minutes"]) if r["min_minutes"] else 0
        hi=float(r["max_minutes"]) if r["max_minutes"] else None
        if lo<0 or hi is not None and hi<lo:
            raise ValueError(f"Invalid effort interval {key}")
        r["interval"]=[lo,hi]
    totals={}
    for system in systems:
        totals[system]={}
        for method in sorted(allowed):
            selected=[r for r in rows if r["subject"] in ("all",system) and r["method"]==method]
            if not selected:
                raise ValueError(f"No ledger for {system}/{method}")
            upper=[r["interval"][1] for r in selected]
            totals[system][method]=[sum(r["interval"][0] for r in selected),sum(upper) if all(v is not None for v in upper) else None]
    return {"rows":rows,"person_minutes":totals,
            "scope":"Shared rows are charged once. Method intervals are incremental. Unrecorded effort has an unknown upper bound."}
