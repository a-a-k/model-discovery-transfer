"""Inspect timeouts and discovery in healthy Train Ticket. No faults, no model fitting."""
from collections import Counter, defaultdict
from datetime import datetime
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
import time

from .campaign import precondition, training_groups
from .combined_campaign import schedule, physical_contract, send_block
from .combined_faults import KUBE, invoke, capture
from .five_validate import Validation, checked_replace
from .live import require_actions, save, Load, read_client_events
from .readiness import Registry

SYSTEM="train-ticket"
CLIENTS=("ts-seat-service","ts-preserve-service","ts-security-service")
LOG_OPTION="-Dlogging.level.com.netflix.loadbalancer.DynamicServerListLoadBalancer=DEBUG"
OUT=Path("publication/diagnosis.json")


def refresh(lines):
    # Keep event times, without exporting log contents, addresses or credentials.
    times=[]
    for line in lines:
        if "List of Servers for " not in line or "Filtered List" in line or "ts-order-service" not in line:
            continue
        try:
            times.append(datetime.fromisoformat(line.split()[0]).timestamp())
        except (ValueError,IndexError):
            continue
    gaps=[round(1000*(b-a),2) for a,b in zip(times,times[1:])]
    return {"events":len(times),"intervals_ms":gaps,"median_ms":median(gaps) if gaps else None}


def stats(values):
    seq=sorted(values)
    return dict(n=len(seq),median_ms=round(median(seq),2) if seq else None,
                p95_ms=round(seq[(95*len(seq)-1)//100],2) if seq else None)


def observe(label):
    events=read_client_events(Path("evidence/blocks")/label/"client.jsonl")
    rows=[r for r in events if r.get("event")=="finish"]
    start=min(e["started_ms"] for e in events)
    result={}
    for op in ("search","reserve"):
        group=[r for r in rows if r["op"]==op]
        lost=[r for r in group if not r["ack"]]
        result[op]=dict(**stats([r["elapsed_ms"] for r in group]),lost=len(lost),
            timeouts=sum(r["timed_out"] for r in lost),
            first_loss_ms=min((r["started_ms"]-start for r in lost),default=None),
            status=dict(Counter(r["status"] for r in group)),
            losses_by_start_second=dict(Counter((r["started_ms"]-start)//1000 for r in lost)))
    return result


def pressure():
    result={}
    for resource in ("cpu","io","memory"):
        path=Path("/proc/pressure")/resource
        if path.exists():
            result[resource]=int(path.read_text().splitlines()[0].split("total=")[-1])
    return result


def inventory():
    result={}
    for client in CLIENTS:
        pod=json.loads(invoke([*KUBE,"get","pods","-l","app="+client,"-o","json"]))["items"][0]
        env=pod["spec"]["containers"][0]["env"]
        value=next(e["value"] for e in env if e["name"]=="JAVA_TOOL_OPTIONS")
        lines=invoke([*KUBE,"logs","deployment/"+client,"--timestamps=true"]).splitlines()
        result[client]=dict(refresh(lines),requested_2s="-Dribbon.ServerListRefreshInterval=2000" in value,
                            debug_requested=LOG_OPTION in value,
                            restarts=sum(c["restartCount"] for c in pod["status"]["containerStatuses"]))
    return result


def spans(label):
    samples=defaultdict(list)
    groups=training_groups(SYSTEM,[label],"obi")
    for g in groups:
        for row in g["spans"]:
            if row["kind"]!="server":
                continue
            d=datetime.fromisoformat(row["end_time"])-datetime.fromisoformat(row["start_time"])
            samples[(g["op"],row["service"])].append(1000*d.total_seconds())
    return {op+"/"+s:stats(t) for (op,s),t in samples.items() if re.fullmatch("ts-[a-z0-9-]+",s)}


def main():
    require_actions()
    profile=sys.argv[1]
    result=dict(profile=profile,run=os.environ["GITHUB_RUN_ID"],revision=os.environ["GITHUB_SHA"],blocks={})
    save(OUT,result)
    Validation(SYSTEM,profile,"diagnostic").prepare()
    checked_replace(Path("scripts/train_manifest.py"),'        c["resources"]={"requests":{"cpu":"35m"',
                    '        if name in '+repr(CLIENTS)+':\n'
                    '            for e in c["env"]:\n'
                    '                if e["name"]=="JAVA_TOOL_OPTIONS":\n'
                    '                    e["value"]+=" '+LOG_OPTION+'"\n'
                    '        c["resources"]={"requests":{"cpu":"35m"')
    subprocess.run(["bash","scripts/train-ticket.sh","up","full","3"],check=True)
    initial=capture(SYSTEM,3)
    registry=Registry(SYSTEM)
    load=Load(SYSTEM,801,"rail-diagnosis")
    precondition(load)
    batch=schedule(SYSTEM,"segment","full")
    def block(label,idx):
        # Identical ordering of operation types across all measured windows.
        rows=physical_contract(load,label,batch,idx)
        if label not in ("warm-1","warm-2"):
            target=result.setdefault("sequence",[r["op"] for r in rows])
            buckets=defaultdict(list)
            for r in reversed(rows):
                buckets[r["op"]].append(r)
            rows=[buckets[op].pop() for op in target]
        before=pressure()
        start=time.monotonic()
        raw=send_block(load,label,batch,rows)
        duration=time.monotonic()-start
        after=pressure()
        item=dict(outcomes=observe(label),started=raw["started"],completed=raw["completed"],
                  dropped=raw["generator_dropped"],generator_exit=raw["generator_exit"],
                  registered=registry.count(),pressure_pct={k:round((after[k]-v)/duration/10000,2)
                                                             for k,v in before.items()})
        result["blocks"][label]=item
        save(OUT,result)
        print(label,json.dumps(item,sort_keys=True),flush=True)
        if raw["started"]!=batch["offered"] or raw["completed"]!=raw["started"] or raw["generator_exit"]:
            raise RuntimeError("Incomplete arrivals")
    block("warm-1",1)
    block("warm-2",2)
    time.sleep(60)
    block("before",3)
    subprocess.run(["bash","scripts/obi.sh",SYSTEM],check=True)
    block("instrumented",4)
    time.sleep(7)
    subprocess.run(["docker","stop","transfer-obi"],check=True)
    block("after",5)
    result["client_lists"]=inventory()
    print("refresh",[(k,v["events"],v["median_ms"]) for k,v in result["client_lists"].items()])
    result["stable_identities"]=({r["uid"] for r in initial["slots"]}==
                                 {r["uid"] for r in capture(SYSTEM,3)["slots"]})
    save(OUT,result)
    result["instrumented_server_spans"]=spans("instrumented")
    save(OUT,result)


if __name__=="__main__":
    main()
