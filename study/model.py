"""Build the pinned PBS model only after validating its observed operation bindings."""
import json
import os
from pathlib import Path
import subprocess
import time

import yaml

from .live import EVIDENCE, OPERATIONS, RUNTIME, save
from .routing import graph_delta
from .context import observed_union
from .telemetry import CONTRACTS, bering_spans, witnesses


def binary(name, *args, log):
    with log.open("a") as stream:
        subprocess.run([str((RUNTIME/"bin"/name).resolve()),*map(str,args)],stdout=stream,stderr=stream,
                       check=True,timeout=180)


def inventory(system):
    if system=="fineract":
        cmd=["docker","compose","-f","deploy/fineract/compose.yaml","config","--format","json"]
        raw=json.loads(subprocess.check_output(cmd))
        services={}
        for service,conf in raw["services"].items():
            name="fineract" if service in ("api1","api2") else service
            item=services.setdefault(name,{"image":conf["image"],"deploy":{"replicas":0}})
            item["deploy"]["replicas"]+=1
            if name=="fineract":
                item["environment"]={k:v for k,v in conf.get("environment",{}).items()
                    if k.startswith(("OTEL_","MANAGEMENT_TRACING","FINERACT_MANAGEMENT_TRACIING"))}
        return [("compose.yaml",{"services":services})]
    env={**os.environ,"KUBECONFIG":str((RUNTIME/"kubeconfig").resolve())}
    items=json.loads(subprocess.check_output(["kubectl","-n","transfer","get","deploy","-o","json"],env=env))["items"]
    docs=[]
    for d in items:
        containers=[{"name":c["name"],"image":c["image"],"ports":c.get("ports",[]),
            "env":[e for e in c.get("env",[]) if e["name"].startswith(("SW_","JAVA_TOOL_OPTIONS"))]} for c in d["spec"]["template"]["spec"]["containers"]]
        name=d["metadata"]["name"]
        docs.append((name+".yaml",{"apiVersion":"apps/v1","kind":"Deployment","metadata":{"name":name,"namespace":"transfer"},
            "spec":{"replicas":d["spec"]["replicas"],"template":{"spec":{"containers":containers}}}}))
    return docs


def build(system, seed, source, groups, health):
    result={}
    runtime_inventory=inventory(system)
    for op in OPERATIONS[system]:
        folder=EVIDENCE/"model"/source/op
        folder.mkdir(parents=True,exist_ok=True)
        witness=witnesses(groups,op)
        result[op]={"status":"unavailable","reason":"missing operation entry, mandatory ancestry or store witness"}
        union_edges=None
        if not witness and source=="supplement":
            try:
                assembly=observed_union(folder/"context",op,groups,binary)
                if assembly:
                    witness,union_edges=assembly
            except (subprocess.SubprocessError,ImportError,OSError,KeyError,ValueError) as e:
                result[op]={"status":"tool_error","reason":str(e)[:450]}
        if not witness:
            save(folder/"result.json",result[op])
            continue
        entry,method,path,targets=CONTRACTS[op]
        target="fineract" if system=="fineract" else "ts-order-service"
        endpoint=f"{entry}:{method} {path}"
        try:
            save(folder/"witness.json",witness)
            spans=bering_spans(groups,op)
            save(folder/"observations.json",{"spans":spans})
            static=folder/"inventory"
            static.mkdir()
            for name,doc in runtime_inventory:
                (static/name).write_text(yaml.safe_dump(doc))
            (static/"operation.tracetest.yaml").write_text(yaml.safe_dump({"type":"Test","spec":{"id":op,
                "name":op,"trigger":{"type":"http","httpRequest":{"url":"http://"+entry+path,"method":method}}}}))
            scope=sorted(set(targets)|{entry})
            save(folder/"goal.json",{"contract":{"name":"io.mb3r.procrustes.goal","version":"0.1.0"},
                "scope":{"namespaces":["compose" if system=="fineract" else "transfer"],"services":scope},
                "operation":{"id":op,"entry_service":entry,"method":method,"path":path,
                             "mandatory_targets":targets,"scenario_ref":"operation.tracetest.yaml"}})
            log=folder/"toolchain.log"
            binary("procrustes","analyze","--source","execution="+str(static.resolve()),"--goal",folder/"goal.json",
                "--out-dir",folder/"preflight",log=log)
            values={}
            closed_form={}
            for replicas in (2,1):
                dest=folder/str(replicas)
                dest.mkdir()
                # Bind only witnessed services. Inventory alone cannot add a missing operation.
                observed={s["service"] for s in spans}
                overlay={"name":"declared-operation","services":[{"id":s,"replicas":replicas if s==target else 1,
                                    "failure_eligible":s==target} for s in sorted(observed)],
                    "endpoints":[{"id":endpoint,"entry_service":entry,"method":method,"path":path,
                        "predicate_ref":op,"semantics":{"predicate_mode":"external_predicate",
                        "mandatory_targets":targets,"dependency_modes":["sync"],"source":"declared-operation"}}]}
                save(dest/"overlay.json",overlay)
                binary("bering","discover","--input",folder/"observations.json","--overlay",
                    folder/"preflight/bering.overlay.yaml","--overlay",dest/"overlay.json",
                    "--discovered-at",spans[0]["start_time"],"--out",dest/"model.json",
                    "--snapshot-out",dest/"snapshot.json",log=log)
                model_path=dest/"model.json"
                model=json.loads(model_path.read_text())
                if union_edges is not None:
                    model["edges"]=union_edges
                    model_path=dest/"derived-context-model.json"
                    save(model_path,model)
                counts={s["id"]:s["replicas"] for s in model["services"]}
                if target in counts and counts[target]!=replicas:
                    raise ValueError("replica overlay inconsistent")
                if replicas==2:
                    closed_form={name:graph_delta(entry,targets,model.get("edges",[]),target,h)
                                 for name,h in health.items()}
                pred={"type":"edge_aware","entry_service":entry,"mandatory_targets":targets,"edge_modes":["sync"]}
                save(dest/"predicate.json",{"schema_version":"1.1","predicates":{op:pred}})
                profiles=[]
                for load,h in health.items():
                    probs={s:(h if s==target else 1.0) for s in counts}
                    profiles.append({"name":load,"sampling_mode":"independent_replica",
                        "reliability":{"services":probs,"edge_live_probability":1}})
                save(dest/"analysis.json",{"schema_version":"1.3","seed":seed,"trials":30000,
                    "predicate_contract":str((dest/"predicate.json").resolve()),"profiles":profiles,
                    "gate":{"mode":"report","global_threshold":0.0}})
                binary("sheaft","run","--model",model_path,"--analysis",dest/"analysis.json",
                    "--out-dir",dest/"simulation",log=log)
                report=json.loads((dest/"simulation/report.json").read_text())
                values[replicas]={p["name"]:p["simulation"]["endpoint_availability"][endpoint] for p in report["profiles"]}
            result[op]={"status":"forecast","values":{load:{"two":values[2][load],"one":values[1][load],
                "delta":1000*(values[2][load]-values[1][load])} for load in health},"graph_exact":closed_form,"witness":witness}
        except (subprocess.SubprocessError,OSError,KeyError,ValueError) as e:
            result[op]={"status":"tool_error","reason":str(e)[:450]}
        save(folder/"result.json",result[op])
    return result
