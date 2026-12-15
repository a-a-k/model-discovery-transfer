"""Check intact controls, SQL effects and timed state evidence on Actions."""
from collections import Counter
from datetime import datetime
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess

from .booking_investigation import PHASE, analyze, assignment
from .client_report import contacts
from .five_diagnosis_report import export, OUT
from .five_rail_check import CLIENTS
from .five_validate import control_quality
from .live import require_actions

RUN="49307379881"
REV="a1f19b1aec761a5095af84d740435f7b738e7fef"


def read(phase,lane):
    name=f"booking-{phase}-{lane}"
    folder=Path("inputs")/name
    subprocess.run(["gh","run","download",RUN,"-n",name,"-D",str(folder)],check=True)
    payload=(folder/"clients.json").read_bytes()
    doc=json.loads(payload)
    if (doc["run"],doc["revision"],doc["phase"],doc["lane"],doc["arm"],doc["seat"],doc["booking"],doc["obi"])!=(
            RUN,REV,phase,lane,assignment(RUN,phase,lane),"short","regular",False):
        raise ValueError("Wrong campaign or assignment")
    if doc["control_quality"]!=control_quality("train-ticket",doc["control"]["rows"]):
        raise ValueError("Control status mismatch")
    if set(doc["clients"])!=set(CLIENTS) or doc["audit_lag_s"]<150:
        raise ValueError("Missing follow-up")
    if len({r["index"] for r in doc["reservations"]})!=230:
        raise ValueError("Incomplete IDs")
    for label in ("control","fault"):
        rows=doc[label]["rows"]
        rsv=[r for r in doc["reservations"] if r["block"]==label]
        if Counter(r["op"] for r in rows)!={"search":460,"reserve":115} or analyze(rsv)!=doc["business"][label]:
            raise ValueError("Outcome mismatch")
        if Counter((r["ack"],r["timeout"]) for r in rsv)!=Counter(
                (r["ok"],r["late"]) for r in rows if r["op"]=="reserve"):
            raise ValueError("Inconsistent confirmations")
    (OUT/(name+".json.gz")).write_bytes(gzip.compress(payload,mtime=0))
    return doc


def exclusion(d):
    times=[]
    for client in d["clients"].values():
        first=client["first_exclusion_ms"]
        if first is None or any(t>first and d["slot"] in slots for t,slots in client["lists"]):
            return None
        times.append(first)
    return max(times)


def periods(doc):
    end=exclusion(doc)
    labels=["control","fault","after_exclusion"]
    if "transition" in doc:
        labels.append("transition")
    for label in labels:
        if label=="after_exclusion" and end is None:
            continue
        block="fault" if label=="after_exclusion" else label
        records=[r for r in doc["reservations"] if r["block"]==block
                 and (label!="after_exclusion" or r["start_ms"]>=end)]
        search=[r for r in doc[block]["rows"] if r["op"]=="search"
                and (label!="after_exclusion" or r["ms"]>=end)]
        yield label,records,search


def outcomes(doc):
    for label,records,search in periods(doc):
        b=analyze(records)
        queued=[r for r in records if any(stage=="verify" and event=="lease" for _,stage,event in r["stages"])]
        yield dict(window=label,search_n=len(search),search_lost=sum(not r["ok"] for r in search),
                   bookings=b["n"],correct_by_2s_and_sql=b["useful"],lost=b["n"]-b["useful"],
                   timeouts=b["late"],no_ack_match_20s=sum(not r["ack"] and r["early_match"] is True for r in records),
                   no_ack_match_150s=b["unacknowledged_commit"],
                   new_match=sum(r["early_match"] is False and r["match"] is True for r in records),
                   verify_pool_wait=len(queued),wait_then_timeout=sum(r["timeout"] for r in queued),
                   wait_timeout_and_order=sum(r["timeout"] and r["match"] is True for r in queued),
                   timeout_and_order=sum(r["timeout"] and r["match"] is True for r in records),
                   wrong_ack=b["bad_ack"],duplicates=b["duplicates"],unknown=b["audit_unknown"],
                   unknown_20s=sum(r["early_match"] is None for r in records),
                   audit_lag_s=round(doc["audit_lag_s"],2))


