"""Four deployments per block. Only the two diagonal settings are confirmatory."""
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from statistics import median

from .booking_budget import derive
from .booking_factor import ARMS, LANES, assign, limits
from .booking_investigation import PHASE
from .booking_factor_plot import render
from .booking_replication_report import PAIRS, collect, match, phase_result
from .booking_report import periods
from .five_diagnosis_report import export, OUT
from .live import require_actions,save

RUN="49533088048"
REV="4dbd0f0f95c36c6ea6e24eec425985be6f2338b4"


def select(run,phase,lane,block):
    return assign(run,phase,block,lane)


def route(r,stage):
    target=[(ms,event[7:]) for ms,k,event in r["stages"] if k==stage and event.startswith("target_")]
    known=bool(target) and all(s in ("a","b","c") for _,s in target)
    return dict(observed=known,attempts=len(target),victim=any(s=="c" for _,s in target),
                first_ms=target[0][0] if target else None)


def diagnose(records):
    failed=unconfirmed=late_create=late_with_order=late_lost=0
    coverage=lookup_victim=create_victim=either=0
    for r in records:
        lost=not (r["ack"] and r["match"] is True)
        written=not r["ack"] and r["match"] is True
        failed+=lost
        unconfirmed+=written
        late=any(ms>2000 and k=="create" and ev=="begin" for ms,k,ev in r["stages"])
        late_create+=late
        late_with_order+=late and written
        late_lost+=late and lost
        lookup=route(r,"lookup")
        create=route(r,"create")
        coverage+=lookup["observed"] and create["observed"]
        lookup_victim+=lookup["victim"]
        create_victim+=create["victim"]
        either+=lookup["victim"] or create["victim"]
    return dict(n=len(records),lost=failed,unconfirmed=unconfirmed,late_create=late_create,
                late_create_lost=late_lost,late_create_unconfirmed=late_with_order,
                both_routes_observed=coverage,lookup_to_removed=lookup_victim,
                create_to_removed=create_victim,either_to_removed=either)


def at_deadline(r):
    """Last recorded milestone for an external timeout, without assigning causality."""
    def times(k,kind):
        return [t for t,stage,event in r["stages"] if k==stage and
                (event=="begin" if kind=="begin" else event=="response" or event.startswith("error_"))]
    milestones=[times(k,kind) for k in ("verify","create") for kind in ("begin","end")]
    if any(len(events)!=1 for events in milestones):
        return "unclear"
    values=[events[0] for events in milestones]
    if sorted(values)!=values:
        return "unclear"
    for t,label in zip(values,("before_verify","in_verify","between_calls","in_create")):
        if t>2000:
            return label
    return "after_create"


def deadline_counts(records):
    counts=Counter(at_deadline(r) for r in records if r["timeout"])
    labels=("before_verify","in_verify","between_calls","in_create","after_create","unclear")
    return dict(timeouts=sum(counts.values()),**{k:counts[k] for k in labels})


def annotate(doc,ident,summary,tables,budget):
    expected=limits(ident["arm"],budget["short_ms"])
    built={k:v["connect_ms"] for k,v in doc["build"].items()}
    if doc["budget"]!=budget or doc["settings"]!=expected or built!=expected:
        raise ValueError("Mismatched timeout configuration")
    observed=doc["observer_limits"]=={k:[v] for k,v in expected.items()}
    summary.update(security_limit_ms=expected["ts-security-service"],
                   preserve_limit_ms=expected["ts-preserve-service"],observer_confirmed=observed)
    for window,records,_ in periods(doc):
        info=diagnose(records)
        tables.setdefault("deadlines",[]).append(dict(**ident,window=window,**deadline_counts(records)))
        tables.setdefault("routes",[]).append(dict(**ident,window=window,**info))
        if window=="fault":
            if info["lost"]!=summary["post_lost"] or info["unconfirmed"]!=summary["no_ack_order"]:
                raise ValueError("Outcome audit disagrees with route counts")
            summary.update({k:v for k,v in info.items() if k not in ("n","lost","unconfirmed")})


def totals(phase,arm,deployments,budget):
    items=[deployments[phase,i,arm] for i in PAIRS if (phase,i,arm) in deployments]
    row=dict(phase=phase,arm=arm,deployments=len(items),valid=sum(r["checks_ok"] for r in items),
             booking_n=115*len(items),search_n=460*len(items))
    row["security_ms"],row["preserve_ms"]=limits(arm,budget["short_ms"]).values()
    for k in ("pre_lost","post_lost","excess","no_ack_order","extra_no_ack_order","search_lost",
              "extra_search_losses","pool_wait","new_match","late_create","late_create_lost",
              "late_create_unconfirmed","both_routes_observed","lookup_to_removed","create_to_removed",
              "either_to_removed","after_n","after_lost","observer_confirmed"):
        row[k]=sum(r[k] for r in items) if items and all(r[k] is not None for r in items) else None
    return row


