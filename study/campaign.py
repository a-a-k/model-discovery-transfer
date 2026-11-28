"""Remote calibration, discovery, interventions and independent paired observations."""
import argparse
import concurrent.futures
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import threading
import time

import requests

from .live import EVIDENCE, RUNTIME, Load, OPERATIONS, require_actions, save
from .model import build
from .telemetry import normalize


def read(path):
    return json.loads(Path(path).read_text())


def subject(system, action, *, check=True):
    return subprocess.run(["bash",f"scripts/{system}.sh",action],check=check,timeout=600)


def calibrate(system, footprint, mode):
    sample=Load(system,0,"pilot-"+mode)
    warm=sample.run("warm",10,1,12)
    outcomes=read(EVIDENCE/"blocks/warm/outcomes.json")
    if not outcomes or any(r["outcome"] is not True for r in outcomes):
        raise ValueError("Healthy fixtures failed end-to-end qualification")
    durations=sorted(r["elapsed_ms"] for r in outcomes)
    deadline=max(2,math.ceil(2*durations[-1]/1000))
    tested=[]
    rates=[0.5,1] if mode=="pilot" else [0.5,1,2,4]
    for ix,rate in enumerate(rates):
        label=f"capacity-{ix}"
        block=sample.run(label,20,rate,deadline)
        rows=read(EVIDENCE/"blocks"/label/"outcomes.json")
        passed=block["started"]==block["offered"] and sum(r["outcome"] is True for r in rows)>=0.99*len(rows)
        tested.append({"rate":rate,"accepted":passed,"actual_rate":block["offered"]/block["seconds"]})
        if not passed:
            break
    valid=[s["actual_rate"] for s in tested if s["accepted"]]
    if not valid:
        raise ValueError("No qualified rate on this footprint")
    cap=max(valid)
    config={"system":system,"footprint":footprint,"mode":mode,"capacity":tested,"deadline":deadline,
        "rates":{"normal":0.30*cap,"elevated":0.75*cap},"warmup_offered":warm["offered"]}
    save(EVIDENCE/"settings.json",config)


def runtime_samples(system, done, values):
    if system=="fineract":
        ids=subprocess.check_output(["docker","compose","-f","deploy/fineract/compose.yaml","ps","-q","api1","api2"],text=True).split()
        ips=[subprocess.check_output(["docker","inspect","-f","{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",cid],text=True).strip() for cid in ids]
        if len(ips)!=2:
            raise ValueError("Two Fineract instances required")
    env={**os.environ,"KUBECONFIG":str((RUNTIME/"kubeconfig").resolve())}
    while not done.is_set():
        if system=="fineract":
            states=[]
            for ip in ips:
                try:
                    states.append(requests.get(f"http://{ip}:8080/fineract-provider/api/v1/offices",
                        auth=("mifos","password"),headers={"Fineract-Platform-TenantId":"default"},timeout=2).status_code==200)
                except requests.RequestException:
                    states.append(False)
        else:
            endpoints=json.loads(subprocess.check_output(["kubectl","-n","transfer","get","endpoints","ts-order-service","-o","json"],env=env,timeout=8))
            ready=sum(len(s.get("addresses",[])) for s in endpoints.get("subsets",[]))
            states=[i<ready for i in range(2)]
        values.append({"time":time.time(),"ready":sum(states),"desired":2})
        done.wait(2)


def schedule(settings, load):
    rate=settings["rates"][load]
    minimum=10 if settings["mode"]=="pilot" else 50
    # Exact 80/20 mix and rate over the whole block.
    count=5*math.ceil(max(minimum,rate*25)/5)
    return count/rate, rate, settings["deadline"]


def training_groups(system, labels, source):
    windows=[]
    ids={}
    for label in labels:
        folder=EVIDENCE/"blocks"/label
        meta=read(folder/"block.json")
        windows.append((meta["started_at"],meta["ended_at"]))
        ids.update({r["trace"]:r["op"] for r in read(folder/"offered.json")})
    path=RUNTIME/("telemetry" if source=="native" else "obi")/"traces.jsonl"
    counts={"source":source,"collector_file":path.is_file(),"bytes":path.stat().st_size if path.is_file() else 0,
            "spans":0,"services":{},"database_spans":0}
    groups=normalize(path,source,windows,ids,counts)
    counts["operation_traces"]=len(groups)
    save(EVIDENCE/f"{source}-capture.json",counts)
    save(EVIDENCE/f"{source}-traces.json",groups)
    return groups


