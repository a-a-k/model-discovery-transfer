"""Apply the published observed-server-edge union to two observed Bering views."""
import hashlib
import importlib
import json
from pathlib import Path
import subprocess
import sys

from .live import RUNTIME, save
from .routing import reachable
from .telemetry import CONTRACTS, bering_spans, operation_for


def observed_union(folder,op,groups,run_binary):
    # A same-operation PostgreSQL client must still descend from a Fineract entry.
    # A logical cross-request graph cannot establish that database witness.
    entry,_,_,targets=CONTRACTS[op]
    if entry=="fineract":
        return None
    views={"native":[g for g in groups if g["op"]==op and g["source"]=="native"],
           "joint":[g for g in groups if g["op"]==op]}
    if not views["native"] or not any(g["source"]=="obi" for g in views["joint"]):
        return None
    roots=[s for g in views["joint"] for s in g["spans"] if s["kind"]=="server" and s["service"]==entry
           and operation_for(s["attributes"].get("http.route",s["name"]),
                            str(s["attributes"].get("http.request.method","")))==op]
    if not roots:
        return None
    folder.mkdir(parents=True,exist_ok=True)
    subprocess.run(["bash","scripts/union.sh"],check=True,timeout=180)
    sys.path.insert(0,str((RUNTIME/"ebpf-acquisition/src").resolve()))
    try:
        union_function=importlib.import_module("ebpf_discovery.toolchain_v5").context_edge_union
    finally:
        sys.path.pop(0)
    models={}
    hashes={}
    for label,view in views.items():
        spans=bering_spans(view,op)
        traces=folder/(label+"-observations.json")
        path=folder/(label+"-bering.json")
        save(traces,{"spans":spans})
        run_binary("bering","discover","--input",traces,"--out",path,"--snapshot-out",folder/(label+"-snapshot.json"),
                   "--discovered-at",spans[0]["start_time"],log=folder/"assembly.log")
        models[label]=json.loads(path.read_text())
        hashes[label]=hashlib.sha256(path.read_bytes()).hexdigest()
    merged,proof=union_function(models["native"],models["joint"])
    proof["inputs_sha256"]=hashes
    save(folder/"union-proof.json",proof)
    save(folder/"derived-model.json",merged)
    if proof["semantic_identity_conflicts"] or not reachable(entry,targets,merged["edges"]):
        return None
    return {"source":"observed_server_edge_union_v1","type":"operation_conditioned_logical_graph",
            "root_trace":roots[0]["trace_id"],"input_models":hashes,"added_edge_ids":proof["added_edge_ids"]},merged["edges"]
