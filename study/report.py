"""Produce a publication table from frozen predictions and fresh per-seed validation pairs."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import mean, stdev

from .live import OPERATIONS,save
from .stats import metric_bounds


def files(root,name):
    for path in root.rglob(name):
        yield path,json.loads(path.read_text())


def summary(values):
    n=len(values)
    if not n:
        return {"n":0,"mean":None,"ci95":None}
    avg=mean(values)
    ci=None
    if n>1 and stdev(values)>0:
        from scipy.stats import t
        h=float(t.ppf(1-0.05/(2*8),n-1))*stdev(values)/math.sqrt(n)
        ci=[avg-h,avg+h]
    return {"n":n,"mean":avg,"ci95":ci}


def report(root,out,systems,seeds,mode):
    models={}
    for path,p in files(root,"predictions.json"):
        checksum=(path.parent/"predictions.sha256").read_text().split()[0]
        if hashlib.sha256(path.read_bytes()).hexdigest()!=checksum:
            raise ValueError("Prediction checksum mismatch")
        key=(p["system"],p["seed"])
        if key in models: raise ValueError("Duplicate prediction")
        models[key]=p
    direct={}
    for path,d in files(root,"direct.json"):
        key=(d["system"],d["load"])
        if key not in direct or len(d["seeds"])>len(direct[key]["seeds"]):
            direct[key]=d
    pairs={}
    for _,p in files(root,"pair.json"):
        if p["role"]=="validation":
            key=(p["system"],p["seed"],p["load"])
            if key in pairs: raise ValueError("Duplicate validation pair")
            pairs[key]=p
    rows=[]
    for system in systems:
        for seed in seeds:
            pred=models.get((system,seed),{})
            for load in ("normal","elevated"):
                pair=pairs.get((system,seed,load),{})
                for op in OPERATIONS[system]:
                    truth=pair.get("operations",{}).get(op,{})
                    model=pred.get("pbs",{}).get(op,{})
                    vals=model.get("values",{}).get(load,{})
                    cheap=pred.get("b0",{}).get(op,{}).get(load,{})
                    live=direct.get((system,load),{}).get("operations",{}).get(op,{})
                    point={"pbs":vals.get("delta"),"b0":cheap.get("delta"),"direct":live.get("delta")}
                    point["routing"]=pred.get("routing",{}).get(op,{}).get(load)
                    point["graph_exact"]=model.get("graph_exact",{}).get(load)
                    point["first_pair"]=live.get("first_pair")
                    row={"system":system,"seed":seed,"load":load,"operation":op,"observed":truth.get("delta"),
                        "observed_lo":truth.get("lo"),"observed_hi":truth.get("hi"),"model_status":model.get("status","missing"),
                        **point}
                    for method,val in point.items():
                        band=metric_bounds(val,truth["lo"],truth["hi"]) if truth else None
                        row[method+"_error_lo"]=band[0] if band else None
                        row[method+"_error_hi"]=band[1] if band else None
                    rows.append(row)
    out.mkdir(parents=True,exist_ok=True)
    with (out/"comparison.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    groups=[]
    for system in systems:
        for load in ("normal","elevated"):
            for op in OPERATIONS[system]:
                group=[r for r in rows if (r["system"],r["load"],r["operation"])==(system,load,op)]
                answers={m:summary([r[m+"_error_lo"] for r in group if r["observed"] is not None and r[m] is not None])
                         for m in ("pbs","b0","direct","routing","graph_exact","first_pair")}
                common=[r for r in group if r["observed"] is not None and r["pbs"] is not None and r["b0"] is not None]
                delta=summary([r["pbs_error_lo"]-r["b0_error_lo"] for r in common])
                groups.append({"system":system,"operation":op,"load":load,"planned":len(group),
                    "observed_points":sum(r["observed"] is not None for r in group),
                    "pbs_issued":sum(r["pbs"] is not None for r in group),"absolute_errors":answers,
                    "paired_error_difference_pbs_minus_b0":delta})
    jobs=[j for _,j in files(root,"job.json")]
    # Total elapsed job timings from the Actions API are published with all run attempts.
    costs={}
    for j in jobs:
        k=j["system"]+"/"+j["phase"]
        costs[k]=costs.get(k,0)+(j["end"]-j["start"])/60
    confirmed=mode=="confirm" and all(g["observed_points"]==g["planned"] for g in groups)
    data={"mode":mode,"groups":groups,"identified_validation_complete":confirmed,
        "workflow_stage_runner_minutes":costs,"human_minutes":None,
        "economic_verdict":"undetermined; no independently timed human preparation ledger",
        "model_availability":sum(r["pbs"] is not None for r in rows),"registered_cases":len(rows)}
    save(out/"results.json",data)
    lines=["# Transfer study results","",f"Series: {mode}. External paired contrasts: {len(rows)} registered. PBS forecasts: {data['model_availability']}.",
        "","Mean absolute error is in extra incorrect operations per 1,000. Coverage reports issued PBS forecasts and identified live contrasts.",
        "","| System | Operation | Load | PBS coverage | Identified live | PBS MAE | B0 MAE | Direct MAE |",
        "|---|---|---|---:|---:|---:|---:|---:|"]
    for g in groups:
        def fmt(m):
            v=g["absolute_errors"][m]["mean"]
            return "—" if v is None else f"{v:.2f}"
        lines.append(f"| {g['system']} | {g['operation']} | {g['load']} | {g['pbs_issued']}/{g['planned']} | {g['observed_points']}/{g['planned']} | {fmt('pbs')} | {fmt('b0')} | {fmt('direct')} |")
    lines+=["","Economic advantage is undetermined until complete comparable human and compute costs are available.",
            "See comparison.csv for coverage, unknown-outcome bounds and the restricted routing comparison."]
    (out/"README.md").write_text("\n".join(lines)+"\n")
    return data


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--systems",required=True)
    p.add_argument("--repeats",type=int,required=True)
    p.add_argument("--mode",required=True)
    a=p.parse_args()
    report(Path("inputs"),Path("publication"),json.loads(a.systems),range(1,a.repeats+1),a.mode)