def discover(settings,seed):
    system=settings["system"]
    started=time.time()
    load=Load(system,seed,"discovery")
    initialized=time.time()
    subprocess.run(["bash","scripts/pbs.sh"],check=True)
    tooling=time.time()
    b0={}
    availability={}
    for profile in settings["rates"]:
        seconds,rate,deadline=schedule(settings,profile)
        rows=load.prepare(profile,round(seconds*rate))
        stop=threading.Event()
        readings=[]
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            sampling=pool.submit(runtime_samples,system,stop,readings)
            try:
                load.run(profile,seconds,rate,deadline,rows)
            finally:
                stop.set()
            sampling.result()
        save(EVIDENCE/f"readiness-{profile}.json",readings)
        if not readings:
            raise ValueError("No calibration readiness samples")
        availability[profile]=sum(r["ready"] for r in readings)/(2*len(readings))
        outcomes=read(EVIDENCE/"blocks"/profile/"outcomes.json")
        for op in OPERATIONS[system]:
            vals=[r["outcome"] for r in outcomes if r["op"]==op]
            known=all(isinstance(v,bool) for v in vals) and bool(vals)
            b0.setdefault(op,{})[profile]={"s":sum(v is True for v in vals),"n":len(vals),
                "unknown":sum(v is None for v in vals),"delta":0 if known else None,
                "probability":sum(v is True for v in vals)/len(vals) if known else None}
    collected=time.time()
    time.sleep(6)
    native=training_groups(system,list(settings["rates"]),"native")
    initial=build(system,seed,"native",native,availability)
    save(EVIDENCE/"native-before-supplement.json",initial)
    fitted=time.time()
    chosen=dict(initial)
    gaps=[op for op,res in initial.items() if res["status"]=="unavailable"]
    if gaps:
        start=time.time()
        agent=subprocess.run(["bash","scripts/obi.sh",system],capture_output=True,text=True,timeout=180)
        info={"triggered_for":gaps,"exit":agent.returncode}
        if agent.returncode==0:
            seconds,rate,deadline=schedule(settings,"normal")
            load.run("supplement",seconds,rate,deadline)
            time.sleep(7)
            extra=training_groups(system,["supplement"],"obi")
            combined=build(system,seed,"supplement",native+extra,availability)
            for op in gaps:
                chosen[op]=combined[op]
            info["source_traces"]=len(extra)
            counts=read(EVIDENCE/"obi-capture.json")
            if not counts["spans"]:
                for op in gaps:
                    if chosen[op]["status"]=="unavailable":
                        chosen[op]={"status":"acquisition_failure","reason":"No eBPF spans in the live supplemental window"}
        else:
            info["diagnostic"]=agent.stderr[-850:]
            for op in gaps:
                chosen[op]={"status":"acquisition_failure","reason":"Supplemental collector did not start"}
        for vessel in ("transfer-obi","transfer-obi-export"):
            with (EVIDENCE/(vessel+".log")).open("w") as stream:
                subprocess.run(["docker","logs","--tail","45",vessel],stdout=stream,stderr=subprocess.STDOUT)
        info["seconds"]=time.time()-start
        save(EVIDENCE/"supplement.json",info)
    # Calibration and all incoming traces precede the independently hosted validation jobs.
    routing={}
    for op,profiles in b0.items():
        routing[op]={}
        for profile,cal in profiles.items():
            h=availability[profile]
            a2=1-(1-h)**2
            q=cal["probability"]
            # This rule is defined only when the targeted tier is mandatory.
            eligible=op in ("read-account","deposit","reserve")
            routing[op][profile]=1000*(a2-h)*min(1,q/a2) if eligible and q is not None and a2 else None
    predictions={"system":system,"seed":seed,"settings":settings,"b0":b0,"routing":routing,"pbs":chosen,
        "availability":availability,"produced_at":time.time(),"elapsed_seconds":time.time()-started}
    save(EVIDENCE/"predictions.json",predictions)
    save(EVIDENCE/"forecast-costs.json",{"system":system,"seed":seed,"seconds":{
        "common_fixture_initialization":initialized-started,"pbs_tool_install":tooling-initialized,
        "common_healthy_requests_and_readiness":collected-tooling,"native_collection_and_fit":fitted-collected,
        "supplement_and_finalization":time.time()-fitted}})
    digest=hashlib.sha256((EVIDENCE/"predictions.json").read_bytes()).hexdigest()
    (EVIDENCE/"predictions.sha256").write_text(digest+"  predictions.json\n")
    if any(v["status"]=="tool_error" for v in chosen.values()):
        raise RuntimeError("PBS tool execution failed; see per-operation diagnostics")


