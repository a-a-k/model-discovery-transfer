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
from .effort import human_effort,comparison


def files(root,name):
    for path in root.rglob(name):
        yield path,json.loads(path.read_text())


def summary(values, bounds=(0,2000)):
    n=len(values)
    if not n:
        return {"n":0,"mean":None,"ci95":None,"bounded_95":None}
    avg=mean(values)
    ci=None
    if n>1 and stdev(values)>0:
        from scipy.stats import t
        h=float(t.ppf(1-0.05/(2*8),n-1))*stdev(values)/math.sqrt(n)
        ci=[avg-h,avg+h]
    radius=(bounds[1]-bounds[0])*math.sqrt(math.log(2*8/.05)/(2*n))
    return {"n":n,"mean":avg,"ci95":ci,
            "bounded_95":[max(bounds[0],avg-radius),min(bounds[1],avg+radius)]}


def report(root,out,systems,seeds,mode):
    settings={s["system"]:s for path,s in files(root,"settings.json") if path.parent.name.startswith("cal-")}
    models={}
    model_hash={}
    for path,p in files(root,"predictions.json"):
        checksum=(path.parent/"predictions.sha256").read_text().split()[0]
        if hashlib.sha256(path.read_bytes()).hexdigest()!=checksum:
            raise ValueError("Prediction checksum mismatch")
        key=(p["system"],p["seed"])
        if key in models: raise ValueError("Duplicate prediction")
        models[key]=p
        model_hash[key]=checksum
    direct={}
    direct_hash={}
    for path,d in files(root,"direct.json"):
        if path.parent.name!=f"direct-{d['system']}-{d['load']}":
            continue
        checksum=(path.parent/"direct.sha256").read_text().split()[0]
        if hashlib.sha256(path.read_bytes()).hexdigest()!=checksum or not d["stop"]:
            raise ValueError("Invalid direct forecast")
        key=(d["system"],d["load"])
        if key not in direct or len(d["seeds"])>len(direct[key]["seeds"]):
            direct[key]=d
            direct_hash[key]=checksum
    pairs={}
    for path,p in files(root,"pair.json"):
        if p["role"]=="validation":
            key=(p["system"],p["seed"],p["load"])
            if key in pairs: raise ValueError("Duplicate validation pair")
            refs={}
            for method,filename in (("model","predictions.sha256"),("direct","direct.sha256")):
                proof=path.parent/filename
                refs[method]=proof.read_text().split()[0] if proof.is_file() else None
            pairs[key]=(p,refs)
    rows=[]
    for system in systems:
        for seed in seeds:
            pred=models.get((system,1),{})
            for load in ("normal","elevated"):
                pair,refs=pairs.get((system,seed,load),({},{}))
                model_linked=bool(pair) and refs.get("model")==model_hash.get((system,1)) and refs.get("model") is not None
                direct_linked=bool(pair) and refs.get("direct")==direct_hash.get((system,load)) and refs.get("direct") is not None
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
                    point["direct_shrunk"]=live.get("direct_shrunk")
                    row={"system":system,"seed":seed,"load":load,"operation":op,"observed":truth.get("delta"),
                        "observed_lo":truth.get("lo"),"observed_hi":truth.get("hi"),"model_status":model.get("status","missing"),
                        **point}
                    for method,val in point.items():
                        linked=direct_linked if method in ("direct","first_pair","direct_shrunk") else model_linked
                        band=metric_bounds(val,truth["lo"],truth["hi"]) if truth and linked else None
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
                answers={m:summary([r[m+"_error_lo"] for r in group if r["observed"] is not None and r[m+"_error_lo"] is not None])
                         for m in ("pbs","b0","direct","routing","graph_exact","first_pair","direct_shrunk")}
                paired_errors={}
                for other in ("b0","direct","routing","graph_exact","first_pair","direct_shrunk"):
                    common=[r for r in group if r["observed"] is not None and r["pbs_error_lo"] is not None and r[other+"_error_lo"] is not None]
                    paired_errors[other]=summary([r["pbs_error_lo"]-r[other+"_error_lo"] for r in common],(-2000,2000))
                groups.append({"system":system,"operation":op,"load":load,"planned":len(group),
                    "observed_points":sum(r["observed"] is not None for r in group),
                    "pbs_issued":sum(r["pbs"] is not None for r in group),"absolute_errors":answers,
                    "paired_error_difference_pbs_minus_control":paired_errors})
    jobs=[j for _,j in files(root,"job.json")]
    # Total elapsed job timings from the Actions API are published with all run attempts.
    costs={}
    for j in jobs:
        k=j["system"]+"/"+j["phase"]
        costs[k]=costs.get(k,0)+(j["end"]-j["start"])/60
    forecast_costs={}
    for _,record in files(root,"forecast-costs.json"):
        for stage,seconds in record["seconds"].items():
            k=record["system"]+"/"+stage
            forecast_costs[k]=forecast_costs.get(k,0)+seconds/60
    controls=[]
    transition_rows=[]
    diagnostics=[d for _,d in files(root,"validation-diagnostics.json")]
    for path,metadata in files(root,"block.json"):
        if metadata["role"].startswith("validation") and metadata["block"] in ("db-control","withdrawal","restoration"):
            outcome=path.parent/"outcomes.json"
            if not outcome.is_file():
                continue
            observed=json.loads(outcome.read_text())
            for op in OPERATIONS[metadata["system"]]:
                sample=[r for r in observed if r["op"]==op]
                record={"system":metadata["system"],"seed":metadata["seed"],"block":metadata["block"],
                        "load":metadata["role"].removeprefix("validation-"),"operation":op,"offered":len(sample),
                        "incorrect":sum(r["outcome"] is False for r in sample),"unknown":sum(r["outcome"] is None for r in sample)}
                (controls if metadata["block"]=="db-control" else transition_rows).append(record)
    ledger=out/"actions-costs.json"
    archived=json.loads(ledger.read_text()) if ledger.is_file() else {}
    effort=human_effort(Path(__file__).resolve().parents[1]/"costs/human-effort.csv",systems)
    save(out/"human-effort.json",effort)
    comparator_cost={s:{} for s in systems}
    for system in systems:
        per=comparator_cost[system]
        per["one_direct_pair_each_load_minutes"]=sum((j["end"]-j["start"])/60 for j in jobs
            if j["system"]==system and j["phase"]=="direct" and j["seed"]==101)
        per["stopped_direct_total_minutes"]=costs.get(system+"/direct")
        per["pbs_discovery_total_minutes"]=costs.get(system+"/discover")
        per["common_pilot_minutes"]=costs.get(system+"/calibrate")
        per["held_out_validation_minutes"]=costs.get(system+"/validation")
        current=[j for j in archived.get("jobs",[]) if str(j["id"])==str(archived.get("run"))
                 and f"campaign ({system}) / " in j["job"] and j["conclusion"] not in (None,"skipped") and j["minutes"] is not None]
        for method,token in (("pbs"," / discovery"),("direct"," / direct ("),("calibration"," / calibration"),("validation"," / validation")):
            durations=[j["minutes"] for j in current if token in j["job"]]
            per[method+"_complete_job_minutes"]=sum(durations) if durations else None
        pbs,direct=per["pbs_complete_job_minutes"],per["direct_complete_job_minutes"]
        base=forecast_costs.get(system+"/common_healthy_requests_and_readiness")
        avoid=forecast_costs.get(system+"/pbs_tool_install",0)+forecast_costs.get(system+"/native_collection_and_fit",0)
        cheap=[base,max(base,pbs-avoid)] if pbs is not None and base is not None else [None,None]
        first=[j["minutes"] for j in current if " / samples1 (101) / " in j["job"]]
        looks=[j["minutes"] for j in current if " / look1 / " in j["job"]]
        per["control_runner_intervals"]={"b0":cheap,"routing":cheap,"graph_exact":[base,pbs],
            "direct":[direct,direct],"direct_shrunk":[direct,direct],
            "first_pair":[sum(first),sum(first)+sum(looks)] if len(first)==2 else [None,None]}
    completed_minutes=sum(j["minutes"] for j in archived.get("jobs",[]) if j["minutes"] is not None)
    confirmed=mode=="confirm" and all(g["observed_points"]==g["planned"] for g in groups)
    decisions={s:[comparison(rows,groups,s,control,comparator_cost[s],effort["person_minutes"])
                  for control in ("b0","routing","graph_exact","direct","first_pair","direct_shrunk")] for s in systems}
    data={"mode":mode,"groups":groups,"calibration":settings,"identified_validation_complete":confirmed,
        "workflow_stage_runner_minutes":costs,"discovery_stage_minutes":forecast_costs,"comparator_minutes":comparator_cost,
        "archived_completed_runner_minutes_all_series":completed_minutes,"human_minutes":effort["person_minutes"],"database_controls":controls,
        "transition_blocks":transition_rows,"validation_diagnostics":diagnostics,
        "cost_accuracy_decisions":decisions,
        "economic_verdict":"supported against all registered controls" if confirmed and all(v["verdict"].startswith("supported_")
            for series in decisions.values() for v in series) else (
            "a control dominates on the registered portfolio" if confirmed and any(v["verdict"].startswith("control_dominates")
            for series in decisions.values() for v in series) else "undetermined"),
        "model_availability":sum(r["pbs"] is not None for r in rows),"registered_cases":len(rows),
        "unique_pbs_forecasts":len({(r["system"],r["operation"],r["load"]) for r in rows if r["pbs"] is not None})}
    save(out/"results.json",data)
    lines=["# Transfer study results","",f"Series: {mode}. External paired contrasts: {len(rows)} registered. Distinct PBS forecasts: {data['unique_pbs_forecasts']}.",
        "","| System | Footprint | Normal operations/s | Elevated operations/s | Deadline (s) |","|---|---|---:|---:|---:|"]
    for s,conf in settings.items():
        lines.append(f"| {s} | {conf['footprint']} | {conf['rates']['normal']:.2f} | {conf['rates']['elevated']:.2f} | {conf['deadline']} |")
    lines+=["","Mean absolute error is in extra incorrect operations per 1,000. Coverage reports issued PBS forecasts and identified live contrasts.",
        "","| System | Operation | Load | PBS coverage | Identified live | PBS MAE | B0 MAE | Direct MAE |",
        "|---|---|---|---:|---:|---:|---:|---:|"]
    for g in groups:
        def fmt(m):
            v=g["absolute_errors"][m]["mean"]
            return "—" if v is None else f"{v:.2f}"
        lines.append(f"| {g['system']} | {g['operation']} | {g['load']} | {g['pbs_issued']}/{g['planned']} | {g['observed_points']}/{g['planned']} | {fmt('pbs')} | {fmt('b0')} | {fmt('direct')} |")
    lines+=["","### Compute cost","",
            "| System | Healthy calibration (min) | PBS discovery (min) | First direct pair at each load (min) | Stopped direct (min) | Held-out validation (min) |",
            "|---|---:|---:|---:|---:|---:|"]
    for s,c in comparator_cost.items():
        values=[c[key] for key in ("common_pilot_minutes","pbs_discovery_total_minutes","one_direct_pair_each_load_minutes",
                                    "stopped_direct_total_minutes","held_out_validation_minutes")]
        lines.append("| "+s+" | "+" | ".join("—" if v is None else f"{v:.1f}" for v in values)+" |")
    if controls:
        lines+=["","### Database interruption at normal load","",
                "| System | Operation | Offered | Incorrect | Unknown |","|---|---|---:|---:|---:|"]
        for system in systems:
            for op in OPERATIONS[system]:
                subset=[c for c in controls if c["system"]==system and c["operation"]==op]
                if subset:
                    numbers=[sum(c[k] for c in subset) for k in ("offered","incorrect","unknown")]
                    lines.append("| "+system+" | "+op+" | "+" | ".join(map(str,numbers))+" |")
    lines+=["","The comparison buys one fixed portfolio of four forecasts per system and reuses it across all held-out seeds. "
            "The cost JSON includes whole GitHub job times and every direct stopping look. Human preparation and intervention bounds are in human-effort.json. "
            "An unrecorded upper bound prevents a total-effort claim.",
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
