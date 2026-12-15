"""Reconcile all preregistered assignments, including missing or weak deployments."""
from collections import Counter
from datetime import datetime
import gzip
from hashlib import sha256
from itertools import product
import json
from math import comb
from pathlib import Path
from statistics import median
import subprocess

from .booking_investigation import PHASE, analyze, assignment
from .booking_plot import render
from .booking_report import exclusion, outcomes, paired, waiting
from .client_report import contacts
from .five_diagnosis_report import OUT, export
from .five_rail_check import CLIENTS
from .five_validate import control_quality
from .live import require_actions

RUN="49510823070"
REV="a753beaa549ba2299b6fb036df1158c580eedd7e"
REPEAT="49524184922"
REPEAT_REV="cb840659987b6b4a093796e08aa5bd16558ce17b"
PAIRS=tuple("123456")
ARMS=("stock","bounded")


def validate(d,phase,pair,lane,run=RUN,revision=REV,*,assigned=None):
    arm=assigned or assignment(run,phase,lane,pair)
    if (d["run"],d["revision"],d["phase"],d["pair"],d["lane"],d["arm"],d["seat"],d["booking"],d["obi"])!=(
            run,revision,phase,pair,lane,arm,"short","regular",False):
        raise ValueError("Incorrect assignment")
    if d["control_quality"]!=control_quality("train-ticket",d["control"]["rows"]):
        raise ValueError("Control mismatch")
    if set(d["clients"])!=set(CLIENTS) or d["audit_lag_s"]<150 or d["slot"]!="c":
        raise ValueError("Incomplete exposure or delayed audit")
    positions={r["index"] for r in d["reservations"]}
    if len(positions)!=238 or len(d["reservations"])!=238:
        raise ValueError("Invalid booking IDs")
    for label,start,end in (("control",0,575),("transition",575,615),("fault",615,1190)):
        n=end-start
        rows=d[label]["rows"]
        rsv=[r for r in d["reservations"] if r["block"]==label]
        if (Counter(r["op"] for r in rows)!={"search":4*n//5,"reserve":n//5}
                or d["actual_windows"][label]["n"]!=n or analyze(rsv)!=d["business"][label]
                or any(not start<=r["index"]<end for r in rsv)):
            raise ValueError("Cohort mismatch")
        if Counter((r["ack"],r["timeout"]) for r in rsv)!=Counter(
                (r["ok"],r["late"]) for r in rows if r["op"]=="reserve"):
            raise ValueError("Wrong receipt flags")
        if any(r["match"] is True and r["count"]!=1 for r in rsv):
            raise ValueError("Ambiguous SQL outcome")


def deployment(d):
    p=paired(d)
    windows={r["window"]:r for r in outcomes(d)}
    c,f=windows["control"],windows["fault"]
    after=windows.get("after_exclusion",{})
    starts=d["actual_windows"]
    t=p["security_ms"]
    p.update(
        control_last_start_ms=round(starts["control"]["last_ms"],2),
        protected=all(s["crossings"]==0 for s in starts.values()),
        registered=d["initial_registered"],
        phase_ok=t is not None and abs(t-1000*PHASE[d["phase"]])<=2000,
        observed_all=exclusion(d) is not None and all(
            q["last_present_ms"] is not None for q in d["clients"].values()),
        clean_sql=all(not any(r[k] for k in ("wrong_ack","duplicates","unknown")) for r in windows.values()),
        search_lost=f["search_lost"],no_ack_order=f["no_ack_match_150s"],
        extra_no_ack_order=f["no_ack_match_150s"]-c["no_ack_match_150s"],
        new_match=f["new_match"],pool_wait=f["verify_pool_wait"],after_n=after.get("bookings"),
        after_lost=after.get("lost"),after_wait_timeout_order=after.get("wait_timeout_and_order"))
    p["checks_ok"]=all(p[k] for k in ("stable","control_ok","protected","phase_ok","observed_all","clean_sql")) and p["registered"]==3
    return p


def match(phase,pair,deployments):
    data=[deployments.get((phase,pair,arm)) for arm in ARMS]
    a,b=data
    row=dict(phase=phase,pair=pair,complete=all(data),comparable=False,stock_pre=None,bounded_pre=None,
             stock_fault=None,bounded_fault=None,stock_excess=None,bounded_excess=None,
             reduction=None,win=None,stock_wait=None,bounded_wait=None,
             stock_unconfirmed=None,bounded_unconfirmed=None,security_gap_ms=None)
    if not all(data):
        return row
    t1,t2=a["security_ms"],b["security_ms"]
    gap=None if None in (t1,t2) else round(abs(t1-t2),3)
    diff=a["excess"]-b["excess"]
    row.update(comparable=a["checks_ok"] and b["checks_ok"] and gap is not None and gap<=2000,
               stock_pre=a["pre_lost"],bounded_pre=b["pre_lost"],
               stock_fault=a["post_lost"],bounded_fault=b["post_lost"],
               stock_excess=a["excess"],bounded_excess=b["excess"],reduction=diff,win=diff>0,
               stock_wait=a["pool_wait"],bounded_wait=b["pool_wait"],
               stock_unconfirmed=a["no_ack_order"],bounded_unconfirmed=b["no_ack_order"],security_gap_ms=gap)
    return row


def sign_tail(wins):
    return sum(comb(6,i) for i in range(wins,7))/64


def phase_result(phase,rows,deployments):
    pairs=[r for r in rows if r["phase"]==phase]
    valid=[r for r in pairs if r["complete"]]
    complete=len(valid)==6
    wins=sum(r["win"] for r in valid)
    p=sign_tail(wins) if complete else None
    strict=sum(r["comparable"] for r in valid)
    result=dict(phase=phase,complete_pairs=len(valid),passing_pairs=strict,wins=wins,
                one_sided_p=p,adjusted_p=min(1,2*p) if complete else None,
                median_reduction=median(r["reduction"] for r in valid) if complete else None)
    safe=complete
    for metric in ("post_lost","excess","pool_wait","search_lost","extra_search_losses","no_ack_order","extra_no_ack_order"):
        for arm in ARMS:
            result[arm+"_"+metric]=sum(deployments[phase,i,arm][metric] for i in PAIRS) if complete else None
        if metric in ("search_lost","extra_search_losses","no_ack_order","extra_no_ack_order"):
            safe=safe and result["bounded_"+metric]<=result["stock_"+metric]
    result["no_worse_secondary"]=safe if complete else None
    result["strict_result"]=strict==6 and safe and p<=0.025
    return result


def previous_controls():
    for file in sorted(Path("results/booking-investigation").glob("booking-*.json.gz")):
        d=json.loads(gzip.decompress(file.read_bytes()))
        lost=[r for r in d["reservations"] if r["block"]=="control" and not (r["ack"] and r["match"])]
        yield dict(phase=d["phase"],arm=d["arm"],previous_control_lost=len(lost),
                   deadline_before_command=sum(r["start_ms"]<=-2000 for r in lost),
                   deadline_overlapping_command=sum(r["start_ms"]>-2000 for r in lost),
                   response_after_command=sum(r["start_ms"]+r["elapsed"]>0 for r in lost))


def setup_summary(records,complete):
    expected={"warm-1":115,"warm-2":115,"control":115,"fault":115,"transition":8,"startup-1":1}
    counts={r["block"]:r["prepared"] for r in records}
    if complete and (any(counts.get(k)!=n for k,n in expected.items()) or
                     any(r["requested"]!=r["prepared"] for r in records)):
        raise ValueError("Incomplete passenger setup on a measured runner")
    incidents=[]
    for r in records:
        if r["mode"]!="serial" or len({e["index"] for e in r["incidents"]})!=len(r["incidents"]):
            raise ValueError("Unexpected contact generation")
        for event in r["incidents"]:
            if complete and event["replacement"]!="ready":
                raise ValueError("Missing replacement passenger")
            incidents.append(dict(block=r["block"],**event))
    return dict(prepared=sum(counts.values()),replacements=len(incidents),
                prepare_seconds=round(sum(r.get("seconds",0) for r in records),3),
                events=json.dumps(incidents,sort_keys=True))


def collect(run,revision,cells,out,*,job_name="replicate",select=assignment,check_extra=None):
    folder=Path("inputs")/run
    out.mkdir(parents=True,exist_ok=True)
    subprocess.run(["gh","run","download",run,"-p","repeat-*","-D",str(folder)],check=True)
    jobs=json.loads(subprocess.check_output(["gh","api",f"repos/{{owner}}/{{repo}}/actions/runs/{run}/jobs?per_page=100"]))["jobs"]
    jobs={j["name"]:j for j in jobs}
    durations=[]
    summaries={}
    tables={"deployments":[],"outcomes":[],"stages":[],"clients":[]}
    baseline=None
    for phase,pair,lane in cells:
        name=f"repeat-{pair}-{phase}-{lane}"
        job=jobs[f"{job_name} ({pair}, {phase}, {lane})"]
        arm=select(run,phase,lane,pair)
        ident=dict(phase=phase,pair=pair,arm=arm,lane=lane)
        seconds=(datetime.fromisoformat(job["completed_at"])-datetime.fromisoformat(job["started_at"])).total_seconds()
        durations.append(dict(**ident,id=job["id"],status=job["conclusion"],runner_seconds=seconds))
        path=folder/name/"clients.json"
        if run==REPEAT or check_extra is not None:
            records=[json.loads(f.read_bytes()) for f in sorted(path.parent.glob("setup-*.json"))]
            summary=setup_summary(records,job["conclusion"]=="success")
            tables.setdefault("preparation",[]).append(dict(**ident,**summary))
            tables.setdefault("preparation-blocks",[]).extend(
                dict(**ident,**{k:v for k,v in r.items() if k!="incidents"},
                     incidents=json.dumps(r["incidents"],sort_keys=True)) for r in records)
        if job["conclusion"]!="success":
            print("Incomplete",name,job["conclusion"])
            if path.exists():
                (out/(name+"-partial.json.gz")).write_bytes(gzip.compress(path.read_bytes(),mtime=0))
            continue
        payload=path.read_bytes()
        d=json.loads(payload)
        validate(d,phase,pair,lane,run,revision,assigned=arm)
        build={k:(v["base"],v["before"],v["image"]) for k,v in d["build"].items()}
        if baseline is not None and build!=baseline:
            raise ValueError("Different input builds")
        baseline=build
        (out/(name+".json.gz")).write_bytes(gzip.compress(payload,mtime=0))
        summary=deployment(d)
        if check_extra is not None:
            check_extra(d,ident,summary,tables)
        summaries[phase,pair,arm]=summary
        tables["deployments"].append(dict(**ident,**summary))
        for key,fn in (("outcomes",outcomes),("stages",waiting),("clients",contacts)):
            tables[key].extend(dict(**ident,**r) for r in fn(d))
    tables["job-durations"]=durations
    return tables,summaries


def observed(phase,pairs,deployments):
    # Descriptive totals only. Incomplete pairs never enter a sign test.
    keys=[r["pair"] for r in pairs if r["phase"]==phase and r["complete"]]
    for arm in ARMS:
        items=[deployments[phase,i,arm] for i in keys]
        row=dict(phase=phase,arm=arm,observed_pairs=len(keys),bookings_per_window=115*len(keys),
                 searches_per_window=460*len(keys))
        for k in ("pre_lost","post_lost","excess","search_lost","extra_search_losses",
                  "no_ack_order","extra_no_ack_order","new_match","pool_wait","after_n","after_lost",
                  "after_wait_timeout_order"):
            row[k]=sum(r[k] for r in items) if items and all(r[k] is not None for r in items) else None
        yield row


def main():
    require_actions()
    import sys
    if sys.argv[1:] not in ([],["--setup-followup"],["--independent"]):
        raise ValueError("Unknown booking series")
    followup=sys.argv[1:]==["--setup-followup"]
    repeat=sys.argv[1:]==["--independent"]
    if followup:
        keys=[("early","3"),("late","5")]
        tables,summaries=collect("49515400632","0d9d23c41a580a8200c276a8ca53877c2ce9db19",
                                 [(p,i,l) for p,i in keys for l in "ab"],OUT)
        tables["pairs"]=[match(p,i,summaries) for p,i in keys]
    else:
        run,revision=(REPEAT,REPEAT_REV) if repeat else (RUN,REV)
        tables,summaries=collect(run,revision,product(PHASE,PAIRS,"ab"),OUT)
        tables["pairs"]=[match(p,i,summaries) for p,i in product(PHASE,PAIRS)]
        tables["phases"]=[phase_result(p,tables["pairs"],summaries) for p in PHASE]
        tables["observed"]=[row for phase in PHASE for row in observed(phase,tables["pairs"],summaries)]
        if repeat:
            total=sum(r["runner_seconds"] for r in tables["job-durations"])
            print("Total deployment runner seconds",total)
            print("Passenger replacement attempts",sum(r["replacements"] for r in tables["preparation"]))
        else:
            tables["previous-controls"]=list(previous_controls())
    for key,rows in tables.items():
        if rows:
            export(key+".csv",rows)
        if key in ("phases","pairs","previous-controls","observed"):
            print((OUT/(key+".csv")).read_text())
    if not followup:
        (OUT/"pairs.svg").write_text(render(tables["pairs"]))
    (OUT/"SHA256SUMS").write_text("".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
                                           for p in sorted(OUT.iterdir()) if p.is_file()))


if __name__=="__main__":
    main()
