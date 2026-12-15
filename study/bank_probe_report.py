"""Matched, failure-inclusive accounting for the Fineract HAProxy timing check."""
from datetime import datetime
from hashlib import sha256
from itertools import product
from math import comb
from pathlib import Path
from statistics import median
import gzip
import json
import subprocess

from .bank_probe import NAMES, PROFILES, SHORT, assignment
from .five_bank_check import boundary
from .five_diagnosis_report import export, OUT
from .live import require_actions

RUN="49563849766"
REV="118ec7ca48e54ce8173115ac521c74634e02a36a"
OPS={"read-account":4000,"deposit":1000}
ARMS=("reference","short")


def window(data,block,op,down):
    rows=[r for r in data["attempts"] if (r["block"],r["op"])==(block,op)]
    failed=[r for r in rows if r["outcome"] is not True]
    writes=rows if op=="deposit" else []
    return dict(block=block,op=op,offered=OPS[op],observed=len(rows),
                lost=OPS[op]-len(rows)+len(failed),timeout=sum(r["timeout"] for r in rows),
                to_removed=sum(r["backend"]==data["victim"] for r in failed),
                failed_unlinked=sum(r["backend"] not in NAMES.values() for r in failed),
                failed_after_down=sum(r["ms"]>=down for r in failed) if down is not None else None,
                control_crossing=sum(r["ms"]+r["elapsed_ms"]>=0 for r in rows) if block=="control" else 0,
                wrong_side=sum((r["ms"]>=0)!=(block=="fault") for r in rows),
                # k6 Date.now() truncates the sub-millisecond part of a start.
                ambiguous=sum(block=="fault" and -1<r["ms"]<0 for r in rows),
                unknown=sum(r["effect"] is None or r["count"] is None for r in writes),
                no_ack_order=sum(r["effect"] is True and not r["ok"] for r in writes),
                bad_ack=sum(r["ok"] and r["outcome"] is not True for r in writes),
                duplicates=sum((r["count"] or 0)>1 for r in writes),
                invalid_write=sum(r["count"]==1 and r["effect"] is not True for r in writes))


def safety(samples,victim):
    issues=[]
    healthy=[]
    control=[r for r in samples if r["end_ms"]<0]
    if not control:
        return False,None,"no control polls"
    for slot in NAMES.values():
        relevant=control if slot==victim else samples
        values=[s["slots"][slot] for s in relevant]
        if not all(v["probe"].startswith("UP") and v["traffic"].startswith("UP") for v in values):
            issues.append(slot+" status")
        counts=[int(v["failures"]) for v in values if (v["failures"] or "").isdigit()]
        if len(counts)!=len(values) or max(counts)!=min(counts):
            issues.append(slot+" failed checks")
        healthy.extend(int(v["duration"]) for v in values
                       if v["result"]=="L7OK" and (v["duration"] or "").isdigit())
    return not issues,max(healthy,default=None)," / ".join(issues)


def measure(d,ident,windows):
    if (d["run"],d["revision"],d["victim"],d["period_ms"],d["limit_ms"],d["lane"],d["pair"],d["profile"])!=(
            RUN,REV,"first",ident["interval"],ident["budget"],ident["lane"],str(ident["pair"]),ident["profile"]):
        raise ValueError("Unexpected assignment")
    stats=d["stats"]
    actual=boundary(stats)
    check=boundary([dict(r,status=r["probe_status"]) for r in stats])
    first=next((r for r in stats if r["probe_status"].startswith("DOWN")),None)
    duration=int(first["check_duration"]) if first and (first["check_duration"] or "").isdigit() else None
    before,after=check
    good,longest,flags=safety(stats,d["victim"])
    rows=[window(d,b,o,actual[1]) for b,o in product(("control","fault"),OPS)]
    windows.extend(dict(**ident,**r) for r in rows)
    def total(k,b):
        return sum(r[k] for r in rows if r["block"]==b)
    pre,post=[total("lost",b) for b in ("control","fault")]
    valid=(good and not d["issues"] and d["audit_lag"]>=20 and duration is not None
           and all(x is not None and x>=0 for x in actual+check)
           and all(r["observed"]==r["offered"] and r["wrong_side"]==r["ambiguous"] and not any(r[k] for k in
               ("unknown","bad_ack","duplicates","invalid_write","failed_unlinked"))
               and (r["block"]!="control" or 100*r["lost"]<=r["offered"]) for r in rows))
    return dict(**ident,valid=valid,raw_sign_valid=valid and not any(r["wrong_side"] for r in rows),
                ambiguous=total("ambiguous","fault"),exit_ms=d["exit_ms"],probe_lo=before,probe_hi=after,
                down_lo=actual[0],down_hi=actual[1],check_ms=duration,
                status=first["check_status"] if first else "",
                start_lo=before-duration if None not in (duration,before) else None,
                start_hi=after-duration if None not in (duration,after) else None,
                healthy_max_ms=longest,healthy_ok=good,flags=flags,poll_errors=len(d["issues"]),
                audit_lag_s=round(d["audit_lag"],3),pre=pre,post=post,
                excess_per_1000=(post-pre)/5,unconfirmed=total("no_ack_order","fault"),
                control_unconfirmed=total("no_ack_order","control"),haproxy=d["haproxy"])


