"""Acquire healthy call sequences. Raw responses and customer data stay on the runner."""
from collections import Counter
from dataclasses import asdict
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from .live import Load, read_client_events, require_actions, save
from .campaign import precondition, training_groups
from .combined_campaign import physical_contract, schedule, send_block
from .combined_faults import KUBE, invoke
from .icse_rounds import availability

LEGACY = {"deathstar": "deathstarbench_social_network", "otel": "opentelemetry_demo",
          "petclinic": "spring_petclinic_microservices"}


def legacy(system, validation=None):
    rc=fixture=None
    from telemetry_availability import v3_comparison_acquisition_v1 as a
    from telemetry_availability.v3_ordinary_identity_v2 import DS_ENTRIES, replica_identity
    profile_id = LEGACY[system]
    settings = a.read(Path("configs/v4_confirmation_design_v1.json"))
    calls = a.read(Path("configs/v3_ordinary_identity_v2.json"))["profiles"][profile_id]["declared_calls"]
    config = a.load_frozen_live_validation_config("configs/m7_frozen_live.yaml").stochastic
    out = Path("workflow-results/acquisition").resolve()
    out.mkdir(parents=True, exist_ok=True)
    namespace = "five-"+os.environ["GITHUB_RUN_ID"]+"-"+os.environ["GITHUB_RUN_ATTEMPT"]
    bundle = Path("bundle").resolve()
    if system == "petclinic":
        _, rc, config, profile, runtime = a.config_objects()
        fixture = a.adapt_fixture(a.read(bundle/"fixture.json"))
        path = a.petclinic_compose(bundle, out, rc, "split")
        if validation:
            validation.configure(out/"haproxy.cfg")
        a.command(["docker","compose","-f",str(path),"up","-d"], log=out/"logs/start.log")
        until = time.monotonic()+rc["startup_deadline_seconds"]
        while time.monotonic() < until:
            if all(a.execute(runtime.base_url, op, f"warm-{op}", fixture, rc)["semantic_success"]
                   for op in ("list_owners","owner_details_with_visits","list_vets")):
                break
            time.sleep(5)
        else:
            raise RuntimeError("Petclinic readiness failed")
    else:
        profile = a.select_placement_pilot_profile(config.placement, profile_id)
        runtime = a.select_runtime_pilot_profile(config.placement.runtime, profile_id)
        path = out/"pinned-compose.json"
        a.wait_for_frontend(runtime, config.placement.runtime.readiness_timeout_seconds)
        time.sleep(config.placement.runtime.post_start_stabilization_seconds)
        a.initialize_profile(runtime)
        checks, _, effects = a._semantic_sentinels(config, profile, runtime, "split", "N", 0, namespace)
        if not effects["passed"] or not all(w["semantic_success"] for w in checks):
            raise RuntimeError("Application sentinels failed")
    config = a.replace(config,request_rate_per_second=settings["request_rate_per_second"],
                       request_workers=settings["request_workers"])
    duration = settings["baseline_seconds"]
    if validation:
        return validation.legacy(a,config,rc,profile,runtime,path,namespace,fixture,duration,settings)
    start = a._utc_now()
    if system == "petclinic":
        identity = dict(profile=profile_id,placement="split",failure_law="N",repetition=0)
        rows, _, _, _ = a.petclinic_period(config,rc,profile,runtime,identity,"baseline",duration,
                                            path,(),namespace,fixture)
    else:
        rows, _, _, _, _ = a._run_period(config,profile,runtime,"split","N",0,"baseline",duration,
                                         path,(),base_seed=settings["main_seed"],request_namespace=namespace)
    time.sleep(settings["trace_flush_seconds"])
    if system != "deathstar":
        collector = "collector" if system == "petclinic" else "otel-collector"
        a.command(["docker","compose","-f",str(path),"stop","-t","30",collector], log=out/"logs/stop.log")
    if system == "petclinic":
        native, fmt = out/"traces/native.jsonl","otlp_jsonl_v1"
    else:
        _, error = a._collect_telemetry(runtime,start,out)
        if error:
            raise RuntimeError(error)
        native, fmt = ((out/"raw-telemetry.json","jaeger_json_v1") if system=="deathstar" else
                       (out/"raw-telemetry.log","otlp_jsonl_v1"))
    grouped, _ = a.read_native(native,{r["trace_id"] for r in rows},fmt)
    dataset = []
    for r in rows:
        op = r["operation"]
        spans = grouped.get(r["trace_id"],[])
        parents = {s.span_id:s for s in spans}
        contacts = []
        unresolved = False
        for s in spans:
            parent = parents.get(s.parent_id)
            if s.service != profile.target_service or (parent and parent.service==s.service):
                continue
            if not parent or not (s.server or (system=="deathstar" and not s.native_kind and s.operation in DS_ENTRIES)):
                unresolved = True
                continue
            label = replica_identity(asdict(s),dict(target_service=profile.target_service,
                                                   replicas=profile.replica_services))["replica"]
            if not label:
                unresolved = True
                continue
            contacts.append((s.start_us, "gateway", label))
        origin = datetime.fromisoformat(r['started_at']).timestamp()*1e6
        sequence = [[round((t-origin)/1000,3),c,label] for t,c,label in sorted(contacts)]
        complete = (len(sequence)==calls[op] and not unresolved and all(x[0]>=0 for x in sequence))
        dataset.append(dict(op=op,ok=bool(r["semantic_success"]) and not r["timed_out"],
                            complete=complete, contacts=sequence, expected=calls[op]))
    return dataset, duration


