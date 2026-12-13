"""Prospective conditional forecasts on the single-service projection of each operation."""
from collections import Counter
import hashlib
import json
import sys
from pathlib import Path
import time
from .five_model import OPS, SLOTS, WINDOW, evaluate
from .live import require_actions, save
from .combined_model import preflight, forecast

SERVICE={"fineract":"fineract","train-ticket":"ts-order-service","otel":"product-catalog",
         "deathstar":"user-timeline-service","petclinic":"visits-service"}


def structural(system,op,required,root):
    # Keep only the controlled service and a logical operation entry. Everything
    # outside this projection is held up, just as in the matched withdrawal.
    target=SERVICE[system]
    entry="operation"
    trigger="/"+op
    signature=f"{entry}:POST {trigger}"
    targets=[target] if required else [entry]
    contract=(entry,"POST",trigger,targets)
    counts={entry:1,target:len(SLOTS[system])}
    folder=root/op
    folder.mkdir(parents=True)
    docs=[("compose.yaml",{"services":{k:{"image":"projection/"+k} for k in counts}})]
    preflight(folder,"projected-compose",op,contract,docs,counts)  # Compose inventory encoder
    edges=[{"from":entry,"to":target,"kind":"sync","blocking":True}] if required else []
    model={"source":{"type":"topology_api","ref":"five://single-service-projection"},
           "services":[{"id":k,"name":k,"replicas":v,"failure_eligible":True} for k,v in counts.items()],
           "edges":edges,"endpoints":[{"id":signature,"entry_service":entry,"method":"POST",
             "path":trigger,"predicate_ref":op,"semantics":{"predicate_mode":"external_predicate",
             "mandatory_targets":targets,"dependency_modes":["sync"],"source":"registered-operation"}}]}
    save(folder/"topology.json",model)
    results={}
    for key,count in [("healthy",counts[target]),("withdraw",counts[target]-1)]:
        _,v=forecast(folder,{**counts,target:count},"2026-12-13T00:00:00Z",op,contract,signature,
                     {key:{}} ,key,1,trials=1)
        results[key]=v[key]["availability"]
    if results!={"healthy":1,"withdraw":1}:
        raise ValueError(f"Unexpected structural result for {op}")
    return results


def predict(folder,system,use_stock=True):
    start=time.monotonic()
    raw=(folder/"healthy.json").read_bytes()
    data=json.loads(raw)
    if data["system"]!=system or data["seconds"]*1000!=WINDOW[system]:
        raise ValueError("Workload or system mismatch")
    n=Counter(r["op"] for r in data["rows"])
    if set(n)-set(OPS[system]):
        raise ValueError("Unknown operation")
    totals=dict(n)
    if (folder/"driver.json").exists():
        totals=json.loads((folder/"driver.json").read_bytes())["offers"]
    operations={}
    for op in OPS[system]:
        result=evaluate(data,op)
        result["offered"]=totals.get(op,0)
        result["route_multiplicities"]=dict(Counter(len(r["contacts"]) for r in data["rows"]
                                                    if r["op"]==op and r["complete"]))
        consistent={r["expected"] for r in data["rows"] if r["op"]==op}
        if len(consistent)==1 and use_stock:
            result["stock"]=structural(system,op,consistent.pop()>0,Path("evidence/structural"))
        result["scope"]="conditional on complete observed calls, fail on stale required contact"
        operations[op]=result
    return dict(system=system,capture_run=data["run"],capture_sha=data["revision"],
                input_sha256=hashlib.sha256(raw).hexdigest(),capture_seconds=data["capture_seconds"],
                calculation_seconds=time.monotonic()-start,operations=operations)


if __name__=="__main__":
    require_actions()
    system=sys.argv[1]
    forecast_data=predict(Path("inputs"),system)
    save(Path("publication/forecast.json"),forecast_data)
    for op,x in forecast_data["operations"].items():
        print(op,x["complete"],x["offered"],x["profiles"][:1],flush=True)
    if any(x["status"]!="conditional" for x in forecast_data["operations"].values()):
        raise RuntimeError("Unavailable operations retained. Inspect before validation.")
