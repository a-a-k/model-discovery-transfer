"""Human preparation and operation intervals. A blank upper bound stays unknown."""
import csv
from pathlib import Path


def human_effort(path,systems):
    fields={"subject","method","stage","min_minutes","max_minutes","evidence"}
    allowed={"common","pbs","direct","b0","routing","graph_exact"}
    optional={"declared_fineract"}
    with Path(path).open(encoding="utf-8",newline="") as stream:
        reader=csv.DictReader(stream)
        if set(reader.fieldnames or ())!=fields:
            raise ValueError("Invalid effort ledger header")
        rows=list(reader)
    seen=set()
    for r in rows:
        key=r["subject"],r["method"],r["stage"]
        if key in seen or not all(key) or not r["evidence"] or r["method"] not in allowed|optional or r["subject"] not in ("all","fineract","train-ticket"):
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
        for method in sorted(allowed|optional):
            selected=[r for r in rows if r["subject"] in ("all",system) and r["method"]==method]
            if not selected:
                if method in optional:
                    continue
                raise ValueError(f"No ledger for {system}/{method}")
            upper=[r["interval"][1] for r in selected]
            totals[system][method]=[sum(r["interval"][0] for r in selected),sum(upper) if all(v is not None for v in upper) else None]
    return {"rows":rows,"person_minutes":totals,
            "scope":"Shared rows are charged once. Method intervals are incremental. Unrecorded effort has an unknown upper bound."}


def comparison(rows,groups,system,other,minutes,people):
    chosen=[r for r in rows if r["system"]==system]
    comparable=bool(chosen) and all(r["observed"] is not None and r["pbs_error_lo"] is not None
                                    and r[other+"_error_lo"] is not None for r in chosen)
    identical=comparable and all(r["pbs"]==r[other] for r in chosen)
    bands=[g["paired_error_difference_pbs_minus_control"][other]["bounded_95"] for g in groups if g["system"]==system]
    accurate=identical or comparable and bool(bands) and all(b and b[1]<=20 for b in bands)
    better=comparable and bool(bands) and all(b and b[1]<-20 for b in bands)
    left=minutes.get("pbs_complete_job_minutes")
    right=minutes["control_runner_intervals"].get(other,[None,None])
    personnel=people[system]
    human_r=personnel["direct"] if other in ("direct","direct_shrunk","first_pair") else personnel.get(other)
    numerical=left is not None and None not in right and human_r is not None and personnel["pbs"][1] is not None and human_r[1] is not None
    result="undetermined"
    if numerical and accurate:
        human_l=personnel["pbs"]
        if left<=right[0] and human_l[1]<=human_r[0] and (better or left<right[0] or human_l[1]<human_r[0]):
            result="supported_against_this_control_for_this_portfolio"
        elif identical and right[1]<=left and human_r[1]<=human_l[0] and (right[1]<left or human_r[1]<human_l[0]):
            result="control_dominates_for_this_portfolio"
    return {"control":other,"all_external_pairs_identified_and_linked":comparable,
            "identical_frozen_predictions":identical,"external_accuracy_within_margin":accurate,
            "pbs_full_job_minutes":left,"control_runner_interval":right,"verdict":result}