def contrast(phase,block,deployments,old,new):
    first=deployments.get((phase,block,old))
    second=deployments.get((phase,block,new))
    primary=(old,new)==("neither","both")
    row=dict(phase=phase,block=block,primary=primary,before=old,after=new,complete=bool(first and second),
             comparable=False,control_before=None,control_after=None,lost_before=None,lost_after=None,
             reduction=None,fewer_unconfirmed=None,fewer_late_starts=None,fewer_search_losses=None)
    if first and second:
        row.update(comparable=first["checks_ok"] and second["checks_ok"]
                   and abs(first["security_ms"]-second["security_ms"])<=2000,
                   control_before=first["pre_lost"],control_after=second["pre_lost"],
                   lost_before=first["post_lost"],lost_after=second["post_lost"],
                   reduction=first["excess"]-second["excess"],
                   fewer_unconfirmed=first["extra_no_ack_order"]-second["extra_no_ack_order"],
                   fewer_late_starts=first["late_create"]-second["late_create"],
                   fewer_search_losses=first["extra_search_losses"]-second["extra_search_losses"])
    return row


def effects(phase,block,data):
    # A positive change denotes fewer excess losses. A positive interaction
    # denotes extra reduction beyond the sum of the two separate reductions.
    cells={a:data.get((phase,block,a)) for a in ARMS}
    row=dict(phase=phase,block=block,complete=all(cells.values()),comparable=False,
             security_effect=None,preserve_effect=None,interaction=None)
    if row["complete"]:
        valid=all(r["checks_ok"] for r in cells.values())
        if valid:
            times=[r["security_ms"] for r in cells.values()]
            row["comparable"]=max(times)-min(times)<=2000
        n,s,p,b=(cells[k]["excess"] for k in ARMS)
        row.update(security_effect=(n-s+p-b)/2,preserve_effect=(n-p+s-b)/2,interaction=s+p-n-b)
    return row


def rename(row):
    return {k.replace("stock_","neither_").replace("bounded_","both_"):v for k,v in row.items()}


def main():
    require_actions()
    budget=derive()
    def check(doc,ident,summary,tables):
        annotate(doc,ident,summary,tables,budget)
    tables,data=collect(RUN,REV,product(PHASE,PAIRS,LANES),OUT,
                        job_name="factorial",select=select,check_extra=check)
    save(OUT/"budget.json",budget)
    # Reuse the decision code with internal labels only. Neither is the old
    # 2,000 ms application baseline here, never the original unbounded image.
    primary={(p,i,alias):r for (p,i,a),r in data.items()
             for alias,arm in (("stock","neither"),("bounded","both")) if a==arm}
    pairs=[match(p,i,primary) for p,i in product(PHASE,PAIRS)]
    tables["pairs"]=[rename(r) for r in pairs]
    tables["phases"]=[rename(phase_result(p,pairs,primary)) for p in PHASE]
    tables["settings"]=[totals(p,a,data,budget) for p,a in product(PHASE,ARMS)]
    contrasts=[("neither","both"),("neither","security"),("preserve","both"),
               ("neither","preserve"),("security","both")]
    tables["contrasts"]=[contrast(p,i,data,a,b) for p,i,(a,b) in product(PHASE,PAIRS,contrasts)]
    tables["interaction"]=[effects(p,i,data) for p,i in product(PHASE,PAIRS)]
    tables["effects"]=[]
    for p,(a,b) in product(PHASE,contrasts):
        rows=[r for r in tables["contrasts"] if (r["phase"],r["before"],r["after"])==(p,a,b) and r["complete"]]
        deltas=[r["reduction"] for r in rows]
        tables["effects"].append(dict(phase=p,before=a,after=b,complete=len(rows),
            comparable=sum(r["comparable"] for r in rows),wins=sum(v>0 for v in deltas),
            ties=deltas.count(0),total_reduction=sum(deltas) if rows else None,
            median_reduction=median(deltas) if rows else None))
    for name,rows in tables.items():
        if rows:
            export(name+".csv",rows)
        if name in ("phases","settings","effects","pairs"):
            print((OUT/(name+".csv")).read_text())
    (OUT/"factor.svg").write_text(render(data,budget["short_ms"]))
    print("Total runner seconds",sum(j["runner_seconds"] for j in tables["job-durations"]))
    print("Contact replacements",sum(r["replacements"] for r in tables["preparation"]))
    (OUT/"SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                            for p in sorted(OUT.iterdir()) if p.is_file()))


if __name__=="__main__":
    main()
