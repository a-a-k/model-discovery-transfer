"""Compare the Preserve -> Order refresh property on GitHub Actions."""
from collections import Counter
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path

from .booking_budget import derive
from .booking_investigation import PHASE
from .booking_plot import render
from .booking_replication_report import ARMS, PAIRS, collect, match, phase_result
from .five_diagnosis_report import export, OUT
from .live import require_actions

RUN="49549435879"
REV="3a535eac19f0e20a09fa6640fafcb35368c6a8f1"
PRESERVE="ts-preserve-service"
SECURITY="ts-security-service"
SEAT="ts-seat-service"
MS={"stock":30000,"bounded":2000}


def interval(t, registry, preserve):
    if t is None or registry is None or preserve is None:
        return "unknown"
    if t>=preserve:
        return "after_preserve"
    return "between" if t>=registry else "before_registry"


def timing(doc):
    """Count offers once by start, then separately by logical creation target time."""
    cutoff=doc["clients"][PRESERVE]["first_exclusion_ms"]
    registry=doc["registry_excluded_ms"]
    counts=Counter()
    for r in doc["reservations"]:
        if r["block"]!="fault":
            continue
        lost=not (r["ack"] and r["match"] is True)
        calls=[(ms,event[7:]) for ms,stage,event in r["stages"]
               if stage=="create" and event.startswith("target_")]
        known=len(calls)==1 and calls[0][1] in ("a","b","c")
        target_time=r["start_ms"]+calls[0][0] if known else None
        victim=any(slot==doc["slot"] for _,slot in calls)
        for origin,t in [("start",r["start_ms"]),("choice",target_time)]:
            period=interval(t,registry,cutoff)
            counts[origin,period,"n"]+=1
            counts[origin,period,"lost"]+=lost
            counts[origin,period,"unknown_target"]+=not known
            counts[origin,period,"withdrawn"]+=victim
            counts[origin,period,"withdrawn_lost"]+=victim and lost
    for origin,period in product(("start","choice"),("before_registry","between","after_preserve","unknown")):
        yield dict(origin=origin,period=period,**{k:counts[origin,period,k]
                   for k in ("n","lost","unknown_target","withdrawn","withdrawn_lost")})


def historical():
    base=Path("results/booking-factor")
    n=0
    for line in (base/"SHA256SUMS").read_text().splitlines():
        digest,name=line.split("  ")
        if not name.endswith(".gz"):
            continue
        raw=(base/name).read_bytes()
        if sha256(raw).hexdigest()!=digest:
            raise ValueError(name)
        doc=json.loads(gzip.decompress(raw))
        if doc["arm"]!="both":
            continue
        if doc["run"]!="49533088048":
            raise ValueError("Unexpected historical deployment")
        n+=1
        for row in timing(doc):
            yield dict(phase=doc["phase"],pair=doc["pair"],**row)
    if n!=12:
        raise ValueError("Incomplete historical data")


def cadence(gap,expected):
    return gap is not None and gap>0 and abs(gap-expected)<abs(gap-(32000-expected))


def annotate(doc,ident,summary,tables,budget):
    expected=MS[ident["arm"]]
    settings={PRESERVE:191,SECURITY:191}
    if (doc["preserve_order_ms"]!=expected or doc["budget"]!=budget or budget["short_ms"]!=191
            or doc["settings"]!=settings or {k:v["connect_ms"] for k,v in doc["build"].items()}!=settings):
        raise ValueError("Wrong client build")
    observed=doc["observer_limits"]=={k:[191] for k in settings}
    clients=doc["clients"]
    cadence_ok=all(cadence(clients[k]["median_gap_ms"],v)
                   for k,v in ((PRESERVE,expected),(SECURITY,30000),(SEAT,2000)))
    rows=list(timing(doc))
    tables.setdefault("timing",[]).extend(dict(**ident,**r) for r in rows)
    selected=[r for r in rows if r["origin"]=="choice"]
    if sum(r["n"] for r in selected)!=115 or sum(r["lost"] for r in selected)!=summary["post_lost"]:
        raise ValueError("Incorrect timing cohort")
    readings=sum(0<=t<29000 for t,_ in clients[PRESERVE]["lists"])
    summary.update(refresh_ms=expected,observed_ms=clients[PRESERVE]["median_gap_ms"],
                   list_reads=readings,observer_ok=observed,cadence_ok=cadence_ok,
                   withdrawn=sum(r["withdrawn"] for r in selected),
                   unknown_target=sum(r["unknown_target"] for r in selected),
                   registry_ms=doc["registry_excluded_ms"])
    summary["checks_ok"] &= observed and cadence_ok


def aggregate(rows,fields):
    groups={}
    for row in rows:
        key=tuple(row[f] for f in fields)
        groups.setdefault(key,Counter()).update({k:row[k] for k in
            ("n","lost","unknown_target","withdrawn","withdrawn_lost")})
    return [dict(**dict(zip(fields,key)),**counts) for key,counts in sorted(groups.items())]


def main():
    require_actions()
    budget=derive()
    def check(doc,ident,summary,tables):
        annotate(doc,ident,summary,tables,budget)
    tables,data=collect(RUN,REV,product(PHASE,PAIRS,"ab"),OUT,job_name="factorial",check_extra=check)
    pairs=[match(p,i,data) for p,i in product(PHASE,PAIRS)]
    tables["pairs"]=pairs
    (OUT/"pairs.svg").write_text(render(pairs,refresh=True))
    tables["phases"]=[]
    tables["settings"]=[]
    tables["paired-settings"]=[]
    tables["previous"]=aggregate(historical(),("phase","origin","period"))
    tables["windows"]=aggregate(tables.get("timing",[]),("phase","arm","origin","period"))
    for phase in PHASE:
        result=phase_result(phase,pairs,data)
        for arm in ARMS:
            rows=[data[phase,i,arm] for i in PAIRS if (phase,i,arm) in data]
            total=dict(phase=phase,arm=arm,refresh_ms=MS[arm],deployments=len(rows),
                       valid=sum(r["checks_ok"] for r in rows),n_per_window=115*len(rows))
            for field in ("pre_lost","post_lost","excess","search_lost","extra_search_losses",
                          "no_ack_order","extra_no_ack_order","withdrawn","unknown_target","list_reads"):
                total[field]=sum(r[field] for r in rows) if rows else None
            tables["settings"].append(total)
            matched=[data[phase,r["pair"],arm] for r in pairs if r["phase"]==phase and r["complete"]]
            paired=dict(phase=phase,arm=arm,refresh_ms=MS[arm],deployments=len(matched),
                        valid=sum(r["checks_ok"] for r in matched),n_per_window=115*len(matched))
            for key in total.keys()-paired.keys():
                paired[key]=sum(r[key] for r in matched) if matched else None
            tables["paired-settings"].append({k:paired[k] for k in total})
            result[arm+"_withdrawn"]=total["withdrawn"]
        result["mechanism_supported"]=bool(result["strict_result"] and
            result["bounded_withdrawn"]<result["stock_withdrawn"])
        tables["phases"].append(result)
    for name,rows in tables.items():
        if rows:
            export(name+".csv",rows)
            if name in ("phases","pairs","settings","paired-settings","windows","previous"):
                print((OUT/(name+".csv")).read_text())
    print("Deployment seconds",sum(j["runner_seconds"] for j in tables["job-durations"]))
    (OUT/"SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                         for p in sorted(OUT.iterdir()) if p.is_file()))


if __name__=="__main__":
    main()