def phase(load, label, action, args, rows):
    """Send actual requests across the transition; persist both control-plane and client timelines."""
    folder=EVIDENCE/"blocks"/label
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(load.run,label,*args,rows,True)
        timeout=time.monotonic()+25
        while not future.done() and time.monotonic()<timeout:
            if (folder/"client.jsonl").is_file() and (folder/"client.jsonl").stat().st_size:
                break
            time.sleep(0.15)
        started=time.time()
        try:
            subject(load.system,action)
        finally:
            save(EVIDENCE/f"transition-{label}.json",{"action":action,"start":started,"ready_or_stopped":time.time()})
        future.result()
    load.reconcile(label)


def observe(settings,seed,profile,role):
    system=settings["system"]
    test=Load(system,seed,role+"-"+profile)
    args=schedule(settings,profile)
    count=round(args[0]*args[1])
    fast_count=5*math.ceil(max(5,12*args[1])/5)
    fast=(fast_count/args[1],args[1],args[2])
    fixtures={s:test.prepare(s,count) for s in ("two","one")}
    if role=="validation":
        fixtures.update({s:test.prepare(s,fast_count) for s in ("withdrawal","restoration")})
    # Prepare both arms while both replicas and the database are healthy.
    if seed%2:
        test.run("two",*args,fixtures["two"])
    if role=="validation":
        phase(test,"withdrawal","one",fast,fixtures["withdrawal"])
    else:
        subject(system,"one")
    test.run("one",*args,fixtures["one"])
    if role=="validation":
        phase(test,"restoration","two",fast,fixtures["restoration"])
    elif seed%2==0:
        subject(system,"two")
    if seed%2==0:
        test.run("two",*args,fixtures["two"])
    if profile=="normal" and role=="validation":
        # Oracle runs only once its storage is available again.
        small=test.prepare("db-control",max(5,round(fast[0]*fast[1])))
        try:
            subject(system,"db-off")
            test.run("db-control",*fast,small,defer=True)
        finally:
            subject(system,"db-on")
        for _ in range(30):
            if subprocess.run(["bash",f"scripts/{system}.sh","sql","SELECT 1"],capture_output=True).returncode==0:
                break
            time.sleep(2)
        test.reconcile("db-control")
    from .stats import paired
    summary=paired(read(EVIDENCE/"blocks/two/outcomes.json"),read(EVIDENCE/"blocks/one/outcomes.json"),OPERATIONS[system])
    save(EVIDENCE/"pair.json",{"system":system,"seed":seed,"load":profile,"role":role,"operations":summary,
        "finished_at":time.time(),"settings":settings})


if __name__=="__main__":
    require_actions()
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["calibrate","discover","direct","validation"])
    parser.add_argument("--system",required=True,choices=OPERATIONS)
    parser.add_argument("--footprint",default="full",choices=["full","slice"])
    parser.add_argument("--mode",default="pilot",choices=["pilot","confirm"])
    parser.add_argument("--seed",type=int,default=1)
    parser.add_argument("--load",choices=["normal","elevated"],default="normal")
    args=parser.parse_args()
    if args.action=="calibrate":
        calibrate(args.system,args.footprint,args.mode)
    else:
        config=read("inputs/settings.json")
        if config["system"]!=args.system:
            raise ValueError("Wrong calibration settings")
        if args.action=="discover":
            discover(config,args.seed)
        else:
            observe(config,args.seed,args.load,args.action)