def decision(profile,pairs,measured):
    rows=[r for r in pairs if r["profile"]==profile and r["complete"]]
    n=len(rows)
    wins=sum(r["reduction"]>0 for r in rows)
    p=min(1,2*sum(comb(6,i) for i in range(wins,7))/64) if n==6 else None
    valid=sum(r["valid"] for r in rows)
    def center(key):
        return median(r[key] for r in rows) if rows and all(r[key] is not None for r in rows) else None
    def writes(arm):
        return sum(measured[profile,r["pair"],arm]["unconfirmed"] for r in rows)
    def average(arm):
        if n:
            return round(sum(measured[profile,r["pair"],arm]["excess_per_1000"] for r in rows)/n,3)
    return dict(profile=profile,pairs=n,passing_pairs=valid,wins=wins,adjusted_p=p,
                reference_per_1000=average("reference"),short_per_1000=average("short"),
                median_gain_per_1000=center("reduction"),median_probe_saved_ms=center("check_saved_ms"),
                median_down_saved_ms=center("down_saved_ms"),
                strict=valid==6 and p<=.05 and writes("short")<=writes("reference"))


def main():
    require_actions()
    OUT.mkdir()
    folder=Path("inputs")/RUN
    subprocess.run(["gh","run","download",RUN,"-p","probe-*","-D",str(folder)],check=True)
    jobs=json.loads(subprocess.check_output(["gh","api",f"repos/{{owner}}/{{repo}}/actions/runs/{RUN}/jobs?per_page=100"]))["jobs"]
    jobs={j["name"]:j for j in jobs}
    inventory,windows,pairs,totals=[],[],[],[]
    measured={}
    for profile,i,lane in product(PROFILES,range(1,7),"ab"):
        job=jobs[f"probe ({profile}, {i}, {lane})"]
        name=f"probe-{profile}-{i}-{lane}"
        budget=assignment(RUN,profile,i,lane)
        arm="short" if budget==SHORT else "reference"
        ident=dict(profile=profile,interval=PROFILES[profile],pair=i,lane=lane,arm=arm,budget=budget)
        seconds=(datetime.fromisoformat(job["completed_at"])-datetime.fromisoformat(job["started_at"])).total_seconds()
        path=folder/name/"diagnosis.json"
        inventory.append(dict(**ident,job=job["id"],seconds=seconds,status=job["conclusion"],artifact=path.exists()))
        if not path.exists():
            continue
        raw=path.read_bytes()
        (OUT/(name+".json.gz")).write_bytes(gzip.compress(raw,mtime=0))
        if job["conclusion"]=="success":
            measured[profile,i,arm]=measure(json.loads(raw),ident,windows)
    for profile,i in product(PROFILES,range(1,7)):
        a,b=[measured.get((profile,i,k)) for k in ARMS]
        full=bool(a and b)
        def diff(k):
            return round(a[k]-b[k],3) if full and None not in (a[k],b[k]) else None
        pairs.append(dict(profile=profile,pair=i,complete=full,
                          raw_sign_valid=full and a["raw_sign_valid"] and b["raw_sign_valid"],
                          valid=full and a["valid"] and b["valid"]
                          and a["haproxy"]==b["haproxy"],
                          reference=(a or {}).get("excess_per_1000"),short=(b or {}).get("excess_per_1000"),
                          reduction=diff("excess_per_1000"),
                          check_saved_ms=diff("check_ms"),down_saved_ms=diff("down_hi"),
                          phase_difference_ms=diff("start_hi")))
    for profile,arm in product(PROFILES,ARMS):
        keys=[r["pair"] for r in pairs if r["complete"] and r["profile"]==profile]
        group=[measured[profile,i,arm] for i in keys]
        def med(k):
            vals=[r[k] for r in group if r[k] is not None]
            return median(vals) if vals else None
        for op in OPS:
            filtered=[r for r in windows if (r["profile"],r["arm"],r["op"])==(profile,arm,op) and r["pair"] in keys]
            def total(k,b="fault"):
                v=[r[k] for r in filtered if r["block"]==b]
                return sum(v) if v and None not in v else None
            totals.append(dict(profile=profile,arm=arm,operation=op,complete_pairs=len(keys),n=len(keys)*OPS[op],
                               median_check=med("check_ms"),median_down_hi=med("down_hi"),
                               control=total("lost","control"),losses=total("lost"),
                               to_removed=total("to_removed"),after_down=total("failed_after_down"),
                               unconfirmed=total("no_ack_order"),duplicates=total("duplicates"),
                               control_crossing=total("control_crossing","control"),
                               unknown=total("unknown"),bad_ack=total("bad_ack")))
    tables=dict(jobs=inventory,deployments=list(measured.values()),windows=windows,pairs=pairs,
                totals=totals,decisions=[decision(p,pairs,measured) for p in PROFILES])
    for key,rows in tables.items():
        if rows:
            export(key+".csv",rows)
        if key in ("totals","decisions","pairs"):
            print((OUT/(key+".csv")).read_text())
    print("Runner seconds",sum(j["seconds"] for j in inventory))
    (OUT/"SHA256SUMS").write_text("".join(f"{sha256(f.read_bytes()).hexdigest()}  {f.name}\n"
                                          for f in sorted(OUT.iterdir()) if f.is_file()))


if __name__=="__main__":
    main()