def alter_bank():
    cfg = Path("deploy/fineract/haproxy.cfg")
    cfg.write_text(cfg.read_text()+"\n  http-response set-header X-Study-Replica %[srv_name]\n")
    script = Path("study/load.js")
    text = script.read_text()
    if text.count("elapsed_ms:elapsed,status:response.status") != 1:
        raise RuntimeError("Unexpected client event schema")
    script.write_text(text.replace("elapsed_ms:elapsed,status:response.status",
                      "backend:response.headers['X-Study-Replica'] || '',elapsed_ms:elapsed,status:response.status"))


def modern(system, validation=None):
    bank = system=="fineract"
    if bank:
        alter_bank()
    if validation:
        validation.prepare()
    subprocess.run(["bash",f"scripts/{system}.sh","up","full","3"],check=True)
    batch = schedule(system,"hour" if bank else "segment","full")
    load = Load(system,801,"five-healthy")
    precondition(load)
    if not bank:
        from .icse_replication import controlled_block
        for i in (1,2):
            controlled_block(load,batch,f"warm-{i}",i)
        time.sleep(60)
        # Only discovery consumes these spans. Withdrawal and control jobs use
        # the sealed healthy forecast and the external client / SQL outcomes.
        if validation is None:
            subprocess.run(["bash","scripts/obi.sh",system],check=True)
    if validation:
        return validation.modern(load,batch)
    label="baseline"
    rows=physical_contract(load,label,batch,3)
    def live_orders():
        pods=json.loads(invoke([*KUBE,"get","pods","-l","app=ts-order-service","-o","json"]))["items"]
        return {p["status"]["podIP"]:p["metadata"]["uid"] for p in pods}
    if not bank:
        before=live_orders()
    raw=send_block(load,label,batch,rows)
    availability(label,raw)
    events=read_client_events(Path("evidence/blocks/baseline/client.jsonl"))
    ends={e["id"]:e for e in events if e.get("event")=="finish"}
    dataset=[]
    if bank:
        for row in rows:
            e=ends[row["id"]]
            slot={"first":"a","second":"b","third":"c"}.get(e["backend"])
            dataset.append(dict(op=row["op"],ok=e["ack"],expected=1,complete=bool(slot),
                                contacts=[[0,"gateway",slot]] if slot else []))
    else:
        if len(before)!=3 or before!=live_orders():
            raise ValueError("Order deployment changed during observation")
        slots={ip:"abc"[i] for i,ip in enumerate(sorted(before))}
        time.sleep(7)
        groups=training_groups(system,[label],"obi")
        for g in groups:
            op=g["op"]
            targets=[s for s in g["spans"] if s["kind"]=="client" and "/orderservice/" in s["name"].lower()]
            roots=[s for s in g["spans"] if s["kind"]=="server" and s["service"]=="ts-gateway-service"]
            if op not in ("reserve","search") or len(roots)!=1:
                continue
            base=datetime.fromisoformat(roots[0]["start_time"])
            expected=6 if op=="search" else 5
            sequence=sorted([[round((datetime.fromisoformat(s["start_time"])-base).total_seconds()*1000,3),
                             s["service"],slots.get(s["attributes"].get("server.address"),"?")] for s in targets])
            complete=len(sequence)==expected and all(t>=0 and r!="?" for t,c,r in sequence)
            dataset.append(dict(op=op,ok=None,expected=expected,complete=complete,contacts=sequence))
        # OBI and client trace identifiers can differ. Never join on timing alone.
    save(Path("evidence/five/driver.json"),dict(offers=dict(Counter(e["op"] for e in ends.values())),
         acknowledged=dict(Counter(e["op"] for e in ends.values() if e["ack"]))))
    return dataset,batch["seconds"]


def main():
    require_actions()
    system=sys.argv[1]
    root=Path.cwd()
    started=time.time()
    if system in LEGACY:
        os.chdir(".run/reference")
        try:
            rows,seconds=legacy(system)
        finally:
            os.chdir(root)
    else:
        rows,seconds=modern(system)
    data=dict(system=system,seconds=seconds,capture_seconds=time.time()-started,revision=os.environ["GITHUB_SHA"],
              run=os.environ["GITHUB_RUN_ID"],rows=rows)
    save(root/"evidence/five/healthy.json",data)
    print(system,len(rows),"resolved",dict(Counter(r["op"] for r in rows if r["complete"])))
    if not any(r["complete"] and r["contacts"] for r in rows):
        raise RuntimeError("No resolved contacts")


if __name__=="__main__":
    main()