def waiting(doc):
    # Count distinct linked bookings, never equate one-second samples to requests.
    for label,records,_ in periods(doc):
        for stage in ("verify","lookup","create"):
            states=Counter()
            longest=[]
            for r in records:
                observed=[(ms,s) for ms,k,s in r["stages"] if k==stage]
                if not observed:
                    continue
                names={s for _,s in observed}
                states.update(names)
                if any(s.startswith("error_") for s in names):
                    states["error"]+=1
                if "begin" in names:
                    start=min(t for t,s in observed if s=="begin")
                    end=max(t for t,_ in observed)
                    longest.append(end-start)
                    if start>2000:
                        states["started_late"]+=1
                    if end-start>2000:
                        states["over_2s"]+=1
                    if "response" not in names and not any(s.startswith("error_") for s in names):
                        states["unfinished"]+=1
            caller="ts-security-service" if stage=="lookup" else "ts-preserve-service"
            yield dict(window=label,stage=stage,factory=doc["factory"].get(caller),bookings=len(records),
                       **{k:states[k] for k in ("begin","connect","lease","read","other","response",
                                                "error","started_late","over_2s","unfinished")},
                       longest_observed_ms=max(longest,default=None),
                       error_types=json.dumps({k:v for k,v in states.items() if k.startswith("error_")},sort_keys=True))


def paired(doc):
    c,f,*_=list(outcomes(doc))
    s=doc["clients"]["ts-security-service"]
    p=doc["clients"]["ts-preserve-service"]
    return dict(slot=doc["slot"],target_s=doc["target_s"],security_ms=s["first_exclusion_ms"],
                preserve_ms=p["first_exclusion_ms"],all_ms=exclusion(doc),
                stable=doc["client_identities_unchanged"],
                control_ok=all(q["meets_objective"] is True for q in doc["control_quality"].values())
                    and 100*c["correct_by_2s_and_sql"]>=99*c["bookings"] and not c["unknown"],
                pre_lost=c["lost"],post_lost=f["lost"],n_each=c["bookings"],
                excess=f["lost"]-c["lost"],topology_only_excess=0,
                extra_search_losses=f["search_lost"]-c["search_lost"],issues=json.dumps(doc["errors"],sort_keys=True))


def main():
    require_actions()
    OUT.mkdir()
    docs=[read(p,lane) for p,lane in product(PHASE,"ab")]
    for d in docs:
        if d["slot"]!=docs[0]["slot"] or any(
                d["build"][k]["base"]!=v["base"] or d["build"][k]["before"]!=v["before"]
                for k,v in docs[0]["build"].items()):
            raise ValueError("Different original release or victim")
    for name,fn in (("pairs",lambda d:[paired(d)]),("outcomes",outcomes),("stages",waiting),("clients",contacts)):
        rows=[dict(phase=d["phase"],arm=d["arm"],lane=d["lane"],**r)
              for d in sorted(docs,key=lambda d:(d["phase"],d["arm"]!="stock")) for r in fn(d)]
        export(name+".csv",rows)
        if name!="clients":
            print((OUT/(name+".csv")).read_text())
    costs=[]
    for run in ("49306045627","49306322644",RUN):
        data=json.loads(subprocess.check_output(["gh","api",f"repos/{{owner}}/{{repo}}/actions/runs/{run}/jobs"]))
        for job in data["jobs"]:
            if job["conclusion"]=="skipped":
                continue
            sec=(datetime.fromisoformat(job["completed_at"])-datetime.fromisoformat(job["started_at"])).total_seconds()
            costs.append(dict(run=run,job=job["name"],conclusion=job["conclusion"],runner_seconds=sec))
    export("job-durations.csv",costs)
    (OUT/"SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                           for p in sorted(OUT.iterdir()) if p.is_file()))


if __name__=="__main__":
    main()
